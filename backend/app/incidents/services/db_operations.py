import hashlib
import io
import mimetypes
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Tuple
from typing import Union

from fastapi import HTTPException
from fastapi import UploadFile
from loguru import logger
from sqlalchemy import asc
from sqlalchemy import delete
from sqlalchemy import desc
from sqlalchemy import distinct
from sqlalchemy import func
from sqlalchemy import literal_column
from sqlalchemy import or_
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.agents.asset_context.services.agent_match import store_match
from app.auth.models.users import User
from app.data_store.data_store_operations import delete_file
from app.data_store.data_store_operations import download_data_store
from app.data_store.data_store_operations import upload_case_data_store
from app.data_store.data_store_operations import upload_case_report_template_data_store
from app.data_store.data_store_schema import CaseDataStoreCreation
from app.data_store.data_store_schema import CaseReportTemplateDataStoreCreation
from app.incidents.middleware.tag_access import tag_access_handler
from app.incidents.models import AIAnalystTriggerEnabled
from app.incidents.models import Alert
from app.incidents.models import AlertContext
from app.incidents.models import AlertTag
from app.incidents.models import AlertTitleFieldName
from app.incidents.models import AlertToIoC
from app.incidents.models import AlertToTag
from app.incidents.models import Asset
from app.incidents.models import AssetFieldName
from app.incidents.models import Case
from app.incidents.models import CaseAlertLink
from app.incidents.models import CaseComment
from app.incidents.models import CaseDataStore
from app.incidents.models import CaseEvent
from app.incidents.models import CaseReportTemplateDataStore
from app.incidents.models import CaseTask
from app.incidents.models import Comment
from app.incidents.models import CustomerCodeFieldName
from app.incidents.models import FieldName
from app.incidents.models import IoC
from app.incidents.models import IoCFieldName
from app.incidents.models import Notification
from app.incidents.models import ThresholdAlertMetadata
from app.incidents.models import TimestampFieldName
from app.incidents.schema.db_operations import ASSIGNEE_FILTER_UNASSIGNED
from app.incidents.schema.db_operations import VERDICT_FILTER_UNTRIAGED
from app.incidents.schema.db_operations import AlertContextCreate
from app.incidents.schema.db_operations import AlertCreate
from app.incidents.schema.db_operations import AlertIoCCreate
from app.incidents.schema.db_operations import AlertIoCDelete
from app.incidents.schema.db_operations import AlertOut
from app.incidents.schema.db_operations import AlertTagBase
from app.incidents.schema.db_operations import AlertTagCreate
from app.incidents.schema.db_operations import AssetBase
from app.incidents.schema.db_operations import AssetCreate
from app.incidents.schema.db_operations import CaseAlertLinkCreate
from app.incidents.schema.db_operations import CaseAlertLinksCreate
from app.incidents.schema.db_operations import CaseAlertUnLink
from app.incidents.schema.db_operations import CaseAlertUnLinkResponse
from app.incidents.schema.db_operations import CaseCommentBase
from app.incidents.schema.db_operations import CaseCommentCreate
from app.incidents.schema.db_operations import CaseCommentEdit
from app.incidents.schema.db_operations import CaseCreate
from app.incidents.schema.db_operations import CaseOut
from app.incidents.schema.db_operations import CaseReportTemplateDataStoreListResponse
from app.incidents.schema.db_operations import CommentBase
from app.incidents.schema.db_operations import CommentCreate
from app.incidents.schema.db_operations import CommentEdit
from app.incidents.schema.db_operations import IoCBase
from app.incidents.schema.db_operations import LinkedCaseCreate
from app.incidents.schema.db_operations import PutNotification
from app.incidents.schema.db_operations import UpdateAlertStatus
from app.incidents.schema.db_operations import UpdateCaseStatus
from app.incidents.services.alert_priority import attach_case_priority
from app.incidents.services.alert_priority import attach_priority
from app.incidents.services.alert_priority import priority_number_sql
from app.incidents.services.alert_severity import default_severity
from app.incidents.services.alert_severity import severity_of
from app.integrations.alert_creation_settings.models.alert_creation_settings import (
    AlertCreationSettings,
)
from app.middleware.customer_access import customer_access_handler
from app.soc_management.models.sla import AlertSlaTracking
from app.soc_management.services.lifecycle import SlaLifecycleRecorder


def build_alert_out(
    alert: Alert,
    *,
    comments: Optional[List[CommentBase]] = None,
    assets: Optional[List[AssetBase]] = None,
    tags: Optional[List[AlertTagBase]] = None,
    iocs: Optional[List[IoCBase]] = None,
    linked_cases: Optional[List[LinkedCaseCreate]] = None,
) -> AlertOut:
    """Single construction point for an ``AlertOut`` from an ``Alert`` row.

    Twenty call sites in this module used to spell out the same ten scalar fields by hand
    and differ only in which relationship lists they had loaded. That made adding a field
    to the alert response a twenty-site edit, and the fastest way to ship a field that is
    silently missing from four of the listing endpoints. Every caller now goes through
    here; the relationship lists stay per-caller because not all of them eager-load all
    five, and omitting one must keep meaning "empty" exactly as it did before.
    """
    return AlertOut(
        id=alert.id,
        alert_creation_time=alert.alert_creation_time,
        time_closed=alert.time_closed,
        alert_name=alert.alert_name,
        alert_description=alert.alert_description,
        status=alert.status,
        customer_code=alert.customer_code,
        source=alert.source,
        assigned_to=alert.assigned_to,
        escalated=alert.escalated,
        severity=severity_of(alert),
        verdict=alert.verdict,
        verdict_reason=alert.verdict_reason,
        verdict_note=alert.verdict_note,
        verdict_by=alert.verdict_by,
        verdict_at=alert.verdict_at,
        comments=comments or [],
        assets=assets or [],
        tags=tags or [],
        iocs=iocs or [],
        linked_cases=linked_cases or [],
    )


async def customer_code_valid(customer_code: str, db: AsyncSession) -> bool:
    result = await db.execute(select(AlertCreationSettings).where(AlertCreationSettings.customer_code == customer_code))
    if result.scalars().first():
        return True
    raise HTTPException(status_code=404, detail="Customer code not found")


async def alert_total(db: AsyncSession) -> int:
    result = await db.execute(select(Alert))
    return len(result.scalars().all())


async def alerts_closed(db: AsyncSession) -> int:
    result = await db.execute(select(Alert).where(Alert.status == "CLOSED"))
    return len(result.scalars().all())


async def alerts_in_progress(db: AsyncSession) -> int:
    result = await db.execute(select(Alert).where(Alert.status == "IN_PROGRESS"))
    return len(result.scalars().all())


async def alerts_open(db: AsyncSession) -> int:
    result = await db.execute(select(Alert).where(Alert.status == "OPEN"))
    return len(result.scalars().all())


async def alert_total_by_assest_name(db: AsyncSession, asset_name: str) -> int:
    result = await db.execute(select(Alert).join(Asset, Alert.id == Asset.alert_linked).where(Asset.asset_name == asset_name))
    return len(result.scalars().all())


async def alerts_closed_by_asset_name(db: AsyncSession, asset_name: str) -> int:
    result = await db.execute(
        select(Alert).join(Asset, Alert.id == Asset.alert_linked).where((Alert.status == "CLOSED") & (Asset.asset_name == asset_name)),
    )
    return len(result.scalars().all())


async def alerts_in_progress_by_assest_name(db: AsyncSession, asset_name: str) -> int:
    result = await db.execute(
        select(Alert).join(Asset, Alert.id == Asset.alert_linked).where((Alert.status == "IN_PROGRESS") & (Asset.asset_name == asset_name)),
    )
    return len(result.scalars().all())


async def alerts_open_by_assest_name(db: AsyncSession, asset_name: str) -> int:
    result = await db.execute(
        select(Alert).join(Asset, Alert.id == Asset.alert_linked).where((Alert.status == "OPEN") & (Asset.asset_name == asset_name)),
    )
    return len(result.scalars().all())


async def alert_total_by_alert_title(db: AsyncSession, alert_title: str) -> int:
    result = await db.execute(select(Alert).where(Alert.alert_name.like(f"%{alert_title}%")))
    return len(result.scalars().all())


async def alerts_closed_by_alert_title(db: AsyncSession, alert_title: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "CLOSED") & (Alert.alert_name.like(f"%{alert_title}%"))))
    return len(result.scalars().all())


async def alerts_in_progress_by_alert_title(db: AsyncSession, alert_title: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "IN_PROGRESS") & (Alert.alert_name.like(f"%{alert_title}%"))))
    return len(result.scalars().all())


async def alerts_open_by_alert_title(db: AsyncSession, alert_title: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "OPEN") & (Alert.alert_name.like(f"%{alert_title}%"))))
    return len(result.scalars().all())


async def alerts_total_by_assigned_to(db: AsyncSession, assigned_to: str) -> int:
    result = await db.execute(select(Alert).where(Alert.assigned_to == assigned_to))
    return len(result.scalars().all())


async def alerts_closed_by_assigned_to(db: AsyncSession, assigned_to: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "CLOSED") & (Alert.assigned_to == assigned_to)))
    return len(result.scalars().all())


async def alerts_in_progress_by_assigned_to(db: AsyncSession, assigned_to: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "IN_PROGRESS") & (Alert.assigned_to == assigned_to)))
    return len(result.scalars().all())


async def alerts_open_by_assigned_to(db: AsyncSession, assigned_to: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "OPEN") & (Alert.assigned_to == assigned_to)))
    return len(result.scalars().all())


async def alerts_total_by_customer_code(db: AsyncSession, customer_code: str) -> int:
    result = await db.execute(select(Alert).where(Alert.customer_code == customer_code))
    return len(result.scalars().all())


async def alerts_closed_by_customer_code(db: AsyncSession, customer_code: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "CLOSED") & (Alert.customer_code == customer_code)))
    return len(result.scalars().all())


async def alerts_in_progress_by_customer_code(db: AsyncSession, customer_code: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "IN_PROGRESS") & (Alert.customer_code == customer_code)))
    return len(result.scalars().all())


async def alerts_open_by_customer_code(db: AsyncSession, customer_code: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "OPEN") & (Alert.customer_code == customer_code)))
    return len(result.scalars().all())


async def alerts_total_by_source(db: AsyncSession, source: str) -> int:
    result = await db.execute(select(Alert).where(Alert.source == source))
    return len(result.scalars().all())


async def alerts_closed_by_source(db: AsyncSession, source: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "CLOSED") & (Alert.source == source)))
    return len(result.scalars().all())


async def alerts_in_progress_by_source(db: AsyncSession, source: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "IN_PROGRESS") & (Alert.source == source)))
    return len(result.scalars().all())


async def alerts_open_by_source(db: AsyncSession, source: str) -> int:
    result = await db.execute(select(Alert).where((Alert.status == "OPEN") & (Alert.source == source)))
    return len(result.scalars().all())


async def alert_total_by_customer_codes(db: AsyncSession, customer_codes: List[str]) -> int:
    """Get total alerts for multiple customer codes"""
    result = await db.execute(select(Alert).where(Alert.customer_code.in_(customer_codes)))
    return len(result.scalars().all())


async def alerts_closed_by_customer_codes(db: AsyncSession, customer_codes: List[str]) -> int:
    """Get closed alerts for multiple customer codes"""
    result = await db.execute(select(Alert).where((Alert.status == "CLOSED") & (Alert.customer_code.in_(customer_codes))))
    return len(result.scalars().all())


async def alerts_in_progress_by_customer_codes(db: AsyncSession, customer_codes: List[str]) -> int:
    """Get in-progress alerts for multiple customer codes"""
    result = await db.execute(select(Alert).where((Alert.status == "IN_PROGRESS") & (Alert.customer_code.in_(customer_codes))))
    return len(result.scalars().all())


async def alerts_open_by_customer_codes(db: AsyncSession, customer_codes: List[str]) -> int:
    """Get open alerts for multiple customer codes"""
    result = await db.execute(select(Alert).where((Alert.status == "OPEN") & (Alert.customer_code.in_(customer_codes))))
    return len(result.scalars().all())


async def alert_visibility_filters_for_user(
    user: User,
    db: AsyncSession,
    customer_codes: Optional[List[str]] = None,
) -> Optional[List[Any]]:
    """WHERE clauses restricting ``Alert`` rows to what ``user`` may see.

    Combines customer scoping (``customer_access_handler``, intersected with an
    optional requested subset) and tag RBAC (``tag_access_handler``). Returns
    ``None`` when the user can see no alert at all — callers must short-circuit
    to an empty result rather than run an unfiltered query. This is the single
    definition every read *and* write path (counts, listings, bulk deletes) must
    go through, so a tag-restricted analyst can never touch an alert the list
    would not show them — the Customer Portal's AI report surface included
    (``customer_portal/services/ai_reports.py`` adds its own switch on top).
    """
    from sqlalchemy import and_
    from sqlalchemy import exists
    from sqlalchemy import or_

    filters: List[Any] = []

    accessible_customers = await customer_access_handler.resolve_effective_customers(user, customer_codes, db)
    if "*" not in accessible_customers:
        if not accessible_customers:
            return None
        filters.append(Alert.customer_code.in_(accessible_customers))

    tag_filters = await tag_access_handler.build_alert_query_filters(user, db)
    accessible_tags = tag_filters["accessible_tags"]

    if "*" not in accessible_tags:
        # Correlated on Alert only: a caller whose query also joins AlertToTag (the
        # filtered list does, for its tag criterion) would otherwise correlate that
        # table too, leaving the subquery without a FROM clause.
        tag_conditions = []
        if accessible_tags:
            tag_conditions.append(
                exists(
                    select(AlertToTag.alert_id)
                    .where(
                        and_(
                            AlertToTag.alert_id == Alert.id,
                            AlertToTag.tag_id.in_(accessible_tags),
                        ),
                    )
                    .correlate(Alert),
                ),
            )
        if tag_filters["include_untagged"]:
            tag_conditions.append(~exists(select(AlertToTag.alert_id).where(AlertToTag.alert_id == Alert.id).correlate(Alert)))

        if not tag_conditions:
            return None
        filters.append(or_(*tag_conditions))

    return filters


