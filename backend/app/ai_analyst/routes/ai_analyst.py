from typing import List
from typing import Optional

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Query
from fastapi import Security
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_analyst.schema.ai_analyst import AlertAnalysisResponse
from app.ai_analyst.schema.ai_analyst import AlertsWithReportsListResponse
from app.ai_analyst.schema.ai_analyst import AlertWithReportDetailResponse
from app.ai_analyst.schema.ai_analyst import CreateJobRequest
from app.ai_analyst.schema.ai_analyst import CreateJobResponse
from app.ai_analyst.schema.ai_analyst import IocDetailResponse
from app.ai_analyst.schema.ai_analyst import IocListResponse
from app.ai_analyst.schema.ai_analyst import JobListResponse
from app.ai_analyst.schema.ai_analyst import MyReviewResponse
from app.ai_analyst.schema.ai_analyst import PalaceConsolidationResponse
from app.ai_analyst.schema.ai_analyst import PalaceSearchResponse
from app.ai_analyst.schema.ai_analyst import QueuePalaceLessonRequest
from app.ai_analyst.schema.ai_analyst import QueuePalaceLessonResponse
from app.ai_analyst.schema.ai_analyst import ReplayRequest
from app.ai_analyst.schema.ai_analyst import ReplayResponse
from app.ai_analyst.schema.ai_analyst import ReportListResponse
from app.ai_analyst.schema.ai_analyst import ReviewDetailResponse
from app.ai_analyst.schema.ai_analyst import ReviewListResponse
from app.ai_analyst.schema.ai_analyst import ReviewStatsResponse
from app.ai_analyst.schema.ai_analyst import SubmitIocsRequest
from app.ai_analyst.schema.ai_analyst import SubmitIocsResponse
from app.ai_analyst.schema.ai_analyst import SubmitReportRequest
from app.ai_analyst.schema.ai_analyst import SubmitReportResponse
from app.ai_analyst.schema.ai_analyst import SubmitReviewRequest
from app.ai_analyst.schema.ai_analyst import SubmitReviewResponse
from app.ai_analyst.schema.ai_analyst import UpdateJobRequest
from app.ai_analyst.schema.ai_analyst import UpdateJobResponse
from app.ai_analyst.services.ai_analyst import create_job
from app.ai_analyst.services.ai_analyst import get_alert_analysis
from app.ai_analyst.services.ai_analyst import get_alert_with_report_by_alert_id
from app.ai_analyst.services.ai_analyst import get_alert_with_report_by_report_id
from app.ai_analyst.services.ai_analyst import get_ioc_by_id
from app.ai_analyst.services.ai_analyst import get_job
from app.ai_analyst.services.ai_analyst import get_my_review
from app.ai_analyst.services.ai_analyst import get_palace_consolidation
from app.ai_analyst.services.ai_analyst import get_review_by_id
from app.ai_analyst.services.ai_analyst import get_review_stats
from app.ai_analyst.services.ai_analyst import list_alerts_with_reports
from app.ai_analyst.services.ai_analyst import list_iocs_by_alert
from app.ai_analyst.services.ai_analyst import list_iocs_by_customer
from app.ai_analyst.services.ai_analyst import list_iocs_by_report
from app.ai_analyst.services.ai_analyst import list_jobs_by_alert
from app.ai_analyst.services.ai_analyst import list_jobs_by_customer
from app.ai_analyst.services.ai_analyst import list_reports_by_alert
from app.ai_analyst.services.ai_analyst import list_reviews_by_customer
from app.ai_analyst.services.ai_analyst import queue_palace_lesson
from app.ai_analyst.services.ai_analyst import submit_iocs
from app.ai_analyst.services.ai_analyst import submit_report
from app.ai_analyst.services.ai_analyst import submit_review
from app.ai_analyst.services.ai_analyst import update_job
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.services.talon import (
    replay_investigation as talon_replay_investigation,
)
from app.connectors.talon.services.talon import (
    search_palace_lessons as talon_search_palace_lessons,
)
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)
from app.db.db_session import get_db
from app.db.universal_models import AiAnalystIoc
from app.db.universal_models import AiAnalystJob
from app.db.universal_models import AiAnalystReport
from app.db.universal_models import AiAnalystReview
from app.incidents.models import Alert
from app.middleware.customer_access import customer_access_handler
from app.middleware.customer_access import enforce_owned_object_access
from app.middleware.customer_access import scoped_customer_codes
from app.middleware.customer_access import verify_customer_code_access
from app.middleware.customer_query import customer_codes_query

