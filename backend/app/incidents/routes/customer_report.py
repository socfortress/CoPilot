import io
import json
from datetime import datetime
from typing import List
from typing import Optional

from fastapi import APIRouter
from fastapi import BackgroundTasks
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Query
from fastapi import Security
from fastapi.responses import StreamingResponse
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.routes.auth import AuthHandler
from app.auth.services.read_only import ensure_may_write
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_files_dependency,
)
from app.customer_portal.services.notification_events import notify_report_ready
from app.db.db_session import get_db
from app.db.db_session import get_db_session
from app.db.universal_models import Customers
from app.db.universal_models import IncidentManagementCustomerReport
from app.incidents.schema.customer_report import STATUS_IDS_MAX
from app.incidents.schema.customer_report import (
    CustomerReportGenerateBackgroundResponse,
)
from app.incidents.schema.customer_report import CustomerReportGenerateRequest
from app.incidents.schema.customer_report import CustomerReportListResponse
from app.incidents.schema.customer_report import CustomerReportStatusResponse
from app.incidents.schema.customer_report import CustomerReportVisibilityRequest
from app.incidents.services.customer_report import DOWNLOAD_URL_TEMPLATE
from app.incidents.services.customer_report import STATUS_URL_TEMPLATE
from app.incidents.services.customer_report import delete_customer_report
from app.incidents.services.customer_report import generate_customer_report
from app.incidents.services.customer_report import get_customer_report_download
from app.incidents.services.customer_report import list_customer_reports
from app.incidents.services.customer_report import report_statuses
from app.incidents.services.customer_report import resolve_user_names
from app.incidents.services.customer_report import set_report_visibility
from app.incidents.services.customer_report import to_response
from app.middleware.customer_access import customer_access_handler
from app.time_utils import now_utc
from app.time_utils import to_naive_utc

customer_reports_router = APIRouter()


async def _require_report(session: AsyncSession, report_id: int) -> IncidentManagementCustomerReport:
    result = await session.execute(
        select(IncidentManagementCustomerReport).where(IncidentManagementCustomerReport.id == report_id),
    )
    report = result.scalars().first()
    if report is None:
        raise HTTPException(status_code=404, detail=f"Report with ID {report_id} not found")
    return report


def _report_snapshot(report: IncidentManagementCustomerReport) -> dict:
    """What the audit row says of a report, read while the row still exists (a deletion expires it)."""
    return {
        "customer_code": report.customer_code,
        "entity_id": report.id,
        "new_value": {
            "report_name": report.report_name,
            "date_from": report.date_from.isoformat() if report.date_from else None,
            "date_to": report.date_to.isoformat() if report.date_to else None,
        },
    }


async def _audit_report(action: AuditAction, user: User, snapshot: dict) -> None:
    """Who generated, downloaded or deleted which report, in the customer's audit log (#1298)."""
    await record_audit_event(
        action=action,
        actor_user_id=user.id,
        actor_username=user.username,
        entity_type="report",
        **snapshot,
    )


async def _ensure_customer_access(user: User, session: AsyncSession, customer_code: str) -> None:
    if not await customer_access_handler.check_customer_access(user, customer_code, session):
        raise HTTPException(status_code=403, detail=f"Access denied to customer {customer_code}")