async def _count_alerts_for_user(user: User, db: AsyncSession, customer_codes: Optional[List[str]], *extra) -> int:
    filters = await alert_visibility_filters_for_user(user, db, customer_codes)
    if filters is None:
        return 0
    result = await db.execute(select(func.count(Alert.id)).where(*extra, *filters))
    return result.scalar_one()


async def alert_total_for_user(user: User, db: AsyncSession, customer_codes: Optional[List[str]] = None) -> int:
    """Get total alerts count with customer and tag filtering"""
    return await _count_alerts_for_user(user, db, customer_codes)


class StatusCounts(NamedTuple):
    """Per-status totals of alerts or cases, from one grouped query."""

    total: int = 0
    open: int = 0
    in_progress: int = 0
    closed: int = 0
    pending_customer: int = 0


def _status_counts(rows) -> StatusCounts:
    by_status = {status: count for status, count in rows}
    return StatusCounts(
        total=sum(by_status.values()),
        open=by_status.get("OPEN", 0),
        in_progress=by_status.get("IN_PROGRESS", 0),
        closed=by_status.get("CLOSED", 0),
        pending_customer=by_status.get("PENDING_CUSTOMER", 0),
    )


async def alert_status_counts(db: AsyncSession, visibility: List[Any]) -> StatusCounts:
    """Alert totals per status within already-built visibility filters, in one ``GROUP BY`` query."""
    result = await db.execute(select(Alert.status, func.count(Alert.id)).where(*visibility).group_by(Alert.status))
    return _status_counts(result.all())


async def alert_status_counts_for_user(user: User, db: AsyncSession, customer_codes: Optional[List[str]] = None) -> StatusCounts:
    """Alert totals per status, with customer and tag filtering."""
    filters = await alert_visibility_filters_for_user(user, db, customer_codes)
    if filters is None:
        return StatusCounts()
    return await alert_status_counts(db, filters)


def _alert_criteria(
    assigned_to: Optional[str] = None,
    alert_title: Optional[str] = None,
    customer_code: Optional[str] = None,
    customer_codes: Optional[List[str]] = None,
    source: Optional[str] = None,
    asset_name: Optional[str] = None,
    status: Optional[Union[str, List[str]]] = None,
    tags: Optional[List[str]] = None,
    ioc_value: Optional[str] = None,
    verdict: Optional[str] = None,
    verdict_reason: Optional[str] = None,
    severity: Optional[List[str]] = None,
    escalated: Optional[bool] = None,
    linked_to_case: Optional[bool] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    alert_name: Optional[str] = None,
    opened_from: Optional[datetime] = None,
    opened_before: Optional[datetime] = None,
) -> List[Any]:
    """WHERE clauses for the alert filter set, shared by the page and its count.

    Asset, tag and IoC criteria name the joined tables; both queries join them the
    same way. ``date_from`` / ``date_to`` bound ``alert_creation_time`` inclusively and
    must be naive UTC, like the column.

    ``alert_name`` is an exact match (``alert_title`` searches). ``opened_from`` (inclusive)
    and ``opened_before`` (exclusive) bound when the alert reached the SOC, its SLA clock's
    ``opened_at``, which ingest never moves: the window the portal's Activity page counts
    in (#1284), so a click on one of its slices lists exactly what it counted.
    """
    filters: List[Any] = []
    if assigned_to == ASSIGNEE_FILTER_UNASSIGNED:
        # Unassigning stores NULL; an empty string is treated the same (#1331).
        filters.append(or_(Alert.assigned_to.is_(None), Alert.assigned_to == ""))
    elif assigned_to:
        filters.append(Alert.assigned_to == assigned_to)
    if alert_title:
        filters.append(Alert.alert_name.like(f"%{alert_title}%"))
    if customer_code:
        filters.append(Alert.customer_code == customer_code)
    if customer_codes:
        filters.append(Alert.customer_code.in_(customer_codes))
    if source:
        filters.append(Alert.source == source)
    if asset_name:
        filters.append(Asset.asset_name == asset_name)
    if status:
        # One status or any of several (#1331): "everything not closed" is one query.
        filters.append(Alert.status.in_([status] if isinstance(status, str) else status))
    if tags:
        filters.append(AlertTag.tag.in_(tags))
    if ioc_value:
        filters.append(IoC.value == ioc_value)
    if verdict:
        # UNTRIAGED is a filter-only sentinel, not a stored value: the untriaged state is
        # NULL on the column, and "no verdict yet" is exactly the slice an analyst working
        # a review queue wants (GitHub issue #1085).
        filters.append(Alert.verdict.is_(None) if verdict == VERDICT_FILTER_UNTRIAGED else Alert.verdict == verdict)
    if verdict_reason:
        filters.append(Alert.verdict_reason == verdict_reason)
    if severity:
        # Any of the levels. NULL means the source gave none and reads as the deployment
        # default (`severity_of`), so the default level's slice includes those alerts:
        # the filter must agree with the severity every other read path shows (#1322).
        by_severity = Alert.severity.in_(severity)
        if default_severity() in severity:
            by_severity = or_(by_severity, Alert.severity.is_(None))
        filters.append(by_severity)
    if escalated is not None:
        filters.append(Alert.escalated.is_(escalated))
    if linked_to_case is not None:
        # alert_id is part of the link's primary key, never NULL, so NOT IN is safe.
        linked = Alert.id.in_(select(CaseAlertLink.alert_id))
        filters.append(linked if linked_to_case else ~linked)
    if date_from:
        filters.append(Alert.alert_creation_time >= date_from)
    if date_to:
        filters.append(Alert.alert_creation_time <= date_to)
    if alert_name:
        filters.append(Alert.alert_name == alert_name)
    if opened_from or opened_before:
        opened = select(AlertSlaTracking.alert_id)
        if opened_from:
            opened = opened.where(AlertSlaTracking.opened_at >= opened_from)
        if opened_before:
            opened = opened.where(AlertSlaTracking.opened_at < opened_before)
        filters.append(Alert.id.in_(opened))
    return filters


#: ``sort_by`` values of the filtered alert list (#1412).
SORT_BY_ID = "id"
SORT_BY_PRIORITY = "priority"


def _matching_alerts(filters: List[Any]):
    """The ids of the alerts matching ``filters``, as a subquery for ``Alert.id.in_()``.

    The filters may name the joined tables, joined as the page's and the count's own queries join
    them; an alert matches when one joined row does, as with their ``DISTINCT``. Correlates nothing,
    so the outer query's ``Alert`` stays its own (the visibility clauses inside correlate to this
    subquery's ``Alert``)."""
    return (
        select(Alert.id)
        .join(Asset, Asset.alert_linked == Alert.id, isouter=True)
        .join(AlertToTag, AlertToTag.alert_id == Alert.id, isouter=True)
        .join(AlertTag, AlertToTag.tag_id == AlertTag.id, isouter=True)
        .join(AlertToIoC, AlertToIoC.alert_id == Alert.id, isouter=True)
        .join(IoC, AlertToIoC.ioc_id == IoC.id, isouter=True)
        .where(*filters)
        .correlate(None)
    )


async def alerts_total_multiple_filters(
    db: AsyncSession,
    assigned_to: Optional[str] = None,
    alert_title: Optional[str] = None,
    customer_code: Optional[str] = None,
    customer_codes: Optional[List[str]] = None,
    source: Optional[str] = None,
    asset_name: Optional[str] = None,
    status: Optional[Union[str, List[str]]] = None,
    tags: Optional[List[str]] = None,
    ioc_value: Optional[str] = None,
    verdict: Optional[str] = None,
    verdict_reason: Optional[str] = None,
    severity: Optional[List[str]] = None,
    escalated: Optional[bool] = None,
    linked_to_case: Optional[bool] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    visibility: Optional[List[Any]] = None,
    alert_name: Optional[str] = None,
    opened_from: Optional[datetime] = None,
    opened_before: Optional[datetime] = None,
    priority: Optional[List[int]] = None,
) -> int:
    """Count alerts matching the filter set.

    ``customer_code`` filters to a single customer; ``customer_codes`` to a set — mirrors
    ``list_alerts_multiple_filters`` so the count and the page it annotates stay in sync.
    Pass the same ``visibility`` (``alert_visibility_filters_for_user``) to both, or the
    count includes alerts the page would hide from the user.
    """
    filters = _alert_criteria(
        assigned_to=assigned_to,
        alert_title=alert_title,
        customer_code=customer_code,
        customer_codes=customer_codes,
        source=source,
        asset_name=asset_name,
        status=status,
        tags=tags,
        ioc_value=ioc_value,
        verdict=verdict,
        verdict_reason=verdict_reason,
        severity=severity,
        escalated=escalated,
        linked_to_case=linked_to_case,
        date_from=date_from,
        date_to=date_to,
        alert_name=alert_name,
        opened_from=opened_from,
        opened_before=opened_before,
    )

    if priority:
        # As the page reads it (#1412): one row per alert, its priority evaluated once.
        query = (
            select(func.count())
            .select_from(Alert)
            .where(Alert.id.in_(_matching_alerts([*filters, *(visibility or [])])), priority_number_sql(Alert).in_(priority))
        )
    else:
        query = (
            select(func.count(distinct(Alert.id)))
            .select_from(Alert)
            .join(Asset, Asset.alert_linked == Alert.id, isouter=True)  # Join with Asset table
            .join(AlertToTag, AlertToTag.alert_id == Alert.id, isouter=True)  # Join with AlertToTag table
            .join(AlertTag, AlertToTag.tag_id == AlertTag.id, isouter=True)  # Join with AlertTag table
            .join(AlertToIoC, AlertToIoC.alert_id == Alert.id, isouter=True)  # Join with AlertToIoC table
            .join(IoC, AlertToIoC.ioc_id == IoC.id, isouter=True)  # Join with IoC table
            .where(*filters, *(visibility or []))
        )

    result = await db.execute(query)
    total = result.scalar_one()
    return total


async def alerts_closed_multiple_filters(
    db: AsyncSession,
    assigned_to: Optional[str] = None,
    alert_title: Optional[str] = None,
    customer_code: Optional[str] = None,
    source: Optional[str] = None,
    asset_name: Optional[str] = None,
    status: Optional[str] = None,
    tags: Optional[List[str]] = None,
    ioc_value: Optional[str] = None,
) -> int:
    # Include the status filter
    filters = [Alert.status == "CLOSED"]
    if assigned_to:
        filters.append(Alert.assigned_to == assigned_to)
    if alert_title:
        filters.append(Alert.alert_name.like(f"%{alert_title}%"))
    if customer_code:
        filters.append(Alert.customer_code == customer_code)
    if source:
        filters.append(Alert.source == source)
    if asset_name:
        filters.append(Asset.asset_name == asset_name)
    if status:
        filters.append(Alert.status == status)
    if tags:
        filters.append(AlertTag.tag.in_(tags))
    if ioc_value:
        filters.append(IoC.value == ioc_value)

    # Build the query with dynamic filters
    query = (
        select(func.count(distinct(Alert.id)))
        .select_from(Alert)
        .join(Asset, Asset.alert_linked == Alert.id, isouter=True)  # Join with Asset table
        .join(AlertToTag, AlertToTag.alert_id == Alert.id, isouter=True)  # Join with AlertToTag table
        .join(AlertTag, AlertToTag.tag_id == AlertTag.id, isouter=True)  # Join with AlertTag table
        .join(AlertToIoC, AlertToIoC.alert_id == Alert.id, isouter=True)  # Join with AlertToIoC table
        .join(IoC, AlertToIoC.ioc_id == IoC.id, isouter=True)  # Join with IoC table
        .where(*filters)
    )

    result = await db.execute(query)
    closed_count = result.scalar_one()
    return closed_count