ai_analyst_router = APIRouter()


# ── per-object tenancy ────────────────────────────────────────────────────────
#
# Every route below is keyed by an *object* id — a job, a report, an IOC, an alert —
# rather than by a customer code, so the `{customer_code}` guards added in #1050 do
# not reach them. Each AiAnalyst* table carries `customer_code` directly, so one
# lookup answers "whose investigation is this".


async def _enforce_owner(current_user: User, session: AsyncSession, column, condition, subject: str) -> None:
    owner = await session.execute(select(column).where(condition))
    await enforce_owned_object_access(current_user, owner.scalars().first(), session, subject=subject)


async def verify_job_access(
    job_id: str,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> str:
    await _enforce_owner(current_user, session, AiAnalystJob.customer_code, AiAnalystJob.id == job_id, f"job {job_id}")
    return job_id


async def verify_report_access(
    report_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> int:
    await _enforce_owner(
        current_user,
        session,
        AiAnalystReport.customer_code,
        AiAnalystReport.id == report_id,
        f"report {report_id}",
    )
    return report_id


async def verify_ioc_access(
    ioc_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> int:
    await _enforce_owner(current_user, session, AiAnalystIoc.customer_code, AiAnalystIoc.id == ioc_id, f"IOC {ioc_id}")
    return ioc_id


async def verify_review_access(
    review_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> int:
    await _enforce_owner(
        current_user,
        session,
        AiAnalystReview.customer_code,
        AiAnalystReview.id == review_id,
        f"review {review_id}",
    )
    return review_id


async def verify_alert_access(
    alert_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> int:
    """The alert row is the authority on the tenant, not the investigation of it."""
    await _enforce_owner(current_user, session, Alert.customer_code, Alert.id == alert_id, f"alert {alert_id}")
    return alert_id


# --- Job endpoints ---


@ai_analyst_router.post(
    "/jobs",
    response_model=CreateJobResponse,
    description="Register a new AI analyst investigation job",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def create_job_route(
    request: CreateJobRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> CreateJobResponse:
    logger.info(f"Creating AI analyst job for alert {request.alert_id}")
    # The tenant is in the body here, so no path dependency sees it.
    await customer_access_handler.enforce_customer_access(current_user, request.customer_code, session)
    return await create_job(request, session)


@ai_analyst_router.patch(
    "/jobs/{job_id}",
    response_model=UpdateJobResponse,
    description="Update an AI analyst job status",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_job_access),
    ],
)
async def update_job_route(
    job_id: str,
    request: UpdateJobRequest,
    session: AsyncSession = Depends(get_db),
) -> UpdateJobResponse:
    logger.info(f"Updating AI analyst job {job_id}")
    answer = await update_job(job_id, request, session)
    if request.status.value in ("completed", "failed"):
        # talon-analyst is done with the job: CoPilot reads its investigation cards (talon-analyst
        # AP-5), detached, never failing this request. Imported here: the Talon connector's services
        # import much of CoPilot.
        from app.connectors.talon.services import talon_job_cards

        talon_job_cards.read_later(answer.job.id if answer.job is not None else job_id)
    return answer


@ai_analyst_router.get(
    "/jobs/{job_id}",
    response_model=CreateJobResponse,
    description="Get a specific AI analyst job",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_job_access),
    ],
)
async def get_job_route(
    job_id: str,
    session: AsyncSession = Depends(get_db),
) -> CreateJobResponse:
    job = await get_job(job_id, session)
    return CreateJobResponse(success=True, message="Job retrieved", job=job)


@ai_analyst_router.get(
    "/jobs/alert/{alert_id}",
    response_model=JobListResponse,
    description="List all AI analyst jobs for an alert",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_alert_access),
    ],
)
async def list_jobs_by_alert_route(
    alert_id: int,
    session: AsyncSession = Depends(get_db),
) -> JobListResponse:
    jobs = await list_jobs_by_alert(alert_id, session)
    return JobListResponse(success=True, message="Jobs retrieved", jobs=jobs)


@ai_analyst_router.get(
    "/jobs/customer/{customer_code}",
    response_model=JobListResponse,
    description="List all AI analyst jobs for a customer",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def list_jobs_by_customer_route(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
) -> JobListResponse:
    jobs = await list_jobs_by_customer(customer_code, session)
    return JobListResponse(success=True, message="Jobs retrieved", jobs=jobs)


# --- Report endpoints ---


@ai_analyst_router.post(
    "/reports",
    response_model=SubmitReportResponse,
    description="Submit an AI analyst investigation report",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def submit_report_route(
    request: SubmitReportRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> SubmitReportResponse:
    logger.info(f"Submitting AI analyst report for job {request.job_id}")
    await customer_access_handler.enforce_customer_access(current_user, request.customer_code, session)
    return await submit_report(request, session)


@ai_analyst_router.get(
    "/reports/alert/{alert_id}",
    response_model=ReportListResponse,
    description="List all AI analyst reports for an alert",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_alert_access),
    ],
)
async def list_reports_by_alert_route(
    alert_id: int,
    session: AsyncSession = Depends(get_db),
) -> ReportListResponse:
    reports = await list_reports_by_alert(alert_id, session)
    return ReportListResponse(success=True, message="Reports retrieved", reports=reports)


# --- IOC endpoints ---


@ai_analyst_router.post(
    "/iocs",
    response_model=SubmitIocsResponse,
    description="Submit extracted IOCs for a report",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def submit_iocs_route(
    request: SubmitIocsRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> SubmitIocsResponse:
    logger.info(f"Submitting IOCs for report {request.report_id}")
    await customer_access_handler.enforce_customer_access(current_user, request.customer_code, session)
    return await submit_iocs(request, session)


@ai_analyst_router.get(
    "/iocs/report/{report_id}",
    response_model=IocListResponse,
    description="List IOCs for a specific report",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_report_access),
    ],
)
async def list_iocs_by_report_route(
    report_id: int,
    session: AsyncSession = Depends(get_db),
) -> IocListResponse:
    iocs = await list_iocs_by_report(report_id, session)
    return IocListResponse(success=True, message="IOCs retrieved", iocs=iocs)


@ai_analyst_router.get(
    "/iocs/alert/{alert_id}",
    response_model=IocListResponse,
    description="List all IOCs for an alert",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_alert_access),
    ],
)
async def list_iocs_by_alert_route(
    alert_id: int,
    session: AsyncSession = Depends(get_db),
) -> IocListResponse:
    iocs = await list_iocs_by_alert(alert_id, session)
    return IocListResponse(success=True, message="IOCs retrieved", iocs=iocs)