@customer_reports_router.post(
    "/generate/background",
    response_model=CustomerReportGenerateBackgroundResponse,
    description="Queue generation of a customer Incident-Management PDF report (aggregated over a date range).",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def generate_report_background(
    request: CustomerReportGenerateRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CustomerReportGenerateBackgroundResponse:
    """Create a ``processing`` placeholder row, then render the PDF in the background.

    The client polls ``GET /status?ids=…`` until ``status`` flips to ``completed``/``failed``,
    then downloads via ``GET /{report_id}/download``.
    """
    await _ensure_customer_access(current_user, db, request.customer_code)
    # A report is filed under the customer: a portal user who may only read it is refused (#1312).
    await ensure_may_write(current_user, request.customer_code, db)

    # Verify the customer exists up front so the caller gets a clean 404.
    customer_result = await db.execute(select(Customers).where(Customers.customer_code == request.customer_code))
    if customer_result.scalars().first() is None:
        raise HTTPException(status_code=404, detail=f"Customer {request.customer_code} not found")

    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    report_name = request.report_name or f"incident_report_{timestamp}"

    role_name = None
    try:
        role_name = RoleEnum(current_user.role_id).name
    except (ValueError, TypeError):
        role_name = None

    if role_name == "customer_user" and request.include_sla:
        # SLA figures are published by the SOC, never self-served (#1187).
        request = request.model_copy(update={"include_sla": False})

    report_record = IncidentManagementCustomerReport(
        report_name=report_name,
        customer_code=request.customer_code,
        bucket_name="incident-management-reports",
        object_key=f"{request.customer_code}/{report_name}_{timestamp}.pdf",
        file_name=f"{report_name}.pdf",
        file_size=0,
        file_hash="pending",
        generated_by=current_user.id,
        generated_by_role=role_name,
        date_from=request.date_from,
        date_to=request.date_to,
        filters_json=json.dumps(
            {
                "date_from": request.date_from.isoformat(),
                "date_to": request.date_to.isoformat(),
                "brand_theme": request.brand_theme,
                "report_template": request.report_template,
                "include_sla": request.include_sla,
            },
        ),
        # Customer-generated reports are always visible to the customer; otherwise
        # honour the analyst/admin's choice from the generation form.
        visible_to_customer=(role_name == "customer_user") or request.visible_to_customer,
        status="processing",
    )
    db.add(report_record)
    await db.commit()
    await db.refresh(report_record)
    report_id = report_record.id

    async def generate_task() -> None:
        try:
            async with get_db_session() as bg_db:
                await generate_customer_report(bg_db, current_user, request, report_id=report_id)
        except Exception as e:  # noqa: BLE001 - status already persisted as failed by the service
            logger.error(f"Background incident report generation failed (ID: {report_id}): {e}")

    background_tasks.add_task(generate_task)
    await _audit_report(AuditAction.REPORT_GENERATE, current_user, _report_snapshot(report_record))

    return CustomerReportGenerateBackgroundResponse(
        success=True,
        message="Report generation queued successfully",
        report_id=report_id,
        report_name=report_name,
        customer_code=request.customer_code,
        status="processing",
        check_status_url=STATUS_URL_TEMPLATE.format(report_id=report_id),
        download_url=DOWNLOAD_URL_TEMPLATE.format(report_id=report_id),
    )


@customer_reports_router.get(
    "",
    response_model=CustomerReportListResponse,
    description="List customer Incident-Management reports (scoped to the user's accessible customers).",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_reports(
    customer_code: Optional[str] = Query(None, description="Filter by customer code"),
    customer_codes: Optional[List[str]] = Query(None, description="Optional subset of customer codes (the portal's customer filter)"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CustomerReportListResponse:
    # The requested subset is intersected with what the caller may see, never widened.
    accessible = await customer_access_handler.resolve_effective_customers(current_user, customer_codes, db)
    # A customer_user (portal) only sees their own reports plus analyst/admin reports
    # explicitly flagged visible; analysts/admins (CoPilot) see everything.
    only_customer_visible = current_user.role_id == RoleEnum.customer_user
    reports = await list_customer_reports(db, accessible, customer_code, only_customer_visible=only_customer_visible)
    names = await resolve_user_names(db, [r.generated_by for r in reports])
    # A failed report's stored error is the exception's own text: the SOC reads it, a
    # customer reads a generic one.
    items = [to_response(r, names.get(r.generated_by), for_customer=only_customer_visible) for r in reports]
    return CustomerReportListResponse(
        reports=items,
        total_count=len(items),
        success=True,
        message="Reports retrieved successfully",
    )


@customer_reports_router.get(
    "/status",
    response_model=CustomerReportStatusResponse,
    description=(
        "Where the named reports' generation stands (status, error, running time), for a poller: "
        "one light query, never the whole list. Ids the caller may not see are listed in `missing`."
    ),
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def report_status(
    ids: List[int] = Query(..., min_length=1, max_length=STATUS_IDS_MAX, description="Report ids, repeated: ?ids=1&ids=2"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CustomerReportStatusResponse:
    # The same visibility as the list: the caller's customers, and for a portal user only
    # their own reports and those shared with them.
    accessible = await customer_access_handler.resolve_effective_customers(current_user, None, db)
    only_customer_visible = current_user.role_id == RoleEnum.customer_user
    reports, missing = await report_statuses(db, ids, accessible, only_customer_visible, to_naive_utc(now_utc()))
    return CustomerReportStatusResponse(reports=reports, missing=missing, success=True, message="Report status retrieved")


@customer_reports_router.get(
    "/{report_id}/download",
    description="Download a customer Incident-Management report PDF.",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def download_report(
    report_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    report = await _require_report(db, report_id)
    await _ensure_customer_access(current_user, db, report.customer_code)
    # A customer_user may only download reports they are allowed to see.
    if current_user.role_id == RoleEnum.customer_user and not (report.visible_to_customer or report.generated_by_role == "customer_user"):
        raise HTTPException(status_code=403, detail="This report is not available.")
    if report.status != "completed":
        raise HTTPException(status_code=409, detail=f"Report is not ready to download (status: {report.status})")

    data = await get_customer_report_download(db, report)
    await _audit_report(AuditAction.REPORT_DOWNLOAD, current_user, _report_snapshot(report))
    return StreamingResponse(
        io.BytesIO(data["file_content"]),
        media_type=data["content_type"],
        headers={"Content-Disposition": f'attachment; filename="{data["file_name"]}"'},
    )


@customer_reports_router.delete(
    "/{report_id}",
    response_model=dict,
    description="Delete a customer Incident-Management report (admin, or the user who generated it).",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def delete_report(
    report_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    report = await _require_report(db, report_id)
    await _ensure_customer_access(current_user, db, report.customer_code)
    await ensure_may_write(current_user, report.customer_code, db)

    is_admin = current_user.role_id == RoleEnum.admin
    is_creator = report.generated_by == current_user.id
    if not (is_admin or is_creator):
        raise HTTPException(status_code=403, detail="Only an admin or the report creator can delete this report")

    report_name = report.report_name
    customer_code = report.customer_code
    snapshot = _report_snapshot(report)
    await delete_customer_report(db, report)
    await _audit_report(AuditAction.REPORT_DELETE, current_user, snapshot)
    logger.info(f"Deleted incident report {report_id} ({report_name}) for customer {customer_code}")
    return {
        "success": True,
        "message": f"Report '{report_name}' deleted successfully",
        "report_id": report_id,
        "report_name": report_name,
        "customer_code": customer_code,
    }


@customer_reports_router.patch(
    "/{report_id}/visibility",
    response_model=dict,
    description="Set whether an analyst/admin report is visible to the customer portal (analyst/admin only).",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def set_report_visibility_endpoint(
    report_id: int,
    request: CustomerReportVisibilityRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    report = await _require_report(db, report_id)
    await _ensure_customer_access(current_user, db, report.customer_code)

    # Customer-generated reports are always visible to the customer; the flag only
    # applies to analyst/admin reports.
    if report.generated_by_role == "customer_user":
        raise HTTPException(status_code=400, detail="Customer-generated reports are always visible to the customer.")

    await set_report_visibility(db, report, request.visible)
    if request.visible:
        # Shared with the customer after it was generated: their users hear of it now (#1282).
        notify_report_ready(report_id)
    logger.info(
        f"{current_user.username} set report {report_id} visible_to_customer={request.visible} " f"for customer {report.customer_code}",
    )
    return {
        "success": True,
        "message": ("Report is now visible to the customer." if request.visible else "Report is now hidden from the customer."),
        "report_id": report_id,
        "visible_to_customer": request.visible,
    }