async def alerts_in_progress_multiple_filters(
    db: AsyncSession,
    assigned_to: Optional[str] = None,
    alert_title: Optional[str] = None,
    customer_code: Optional[str] = None,
    source: Optional[str] = None,
    asset_name: Optional[str] = None,
    status: Optional[str] = None,
    tags: Optional[List[str]] = None,
    ioc_value: Optional[str] = None,
) -> int:
    filters = [Alert.status == "IN_PROGRESS"]
    if assigned_to:
        filters.append(Alert.assigned_to == assigned_to)
    if alert_title:
        filters.append(Alert.alert_name.like(f"%{alert_title}%"))
    if customer_code:
        filters.append(Alert.customer_code == customer_code)
    if source:
        filters.append(Alert.source == source)
    if asset_name:
        filters.append(Asset.asset_name == asset_name)
    if status:
        filters.append(Alert.status == status)
    if tags:
        filters.append(AlertTag.tag.in_(tags))
    if ioc_value:
        filters.append(IoC.value == ioc_value)

    query = (
        select(func.count(distinct(Alert.id)))
        .select_from(Alert)
        .join(Asset, Asset.alert_linked == Alert.id, isouter=True)  # Join with Asset table
        .join(AlertToTag, AlertToTag.alert_id == Alert.id, isouter=True)  # Join with AlertToTag table
        .join(AlertTag, AlertToTag.tag_id == AlertTag.id, isouter=True)  # Join with AlertTag table
        .join(AlertToIoC, AlertToIoC.alert_id == Alert.id, isouter=True)  # Join with AlertToIoC table
        .join(IoC, AlertToIoC.ioc_id == IoC.id, isouter=True)  # Join with IoC table
        .where(*filters)
    )

    result = await db.execute(query)
    in_progress_count = result.scalar_one()
    return in_progress_count


async def alerts_open_multiple_filters(
    db: AsyncSession,
    assigned_to: Optional[str] = None,
    alert_title: Optional[str] = None,
    customer_code: Optional[str] = None,
    source: Optional[str] = None,
    asset_name: Optional[str] = None,
    status: Optional[str] = None,
    tags: Optional[List[str]] = None,
    ioc_value: Optional[str] = None,
) -> int:
    filters = [Alert.status == "OPEN"]
    if assigned_to:
        filters.append(Alert.assigned_to == assigned_to)
    if alert_title:
        filters.append(Alert.alert_name.like(f"%{alert_title}%"))
    if customer_code:
        filters.append(Alert.customer_code == customer_code)
    if source:
        filters.append(Alert.source == source)
    if asset_name:
        filters.append(Asset.asset_name == asset_name)
    if status:
        filters.append(Alert.status == status)
    if tags:
        filters.append(AlertTag.tag.in_(tags))
    if ioc_value:
        filters.append(IoC.value == ioc_value)

    query = (
        select(func.count(distinct(Alert.id)))
        .select_from(Alert)
        .join(Asset, Asset.alert_linked == Alert.id, isouter=True)  # Join with Asset table
        .join(AlertToTag, AlertToTag.alert_id == Alert.id, isouter=True)  # Join with AlertToTag table
        .join(AlertTag, AlertToTag.tag_id == AlertTag.id, isouter=True)  # Join with AlertTag table
        .join(AlertToIoC, AlertToIoC.alert_id == Alert.id, isouter=True)  # Join with AlertToIoC table
        .join(IoC, AlertToIoC.ioc_id == IoC.id, isouter=True)  # Join with IoC table
        .where(*filters)
    )

    result = await db.execute(query)
    open_count = result.scalar_one()
    return open_count


async def alerts_total_by_ioc(db: AsyncSession, ioc_value: str) -> int:
    result = await db.execute(
        select(Alert)
        .join(AlertToIoC, Alert.id == AlertToIoC.alert_id)
        .join(IoC, AlertToIoC.ioc_id == IoC.id)
        .where(IoC.value == ioc_value),
    )
    return len(result.scalars().all())


async def alerts_closed_by_ioc(db: AsyncSession, ioc_value: str) -> int:
    result = await db.execute(
        select(Alert)
        .join(AlertToIoC, Alert.id == AlertToIoC.alert_id)
        .join(IoC, AlertToIoC.ioc_id == IoC.id)
        .where((Alert.status == "CLOSED") & (IoC.value == ioc_value)),
    )
    return len(result.scalars().all())


async def alerts_in_progress_by_ioc(db: AsyncSession, ioc_value: str) -> int:
    result = await db.execute(
        select(Alert)
        .join(AlertToIoC, Alert.id == AlertToIoC.alert_id)
        .join(IoC, AlertToIoC.ioc_id == IoC.id)
        .where((Alert.status == "IN_PROGRESS") & (IoC.value == ioc_value)),
    )
    return len(result.scalars().all())


async def alerts_open_by_ioc(db: AsyncSession, ioc_value: str) -> int:
    result = await db.execute(
        select(Alert)
        .join(AlertToIoC, Alert.id == AlertToIoC.alert_id)
        .join(IoC, AlertToIoC.ioc_id == IoC.id)
        .where((Alert.status == "OPEN") & (IoC.value == ioc_value)),
    )
    return len(result.scalars().all())


async def alerts_total_by_tag(db: AsyncSession, tag: str) -> int:
    result = await db.execute(
        select(Alert)
        .join(AlertToTag, Alert.id == AlertToTag.alert_id)
        .join(AlertTag, AlertToTag.tag_id == AlertTag.id)
        .where(AlertTag.tag == tag),
    )
    return len(result.scalars().all())


async def alerts_closed_by_tag(db: AsyncSession, tag: str) -> int:
    result = await db.execute(
        select(Alert)
        .join(AlertToTag, Alert.id == AlertToTag.alert_id)
        .join(AlertTag, AlertToTag.tag_id == AlertTag.id)
        .where((Alert.status == "CLOSED") & (AlertTag.tag == tag)),
    )
    return len(result.scalars().all())


async def alerts_in_progress_by_tag(db: AsyncSession, tag: str) -> int:
    result = await db.execute(
        select(Alert)
        .join(AlertToTag, Alert.id == AlertToTag.alert_id)
        .join(AlertTag, AlertToTag.tag_id == AlertTag.id)
        .where((Alert.status == "IN_PROGRESS") & (AlertTag.tag == tag)),
    )
    return len(result.scalars().all())


async def alerts_open_by_tag(db: AsyncSession, tag: str) -> int:
    result = await db.execute(
        select(Alert)
        .join(AlertToTag, Alert.id == AlertToTag.alert_id)
        .join(AlertTag, AlertToTag.tag_id == AlertTag.id)
        .where((Alert.status == "OPEN") & (AlertTag.tag == tag)),
    )
    return len(result.scalars().all())


async def validate_source_exists(source: str, session: AsyncSession):
    # Check each of the FieldName tables and ensure each contains at least one entry for the source
    field_names = await get_field_names(source, session)
    asset_names = await get_asset_names(source, session)
    timefield_names = await get_timefield_names(source, session)
    alert_title_names = await get_alert_title_names(source, session)

    if not field_names or not asset_names or not timefield_names or not alert_title_names:
        raise HTTPException(status_code=400, detail="Source does not exist")


async def get_field_names(source: str, session: AsyncSession):
    result = await session.execute(select(FieldName.field_name).where(FieldName.source == source).distinct())
    return result.scalars().all()


async def get_asset_names(source: str, session: AsyncSession):
    result = await session.execute(select(AssetFieldName.field_name).where(AssetFieldName.source == source).distinct())
    return result.scalars().first()


async def get_timefield_names(source: str, session: AsyncSession):
    result = await session.execute(select(TimestampFieldName.field_name).where(TimestampFieldName.source == source).distinct())
    return result.scalars().first()


async def get_ioc_names(source: str, session: AsyncSession):
    result = await session.execute(select(IoCFieldName.field_name).where(IoCFieldName.source == source).distinct())
    return result.scalars().all()


async def get_alert_title_names(source: str, session: AsyncSession):
    result = await session.execute(select(AlertTitleFieldName.field_name).where(AlertTitleFieldName.source == source).distinct())
    return result.scalars().first()


# ! NOT USING FOR NOW. GETTING THE CUSTOMER CODE FROM THE ALERTS SOURCE FIELD INSTEAD ! #
async def get_customer_code_names(source: str, session: AsyncSession):
    result = await session.execute(select(CustomerCodeFieldName.field_name).where(CustomerCodeFieldName.source == source).distinct())
    return result.scalars().first()


async def get_customer_ai_trigger(customer_code: str, session: AsyncSession):
    result = await session.execute(select(AIAnalystTriggerEnabled).where(AIAnalystTriggerEnabled.customer_code == customer_code))
    notification = result.scalars().first()
    logger.info(f"AI Notification: {notification}")
    return [notification] if notification is not None else []


async def put_customer_ai_trigger(notification: PutNotification, session: AsyncSession):
    result = await session.execute(
        select(AIAnalystTriggerEnabled).where(AIAnalystTriggerEnabled.customer_code == notification.customer_code),
    )
    existing_notification = result.scalars().first()
    if existing_notification is None:
        new_notification = AIAnalystTriggerEnabled(**notification.model_dump())
        session.add(new_notification)
    else:
        existing_notification.customer_code = notification.customer_code
        existing_notification.enabled = notification.enabled
    await session.commit()


async def get_customer_notification(customer_code: str, session: AsyncSession):
    result = await session.execute(select(Notification).where(Notification.customer_code == customer_code))
    notification = result.scalars().first()
    logger.info(f"Notification: {notification}")
    return [notification] if notification is not None else []


async def put_customer_notification(notification: PutNotification, session: AsyncSession):
    result = await session.execute(select(Notification).where(Notification.customer_code == notification.customer_code))
    existing_notification = result.scalars().first()
    if existing_notification is None:
        new_notification = Notification(**notification.model_dump())
        session.add(new_notification)
    else:
        existing_notification.customer_code = notification.customer_code
        existing_notification.shuffle_workflow_id = notification.shuffle_workflow_id
        existing_notification.enabled = notification.enabled
    await session.commit()


async def add_field_name(source: str, field_name: str, session: AsyncSession):
    result = await session.execute(select(FieldName).where((FieldName.source == source) & (FieldName.field_name == field_name)))
    existing_field = result.scalars().first()
    if existing_field is None:
        field = FieldName(source=source, field_name=field_name)
        session.add(field)


async def add_asset_name(source: str, asset_name: str, session: AsyncSession):
    result = await session.execute(
        select(AssetFieldName).where((AssetFieldName.source == source) & (AssetFieldName.field_name == asset_name)),
    )
    existing_asset = result.scalars().first()
    if existing_asset is None:
        asset = AssetFieldName(source=source, field_name=asset_name)
        session.add(asset)


async def add_timefield_name(source: str, timefield_name: str, session: AsyncSession):
    result = await session.execute(
        select(TimestampFieldName).where((TimestampFieldName.source == source) & (TimestampFieldName.field_name == timefield_name)),
    )
    existing_timefield = result.scalars().first()
    if existing_timefield is None:
        timefield = TimestampFieldName(source=source, field_name=timefield_name)
        session.add(timefield)


async def add_alert_title_name(source: str, alert_title_name: str, session: AsyncSession):
    result = await session.execute(
        select(AlertTitleFieldName).where((AlertTitleFieldName.source == source) & (AlertTitleFieldName.field_name == alert_title_name)),
    )
    existing_alert_title = result.scalars().first()
    if existing_alert_title is None:
        alert_title = AlertTitleFieldName(source=source, field_name=alert_title_name)
        session.add(alert_title)


async def add_ioc_name(source: str, ioc_name: str, session: AsyncSession):
    result = await session.execute(
        select(IoCFieldName).where((IoCFieldName.source == source) & (IoCFieldName.field_name == ioc_name)),
    )
    existing_ioc = result.scalars().first()
    if existing_ioc is None:
        ioc = IoCFieldName(source=source, field_name=ioc_name)
        session.add(ioc)


# ! NOT USING FOR NOW. GETTING THE CUSTOMER CODE FROM THE ALERTS SOURCE FIELD INSTEAD ! #
async def add_customer_code_name(source: str, customer_code_name: str, session: AsyncSession):
    result = await session.execute(
        select(CustomerCodeFieldName).where(
            (CustomerCodeFieldName.source == source) & (CustomerCodeFieldName.field_name == customer_code_name),
        ),
    )
    existing_customer_code = result.scalars().first()
    if existing_customer_code is None:
        customer_code = CustomerCodeFieldName(source=source, field_name=customer_code_name)
        session.add(customer_code)


async def replace_field_name(source: str, field_names: List[str], session: AsyncSession):
    # First delete all the field names for this source, then add the new field names
    result = await session.execute(select(FieldName).where(FieldName.source == source))
    fields = result.scalars().all()

    # Delete all the field names for this source
    for field in fields:
        await session.delete(field)

    # Add the new field names
    for field_name in field_names:
        await add_field_name(source, field_name, session)

    # Commit the changes
    await session.commit()


async def replace_ioc_name(source: str, ioc_names: List[str], session: AsyncSession):
    # First delete all the ioc names for this source, then add the new ioc names
    result = await session.execute(select(IoCFieldName).where(IoCFieldName.source == source))
    iocs = result.scalars().all()

    # Delete all the ioc names for this source
    for ioc in iocs:
        await session.delete(ioc)

    # Add the new ioc names
    for ioc_name in ioc_names:
        await add_ioc_name(source, ioc_name, session)

    # Commit the changes
    await session.commit()


async def replace_asset_name(source: str, asset_name: str, session: AsyncSession):
    # Load the current asset for this source from the DB, then delete it and replace it with `asset_name`
    result = await session.execute(select(AssetFieldName).where(AssetFieldName.source == source))
    assets = result.scalars().all()

    # Assuming you want to update the field_name for all assets matching the source
    for asset in assets:
        asset.field_name = asset_name

    # Commit the changes
    await session.commit()