@ai_analyst_router.get(
    "/iocs/customer/{customer_code}",
    response_model=IocListResponse,
    description="List IOCs for a customer, optionally filtered by VT verdict",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def list_iocs_by_customer_route(
    customer_code: str,
    vt_verdict: Optional[str] = Query(None, description="Filter by VirusTotal verdict"),
    session: AsyncSession = Depends(get_db),
) -> IocListResponse:
    iocs = await list_iocs_by_customer(customer_code, session, vt_verdict=vt_verdict)
    return IocListResponse(success=True, message="IOCs retrieved", iocs=iocs)


@ai_analyst_router.get(
    "/iocs/{ioc_id}",
    response_model=IocDetailResponse,
    description="Get a single IOC by id",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_ioc_access),
    ],
)
async def get_ioc_route(
    ioc_id: int,
    session: AsyncSession = Depends(get_db),
) -> IocDetailResponse:
    ioc = await get_ioc_by_id(ioc_id, session)
    return IocDetailResponse(success=True, message="IOC retrieved", ioc=ioc)


# --- Alerts with reports ---


@ai_analyst_router.get(
    "/alerts_with_reports",
    response_model=AlertsWithReportsListResponse,
    description="List all alerts that have an AI analyst report",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def list_alerts_with_reports_route(
    customer_codes: Optional[List[str]] = Depends(customer_codes_query),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AlertsWithReportsListResponse:
    # The requested codes are a filter, not a grant: narrow them to the caller's customers.
    # `[]` means the caller may see none of them, which the service would read as "no filter".
    scoped = await scoped_customer_codes(current_user, customer_codes, session)
    if scoped == []:
        return AlertsWithReportsListResponse(success=True, message="0 alerts with reports found", alerts=[])
    alerts = await list_alerts_with_reports(session, customer_codes=scoped)
    return AlertsWithReportsListResponse(
        success=True,
        message=f"{len(alerts)} alerts with reports found",
        alerts=alerts,
    )


@ai_analyst_router.get(
    "/alerts_with_reports/{alert_id}",
    response_model=AlertWithReportDetailResponse,
    description="Fetch a single alert with its latest AI analyst report",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_alert_access),
    ],
)
async def get_alert_with_report_by_alert_id_route(
    alert_id: int,
    session: AsyncSession = Depends(get_db),
) -> AlertWithReportDetailResponse:
    alert = await get_alert_with_report_by_alert_id(alert_id, session)
    return AlertWithReportDetailResponse(
        success=True,
        message="Alert with report retrieved",
        alert=alert,
    )