async def replace_timefield_name(source: str, timefield_name: str, session: AsyncSession):
    # Load the current timefield for this source from the DB, then delete it and replace it with `timefield_name`
    result = await session.execute(select(TimestampFieldName).where(TimestampFieldName.source == source))
    timefields = result.scalars().all()

    # Assuming you want to update the field_name for all timefields matching the source
    for timefield in timefields:
        timefield.field_name = timefield_name

    # Commit the changes
    await session.commit()


async def replace_alert_title_name(source: str, alert_title_name: str, session: AsyncSession):
    # Load the current alert_title for this source from the DB, then delete it and replace it with `alert_title_name`
    result = await session.execute(select(AlertTitleFieldName).where(AlertTitleFieldName.source == source))
    alert_titles = result.scalars().all()

    # Assuming you want to update the field_name for all alert_titles matching the source
    for alert_title in alert_titles:
        alert_title.field_name = alert_title_name

    # Commit the changes
    await session.commit()


# ! NOT USING FOR NOW. GETTING THE CUSTOMER CODE FROM THE ALERTS SOURCE FIELD INSTEAD ! #
async def replace_customer_code_name(source: str, customer_code_name: str, session: AsyncSession):
    # Load the current customer_code for this source from the DB, then delete it and replace it with `customer_code_name`
    result = await session.execute(select(CustomerCodeFieldName).where(CustomerCodeFieldName.source == source))
    customer_codes = result.scalars().all()

    # Assuming you want to update the field_name for all customer_codes matching the source
    for customer_code in customer_codes:
        customer_code.field_name = customer_code_name

    # Commit the changes
    await session.commit()


async def delete_field_name(source: str, field_name: str, session: AsyncSession):
    logger.info(f"Deleting field name {field_name} for source {source}")
    field = await session.execute(select(FieldName).where((FieldName.source == source) & (FieldName.field_name == field_name)))
    field = field.scalar_one_or_none()
    if field:
        await session.delete(field)


async def delete_ioc_name(source: str, ioc_name: str, session: AsyncSession):
    logger.info(f"Deleting ioc name {ioc_name} for source {source}")
    ioc = await session.execute(
        select(IoCFieldName).where((IoCFieldName.source == source) & (IoCFieldName.field_name == ioc_name)),
    )
    ioc = ioc.scalar_one_or_none()
    if ioc:
        await session.delete(ioc)


async def delete_asset_name(source: str, asset_name: str, session: AsyncSession):
    logger.info(f"Deleting asset name {asset_name} for source {source}")
    asset = await session.execute(
        select(AssetFieldName).where((AssetFieldName.source == source) & (AssetFieldName.field_name == asset_name)),
    )
    asset = asset.scalar_one_or_none()
    if asset:
        await session.delete(asset)


async def delete_timefield_name(source: str, timefield_name: str, session: AsyncSession):
    logger.info(f"Deleting timefield name {timefield_name} for source {source}")
    timefield = await session.execute(
        select(TimestampFieldName).where((TimestampFieldName.source == source) & (TimestampFieldName.field_name == timefield_name)),
    )
    timefield = timefield.scalar_one_or_none()
    if timefield:
        await session.delete(timefield)


async def delete_alert_title_name(source: str, alert_title_name: str, session: AsyncSession):
    logger.info(f"Deleting alert title name {alert_title_name} for source {source}")
    alert_title = await session.execute(
        select(AlertTitleFieldName).where((AlertTitleFieldName.source == source) & (AlertTitleFieldName.field_name == alert_title_name)),
    )
    alert_title = alert_title.scalar_one_or_none()
    if alert_title:
        await session.delete(alert_title)


# ! NOT USING FOR NOW. GETTING THE CUSTOMER CODE FROM THE ALERTS SOURCE FIELD INSTEAD ! #
async def delete_customer_code_name(source: str, customer_code_name: str, session: AsyncSession):
    logger.info(f"Deleting customer code name {customer_code_name} for source {source}")
    customer_code = await session.execute(
        select(CustomerCodeFieldName).where(
            (CustomerCodeFieldName.source == source) & (CustomerCodeFieldName.field_name == customer_code_name),
        ),
    )
    customer_code = customer_code.scalar_one_or_none()
    if customer_code:
        await session.delete(customer_code)


async def create_alert(alert: AlertCreate, db: AsyncSession) -> Alert:
    db_alert = Alert(**alert.model_dump())
    db.add(db_alert)
    try:
        await db.flush()
        await db.refresh(db_alert)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Alert already exists")
    # Start the SLA clocks here, not in the route: no creation path may skip it (#1187).
    await SlaLifecycleRecorder().alert_opened(db_alert)
    return db_alert


async def update_alert_status(update_alert_status: UpdateAlertStatus, db: AsyncSession) -> Alert:
    result = await db.execute(select(Alert).where(Alert.id == update_alert_status.alert_id))
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.status = update_alert_status.status

    # Set time_closed if status is CLOSED; any other status reopens it, so the stamp goes
    # (a stale one made reports count an alert reopened to IN_PROGRESS as closed).
    if update_alert_status.status == "CLOSED":
        alert.time_closed = datetime.utcnow()
    else:
        alert.time_closed = None

    await db.commit()
    return alert


async def update_case_status(update_case_status: UpdateCaseStatus, db: AsyncSession) -> Case:
    result = await db.execute(select(Case).where(Case.id == update_case_status.case_id))
    case = result.scalars().first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    case.case_status = update_case_status.status

    # Set case_closed_time if status is CLOSED; any other status reopens it (see above).
    if update_case_status.status == "CLOSED":
        case.case_closed_time = datetime.utcnow()
    else:
        case.case_closed_time = None

    await db.commit()
    return case


async def update_case_assigned_to(case_id: int, assigned_to: str, db: AsyncSession) -> Case:
    result = await db.execute(select(Case).where(Case.id == case_id))
    case = result.scalars().first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    case.assigned_to = assigned_to
    await db.commit()
    return case


async def update_case_severity(case_id: int, severity: Optional[str], db: AsyncSession) -> Tuple[Case, Optional[str]]:
    """Set (or clear, with ``None``) a case's severity. Returns the case and the previous value."""
    result = await db.execute(select(Case).where(Case.id == case_id))
    case = result.scalars().first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    previous = case.severity
    case.severity = severity
    await db.commit()
    return case, previous


async def update_case_customer_code(case_id: int, customer_code: str, db: AsyncSession) -> Case:
    await customer_code_valid(customer_code, db)
    result = await db.execute(select(Case).where(Case.id == case_id))
    case = result.scalars().first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    case.customer_code = customer_code
    await db.commit()
    return case


async def update_alert_assigned_to(alert_id: int, assigned_to: str, db: AsyncSession) -> Alert:
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.assigned_to = assigned_to
    await db.commit()
    return alert


async def update_alert_verdict(
    alert_id: int,
    verdict: Optional[str],
    verdict_reason: Optional[str],
    verdict_note: Optional[str],
    actor: Optional[str],
    db: AsyncSession,
) -> Tuple[Alert, dict]:
    """Set, change or clear an alert's triage verdict (GitHub issue #1085).

    Returns the alert plus the previous verdict snapshot, so the caller can write the
    audit record without re-reading the row. Clearing (``verdict=None``) wipes the reason,
    note and attribution together -- leaving a stale "marked false positive by X" behind
    an absent verdict is worse than no attribution at all.
    """
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    previous = {
        "verdict": alert.verdict,
        "verdict_reason": alert.verdict_reason,
        "verdict_note": alert.verdict_note,
        "verdict_by": alert.verdict_by,
    }

    alert.verdict = verdict
    if verdict is None:
        alert.verdict_reason = None
        alert.verdict_note = None
        alert.verdict_by = None
        alert.verdict_at = None
    else:
        alert.verdict_reason = verdict_reason
        alert.verdict_note = verdict_note
        alert.verdict_by = actor
        alert.verdict_at = datetime.utcnow()

    await db.commit()
    return alert, previous


async def alert_verdict_states(alert_ids: List[int], user: User, db: AsyncSession) -> Tuple[List[Any], List[int]]:
    """The current verdict of each requested alert the user may see, in one query, and the requested
    ids that are missing or not visible (one list: the caller must not learn which is which).

    Visibility is ``alert_visibility_filters_for_user`` (customer scoping and tag RBAC), the same
    definition as the lists, so this can never reveal an alert the caller could not open.
    """
    requested = list(dict.fromkeys(alert_ids))
    filters = await alert_visibility_filters_for_user(user, db)
    if filters is None:
        return [], requested
    result = await db.execute(
        select(Alert.id, Alert.verdict, Alert.verdict_reason, Alert.verdict_note, Alert.verdict_by, Alert.verdict_at)
        .where(Alert.id.in_(requested), *filters)
        .order_by(Alert.id),
    )
    rows = list(result.all())
    found = {row.id for row in rows}
    return rows, [alert_id for alert_id in requested if alert_id not in found]


async def update_alert_escalated(alert_id: int, escalated: bool, db: AsyncSession) -> Alert:
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.escalated = escalated
    await db.commit()
    return alert


async def update_case_escalated(case_id: int, escalated: bool, db: AsyncSession) -> Case:
    result = await db.execute(select(Case).where(Case.id == case_id))
    case = result.scalars().first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    case.escalated = escalated
    await db.commit()
    return case


async def increment_case_notification_count(case_id: int, db: AsyncSession) -> Case:
    result = await db.execute(select(Case).where(Case.id == case_id))
    case = result.scalars().first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    # Initialize notification_invoked_number to 0 if it is None
    if case.notification_invoked_number is None:
        case.notification_invoked_number = 0

    case.notification_invoked_number += 1
    await db.commit()
    return case


async def create_comment(comment: CommentCreate, db: AsyncSession) -> Comment:
    # Check if the alert exists
    result = await db.execute(select(Alert).options(selectinload(Alert.comments)).where(Alert.id == comment.alert_id))
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    # Create comment with automatic timestamp if not provided
    comment_data = comment.model_dump()
    if comment_data.get("created_at") is None:
        comment_data["created_at"] = datetime.utcnow()

    db_comment = Comment(**comment_data)
    db.add(db_comment)
    try:
        await db.commit()
    except IntegrityError:
        raise HTTPException(status_code=400, detail="Comment already exists")
    return db_comment


async def edit_comment(comment: CommentEdit, db: AsyncSession) -> Comment:
    result = await db.execute(select(Comment).where(Comment.id == comment.comment_id))
    db_comment = result.scalars().first()
    if not db_comment:
        raise HTTPException(status_code=404, detail="Comment not found")
    db_comment.comment = comment.comment
    db_comment.user_name = comment.user_name
    await db.commit()
    return db_comment


async def delete_comment(comment_id: int, db: AsyncSession) -> Comment:
    result = await db.execute(select(Comment).where(Comment.id == comment_id))
    comment = result.scalars().first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")
    await db.execute(delete(Comment).where(Comment.id == comment_id))
    await db.commit()
    return comment


async def create_case_comment(comment: CaseCommentCreate, db: AsyncSession) -> CaseComment:
    # Check if the case exists
    result = await db.execute(select(Case).options(selectinload(Case.comments)).where(Case.id == comment.case_id))
    case = result.scalars().first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    # Create comment with automatic timestamp if not provided
    comment_data = comment.model_dump()
    if comment_data.get("created_at") is None:
        comment_data["created_at"] = datetime.utcnow()

    db_comment = CaseComment(**comment_data)
    db.add(db_comment)
    try:
        await db.commit()
    except IntegrityError:
        raise HTTPException(status_code=400, detail="Comment already exists")
    return db_comment


async def edit_case_comment(comment: CaseCommentEdit, db: AsyncSession) -> CaseComment:
    result = await db.execute(select(CaseComment).where(CaseComment.id == comment.comment_id))
    db_comment = result.scalars().first()
    if not db_comment:
        raise HTTPException(status_code=404, detail="Comment not found")
    db_comment.comment = comment.comment
    db_comment.user_name = comment.user_name
    await db.commit()
    return db_comment


async def delete_case_comment(comment_id: int, db: AsyncSession) -> CaseComment:
    result = await db.execute(select(CaseComment).where(CaseComment.id == comment_id))
    comment = result.scalars().first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")
    await db.execute(delete(CaseComment).where(CaseComment.id == comment_id))
    await db.commit()
    return comment


async def create_asset(asset: AssetCreate, db: AsyncSession) -> Asset:
    # Check if the alert exists
    result = await db.execute(select(Alert).options(selectinload(Alert.assets)).where(Alert.id == asset.alert_linked))
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    # Check that the alert_context exists
    result = await db.execute(select(AlertContext).where(AlertContext.id == asset.alert_context_id))
    alert_context = result.scalars().first()
    if not alert_context:
        raise HTTPException(status_code=404, detail="Alert context not found")

    db_asset = Asset(**asset.model_dump())
    # Its agent among the alert's customer's agents (#1412), not the customer the body names.
    await store_match(db_asset, alert.customer_code, db)
    db.add(db_asset)
    try:
        await db.commit()
    except IntegrityError:
        raise HTTPException(status_code=400, detail="Asset already exists")
    return db_asset