@ai_analyst_router.get(
    "/reports/{report_id}",
    response_model=AlertWithReportDetailResponse,
    description="Fetch alert metadata for a single AI analyst report",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_report_access),
    ],
)
async def get_alert_with_report_by_report_id_route(
    report_id: int,
    session: AsyncSession = Depends(get_db),
) -> AlertWithReportDetailResponse:
    alert = await get_alert_with_report_by_report_id(report_id, session)
    return AlertWithReportDetailResponse(
        success=True,
        message="Alert with report retrieved",
        alert=alert,
    )


# --- Combined alert analysis endpoint ---


@ai_analyst_router.get(
    "/alert/{alert_id}",
    response_model=AlertAnalysisResponse,
    description="Get the full AI analysis for an alert (job, report, IOCs)",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_alert_access),
    ],
)
async def get_alert_analysis_route(
    alert_id: int,
    session: AsyncSession = Depends(get_db),
) -> AlertAnalysisResponse:
    job, report, iocs = await get_alert_analysis(alert_id, session)
    if not job:
        return AlertAnalysisResponse(success=False, message="No AI analysis found for this alert")
    return AlertAnalysisResponse(
        success=True,
        message="Alert analysis retrieved",
        job=job,
        report=report,
        iocs=iocs,
    )


# --- Review / Palace lesson / Replay endpoints ---