async def create_alert_ioc(alert_ioc: AlertIoCCreate, db: AsyncSession) -> AlertToIoC:
    # Create the IoC instance
    db_alert_ioc = IoC(
        value=alert_ioc.ioc_value,
        type=alert_ioc.ioc_type,
        description=alert_ioc.ioc_description,
    )
    db.add(db_alert_ioc)
    await db.flush()

    # Create the AlertToIoC instance
    db_alert_to_ioc = AlertToIoC(alert_id=alert_ioc.alert_id, ioc_id=db_alert_ioc.id)
    db.add(db_alert_to_ioc)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Alert IoC already exists")
    return AlertToIoC(alert_id=db_alert_to_ioc.alert_id, ioc_id=db_alert_to_ioc.ioc_id)


async def delete_alert_ioc(ioc: AlertIoCDelete, db: AsyncSession) -> AlertToIoC:
    result = await db.execute(select(AlertToIoC).where((AlertToIoC.alert_id == ioc.alert_id) & (AlertToIoC.ioc_id == ioc.ioc_id)))
    alert_ioc = result.scalars().first()
    if not alert_ioc:
        raise HTTPException(status_code=404, detail="Alert IoC not found")

    await db.execute(delete(AlertToIoC).where((AlertToIoC.alert_id == ioc.alert_id) & (AlertToIoC.ioc_id == ioc.ioc_id)))

    # Delete the IoC from the IoC table
    await db.execute(delete(IoC).where(IoC.id == ioc.ioc_id))

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Error deleting alert IoC")

    return alert_ioc


async def create_alert_tag(alert_tag: AlertTagCreate, db: AsyncSession) -> AlertTag:
    # Create the AlertTag instance
    db_alert_tag = AlertTag(**alert_tag.model_dump())
    db.add(db_alert_tag)
    await db.flush()

    # Create the AlertToTag instance
    db_alert_to_tag = AlertToTag(alert_id=alert_tag.alert_id, tag_id=db_alert_tag.id)
    db.add(db_alert_to_tag)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Alert tag already exists")
    return db_alert_tag


async def add_alert_tag_if_not_exists(alert_tag: AlertTagCreate, db: AsyncSession) -> AlertTag:
    # Check if the tag already exists
    result = await db.execute(select(AlertTag).where(AlertTag.tag == alert_tag.tag))
    existing_tag = result.scalars().first()

    if existing_tag:
        logger.info(f"Tag {alert_tag.tag} already exists with ID {alert_tag.alert_id}")
        return None

    # If it doesn't exist, create a new one
    return await create_alert_tag(alert_tag, db)


async def delete_alert_tag(alert_id: int, tag_id: int, db: AsyncSession):
    result = await db.execute(select(AlertTag).where(AlertTag.id == tag_id))
    alert_tag = result.scalars().first()
    if not alert_tag:
        raise HTTPException(status_code=404, detail="Alert tag not found")

    result = await db.execute(select(AlertToTag).where((AlertToTag.alert_id == alert_id) & (AlertToTag.tag_id == tag_id)))
    alert_to_tag = result.scalars().first()
    if not alert_to_tag:
        raise HTTPException(status_code=404, detail="Alert to tag link not found")

    await db.execute(delete(AlertToTag).where((AlertToTag.alert_id == alert_id) & (AlertToTag.tag_id == tag_id)))

    # Delete the tag from the AlertTag table
    await db.execute(delete(AlertTag).where(AlertTag.id == tag_id))

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Error deleting alert tag")

    return alert_tag


async def create_alert_context(alert_context: AlertContextCreate, db: AsyncSession) -> AlertContext:
    db_alert_context = AlertContext(**alert_context.model_dump())
    db.add(db_alert_context)
    try:
        await db.flush()
        await db.refresh(db_alert_context)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Alert context already exists")
    return db_alert_context


async def get_alert_by_id(alert_id: int, db: AsyncSession, user: Optional[User] = None) -> AlertOut:
    """
    Get alert by ID with optional tag-based access validation.

    Args:
        alert_id: The alert ID to retrieve
        db: Database session
        user: Optional user for tag access validation
    """
    result = await db.execute(
        select(Alert)
        .where(Alert.id == alert_id)
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases).selectinload(CaseAlertLink.case),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
        ),
    )
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    # Check tag access if user is provided
    if user:
        has_access = await tag_access_handler.check_alert_tag_access(user, alert, db)
        if not has_access:
            raise HTTPException(status_code=403, detail=f"Access denied to alert {alert_id} - insufficient tag permissions")

    comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
    assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
    tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
    iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
    linked_cases = [LinkedCaseCreate(**case_alert_link.case.__dict__) for case_alert_link in alert.cases]

    alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs, linked_cases=linked_cases)

    return (await attach_priority([alert_out], db))[0]


async def list_alerts(db: AsyncSession, page: int = 1, page_size: int = 25, order: str = "desc") -> List[AlertOut]:
    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)

    result = await db.execute(
        select(Alert)
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases).selectinload(CaseAlertLink.case),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )

    alerts = result.scalars().all()
    alerts_out = []
    for alert in alerts:
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
        linked_cases = [LinkedCaseCreate(**case_alert_link.case.__dict__) for case_alert_link in alert.cases]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs, linked_cases=linked_cases)
        alerts_out.append(alert_out)
    return await attach_priority(alerts_out, db)


async def create_case(
    case: CaseCreate,
    db: AsyncSession,
    *,
    actor: Optional[str] = None,
    template_id: Optional[int] = None,
) -> Case:
    """
    Create a Case manually (no originating alert).

    When ``template_id`` is supplied, the named CaseTemplate is applied
    immediately. Otherwise tasks are NOT auto-applied — the manual path
    has no source hint to pick from. Analysts can apply a template later
    via ``POST /case/{id}/apply-template/{template_id}``.
    """
    data = case.model_dump()
    data["severity"] = case.severity.value if case.severity else None
    db_case = Case(**data)
    db.add(db_case)
    try:
        await db.flush()
        await db.refresh(db_case)

        if template_id is not None:
            from app.incidents.services.case_tasks import apply_template_to_case

            await apply_template_to_case(
                case_id=db_case.id,
                template_id=template_id,
                actor=actor or "system",
                session=db,
                commit=False,
            )

        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Case already exists")
    await SlaLifecycleRecorder().case_opened(db_case)
    return db_case


async def create_case_from_alert(
    alert_id: int,
    db: AsyncSession,
    *,
    actor: Optional[str] = None,
    template_id: Optional[int] = None,
) -> Case:
    """
    Create a Case from an Alert and (Phase 3, issue #792) auto-apply a
    matching CaseTemplate.

    Template selection (when ``template_id`` is not supplied): pick by
    ``(alert.customer_code, alert.source)`` using the priority order in
    ``app.incidents.services.case_tasks.pick_template_for_case``. The
    materialized tasks are stamped with the originating alert's id so
    the Tasks UI can group them under that alert. Subsequent alerts
    linked to this case retrigger per-alert auto-apply against their
    own source. If no template matches, no tasks are created and the
    case is returned unchanged.

    ``actor`` is the username performing the action; used as
    ``CaseTask.created_by`` for snapshot rows. Defaults to "system" when
    the caller doesn't have it (legacy code paths).
    """
    logger.info(f"Creating case from alert {alert_id}")
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    case = Case(
        case_name=alert.alert_name,
        case_description=alert.alert_description,
        case_status=alert.status,
        assigned_to=alert.assigned_to,
        escalated=alert.escalated,
        customer_code=alert.customer_code,
    )
    db.add(case)
    try:
        await db.flush()
        await db.refresh(case)

        # Apply a case template (Phase 3, issue #792). Imported lazily to
        # avoid a circular import — case_tasks pulls from this module too.
        # The originating alert id is stamped on the materialized tasks so
        # the Tasks UI can group them under that alert.
        from app.incidents.services.case_tasks import apply_template_to_case
        from app.incidents.services.case_tasks import auto_apply_template_for_new_case

        actor_name = actor or "system"
        if template_id is not None:
            await apply_template_to_case(
                case_id=case.id,
                template_id=template_id,
                actor=actor_name,
                session=db,
                alert_id=alert.id,
                commit=False,
            )
        else:
            await auto_apply_template_for_new_case(
                case=case,
                alert=alert,
                actor=actor_name,
                session=db,
            )

        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Case already exists")
    # Opened with no link yet; the route re-targets once the originating alert is linked.
    await SlaLifecycleRecorder().case_opened(case)
    return case


async def create_case_alert_link(
    case_alert_link: CaseAlertLinkCreate,
    db: AsyncSession,
    *,
    actor: Optional[str] = None,
    auto_apply_template: bool = True,
) -> CaseAlertLink:
    """
    Link an alert to a case.

    When ``auto_apply_template`` is True (the default for analyst-driven
    linking), the per-alert auto-apply rule runs: a matching CaseTemplate
    is picked against the case's customer_code and the linked alert's
    source, and any materialized tasks are stamped with that alert's id
    so the Tasks UI can group them under their originating alert.

    Pass ``auto_apply_template=False`` when the caller has already handled
    template application for this alert (e.g., ``/case/from-alert`` runs
    ``create_case_from_alert`` first, which does its own apply against the
    originating alert — re-applying on the subsequent link would double the
    tasks).
    """
    # Check if the case exists
    result = await db.execute(select(Case).where(Case.id == case_alert_link.case_id))
    case = result.scalars().first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    # Check if the alert exists
    result = await db.execute(select(Alert).where(Alert.id == case_alert_link.alert_id))
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    db_case_alert_link = CaseAlertLink(**case_alert_link.model_dump())
    db.add(db_case_alert_link)
    try:
        await db.flush()
        if auto_apply_template:
            from app.incidents.services.case_tasks import (
                auto_apply_template_for_new_case,
            )

            await auto_apply_template_for_new_case(
                case=case,
                alert=alert,
                actor=actor or "system",
                session=db,
            )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Case alert link already exists")
    return db_case_alert_link


async def case_alert_unlink(case_alert_unlink: CaseAlertUnLink, db: AsyncSession) -> CaseAlertUnLinkResponse:
    """
    Unlink an alert from a case.

    Any CaseTask rows that were stamped with this alert id are *orphaned*
    (alert_id set NULL) rather than deleted — analysts already accumulated
    investigation evidence on them, and the snapshot-preserving spirit of
    the case-templates feature says that history outlives the link.
    """
    result = await db.execute(
        select(CaseAlertLink).where(
            (CaseAlertLink.case_id == case_alert_unlink.case_id) & (CaseAlertLink.alert_id == case_alert_unlink.alert_id),
        ),
    )
    case_alert_link = result.scalars().first()
    if not case_alert_link:
        raise HTTPException(status_code=404, detail="Case alert link not found")
    await db.execute(
        delete(CaseAlertLink).where(
            (CaseAlertLink.case_id == case_alert_unlink.case_id) & (CaseAlertLink.alert_id == case_alert_unlink.alert_id),
        ),
    )

    from app.incidents.services.case_tasks import orphan_tasks_for_alert

    orphaned = await orphan_tasks_for_alert(
        case_id=case_alert_unlink.case_id,
        alert_id=case_alert_unlink.alert_id,
        session=db,
        commit=False,
    )
    await db.commit()
    return CaseAlertUnLinkResponse(
        success=True,
        message=(
            f"Case alert link deleted successfully; {orphaned} task(s) orphaned" if orphaned else "Case alert link deleted successfully"
        ),
        tasks_orphaned=orphaned,
    )


async def create_case_alert_links_bulk(
    case_alert_links: CaseAlertLinksCreate,
    db: AsyncSession,
    *,
    actor: Optional[str] = None,
    auto_apply_template: bool = True,
) -> List[CaseAlertLink]:
    """
    Bulk-link multiple alerts to a single case.

    Per-alert auto-apply runs once per linked alert (same matching rules as
    the single-link path). 50 alerts of the same source → 50 task batches;
    that's the model. Pass ``auto_apply_template=False`` to skip.
    """
    db_case_alert_links = [CaseAlertLink(case_id=case_alert_links.case_id, alert_id=alert_id) for alert_id in case_alert_links.alert_ids]
    db.add_all(db_case_alert_links)
    try:
        await db.flush()
        if auto_apply_template and case_alert_links.alert_ids:
            from app.incidents.services.case_tasks import (
                auto_apply_template_for_new_case,
            )

            case_result = await db.execute(select(Case).where(Case.id == case_alert_links.case_id))
            case = case_result.scalars().first()
            if case is None:
                raise HTTPException(status_code=404, detail="Case not found")

            alerts_result = await db.execute(
                select(Alert).where(Alert.id.in_(case_alert_links.alert_ids)),
            )
            alerts = alerts_result.scalars().all()
            actor_name = actor or "system"
            for alert in alerts:
                await auto_apply_template_for_new_case(
                    case=case,
                    alert=alert,
                    actor=actor_name,
                    session=db,
                )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Case alert links already exist")
    return db_case_alert_links


async def get_case_by_id(case_id: int, db: AsyncSession) -> CaseOut:
    result = await db.execute(
        select(Case)
        .where(Case.id == case_id)
        .options(
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.comments),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.assets),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.cases).selectinload(CaseAlertLink.case),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
            selectinload(Case.comments),
        ),
    )
    case = result.scalars().first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    alerts_out = []
    for case_alert_link in case.alerts:
        alert = case_alert_link.alert
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        linked_cases = [LinkedCaseCreate(**case_alert_link.case.__dict__) for case_alert_link in alert.cases]
        iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs, linked_cases=linked_cases)
        alerts_out.append(alert_out)

    # Extract case comments
    case_comments = [CaseCommentBase(**comment.__dict__) for comment in case.comments]

    case_out = CaseOut(
        id=case.id,
        case_name=case.case_name,
        case_description=case.case_description,
        assigned_to=case.assigned_to,
        alerts=alerts_out,
        case_status=case.case_status,
        case_creation_time=case.case_creation_time,
        customer_code=case.customer_code,
        notification_invoked_number=case.notification_invoked_number or 0,
        comments=case_comments,
        escalated=case.escalated,
        severity=case.severity,
    )
    return (await attach_case_priority([case_out], db))[0]


async def list_cases(db: AsyncSession) -> List[CaseOut]:
    result = await db.execute(
        select(Case).options(
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.comments),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.assets),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.cases).selectinload(CaseAlertLink.case),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
            selectinload(Case.comments),
        ),
    )
    cases = result.scalars().all()
    cases_out = []
    for case in cases:
        alerts_out = []
        for case_alert_link in case.alerts:
            alert = case_alert_link.alert
            comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
            assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
            tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
            linked_cases = [LinkedCaseCreate(**case_alert_link.case.__dict__) for case_alert_link in alert.cases]
            iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
            alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs, linked_cases=linked_cases)
            alerts_out.append(alert_out)

        # Extract case comments
        case_comments = [CaseCommentBase(**comment.__dict__) for comment in case.comments]

        case_out = CaseOut(
            id=case.id,
            case_name=case.case_name,
            case_description=case.case_description,
            assigned_to=case.assigned_to,
            alerts=alerts_out,
            case_creation_time=case.case_creation_time,
            case_status=case.case_status,
            customer_code=case.customer_code,
            notification_invoked_number=case.notification_invoked_number or 0,
            comments=case_comments,
            escalated=case.escalated,
            severity=case.severity,
        )
        cases_out.append(case_out)
    return await attach_case_priority(cases_out, db)


async def list_cases_by_status(status: str, db: AsyncSession, page: int = 1, page_size: int = 25, order: str = "desc") -> List[CaseOut]:
    offset = (page - 1) * page_size
    order_by = asc(Case.id) if order == "asc" else desc(Case.id)

    result = await db.execute(
        select(Case)
        .where(Case.case_status == status)
        .options(
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.comments),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.assets),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.cases).selectinload(CaseAlertLink.case),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
            selectinload(Case.comments),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )
    cases = result.scalars().all()
    cases_out = []
    for case in cases:
        alerts_out = []
        for case_alert_link in case.alerts:
            alert = case_alert_link.alert
            comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
            assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
            tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
            linked_cases = [LinkedCaseCreate(**case_alert_link.case.__dict__) for case_alert_link in alert.cases]
            iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
            alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs, linked_cases=linked_cases)
            alerts_out.append(alert_out)

        # Extract case comments
        case_comments = [CaseCommentBase(**comment.__dict__) for comment in case.comments]

        case_out = CaseOut(
            id=case.id,
            case_name=case.case_name,
            case_description=case.case_description,
            assigned_to=case.assigned_to,
            alerts=alerts_out,
            case_creation_time=case.case_creation_time,
            case_status=case.case_status,
            customer_code=case.customer_code,
            notification_invoked_number=case.notification_invoked_number or 0,
            comments=case_comments,
            escalated=case.escalated,
            severity=case.severity,
        )
        cases_out.append(case_out)
    return await attach_case_priority(cases_out, db)


def _case_to_out(case: Case) -> CaseOut:
    """Map a Case ORM row (with alerts/comments eager-loaded) to its CaseOut schema."""
    alerts_out = []
    for case_alert_link in case.alerts:
        alert = case_alert_link.alert
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        linked_cases = [LinkedCaseCreate(**link.case.__dict__) for link in alert.cases]
        iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
        alerts_out.append(
            build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs, linked_cases=linked_cases),
        )

    case_comments = [CaseCommentBase(**comment.__dict__) for comment in case.comments]

    return CaseOut(
        id=case.id,
        case_name=case.case_name,
        case_description=case.case_description,
        assigned_to=case.assigned_to,
        alerts=alerts_out,
        case_creation_time=case.case_creation_time,
        case_status=case.case_status,
        customer_code=case.customer_code,
        notification_invoked_number=case.notification_invoked_number or 0,
        comments=case_comments,
        escalated=case.escalated,
        severity=case.severity,
    )


async def list_cases_by_name(
    case_name: str,
    db: AsyncSession,
    page: int = 1,
    page_size: int = 25,
    order: str = "desc",
) -> List[CaseOut]:
    """List cases whose name contains ``case_name`` (case-insensitive substring)."""
    offset = (page - 1) * page_size
    order_by = asc(Case.id) if order == "asc" else desc(Case.id)

    result = await db.execute(
        select(Case)
        .where(Case.case_name.like(f"%{case_name}%"))
        .options(
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.comments),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.assets),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.cases).selectinload(CaseAlertLink.case),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
            selectinload(Case.comments),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )
    return await attach_case_priority([_case_to_out(case) for case in result.scalars().all()], db)


async def list_cases_by_assigned_to(assigned_to: str, db: AsyncSession) -> List[CaseOut]:
    result = await db.execute(
        select(Case)
        .where(Case.assigned_to == assigned_to)
        .options(
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.comments),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.assets),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Case.comments),
        ),
    )
    cases = result.scalars().all()
    cases_out = []
    for case in cases:
        alerts_out = []
        for case_alert_link in case.alerts:
            alert = case_alert_link.alert
            comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
            assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
            tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
            alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags)
            alerts_out.append(alert_out)

        # Handle case comments
        case_comments = []
        for comment in case.comments:
            case_comment = CaseCommentBase(
                id=comment.id,
                case_id=comment.case_id,
                user_name=comment.user_name,
                comment=comment.comment,
                created_at=comment.created_at,
            )
            case_comments.append(case_comment)

        case_out = CaseOut(
            id=case.id,
            case_name=case.case_name,
            case_description=case.case_description,
            assigned_to=case.assigned_to,
            alerts=alerts_out,
            case_status=case.case_status,
            case_creation_time=case.case_creation_time,
            customer_code=case.customer_code,
            notification_invoked_number=case.notification_invoked_number or 0,
            comments=case_comments,
            escalated=case.escalated,
            severity=case.severity,
        )
        cases_out.append(case_out)
    return await attach_case_priority(cases_out, db)


async def list_cases_by_asset_name(asset_name: str, db: AsyncSession, customer_codes: Optional[List[str]] = None) -> List[CaseOut]:
    """Cases with an alert on the asset ``asset_name``, newest first, each once.

    Asset names are not unique across tenants (two customers can both have a
    ``web-01``), so a caller acting for particular customers must pass
    ``customer_codes``: without it, every tenant's cases on that name come back.
    An empty list matches nothing.
    """
    linked = select(CaseAlertLink.case_id).join(Alert, Alert.id == CaseAlertLink.alert_id).join(Asset, Asset.alert_linked == Alert.id)
    query = select(Case).where(Case.id.in_(linked.where(Asset.asset_name == asset_name)))
    if customer_codes is not None:
        query = query.where(Case.customer_code.in_(customer_codes))
    result = await db.execute(
        query.order_by(Case.id.desc()).options(
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.comments),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.assets),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Case.comments),
        ),
    )
    cases = result.scalars().all()
    cases_out = []
    for case in cases:
        alerts_out = []
        for case_alert_link in case.alerts:
            alert = case_alert_link.alert
            comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
            assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
            tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
            alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags)
            alerts_out.append(alert_out)

        # Handle case comments
        case_comments = []
        for comment in case.comments:
            case_comment = CaseCommentBase(
                id=comment.id,
                case_id=comment.case_id,
                user_name=comment.user_name,
                comment=comment.comment,
                created_at=comment.created_at,
            )
            case_comments.append(case_comment)

        case_out = CaseOut(
            id=case.id,
            case_name=case.case_name,
            case_description=case.case_description,
            assigned_to=case.assigned_to,
            alerts=alerts_out,
            case_status=case.case_status,
            case_creation_time=case.case_creation_time,
            customer_code=case.customer_code,
            notification_invoked_number=case.notification_invoked_number or 0,
            comments=case_comments,
            escalated=case.escalated,
            severity=case.severity,
        )
        cases_out.append(case_out)
    return await attach_case_priority(cases_out, db)


async def list_cases_by_customer_code(customer_code: str, db: AsyncSession) -> List[CaseOut]:
    result = await db.execute(
        select(Case)
        .where(Case.customer_code == customer_code)
        .options(
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.comments),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.assets),
            selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Case.comments),
        ),
    )
    cases = result.scalars().all()
    cases_out = []
    for case in cases:
        alerts_out = []
        for case_alert_link in case.alerts:
            alert = case_alert_link.alert
            comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
            assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
            tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
            alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags)
            alerts_out.append(alert_out)

        # Handle case comments
        case_comments = []
        for comment in case.comments:
            case_comment = CaseCommentBase(
                id=comment.id,
                case_id=comment.case_id,
                user_name=comment.user_name,
                comment=comment.comment,
                created_at=comment.created_at,
            )
            case_comments.append(case_comment)

        case_out = CaseOut(
            id=case.id,
            case_name=case.case_name,
            case_description=case.case_description,
            assigned_to=case.assigned_to,
            alerts=alerts_out,
            case_status=case.case_status,
            case_creation_time=case.case_creation_time,
            customer_code=case.customer_code,
            notification_invoked_number=case.notification_invoked_number or 0,
            comments=case_comments,
            escalated=case.escalated,
            severity=case.severity,
        )
        cases_out.append(case_out)
    return await attach_case_priority(cases_out, db)


async def get_alert_context_by_id(alert_context_id: int, db: AsyncSession) -> AlertContext:
    result = await db.execute(select(AlertContext).where(AlertContext.id == alert_context_id))
    alert_context = result.scalars().first()
    if not alert_context:
        raise HTTPException(status_code=404, detail="Alert context not found")
    return alert_context


async def list_alerts_by_ioc(ioc_value: str, db: AsyncSession, page: int = 1, page_size: int = 25, order: str = "desc") -> List[AlertOut]:
    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)
    logger.info(f"Listing alerts by IoC {ioc_value}")

    result = await db.execute(
        select(Alert)
        .join(AlertToIoC)
        .join(IoC)
        .where(IoC.value == ioc_value)
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )

    alerts = result.scalars().all()
    alerts_out = []
    for alert in alerts:
        comments: List[CommentBase] = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets: List[AssetBase] = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags: List[AlertTagBase] = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        iocs: List[IoCBase] = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs)
        alerts_out.append(alert_out)
    return await attach_priority(alerts_out, db)


async def list_alerts_by_tag(tag: str, db: AsyncSession, page: int = 1, page_size: int = 25, order: str = "desc") -> List[AlertOut]:
    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)

    result = await db.execute(
        select(Alert)
        .join(AlertToTag)
        .join(AlertTag)
        .where(AlertTag.tag == tag)
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )
    alerts = result.scalars().all()
    alerts_out = []
    for alert in alerts:
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs)
        alerts_out.append(alert_out)
    return await attach_priority(alerts_out, db)


async def list_alert_by_status(status: str, db: AsyncSession, page: int = 1, page_size: int = 25, order: str = "desc") -> List[AlertOut]:
    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)

    result = await db.execute(
        select(Alert)
        .where(Alert.status == status)
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )

    alerts = result.scalars().all()
    alerts_out = []
    for alert in alerts:
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs)
        alerts_out.append(alert_out)
    return await attach_priority(alerts_out, db)


async def list_alerts_by_asset_name(
    asset_name: str,
    db: AsyncSession,
    page: int = 1,
    page_size: int = 25,
    order: str = "desc",
) -> List[AlertOut]:
    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)

    result = await db.execute(
        select(Alert)
        .join(Asset)
        .where(Asset.asset_name == asset_name)
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )
    alerts = result.scalars().all()
    alerts_out = []
    for alert in alerts:
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags)
        alerts_out.append(alert_out)
    return await attach_priority(alerts_out, db)


async def list_alert_by_assigned_to(
    assigned_to: str,
    db: AsyncSession,
    page: int = 1,
    page_size: int = 25,
    order: str = "desc",
) -> List[AlertOut]:
    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)

    result = await db.execute(
        select(Alert)
        .where(Alert.assigned_to == assigned_to)
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )
    alerts = result.scalars().all()
    alerts_out = []
    for alert in alerts:
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags)
        alerts_out.append(alert_out)
    return await attach_priority(alerts_out, db)


async def list_alerts_by_title(
    alert_title: str,
    db: AsyncSession,
    page: int = 1,
    page_size: int = 25,
    order: str = "desc",
) -> List[AlertOut]:
    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)

    result = await db.execute(
        select(Alert)
        .where(Alert.alert_name.like(f"%{alert_title}%"))
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )
    alerts = result.scalars().all()
    alerts_out = []
    for alert in alerts:
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags)
        alerts_out.append(alert_out)
    return await attach_priority(alerts_out, db)


async def list_alerts_by_customer_code(
    customer_code: str,
    db: AsyncSession,
    page: int = 1,
    page_size: int = 25,
    order: str = "desc",
) -> List[AlertOut]:
    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)

    result = await db.execute(
        select(Alert)
        .where(Alert.customer_code == customer_code)
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )
    alerts = result.scalars().all()
    alerts_out = []
    for alert in alerts:
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags)
        alerts_out.append(alert_out)
    return await attach_priority(alerts_out, db)