@ai_analyst_router.post(
    "/reports/{report_id}/review",
    response_model=SubmitReviewResponse,
    description="Submit an analyst review (rubric + IOC corrections) for a report",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_report_access),
    ],
)
async def submit_review_route(
    report_id: int,
    request: SubmitReviewRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> SubmitReviewResponse:
    """
    Persist an analyst review rubric + per-IOC corrections. Scope gated
    (admin OR analyst) via require_any_scope; the authenticated user's id is
    captured as reviewer_user_id for audit.
    """
    logger.info(f"User {current_user.id} submitting review for report {report_id}")
    return await submit_review(
        report_id=report_id,
        request=request,
        reviewer_user_id=current_user.id,
        session=session,
    )


@ai_analyst_router.get(
    "/reports/{report_id}/review/mine",
    response_model=MyReviewResponse,
    description="Fetch the current user's existing review for a report (returns review=null if none yet)",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_report_access),
    ],
)
async def get_my_review_route(
    report_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> MyReviewResponse:
    """UI calls this on open to decide between create-mode and edit-existing-mode."""
    return await get_my_review(
        report_id=report_id,
        reviewer_user_id=current_user.id,
        session=session,
    )


@ai_analyst_router.post(
    "/reports/{report_id}/replay",
    response_model=ReplayResponse,
    description="Replay an investigation for the given report's alert with a forced template override",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_report_access),
        # Never the Talon service account: it would send its own trigger records (talon-analyst AP-2a).
        Depends(refuse_talon_service_account_dependency),
    ],
)
async def replay_report_route(
    report_id: int,
    request: ReplayRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> ReplayResponse:
    """
    Triggers Talon POST /investigate with template_override. The new run will
    create its own AiAnalystJob/Report via Talon's existing webhook callbacks —
    this endpoint does not mutate local DB itself.
    """
    report = await session.get(AiAnalystReport, report_id)
    if not report:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")

    # Guard: customer_code from the client must match the report's, preventing
    # replay injection across tenants
    if request.customer_code != report.customer_code:
        raise HTTPException(
            status_code=400,
            detail=(f"customer_code mismatch: report belongs to {report.customer_code}, " f"got {request.customer_code}"),
        )

    logger.info(
        f"Replaying investigation for report {report_id} (alert {report.alert_id}) " f"with template_override={request.template_override}",
    )
    talon_response = await talon_replay_investigation(
        alert_id=report.alert_id,
        customer_code=request.customer_code,
        template_override=request.template_override,
        sender=request.sender,
        user=current_user,
    )
    return ReplayResponse(
        success=True,
        message="Replay triggered",
        data=talon_response.get("data"),
    )


@ai_analyst_router.post(
    "/palace_lessons",
    response_model=QueuePalaceLessonResponse,
    description="Queue a MemPalace lesson for async ingestion by the NanoClaw drainer",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def queue_palace_lesson_route(
    request: QueuePalaceLessonRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> QueuePalaceLessonResponse:
    logger.info(f"Queuing palace lesson for customer {request.customer_code}")
    await customer_access_handler.enforce_customer_access(current_user, request.customer_code, session)
    return await queue_palace_lesson(request, session)


@ai_analyst_router.get(
    "/reviews/{review_id}",
    response_model=ReviewDetailResponse,
    description="Fetch a single review by id (with nested IOC reviews)",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_review_access),
    ],
)
async def get_review_by_id_route(
    review_id: int,
    session: AsyncSession = Depends(get_db),
) -> ReviewDetailResponse:
    logger.info(f"Fetching review {review_id}")
    review = await get_review_by_id(review_id, session)
    return ReviewDetailResponse(
        success=True,
        message="Review retrieved",
        review=review,
    )


@ai_analyst_router.get(
    "/reviews/customer/{customer_code}",
    response_model=ReviewListResponse,
    description="Review dashboard feed for a customer (newest first, with per-IOC reviews)",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def list_reviews_by_customer_route(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
) -> ReviewListResponse:
    reviews = await list_reviews_by_customer(customer_code, session)
    return ReviewListResponse(
        success=True,
        message=f"{len(reviews)} reviews retrieved",
        reviews=reviews,
    )


@ai_analyst_router.get(
    "/reviews/customer/{customer_code}/stats",
    response_model=ReviewStatsResponse,
    description="Aggregate review metrics (feedback dashboard) for a customer — SQL-side rollup",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def get_review_stats_route(
    customer_code: str,
    recent_limit: int = Query(10, ge=0, le=50, description="How many recent reviews to embed"),
    session: AsyncSession = Depends(get_db),
) -> ReviewStatsResponse:
    logger.info(f"Fetching review stats for customer {customer_code}")
    return await get_review_stats(
        customer_code=customer_code,
        session=session,
        recent_limit=recent_limit,
    )


@ai_analyst_router.get(
    "/palace_lessons/customer/{customer_code}",
    response_model=PalaceSearchResponse,
    description="Preview similar MemPalace lessons for a customer (proxies to Talon /palace/search)",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def search_palace_lessons_route(
    customer_code: str,
    query: str = Query(..., min_length=1, description="Semantic search query"),
    room: Optional[str] = Query(None, description="Optional room filter"),
    limit: int = Query(5, ge=1, le=25, description="Max hits"),
) -> PalaceSearchResponse:
    logger.info(
        f"Searching palace for customer={customer_code} query={query!r} room={room} limit={limit}",
    )
    talon_response = await talon_search_palace_lessons(
        customer_code=customer_code,
        query=query,
        room=room,
        limit=limit,
    )
    # Talon returns {data: {...}} — try to extract the lessons list regardless of shape
    data = talon_response.get("data") or {}
    raw_lessons = data.get("lessons") if isinstance(data, dict) else None
    if raw_lessons is None and isinstance(data, list):
        raw_lessons = data
    if raw_lessons is None:
        raw_lessons = []
    return PalaceSearchResponse(
        success=True,
        message=f"{len(raw_lessons)} palace lessons matched",
        lessons=raw_lessons,
    )


@ai_analyst_router.get(
    "/palace_lessons/customer/{customer_code}/consolidation",
    response_model=PalaceConsolidationResponse,
    description=(
        "Manual consolidation digest for a customer's active MemPalace lessons — "
        "groups by room, flags near-duplicate pairs, and surfaces one-offs about "
        "to be swept. Pure read-only; no Talon round-trip."
    ),
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def get_palace_consolidation_route(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
) -> PalaceConsolidationResponse:
    logger.info(f"Building palace consolidation for customer {customer_code}")
    return await get_palace_consolidation(customer_code, session)