async def list_alerts_by_source(
    source: str,
    db: AsyncSession,
    page: int = 1,
    page_size: int = 25,
    order: str = "desc",
) -> List[AlertOut]:
    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)

    result = await db.execute(
        select(Alert)
        .where(Alert.source == source)
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
        )
        .order_by(order_by)
        .offset(offset)
        .limit(page_size),
    )
    alerts = result.scalars().all()
    alerts_out = []
    for alert in alerts:
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags)
        alerts_out.append(alert_out)
    return await attach_priority(alerts_out, db)


async def list_alerts_multiple_filters(
    db: AsyncSession,
    assigned_to: Optional[str] = None,
    alert_title: Optional[str] = None,
    customer_code: Optional[str] = None,
    customer_codes: Optional[List[str]] = None,
    source: Optional[str] = None,
    asset_name: Optional[str] = None,
    status: Optional[Union[str, List[str]]] = None,
    tags: Optional[List[str]] = None,
    ioc_value: Optional[str] = None,
    verdict: Optional[str] = None,
    verdict_reason: Optional[str] = None,
    severity: Optional[List[str]] = None,
    escalated: Optional[bool] = None,
    linked_to_case: Optional[bool] = None,
    page: int = 1,
    page_size: int = 25,
    order: str = "desc",
    user: Optional[User] = None,  # New parameter for tag filtering
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    visibility: Optional[List[Any]] = None,
    alert_name: Optional[str] = None,
    opened_from: Optional[datetime] = None,
    opened_before: Optional[datetime] = None,
    priority: Optional[List[int]] = None,
    sort_by: str = SORT_BY_ID,
) -> List[AlertOut]:
    """List alerts with multiple filters including tag-based RBAC.

    ``customer_code`` filters to a single customer; ``customer_codes`` filters to
    a set (used to constrain scoped users to their accessible customers — passing
    the caller's full accessible set prevents cross-tenant disclosure).

    ``visibility`` — the clauses from ``alert_visibility_filters_for_user`` — replaces
    the ``user`` tag check below with the single definition of what a user may see;
    pass the same list to ``alerts_total_multiple_filters`` so the count matches.

    ``priority`` (numbers 1 to 5) keeps alerts of those priorities; ``sort_by="priority"``
    orders P1 first, newest first within each (``order`` then doesn't apply). Both read the
    priority as ``alert_priority.priority_number_sql`` works it out (#1412).
    """
    from sqlalchemy import and_
    from sqlalchemy import exists
    from sqlalchemy import or_

    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)

    filters = _alert_criteria(
        assigned_to=assigned_to,
        alert_title=alert_title,
        customer_code=customer_code,
        customer_codes=customer_codes,
        source=source,
        asset_name=asset_name,
        status=status,
        tags=tags,
        ioc_value=ioc_value,
        verdict=verdict,
        verdict_reason=verdict_reason,
        severity=severity,
        escalated=escalated,
        linked_to_case=linked_to_case,
        date_from=date_from,
        date_to=date_to,
        alert_name=alert_name,
        opened_from=opened_from,
        opened_before=opened_before,
    )

    if visibility is not None:
        filters.extend(visibility)
    # Apply tag-based RBAC filtering if user is provided
    elif user:
        tag_filters = await tag_access_handler.build_alert_query_filters(user, db)
        accessible_tags = tag_filters["accessible_tags"]

        if "*" not in accessible_tags:
            tag_conditions = []

            if accessible_tags:
                # Alerts that have at least one accessible tag
                # Correlated on Alert only: the query below joins AlertToTag as well.
                has_accessible_tag = exists(
                    select(AlertToTag.alert_id)
                    .where(
                        and_(
                            AlertToTag.alert_id == Alert.id,
                            AlertToTag.tag_id.in_(accessible_tags),
                        ),
                    )
                    .correlate(Alert),
                )
                tag_conditions.append(has_accessible_tag)

            if tag_filters["include_untagged"]:
                # Include untagged alerts
                is_untagged = ~exists(
                    select(AlertToTag.alert_id).where(AlertToTag.alert_id == Alert.id).correlate(Alert),
                )
                tag_conditions.append(is_untagged)

            if tag_conditions:
                filters.append(or_(*tag_conditions))
            else:
                # No accessible tags and untagged not allowed - return empty
                return []

    if priority or sort_by == SORT_BY_PRIORITY:
        # The priority is worked out per alert (#1412): the joins the filters may name stay in a
        # subquery, so each alert is one row here and its priority is evaluated once.
        number = priority_number_sql(Alert)
        query = select(Alert, number.label("alert_priority")).where(Alert.id.in_(_matching_alerts(filters)))
        if priority:
            query = query.where(number.in_(priority))
        query = (
            query.order_by(literal_column("alert_priority").asc(), desc(Alert.id))
            if sort_by == SORT_BY_PRIORITY
            else query.order_by(order_by)
        )
    else:
        query = (
            select(Alert)
            .distinct(Alert.id)
            .join(Asset, Asset.alert_linked == Alert.id, isouter=True)
            .join(AlertToTag, AlertToTag.alert_id == Alert.id, isouter=True)
            .join(AlertTag, AlertToTag.tag_id == AlertTag.id, isouter=True)
            .join(AlertToIoC, AlertToIoC.alert_id == Alert.id, isouter=True)
            .join(IoC, AlertToIoC.ioc_id == IoC.id, isouter=True)
            .where(*filters)
            .order_by(order_by)
        )
    query = (
        query.options(
            selectinload(Alert.comments),
            selectinload(Alert.assets),
            selectinload(Alert.cases).selectinload(CaseAlertLink.case),
            selectinload(Alert.tags).selectinload(AlertToTag.tag),
            selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
        )
        .offset(offset)
        .limit(page_size)
    )

    result = await db.execute(query)
    alerts = result.scalars().all()

    alerts_out = []
    for alert in alerts:
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags_out = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
        linked_cases = [LinkedCaseCreate(**case_alert_link.case.__dict__) for case_alert_link in alert.cases]
        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags_out, iocs=iocs, linked_cases=linked_cases)
        alerts_out.append(alert_out)

    return await attach_priority(alerts_out, db)


async def list_alerts_for_user(
    user: User,
    session: AsyncSession,
    page: int = 1,
    page_size: int = 25,
    order: str = "desc",
    customer_codes: Optional[List[str]] = None,
) -> List[AlertOut]:
    """List alerts filtered by user's customer access and tag access"""
    from sqlalchemy import and_

    offset = (page - 1) * page_size
    order_by = asc(Alert.id) if order == "asc" else desc(Alert.id)

    # Start building the query
    base_query = select(Alert).options(
        selectinload(Alert.comments),
        selectinload(Alert.assets),
        selectinload(Alert.cases).selectinload(CaseAlertLink.case),
        selectinload(Alert.tags).selectinload(AlertToTag.tag),
        selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
    )

    filters = await alert_visibility_filters_for_user(user, session, customer_codes)
    if filters is None:
        # No accessible tags and untagged not allowed - return empty
        return []

    # Apply all filters
    if filters:
        base_query = base_query.where(and_(*filters))

    # Apply ordering and pagination
    final_query = base_query.order_by(order_by).offset(offset).limit(page_size)
    result = await session.execute(final_query)
    alerts = result.scalars().all()

    # Convert to AlertOut objects
    alerts_out = []
    for alert in alerts:
        comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
        assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
        tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
        iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
        linked_cases = [LinkedCaseCreate(**case_alert_link.case.__dict__) for case_alert_link in alert.cases]

        alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs, linked_cases=linked_cases)
        alerts_out.append(alert_out)

    return await attach_priority(alerts_out, session)


async def case_total_for_user(user: User, session: AsyncSession, customer_codes: Optional[List[str]] = None) -> int:
    """Get total cases count with customer filtering"""
    base_query = select(func.count(Case.id))

    accessible_customers = await customer_access_handler.resolve_effective_customers(user, customer_codes, session)
    if "*" not in accessible_customers:
        base_query = base_query.where(Case.customer_code.in_(accessible_customers))

    result = await session.execute(base_query)
    return result.scalar_one()


async def case_status_counts_for_user(
    user: User,
    session: AsyncSession,
    customer_codes: Optional[List[str]] = None,
) -> StatusCounts:
    """Case totals per status, with customer filtering, in one ``GROUP BY`` query."""
    query = select(Case.case_status, func.count(Case.id)).group_by(Case.case_status)

    accessible_customers = await customer_access_handler.resolve_effective_customers(user, customer_codes, session)
    if "*" not in accessible_customers:
        if not accessible_customers:
            return StatusCounts()
        query = query.where(Case.customer_code.in_(accessible_customers))

    result = await session.execute(query)
    return _status_counts(result.all())


async def list_cases_for_user(
    user: User,
    session: AsyncSession,
    page: int = 1,
    page_size: int = 25,
    order: str = "desc",
    customer_codes: Optional[List[str]] = None,
) -> List[CaseOut]:
    """List cases filtered by user's customer access with pagination"""

    offset = (page - 1) * page_size
    order_by = asc(Case.id) if order == "asc" else desc(Case.id)

    base_query = select(Case).options(
        selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.comments),
        selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.assets),
        selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.tags).selectinload(AlertToTag.tag),
        selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.cases).selectinload(CaseAlertLink.case),
        selectinload(Case.alerts).selectinload(CaseAlertLink.alert).selectinload(Alert.iocs).selectinload(AlertToIoC.ioc),
        selectinload(Case.comments),
    )

    # Apply customer filtering (optionally narrowed to a requested subset)
    filtered_query = await customer_access_handler.filter_query_by_customer_access(
        user,
        session,
        base_query,
        Case.customer_code,
        requested_customers=customer_codes,
    )

    # Apply ordering and pagination
    final_query = filtered_query.order_by(order_by).offset(offset).limit(page_size)

    result = await session.execute(final_query)
    cases = result.scalars().all()

    # Convert to CaseOut objects (using same logic as list_cases)
    cases_out = []
    for case in cases:
        alerts_out = []
        for case_alert_link in case.alerts:
            alert = case_alert_link.alert
            comments = [CommentBase(**comment.__dict__) for comment in alert.comments]
            assets = [AssetBase(**asset.__dict__) for asset in alert.assets]
            tags = [AlertTagBase(**alert_to_tag.tag.__dict__) for alert_to_tag in alert.tags]
            linked_cases = [LinkedCaseCreate(**case_alert_link.case.__dict__) for case_alert_link in alert.cases]
            iocs = [IoCBase(**alert_to_ioc.ioc.__dict__) for alert_to_ioc in alert.iocs]
            alert_out = build_alert_out(alert, comments=comments, assets=assets, tags=tags, iocs=iocs, linked_cases=linked_cases)
            alerts_out.append(alert_out)

        # Handle case comments
        case_comments = []
        for comment in case.comments:
            case_comment = CaseCommentBase(
                id=comment.id,
                case_id=comment.case_id,
                user_name=comment.user_name,
                comment=comment.comment,
                created_at=comment.created_at,
            )
            case_comments.append(case_comment)

        case_out = CaseOut(
            id=case.id,
            case_name=case.case_name,
            case_description=case.case_description,
            assigned_to=case.assigned_to,
            alerts=alerts_out,
            case_creation_time=case.case_creation_time,
            case_status=case.case_status,
            customer_code=case.customer_code,
            notification_invoked_number=case.notification_invoked_number or 0,
            comments=case_comments,
            escalated=case.escalated,
            severity=case.severity,
        )
        cases_out.append(case_out)
    return await attach_case_priority(cases_out, session)


async def delete_comments(alert_id: int, db: AsyncSession):
    result = await db.execute(select(Comment).where(Comment.alert_id == alert_id))
    comments = result.scalars().all()
    for comment in comments:
        await db.execute(delete(Comment).where(Comment.id == comment.id))


async def delete_assets(alert_id: int, db: AsyncSession):
    result = await db.execute(select(Asset).where(Asset.alert_linked == alert_id))
    assets = result.scalars().all()
    for asset in assets:
        await db.execute(delete(Asset).where(Asset.id == asset.id))
        context_result = await db.execute(select(Asset).where(Asset.alert_context_id == asset.alert_context_id))
        if not context_result.scalars().all():
            await db.execute(delete(AlertContext).where(AlertContext.id == asset.alert_context_id))


async def delete_tags(alert_id: int, db: AsyncSession):
    result = await db.execute(select(AlertToTag).where(AlertToTag.alert_id == alert_id))
    alert_to_tags = result.scalars().all()
    for alert_to_tag in alert_to_tags:
        await db.execute(
            delete(AlertToTag).where((AlertToTag.alert_id == alert_to_tag.alert_id) & (AlertToTag.tag_id == alert_to_tag.tag_id)),
        )


async def delete_iocs(alert_id: int, db: AsyncSession):
    result = await db.execute(select(AlertToIoC).where(AlertToIoC.alert_id == alert_id))
    alert_to_iocs = result.scalars().all()
    for alert_to_ioc in alert_to_iocs:
        await db.execute(
            delete(AlertToIoC).where((AlertToIoC.alert_id == alert_to_ioc.alert_id) & (AlertToIoC.ioc_id == alert_to_ioc.ioc_id)),
        )


async def is_alert_linked_to_case(alert_id: int, db: AsyncSession) -> bool:
    result = await db.execute(select(CaseAlertLink).where(CaseAlertLink.alert_id == alert_id))
    linked_cases = result.scalars().all()

    if linked_cases:
        raise HTTPException(status_code=400, detail="Alert is linked to a case, and cannot be deleted")
    return False


async def delete_alert(alert_id: int, db: AsyncSession):
    """
    Delete an alert from the database.

    Args:
        alert_id (int): The ID of the alert to be deleted.
        db (AsyncSession): The database session.

    Raises:
        HTTPException: If the alert is not found or there is an error deleting the alert.

    """
    logger.info(f"Deleting alert {alert_id}")
    result = await db.execute(
        select(Alert)
        .options(
            selectinload(Alert.comments),
            selectinload(Alert.assets).selectinload(Asset.alert_context),
            selectinload(Alert.tags),
            selectinload(Alert.iocs),
        )
        .where(Alert.id == alert_id),
    )
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    await delete_comments(alert_id, db)
    await delete_assets(alert_id, db)
    await delete_tags(alert_id, db)
    await delete_iocs(alert_id, db)
    await db.execute(delete(ThresholdAlertMetadata).where(ThresholdAlertMetadata.alert_id == alert_id))

    # Orphan any case tasks that were stamped with this alert id (matches the
    # alert-unlink behavior — tasks survive as case-wide so investigation
    # evidence isn't lost when an alert is purged). Spans all cases.
    await db.execute(
        update(CaseTask).where(CaseTask.alert_id == alert_id).values(alert_id=None, updated_at=datetime.utcnow()),
    )

    await db.execute(delete(Alert).where(Alert.id == alert.id))

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Error deleting alert")


async def delete_case(case_id: int, db: AsyncSession):
    """
    Delete a case and all its related records (comments, alert links, data store files, etc.)

    Args:
        case_id: The ID of the case to delete
        db: Database session
    """
    try:
        # 1. Delete all case comments first
        logger.info(f"Deleting case comments for case {case_id}")
        await db.execute(delete(CaseComment).where(CaseComment.case_id == case_id))

        # 2. Delete all case alert links
        logger.info(f"Deleting case alert links for case {case_id}")
        await db.execute(delete(CaseAlertLink).where(CaseAlertLink.case_id == case_id))

        # 3. Delete case tasks and their audit-log events (both FK to Case).
        # Tasks first to avoid leaving dangling task_id references in payloads,
        # though the events table doesn't FK to case_task directly so order is
        # only a logical preference, not a correctness requirement.
        logger.info(f"Deleting case tasks for case {case_id}")
        await db.execute(delete(CaseTask).where(CaseTask.case_id == case_id))
        logger.info(f"Deleting case timeline events for case {case_id}")
        await db.execute(delete(CaseEvent).where(CaseEvent.case_id == case_id))

        # 4. Delete all data store files associated with the case
        logger.info(f"Deleting data store files for case {case_id}")
        files = await list_files_by_case_id(case_id, db)
        for file in files:
            try:
                await delete_file_from_case(case_id, file.file_name, db)
            except Exception as e:
                logger.warning(f"Failed to delete file {file.file_name} from case {case_id}: {e}")

        # 5. Finally delete the case itself
        logger.info(f"Deleting case {case_id}")
        await db.execute(delete(Case).where(Case.id == case_id))

        # Commit all changes
        await db.commit()
        logger.info(f"Successfully deleted case {case_id} and all related records")

    except Exception as e:
        logger.error(f"Error deleting case {case_id}: {e}")
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to delete case: {str(e)}")


async def list_all_files(db: AsyncSession) -> List[CaseDataStore]:
    query = select(CaseDataStore)
    result = await db.execute(query)
    return result.scalars().all()


async def list_files_by_case_id(case_id: int, db: AsyncSession) -> List[CaseDataStore]:
    query = select(CaseDataStore).where(CaseDataStore.case_id == case_id)
    result = await db.execute(query)
    return result.scalars().all()


async def file_exists(case_id: int, file_name: str, db: AsyncSession) -> bool:
    query = select(CaseDataStore).where(CaseDataStore.case_id == case_id, CaseDataStore.file_name == file_name)
    result = await db.execute(query)
    return result.scalars().first() is not None


async def report_template_exists(file_name: str, db: AsyncSession) -> bool:
    query = select(CaseReportTemplateDataStore).where(CaseReportTemplateDataStore.report_template_name == file_name)
    result = await db.execute(query)
    return result.scalars().first() is not None


async def sha256_hash_file(file: UploadFile) -> str:
    await file.seek(0)
    file_content = await file.read()
    file_hash = hashlib.sha256(file_content).hexdigest()
    return file_hash


async def get_file_size(file: UploadFile) -> int:
    await file.seek(0)
    content = await file.read()
    return len(content)


async def add_file_to_db(case_id: int, file: UploadFile, file_size: int, file_hash: str, db: AsyncSession) -> None:
    db_file = CaseDataStore(
        case_id=case_id,
        bucket_name="copilot-cases",
        object_key=f"{case_id}/{file.filename}",
        file_name=file.filename,
        content_type=file.content_type,
        file_size=file_size,
        file_hash=file_hash,
    )
    db.add(db_file)
    await db.commit()
    return db_file


async def add_report_template_to_db(file: UploadFile, file_size: int, file_hash: str, db: AsyncSession) -> None:
    db_file = CaseReportTemplateDataStore(
        report_template_name=file.filename,
        bucket_name="copilot-case-report-templates",
        object_key=file.filename,
        content_type=file.content_type,
        file_name=file.filename,
        file_size=file_size,
        file_hash=file_hash,
    )
    db.add(db_file)
    await db.commit()
    return db_file


async def upload_file_to_case(case_id: int, file: UploadFile, db: AsyncSession) -> CaseDataStore:
    file_size = await get_file_size(file)
    file_hash = await sha256_hash_file(file)
    await file.seek(0)
    # Upload the file to Minio
    await upload_case_data_store(
        data=CaseDataStoreCreation(
            case_id=case_id,
            bucket_name="copilot-cases",
            object_key=file.filename,
            file_name=file.filename,
            content_type=file.content_type,
            file_hash=file_hash,
        ),
        file=file,
    )

    # Add the file to the database
    return await add_file_to_db(case_id, file, file_size, file_hash, db)


async def upload_report_template(file: UploadFile, db: AsyncSession) -> CaseReportTemplateDataStore:
    file_size = await get_file_size(file)
    file_hash = await sha256_hash_file(file)
    await file.seek(0)
    # Upload the file to Minio
    await upload_case_report_template_data_store(
        data=CaseReportTemplateDataStoreCreation(
            report_template_name=file.filename,
            bucket_name="copilot-case-report-templates",
            object_key=file.filename,
            file_name=file.filename,
            content_type=file.content_type,
            file_hash=file_hash,
        ),
        file=file,
    )

    # Add the file to the database
    return await add_report_template_to_db(file, file_size, file_hash, db)


async def get_file_by_case_id_and_name(case_id: int, file_name: str, db: AsyncSession) -> CaseDataStore:
    logger.info(f"Getting file {file_name} from case {case_id}")
    query = select(CaseDataStore).where(CaseDataStore.case_id == case_id, CaseDataStore.file_name == file_name)
    result = await db.execute(query)
    return result.scalars().first()


async def get_report_template_by_name(file_name: str, db: AsyncSession) -> CaseReportTemplateDataStore:
    logger.info(f"Getting file {file_name}")
    query = select(CaseReportTemplateDataStore).where(CaseReportTemplateDataStore.report_template_name == file_name)
    result = await db.execute(query)
    return result.scalars().first()


async def remove_file_from_db(file_id: int, db: AsyncSession) -> None:
    await db.execute(delete(CaseDataStore).where(CaseDataStore.id == file_id))
    await db.commit()


async def remove_report_template_from_db(file_id: int, db: AsyncSession) -> None:
    await db.execute(delete(CaseReportTemplateDataStore).where(CaseReportTemplateDataStore.id == file_id))
    await db.commit()


async def delete_file_from_case(case_id: int, file_name: str, db: AsyncSession) -> None:
    file = await get_file_by_case_id_and_name(case_id, file_name, db)
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    await delete_file(file.bucket_name, file.object_key)
    await remove_file_from_db(file.id, db)


async def download_file_from_case(case_id: int, file_name: str, db: AsyncSession) -> Tuple[bytes, str]:
    file = await get_file_by_case_id_and_name(case_id, file_name, db)
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    file_content = await download_data_store(file.bucket_name, file.object_key)
    return file_content, file.content_type


async def delete_report_template(file_name: str, db: AsyncSession) -> None:
    file = await get_report_template_by_name(file_name, db)
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    await delete_file(file.bucket_name, file.object_key)
    await remove_report_template_from_db(file.id, db)


async def download_report_template(file_name: str, db: AsyncSession) -> Tuple[bytes, str]:
    file = await get_report_template_by_name(file_name, db)
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    file_content = await download_data_store(file.bucket_name, file.object_key)
    return file_content, file.content_type


async def upload_report_template_to_data_store(db: AsyncSession) -> CaseReportTemplateDataStoreListResponse:
    current_dir = Path(os.getcwd())
    templates_dir = current_dir.parent / "backend" / "app" / "incidents" / "templates"

    templates_list = []

    for file in templates_dir.iterdir():
        logger.info(f"Uploading report template {file.name} to Minio")
        if file.is_file():
            if await report_template_exists(file.name, db):
                raise HTTPException(status_code=400, detail="File name already exists for this template")
            with open(file, "rb") as f:
                content = f.read()
                content_type = mimetypes.guess_type(file)[0]
                upload_file = UploadFile(filename=file.name, file=io.BytesIO(content))
                await upload_case_report_template_data_store(
                    data=CaseReportTemplateDataStoreCreation(
                        report_template_name=file.name,
                        bucket_name="copilot-case-report-templates",
                        object_key=file.name,
                        file_name=file.name,
                        content_type=content_type,
                        file_hash=hashlib.sha256(content).hexdigest(),
                    ),
                    file=upload_file,
                )
            templates_list.append(file.name)
            await add_report_template_to_db(upload_file, len(content), hashlib.sha256(content).hexdigest(), db)

    return templates_list


async def get_alert_filter_options(user: User, db: AsyncSession, include_assets: bool = True) -> dict:
    """Distinct sources, tags and asset names of the alerts the user can see.

    ``include_assets=False`` leaves the asset names out: a large tenant has thousands, far
    too many for a select. The portal searches them instead
    (``search_alert_asset_names``).
    """
    visibility = await alert_visibility_filters_for_user(user, db)
    if visibility is None:
        return {"sources": [], "assets": [], "tags": []}

    sources_result = await db.execute(select(distinct(Alert.source)).where(*visibility).order_by(Alert.source))
    sources = [row[0] for row in sources_result if row[0]]

    tags_query = (
        select(distinct(AlertTag.tag))
        .join(AlertToTag, AlertToTag.tag_id == AlertTag.id)
        .where(AlertToTag.alert_id.in_(_visible_alert_ids(visibility)))
        .order_by(AlertTag.tag)
    )
    tags = [row[0] for row in await db.execute(tags_query) if row[0]]

    assets = await _asset_names(db, visibility) if include_assets else []
    return {"sources": sources, "assets": assets, "tags": tags}


def _visible_alert_ids(visibility: List[Any]):
    """The ids of the visible alerts, as a subquery.

    A subquery rather than a join: the tag conditions in ``visibility`` are EXISTS clauses
    on ``Alert``, which would auto-correlate against a joined ``Alert``.
    """
    return select(Alert.id).where(*visibility).scalar_subquery()


async def _asset_names(db: AsyncSession, visibility: List[Any], search: Optional[str] = None, limit: Optional[int] = None) -> List[str]:
    query = select(distinct(Asset.asset_name)).where(Asset.alert_linked.in_(_visible_alert_ids(visibility)))
    if search:
        query = query.where(Asset.asset_name.ilike(f"%{search}%"))
    query = query.order_by(Asset.asset_name)
    if limit is not None:
        query = query.limit(limit)
    return [row[0] for row in await db.execute(query) if row[0]]


async def search_alert_asset_names(user: User, db: AsyncSession, search: Optional[str], limit: int) -> List[str]:
    """Asset names on the alerts the user can see, matching ``search``, at most ``limit`` of them."""
    visibility = await alert_visibility_filters_for_user(user, db)
    if visibility is None:
        return []
    return await _asset_names(db, visibility, search=search.strip() if search else None, limit=limit)


async def get_case_filter_options(user: User, db: AsyncSession) -> Tuple[List[str], List[str]]:
    """Distinct case statuses and assignees across the customers the user can see."""
    accessible_customers = await customer_access_handler.get_user_accessible_customers(user, db)
    scope = [] if "*" in accessible_customers else [Case.customer_code.in_(accessible_customers)]

    statuses_q = select(distinct(Case.case_status)).where(*scope).order_by(Case.case_status)
    assigned_q = select(distinct(Case.assigned_to)).where(*scope, Case.assigned_to.isnot(None)).order_by(Case.assigned_to)

    statuses = [row[0] for row in await db.execute(statuses_q) if row[0]]
    assigned_to = [row[0] for row in await db.execute(assigned_q) if row[0]]
    return statuses, assigned_to
