import io
import os
from datetime import datetime
from datetime import timedelta
from typing import List
from typing import Optional

from fastapi import APIRouter
from fastapi import Depends
from fastapi import File
from fastapi import HTTPException
from fastapi import Query
from fastapi import Request
from fastapi import Security
from fastapi import UploadFile
from fastapi.responses import StreamingResponse
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.schema.asset_context import AlertAssetContextResponse
from app.agents.asset_context.services.alert_assets import alert_asset_context
from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.services.read_only import ensure_may_write
from app.auth.services.universal import select_all_users
from app.auth.utils import AuthHandler
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_files_dependency,
)
from app.connectors.wazuh_indexer.utils.universal import (
    get_available_indices_via_source,
)
from app.connectors.wazuh_indexer.utils.universal import get_index_mappings_key_names
from app.connectors.wazuh_indexer.utils.universal import get_index_source
from app.customer_portal.services.notification_events import notify_alert_created
from app.customer_portal.services.notification_events import notify_status_change
from app.customer_portal.services.soc_request_answers import mark_answered_by_comment
from app.customer_provisioning.routes.provision import check_customer_exists
from app.data_store.data_store_operations import (
    list_case_report_template_data_store_files,
)
from app.db.db_session import get_db
from app.db.universal_models import Customers
from app.incidents.models import Alert
from app.incidents.models import CaseAlertLink
from app.incidents.models import CaseComment
from app.incidents.models import Comment
from app.incidents.models import FieldName
from app.incidents.schema.case_templates import CaseTaskCreate
from app.incidents.schema.case_templates import CaseTaskUpdate
from app.incidents.schema.db_operations import AITriggerResponse
from app.incidents.schema.db_operations import AlertAssetOptionsResponse
from app.incidents.schema.db_operations import AlertContextCreate
from app.incidents.schema.db_operations import AlertContextResponse
from app.incidents.schema.db_operations import AlertCreate
from app.incidents.schema.db_operations import AlertFilterOptionsResponse
from app.incidents.schema.db_operations import AlertIoCCreate
from app.incidents.schema.db_operations import AlertIoCDelete
from app.incidents.schema.db_operations import AlertIoCResponse
from app.incidents.schema.db_operations import AlertOutResponse
from app.incidents.schema.db_operations import AlertPriority
from app.incidents.schema.db_operations import AlertResponse
from app.incidents.schema.db_operations import AlertSortBy
from app.incidents.schema.db_operations import AlertStatus
from app.incidents.schema.db_operations import AlertTagCreate
from app.incidents.schema.db_operations import AlertTagDelete
from app.incidents.schema.db_operations import AlertTagResponse
from app.incidents.schema.db_operations import AlertVerdictState
from app.incidents.schema.db_operations import AlertVerdictStateRequest
from app.incidents.schema.db_operations import AlertVerdictStateResponse
from app.incidents.schema.db_operations import AssetCreate
from app.incidents.schema.db_operations import AssetResponse
from app.incidents.schema.db_operations import AssignedToAlert
from app.incidents.schema.db_operations import AssignedToCase
from app.incidents.schema.db_operations import AvailableIndicesResponse
from app.incidents.schema.db_operations import AvailableSourcesResponse
from app.incidents.schema.db_operations import AvailableUsersResponse
from app.incidents.schema.db_operations import BulkAlertUpdateResponse
from app.incidents.schema.db_operations import BulkAssignedToAlert
from app.incidents.schema.db_operations import BulkUpdateAlertStatus
from app.incidents.schema.db_operations import CaseAlertLinkCreate
from app.incidents.schema.db_operations import CaseAlertLinkResponse
from app.incidents.schema.db_operations import CaseAlertLinksCreate
from app.incidents.schema.db_operations import CaseAlertLinksResponse
from app.incidents.schema.db_operations import CaseAlertUnLink
from app.incidents.schema.db_operations import CaseAlertUnLinkResponse
from app.incidents.schema.db_operations import CaseCommentCreate
from app.incidents.schema.db_operations import CaseCommentEdit
from app.incidents.schema.db_operations import CaseCommentResponse
from app.incidents.schema.db_operations import CaseCreate
from app.incidents.schema.db_operations import CaseCreateFromAlert
from app.incidents.schema.db_operations import CaseDataStoreResponse
from app.incidents.schema.db_operations import CaseFilterOptionsResponse
from app.incidents.schema.db_operations import CaseNotificationCreate
from app.incidents.schema.db_operations import CaseNotificationResponse
from app.incidents.schema.db_operations import CaseOutResponse
from app.incidents.schema.db_operations import CaseReportTemplateDataStoreListResponse
from app.incidents.schema.db_operations import CaseReportTemplateDataStoreResponse
from app.incidents.schema.db_operations import CaseResponse
from app.incidents.schema.db_operations import CaseSeverity
from app.incidents.schema.db_operations import CommentAuthorsResponse
from app.incidents.schema.db_operations import CommentCreate
from app.incidents.schema.db_operations import CommentEdit
from app.incidents.schema.db_operations import CommentResponse
from app.incidents.schema.db_operations import ConfiguredSourcesResponse
from app.incidents.schema.db_operations import DefaultReportTemplateFileNames
from app.incidents.schema.db_operations import DeleteAlertsRequest
from app.incidents.schema.db_operations import DeleteAlertsResponse
from app.incidents.schema.db_operations import EscalateAlert
from app.incidents.schema.db_operations import EscalateCase
from app.incidents.schema.db_operations import FalsePositiveCustomerStat
from app.incidents.schema.db_operations import FalsePositiveRuleStat
from app.incidents.schema.db_operations import FieldAndAssetNames
from app.incidents.schema.db_operations import FieldAndAssetNamesResponse
from app.incidents.schema.db_operations import ListCaseDataStoreResponse
from app.incidents.schema.db_operations import MappingsResponse
from app.incidents.schema.db_operations import NotificationResponse
from app.incidents.schema.db_operations import PutAITrigger
from app.incidents.schema.db_operations import PutNotification
from app.incidents.schema.db_operations import SocfortressRecommendsWazuhAlertTitleName
from app.incidents.schema.db_operations import SocfortressRecommendsWazuhAssetName
from app.incidents.schema.db_operations import SocfortressRecommendsWazuhFieldNames
from app.incidents.schema.db_operations import SocfortressRecommendsWazuhIoCFieldNames
from app.incidents.schema.db_operations import SocfortressRecommendsWazuhResponse
from app.incidents.schema.db_operations import SocfortressRecommendsWazuhTimeFieldName
from app.incidents.schema.db_operations import UpdateAlertStatus
from app.incidents.schema.db_operations import UpdateAlertVerdict
from app.incidents.schema.db_operations import UpdateCaseSeverity
from app.incidents.schema.db_operations import UpdateCaseStatus
from app.incidents.schema.db_operations import VerdictStatsResponse
from app.incidents.schema.db_operations import VerdictTrendPoint
from app.incidents.schema.incident_alert import CreatedAlertPayload
from app.incidents.schema.incident_alert import CreatedCaseNotificationPayload
from app.incidents.services.alert_priority import priority_numbers
from app.incidents.services.alert_severity import severity_of
from app.incidents.services.audit_trail import record_incident_event
from app.incidents.services.audit_trail import record_status_changes
from app.incidents.services.comment_authors import alert_comment_authors
from app.incidents.services.comment_authors import case_comment_authors
from app.incidents.services.customer_reply import ensure_customer_may_set_status
from app.incidents.services.customer_reply import resume_alert_on_reply
from app.incidents.services.customer_reply import resume_case_on_reply

# from app.incidents.services.db_operations import list_alerts
# from app.incidents.services.db_operations import alerts_open_multiple_filters
# from app.incidents.services.db_operations import alerts_in_progress_multiple_filters
# from app.incidents.services.db_operations import alerts_closed_multiple_filters
from app.incidents.services.db_operations import add_alert_title_name
from app.incidents.services.db_operations import add_asset_name
from app.incidents.services.db_operations import add_field_name
from app.incidents.services.db_operations import add_ioc_name
from app.incidents.services.db_operations import add_timefield_name
from app.incidents.services.db_operations import alert_status_counts_for_user
from app.incidents.services.db_operations import alert_total
from app.incidents.services.db_operations import alert_total_by_alert_title
from app.incidents.services.db_operations import alert_total_by_assest_name
from app.incidents.services.db_operations import alert_total_by_customer_codes
from app.incidents.services.db_operations import alert_verdict_states
from app.incidents.services.db_operations import alert_visibility_filters_for_user
from app.incidents.services.db_operations import alerts_closed
from app.incidents.services.db_operations import alerts_closed_by_alert_title
from app.incidents.services.db_operations import alerts_closed_by_asset_name
from app.incidents.services.db_operations import alerts_closed_by_assigned_to
from app.incidents.services.db_operations import alerts_closed_by_customer_code
from app.incidents.services.db_operations import alerts_closed_by_customer_codes
from app.incidents.services.db_operations import alerts_closed_by_ioc
from app.incidents.services.db_operations import alerts_closed_by_source
from app.incidents.services.db_operations import alerts_closed_by_tag
from app.incidents.services.db_operations import alerts_in_progress
from app.incidents.services.db_operations import alerts_in_progress_by_alert_title
from app.incidents.services.db_operations import alerts_in_progress_by_assest_name
from app.incidents.services.db_operations import alerts_in_progress_by_assigned_to
from app.incidents.services.db_operations import alerts_in_progress_by_customer_code
from app.incidents.services.db_operations import alerts_in_progress_by_customer_codes
from app.incidents.services.db_operations import alerts_in_progress_by_ioc
from app.incidents.services.db_operations import alerts_in_progress_by_source
from app.incidents.services.db_operations import alerts_in_progress_by_tag
from app.incidents.services.db_operations import alerts_open
from app.incidents.services.db_operations import alerts_open_by_alert_title
from app.incidents.services.db_operations import alerts_open_by_assest_name
from app.incidents.services.db_operations import alerts_open_by_assigned_to
from app.incidents.services.db_operations import alerts_open_by_customer_code
from app.incidents.services.db_operations import alerts_open_by_customer_codes
from app.incidents.services.db_operations import alerts_open_by_ioc
from app.incidents.services.db_operations import alerts_open_by_source
from app.incidents.services.db_operations import alerts_open_by_tag
from app.incidents.services.db_operations import alerts_total_by_assigned_to
from app.incidents.services.db_operations import alerts_total_by_customer_code
from app.incidents.services.db_operations import alerts_total_by_ioc
from app.incidents.services.db_operations import alerts_total_by_source
from app.incidents.services.db_operations import alerts_total_by_tag
from app.incidents.services.db_operations import alerts_total_multiple_filters
from app.incidents.services.db_operations import case_alert_unlink
from app.incidents.services.db_operations import case_status_counts_for_user
from app.incidents.services.db_operations import create_alert
from app.incidents.services.db_operations import create_alert_context
from app.incidents.services.db_operations import create_alert_ioc
from app.incidents.services.db_operations import create_alert_tag
from app.incidents.services.db_operations import create_asset
from app.incidents.services.db_operations import create_case
from app.incidents.services.db_operations import create_case_alert_link
from app.incidents.services.db_operations import create_case_alert_links_bulk
from app.incidents.services.db_operations import create_case_comment
from app.incidents.services.db_operations import create_case_from_alert
from app.incidents.services.db_operations import create_comment
from app.incidents.services.db_operations import delete_alert
from app.incidents.services.db_operations import delete_alert_ioc
from app.incidents.services.db_operations import delete_alert_tag
from app.incidents.services.db_operations import delete_alert_title_name
from app.incidents.services.db_operations import delete_asset_name
from app.incidents.services.db_operations import delete_case
from app.incidents.services.db_operations import delete_case_comment
from app.incidents.services.db_operations import delete_comment
from app.incidents.services.db_operations import delete_field_name
from app.incidents.services.db_operations import delete_file_from_case
from app.incidents.services.db_operations import delete_ioc_name
from app.incidents.services.db_operations import delete_report_template
from app.incidents.services.db_operations import delete_timefield_name
from app.incidents.services.db_operations import download_file_from_case
from app.incidents.services.db_operations import download_report_template
from app.incidents.services.db_operations import edit_case_comment
from app.incidents.services.db_operations import edit_comment
from app.incidents.services.db_operations import file_exists
from app.incidents.services.db_operations import get_alert_by_id
from app.incidents.services.db_operations import get_alert_context_by_id
from app.incidents.services.db_operations import get_alert_filter_options
from app.incidents.services.db_operations import get_alert_title_names
from app.incidents.services.db_operations import get_asset_names
from app.incidents.services.db_operations import get_case_by_id
from app.incidents.services.db_operations import get_case_filter_options
from app.incidents.services.db_operations import get_customer_ai_trigger
from app.incidents.services.db_operations import get_customer_notification
from app.incidents.services.db_operations import get_field_names
from app.incidents.services.db_operations import get_ioc_names
from app.incidents.services.db_operations import get_timefield_names
from app.incidents.services.db_operations import increment_case_notification_count
from app.incidents.services.db_operations import is_alert_linked_to_case
from app.incidents.services.db_operations import list_alert_by_assigned_to
from app.incidents.services.db_operations import list_alert_by_status
from app.incidents.services.db_operations import list_alerts_by_asset_name
from app.incidents.services.db_operations import list_alerts_by_customer_code
from app.incidents.services.db_operations import list_alerts_by_ioc
from app.incidents.services.db_operations import list_alerts_by_source
from app.incidents.services.db_operations import list_alerts_by_tag
from app.incidents.services.db_operations import list_alerts_by_title
from app.incidents.services.db_operations import list_alerts_for_user
from app.incidents.services.db_operations import list_alerts_multiple_filters
from app.incidents.services.db_operations import list_all_files
from app.incidents.services.db_operations import list_cases_by_asset_name
from app.incidents.services.db_operations import list_cases_by_assigned_to
from app.incidents.services.db_operations import list_cases_by_customer_code
from app.incidents.services.db_operations import list_cases_by_name
from app.incidents.services.db_operations import list_cases_by_status
from app.incidents.services.db_operations import list_cases_for_user
from app.incidents.services.db_operations import list_files_by_case_id
from app.incidents.services.db_operations import put_customer_ai_trigger
from app.incidents.services.db_operations import put_customer_notification
from app.incidents.services.db_operations import replace_alert_title_name
from app.incidents.services.db_operations import replace_asset_name
from app.incidents.services.db_operations import replace_field_name
from app.incidents.services.db_operations import replace_ioc_name
from app.incidents.services.db_operations import replace_timefield_name
from app.incidents.services.db_operations import report_template_exists
from app.incidents.services.db_operations import search_alert_asset_names
from app.incidents.services.db_operations import update_alert_assigned_to
from app.incidents.services.db_operations import update_alert_escalated
from app.incidents.services.db_operations import update_alert_status
from app.incidents.services.db_operations import update_alert_verdict
from app.incidents.services.db_operations import update_case_assigned_to
from app.incidents.services.db_operations import update_case_customer_code
from app.incidents.services.db_operations import update_case_escalated
from app.incidents.services.db_operations import update_case_severity
from app.incidents.services.db_operations import update_case_status
from app.incidents.services.db_operations import upload_file_to_case
from app.incidents.services.db_operations import upload_report_template
from app.incidents.services.db_operations import upload_report_template_to_data_store
from app.incidents.services.db_operations import validate_source_exists
from app.incidents.services.incident_case import handle_customer_notifications_case
from app.incidents.services.notification_enrichment import extract_rule_level
from app.incidents.services.notification_enrichment import severity_from_rule_level
from app.incidents.services.status_cascade import cascade_for
from app.incidents.services.verdict_stats import false_positive_trend
from app.incidents.services.verdict_stats import false_positives_by_customer
from app.incidents.services.verdict_stats import false_positives_by_reason
from app.incidents.services.verdict_stats import top_false_positives_by_alert_name
from app.incidents.services.verdict_stats import verdict_counts
from app.middleware.customer_access import customer_access_handler
from app.middleware.customer_access import verify_customer_code_access
from app.middleware.customer_query import customer_codes_query
from app.middleware.document_access import ensure_index_visible
from app.middleware.document_access import scoped_codes
from app.middleware.document_access import visible_index_names
from app.notifications.services.emit import emit
from app.notifications.services.event_builders import alert_assigned_event
from app.notifications.services.event_builders import case_assigned_event
from app.soc_management.domain.lifecycle import Actor
from app.soc_management.domain.lifecycle import LifecycleAction
from app.soc_management.services.lifecycle import SlaLifecycleRecorder
from app.time_utils import to_naive_utc

incidents_db_operations_router = APIRouter()


@incidents_db_operations_router.get(
    "/ai_trigger/{customer_code}",
    response_model=AITriggerResponse,
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def get_customer_ai_trigger_endpoint(
    customer_code: str,
    _customer: Customers = Depends(check_customer_exists),
    db: AsyncSession = Depends(get_db),
):
    return AITriggerResponse(
        ai_triggers=await get_customer_ai_trigger(customer_code, db),
        success=True,
        message="AI Trigger retrieved successfully",
    )


@incidents_db_operations_router.put(
    "/ai_trigger",
    response_model=AITriggerResponse,
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        # Runs before `check_customer_exists`, so a scoped caller gets 403 for an unknown
        # code as for a foreign one, rather than learning which codes exist from a 404.
        Depends(verify_customer_code_access),
    ],
)
async def put_customer_ai_trigger_endpoint(
    notification: PutAITrigger,
    customer: Customers = Depends(check_customer_exists),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_settings_customer(notification.customer_code, customer, current_user, db)
    await put_customer_ai_trigger(notification, db)
    return AITriggerResponse(
        ai_triggers=await get_customer_ai_trigger(notification.customer_code, db),
        success=True,
        message="AI Trigger updated successfully",
    )


@incidents_db_operations_router.get(
    "/notification/{customer_code}",
    response_model=NotificationResponse,
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def get_customer_notification_endpoint(
    customer_code: str,
    _customer: Customers = Depends(check_customer_exists),
    db: AsyncSession = Depends(get_db),
):
    return NotificationResponse(
        notifications=await get_customer_notification(customer_code, db),
        success=True,
        message="Notification retrieved successfully",
    )


@incidents_db_operations_router.put(
    "/notification",
    response_model=NotificationResponse,
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        # Runs before `check_customer_exists`, so a scoped caller gets 403 for an unknown
        # code as for a foreign one, rather than learning which codes exist from a 404.
        Depends(verify_customer_code_access),
    ],
)
async def put_customer_notification_endpoint(
    notification: PutNotification,
    customer: Customers = Depends(check_customer_exists),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_settings_customer(notification.customer_code, customer, current_user, db)
    await put_customer_notification(notification, db)
    return NotificationResponse(
        notifications=await get_customer_notification(notification.customer_code, db),
        success=True,
        message="Notification updated successfully",
    )


@incidents_db_operations_router.get(
    "/available-source/{index_name}",
    response_model=AvailableSourcesResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_available_source_values(
    index_name: str,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
):
    # Index names name customers: a scoped caller reads only their customers' indices.
    await ensure_index_visible(current_user, index_name, session)
    return AvailableSourcesResponse(source=await get_index_source(index_name), success=True, message="Source retrieved successfully")


@incidents_db_operations_router.get(
    "/available-indices/{source}",
    response_model=AvailableIndicesResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_available_indices(
    source: str,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
):
    indices = await get_available_indices_via_source(source)
    codes = await scoped_codes(current_user, session)
    if codes is not None:
        indices = await visible_index_names(codes, indices, session)
    return AvailableIndicesResponse(
        indices=indices,
        success=True,
        message="Indices retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/socfortress/recommends/wazuh",
    response_model=SocfortressRecommendsWazuhResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_socfortress_recommends_wazuh(session: AsyncSession = Depends(get_db)):
    return SocfortressRecommendsWazuhResponse(
        field_names=[field.value for field in SocfortressRecommendsWazuhFieldNames],
        asset_name=SocfortressRecommendsWazuhAssetName.agent_name.value,
        timefield_name=SocfortressRecommendsWazuhTimeFieldName.timestamp_utc.value,
        alert_title_name=SocfortressRecommendsWazuhAlertTitleName.rule_description.value,
        ioc_field_names=[ioc.value for ioc in SocfortressRecommendsWazuhIoCFieldNames],
        source="wazuh",
        success=True,
        message="Field names and asset names retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/configured/sources",
    response_model=ConfiguredSourcesResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_configured_sources(session: AsyncSession = Depends(get_db)):
    query = select(FieldName.source).distinct()
    result = await session.execute(query)
    return ConfiguredSourcesResponse(sources=[row[0] for row in result], success=True, message="Configured sources retrieved successfully")


@incidents_db_operations_router.delete(
    "/configured/sources/{source}",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_configured_source(source: str, session: AsyncSession = Depends(get_db)):
    # Fully deletes the configured sources `field_names`, `asset_name`, timefield_name`, alert_title_name`
    field_names = await get_field_names(source, session)
    asset_name = await get_asset_names(source, session)
    timefield_name = await get_timefield_names(source, session)
    alert_title_name = await get_alert_title_names(source, session)
    ioc_names = await get_ioc_names(source, session)

    logger.info(
        f"Field names found: {field_names}, Asset name found: {asset_name}, Timefield name found: {timefield_name}, Alert title name found: {alert_title_name}",
    )

    for field_name in field_names:
        await delete_field_name(source, field_name, session)

    await delete_asset_name(source, asset_name, session)

    await delete_timefield_name(source, timefield_name, session)

    await delete_alert_title_name(source, alert_title_name, session)

    if ioc_names:
        for ioc_name in ioc_names:
            await delete_ioc_name(ioc_name=ioc_name, source=source, session=session)

    logger.info(f"Field names and asset names deleted successfully for source {source}. Committing changes to the database")

    await session.commit()

    return {"message": f"Configured source {source} deleted successfully", "success": True}


@incidents_db_operations_router.get(
    "/mappings/fields-assets-title-and-timefield",
    response_model=MappingsResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_wazuh_fields_and_assets(
    index_name: str,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
):
    await ensure_index_visible(current_user, index_name, session)
    index_mapping = await get_index_mappings_key_names(index_name)
    return MappingsResponse(available_mappings=index_mapping, success=True, message="Field names and asset names retrieved successfully")


@incidents_db_operations_router.get(
    "/fields-assets-title-and-timefield",
    response_model=FieldAndAssetNamesResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_source_fields_and_assets(source: str, session: AsyncSession = Depends(get_db)):
    await validate_source_exists(source, session)
    return FieldAndAssetNamesResponse(
        field_names=await get_field_names(source, session),
        asset_name=await get_asset_names(source, session),
        timefield_name=await get_timefield_names(source, session),
        alert_title_name=await get_alert_title_names(source, session),
        ioc_field_names=await get_ioc_names(source, session),
        source=source,
        success=True,
        message="Field names and asset names retrieved successfully",
    )


@incidents_db_operations_router.post(
    "/fields-assets-title-and-timefield",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def create_wazuh_fields_and_assets(names: FieldAndAssetNames, session: AsyncSession = Depends(get_db)):
    for field_name in names.field_names:
        await add_field_name(names.source, field_name, session)

    await add_asset_name(names.source, names.asset_name, session)

    await add_timefield_name(names.source, names.timefield_name, session)

    await add_alert_title_name(names.source, names.alert_title_name, session)

    if names.ioc_field_names:
        for ioc_name in names.ioc_field_names:
            await add_ioc_name(names.source, ioc_name, session)

    logger.info(f"Field names, asset names, and timefield name created successfully for source {names.source}")

    await session.commit()

    return {"message": "Field names and asset names created successfully", "success": True}


@incidents_db_operations_router.put(
    "/fields-assets-title-and-timefield",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def update_fields_and_assets(names: FieldAndAssetNames, session: AsyncSession = Depends(get_db)):
    await replace_field_name(names.source, names.field_names, session)

    await replace_asset_name(names.source, names.asset_name, session)

    await replace_timefield_name(names.source, names.timefield_name, session)

    await replace_alert_title_name(names.source, names.alert_title_name, session)

    await replace_ioc_name(names.source, names.ioc_field_names, session)

    return {"message": "Field names and asset names created successfully", "success": True}


@incidents_db_operations_router.delete(
    "/delete-fields-assets-title-and-timefield",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_wazuh_fields_and_assets(names: FieldAndAssetNames, session: AsyncSession = Depends(get_db)):
    for field_name in names.field_names:
        await delete_field_name(names.source, field_name, session)

    await delete_asset_name(names.source, names.asset_name, session)

    await delete_timefield_name(names.source, names.timefield_name, session)

    await delete_alert_title_name(names.source, names.alert_title_name, session)

    if names.ioc_field_names:
        logger.info(f"Deleting IoC field names: {names.ioc_field_names}")
        for ioc_name in names.ioc_field_names:
            await delete_ioc_name(ioc_value=ioc_name, source=names.source, session=session)
    logger.info(f"Field names and asset names deleted successfully for source {names.source}. Committing changes to the database")
    await session.commit()

    return {"message": "Field names and asset names deleted successfully", "success": True}


@incidents_db_operations_router.delete(
    "/field_name/{field_name}/{source}",
    deprecated=True,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_field_name_endpoint(field_name: str, source: str, db: AsyncSession = Depends(get_db)):
    return await delete_field_name(source, field_name, db)


@incidents_db_operations_router.delete(
    "/asset_name/{asset_name}/{source}",
    deprecated=True,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_asset_name_endpoint(asset_name: str, source: str, db: AsyncSession = Depends(get_db)):
    return await delete_asset_name(source, asset_name, db)


@incidents_db_operations_router.delete(
    "/timefield_name/{timefield_name}/{source}",
    deprecated=True,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_timefield_name_endpoint(timefield_name: str, source: str, db: AsyncSession = Depends(get_db)):
    return await delete_timefield_name(source, timefield_name, db)


@incidents_db_operations_router.delete(
    "/alert_title_name/{alert_title_name}/{source}",
    deprecated=True,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_alert_title_name_endpoint(alert_title_name: str, source: str, db: AsyncSession = Depends(get_db)):
    return await delete_alert_title_name(source, alert_title_name, db)


@incidents_db_operations_router.post(
    "/alert",
    response_model=Alert,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def create_alert_endpoint(
    alert: AlertCreate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # `customer_code` is taken from the request body, so it has to be asserted
    # against the caller's entitlements the way `/case/create` does -- otherwise a
    # scoped analyst can file an alert against any tenant (#1102).
    await _ensure_customer_access(alert.customer_code, current_user, db)
    created = await create_alert(alert, db)
    # A SOC user filing an alert by hand has responded to it by definition (#1187).
    await SlaLifecycleRecorder().alert_action(created.id, LifecycleAction.CREATED, Actor.from_user(current_user))
    notify_alert_created(created.id)
    return created


@incidents_db_operations_router.put(
    "/alert/status",
    response_model=AlertResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def update_alert_status_endpoint(
    alert_status: UpdateAlertStatus,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_customer_may_set_status(current_user, alert_status.status)
    # Enforce per-object ownership: resolve the alert's customer and reject a
    # caller who is not entitled to it (GHSA-wjpw-xrg8-vmf9).
    alert = await _ensure_alert_access(alert_status.alert_id, current_user, db, write=True)
    old_status = alert.status
    updated = await update_alert_status(alert_status, db)
    await record_status_changes(
        "alert",
        current_user,
        [(alert_status.alert_id, alert.customer_code, old_status, alert_status.status.value)],
    )
    await SlaLifecycleRecorder().alert_action(
        alert_status.alert_id,
        LifecycleAction.STATUS_CHANGED,
        Actor.from_user(current_user),
        to_status=alert_status.status.value,
    )
    # After the SLA recorder: a wait's dedupe key is the clock's `paused_at` (#1282).
    notify_status_change("alert", [alert_status.alert_id], alert_status.status.value, current_user.id)
    return AlertResponse(alert=updated, success=True, message="Alert status updated successfully")


@incidents_db_operations_router.put(
    "/alerts/status",
    response_model=BulkAlertUpdateResponse,
    description="Apply one status to every alert in a selection",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def bulk_update_alert_status_endpoint(
    bulk_status: BulkUpdateAlertStatus,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Set the same status on many alerts at once (GitHub issue #1098).

    Scoped to match the single-alert `/alert/status` route, `customer_user`
    included -- bulk is a convenience over the same operation, not a wider
    permission.

    Access is checked per alert, not once for the request: a selection can span
    customers, and the caller may be entitled to only some of them. An alert the
    caller cannot reach is skipped and reported, which is also why this does not
    distinguish 403 from 404 in the response -- doing so would confirm that an id
    exists in a tenant the caller cannot see.
    """
    updated_alert_ids = []
    not_updated_alert_ids = []
    status_changes = []

    for alert_id in bulk_status.alert_ids:
        try:
            ensure_customer_may_set_status(current_user, bulk_status.status)
            alert = await _ensure_alert_access(alert_id, current_user, db, write=True)
            old_status, customer_code = alert.status, alert.customer_code
            await update_alert_status(UpdateAlertStatus(alert_id=alert_id, status=bulk_status.status), db)
            updated_alert_ids.append(alert_id)
            status_changes.append((alert_id, customer_code, old_status, bulk_status.status.value))
        except HTTPException as e:
            logger.info(f"Skipping alert {alert_id} in bulk status update: {e.detail}")
            not_updated_alert_ids.append(alert_id)

    await SlaLifecycleRecorder().alerts_action(
        updated_alert_ids,
        LifecycleAction.STATUS_CHANGED,
        Actor.from_user(current_user),
        to_status=bulk_status.status.value,
    )
    notify_status_change("alert", updated_alert_ids, bulk_status.status.value, current_user.id)
    await record_status_changes("alert", current_user, status_changes)

    return BulkAlertUpdateResponse(
        message=f"Updated {len(updated_alert_ids)} alert(s) to {bulk_status.status.value}",
        updated_alert_ids=updated_alert_ids,
        not_updated_alert_ids=not_updated_alert_ids,
        success=True,
    )


@incidents_db_operations_router.put(
    "/alert/verdict",
    response_model=AlertResponse,
    description="Set, change or clear an alert's triage verdict (true positive / false positive)",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def update_alert_verdict_endpoint(
    alert_verdict: UpdateAlertVerdict,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Record an analyst's triage verdict on an alert (GitHub issue #1085).

    Scoped to admin/analyst, deliberately narrower than the sibling `/alert/status` route
    which also admits `customer_user`. The verdict feeds SOC quality metrics and detection
    tuning, so the set of people who can move those numbers is kept to the SOC. Widening
    it later is a one-word change; narrowing it after release would break callers.
    """
    # Enforce per-object ownership: resolve the alert's customer and reject a
    # caller who is not entitled to it (GHSA-wjpw-xrg8-vmf9).
    await _ensure_alert_access(alert_verdict.alert_id, current_user, db)

    verdict_value = alert_verdict.verdict.value if alert_verdict.verdict else None
    reason_value = alert_verdict.verdict_reason.value if alert_verdict.verdict_reason else None

    updated_alert, previous = await update_alert_verdict(
        alert_id=alert_verdict.alert_id,
        verdict=verdict_value,
        verdict_reason=reason_value,
        verdict_note=alert_verdict.verdict_note,
        actor=current_user.username,
        db=db,
    )

    # The columns carry the current verdict only; the audit log carries the history, so a
    # verdict that was set and later reversed stays answerable after the fact.
    await record_audit_event(
        action=AuditAction.ALERT_VERDICT_CLEAR if verdict_value is None else AuditAction.ALERT_VERDICT_SET,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        customer_code=updated_alert.customer_code,
        entity_type="alert",
        entity_id=updated_alert.id,
        old_value=previous,
        new_value={
            "verdict": verdict_value,
            "verdict_reason": reason_value,
            "verdict_note": alert_verdict.verdict_note,
        },
        request=request,
    )
    await SlaLifecycleRecorder().alert_action(updated_alert.id, LifecycleAction.VERDICT_SET, Actor.from_user(current_user))

    return AlertResponse(alert=updated_alert, success=True, message="Alert verdict updated successfully")


@incidents_db_operations_router.post(
    "/alerts/verdict-state",
    response_model=AlertVerdictStateResponse,
    description=(
        "The current triage verdict of up to 500 alerts in one call, for integrations that follow verdicts "
        "(UBA). Ids that do not exist or that the caller may not see are listed in `missing`, alike."
    ),
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_alert_verdict_states_endpoint(
    body: AlertVerdictStateRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Read-only, so POST only for the id list (#1239). Same scope as `PUT /alert/verdict`; customer
    and tag visibility come from the service, so a scoped analyst gets their own alerts' verdicts only."""
    rows, missing = await alert_verdict_states(body.alert_ids, current_user, db)
    return AlertVerdictStateResponse(
        alerts=[AlertVerdictState.model_validate(row) for row in rows],
        missing=missing,
        success=True,
        message=f"{len(rows)} alert verdict(s)",
    )


@incidents_db_operations_router.put(
    "/alert/escalated",
    response_model=AlertResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def update_alert_escalated_endpoint(
    escalate_alert: EscalateAlert,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update alert escalated status with customer and tag access validation"""
    logger.info(
        f"Updating alert {escalate_alert.alert_id} escalated status for user: {current_user.username} with role_id: {current_user.role_id}",
    )

    # Get the alert first to check customer and tag access
    alert = await get_alert_by_id(escalate_alert.alert_id, db, user=current_user)

    # Check if user has access to this alert's customer
    if not await customer_access_handler.check_customer_access(current_user, alert.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to alert {escalate_alert.alert_id} - insufficient customer permissions")

    updated_alert = await update_alert_escalated(escalate_alert.alert_id, escalate_alert.escalated, db)
    await SlaLifecycleRecorder().alert_action(escalate_alert.alert_id, LifecycleAction.ESCALATED, Actor.from_user(current_user))
    return AlertResponse(alert=updated_alert, success=True, message="Alert escalated status updated successfully")


def _ensure_can_modify_comment(user: User, author: str) -> None:
    """End customers may change only their own comments; admin/analyst moderate any.

    ``user_name`` is the only authorship a comment carries, which is why the create/edit
    routes stamp it from the caller rather than trusting the body.
    """
    if user.role_id == RoleEnum.customer_user.value and author != user.username:
        raise HTTPException(status_code=403, detail="You can only modify your own comments")


@incidents_db_operations_router.post(
    "/alert/comment",
    response_model=CommentResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def create_comment_endpoint(
    comment: CommentCreate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Get the alert to check customer and tag access
    alert = await get_alert_by_id(comment.alert_id, db, user=current_user)

    # Check if user has access to this alert's customer
    if not await customer_access_handler.check_customer_access(current_user, alert.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to alert {comment.alert_id} - insufficient customer permissions")
    await ensure_may_write(current_user, alert.customer_code, db)

    comment.user_name = current_user.username
    created = await create_comment(comment, db)
    # Recorded here, never in create_comment: ingest also writes comments (signed "admin"),
    # and only a person commenting through the API is a response (#1187).
    await SlaLifecycleRecorder().alert_action(comment.alert_id, LifecycleAction.COMMENTED, Actor.from_user(current_user))
    # A customer answering an alert the SOC waits on hands it back (and resumes its SLA).
    await resume_alert_on_reply(comment.alert_id, current_user, db)
    await record_incident_event(
        AuditAction.ALERT_COMMENT_CREATE,
        current_user,
        customer_code=alert.customer_code,
        entity_type="alert",
        entity_id=comment.alert_id,
        new_value={"comment_id": created.id},
    )
    # The SOC's comment answers the customer's open questions on this alert (#1305).
    await mark_answered_by_comment("alert", comment.alert_id, current_user, db)
    return CommentResponse(comment=created, success=True, message="Comment created successfully")


@incidents_db_operations_router.put(
    "/alert/comment",
    response_model=CommentResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def edit_comment_endpoint(
    comment: CommentEdit,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # The comment decides which alert is checked: trusting the body's alert_id would let a
    # caller pass their own alert and edit a comment that lives on another tenant's.
    result = await db.execute(select(Comment).where(Comment.id == comment.comment_id))
    existing = result.scalars().first()
    if not existing or existing.alert_id != comment.alert_id:
        raise HTTPException(status_code=404, detail="Comment not found")

    # Get the alert to check customer and tag access
    alert = await get_alert_by_id(existing.alert_id, db, user=current_user)

    # Check if user has access to this alert's customer
    if not await customer_access_handler.check_customer_access(current_user, alert.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to alert {comment.alert_id} - insufficient customer permissions")
    await ensure_may_write(current_user, alert.customer_code, db)

    _ensure_can_modify_comment(current_user, existing.user_name)
    comment.user_name = current_user.username
    edited = await edit_comment(comment, db)
    await record_incident_event(
        AuditAction.ALERT_COMMENT_EDIT,
        current_user,
        customer_code=alert.customer_code,
        entity_type="alert",
        entity_id=existing.alert_id,
        new_value={"comment_id": comment.comment_id},
    )
    return CommentResponse(comment=edited, success=True, message="Comment edited successfully")


@incidents_db_operations_router.delete(
    "/alert/comment/{comment_id}",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def delete_comment_endpoint(
    comment_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # First get the comment to find the alert_id
    result = await db.execute(select(Comment).where(Comment.id == comment_id))
    comment = result.scalars().first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")

    # Get the alert to check customer and tag access
    alert = await get_alert_by_id(comment.alert_id, db, user=current_user)

    # Check if user has access to this alert's customer
    if not await customer_access_handler.check_customer_access(current_user, alert.customer_code, db):
        raise HTTPException(
            status_code=403,
            detail=f"Access denied to comment on alert {comment.alert_id} - insufficient customer permissions",
        )
    await ensure_may_write(current_user, alert.customer_code, db)

    _ensure_can_modify_comment(current_user, comment.user_name)
    alert_id, customer_code = comment.alert_id, alert.customer_code
    await delete_comment(comment_id, db)
    await record_incident_event(
        AuditAction.ALERT_COMMENT_DELETE,
        current_user,
        customer_code=customer_code,
        entity_type="alert",
        entity_id=alert_id,
        new_value={"comment_id": comment_id},
    )
    return {"message": "Comment deleted successfully", "success": True}


@incidents_db_operations_router.post(
    "/case/comment",
    response_model=CaseCommentResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def create_case_comment_endpoint(
    comment: CaseCommentCreate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Get the case to check customer access
    case = await get_case_by_id(comment.case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {comment.case_id} - insufficient customer permissions")
    await ensure_may_write(current_user, case.customer_code, db)

    comment.user_name = current_user.username
    created = await create_case_comment(comment, db)

    from app.incidents.schema.case_templates import CaseEventType
    from app.incidents.services.case_events import emit_case_event
    from app.incidents.services.case_events import payload_comment

    await emit_case_event(
        session=db,
        case_id=comment.case_id,
        event_type=CaseEventType.COMMENT_ADDED,
        actor=current_user.username,
        payload=payload_comment(comment_id=created.id, snippet=created.comment),
        commit=True,
    )
    await SlaLifecycleRecorder().case_action(comment.case_id, LifecycleAction.COMMENTED, Actor.from_user(current_user))
    await resume_case_on_reply(comment.case_id, current_user, db)
    await record_incident_event(
        AuditAction.CASE_COMMENT_CREATE,
        current_user,
        customer_code=case.customer_code,
        entity_type="case",
        entity_id=comment.case_id,
        new_value={"comment_id": created.id},
    )
    # The SOC's comment answers the customer's open questions on this case (#1305).
    await mark_answered_by_comment("case", comment.case_id, current_user, db)

    return CaseCommentResponse(comment=created, success=True, message="Case comment created successfully")


@incidents_db_operations_router.put(
    "/case/comment",
    response_model=CaseCommentResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def edit_case_comment_endpoint(
    comment: CaseCommentEdit,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # As for alert comments: the comment, not the body's case_id, decides what is checked.
    result = await db.execute(select(CaseComment).where(CaseComment.id == comment.comment_id))
    existing = result.scalars().first()
    if not existing or existing.case_id != comment.case_id:
        raise HTTPException(status_code=404, detail="Comment not found")

    # Get the case to check customer access
    case = await get_case_by_id(existing.case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {comment.case_id} - insufficient customer permissions")
    await ensure_may_write(current_user, case.customer_code, db)

    _ensure_can_modify_comment(current_user, existing.user_name)
    comment.user_name = current_user.username
    edited = await edit_case_comment(comment, db)
    await record_incident_event(
        AuditAction.CASE_COMMENT_EDIT,
        current_user,
        customer_code=case.customer_code,
        entity_type="case",
        entity_id=existing.case_id,
        new_value={"comment_id": comment.comment_id},
    )
    return CaseCommentResponse(comment=edited, success=True, message="Case comment edited successfully")


@incidents_db_operations_router.delete(
    "/case/comment/{comment_id}",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def delete_case_comment_endpoint(
    comment_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # First get the comment to find the case_id
    result = await db.execute(select(CaseComment).where(CaseComment.id == comment_id))
    comment = result.scalars().first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")

    # Get the case to check customer access
    case = await get_case_by_id(comment.case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(
            status_code=403,
            detail=f"Access denied to comment on case {comment.case_id} - insufficient customer permissions",
        )
    await ensure_may_write(current_user, case.customer_code, db)

    _ensure_can_modify_comment(current_user, comment.user_name)
    case_id, customer_code = comment.case_id, case.customer_code
    await delete_case_comment(comment_id, db)
    await record_incident_event(
        AuditAction.CASE_COMMENT_DELETE,
        current_user,
        customer_code=customer_code,
        entity_type="case",
        entity_id=case_id,
        new_value={"comment_id": comment_id},
    )
    return {"message": "Case comment deleted successfully", "success": True}


@incidents_db_operations_router.get(
    "/alert/available-users",
    response_model=AvailableUsersResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_available_users(db: AsyncSession = Depends(get_db)):
    all_users = await select_all_users()
    return AvailableUsersResponse(
        available_users=[user.username for user in all_users],
        success=True,
        message="Available users retrieved successfully",
    )


@incidents_db_operations_router.put(
    "/alert/assigned-to",
    response_model=AlertResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def update_assigned_to_endpoint(
    assigned_to: AssignedToAlert,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    all_users = await select_all_users()
    user_names = [user.username for user in all_users]
    if assigned_to.assigned_to not in user_names:
        raise HTTPException(status_code=400, detail="User does not exist")

    # Enforce per-object ownership, as the sibling `/alert/status` and `/alert/verdict`
    # routes do. Without it an analyst scoped to one customer could reassign another
    # customer's alerts, and the notification emitted below would carry that alert's
    # title, customer code and severity to whichever route is listening (#1099).
    await _ensure_alert_access(assigned_to.alert_id, current_user, db)

    # Read the current assignee BEFORE the mutation: the notification below only
    # fires on an actual change, so rewriting the same value stays silent.
    existing = await db.execute(select(Alert).where(Alert.id == assigned_to.alert_id))
    existing_alert = existing.scalars().first()
    previous_assignee = existing_alert.assigned_to if existing_alert else None
    alert_title = existing_alert.alert_name if existing_alert else None
    alert_customer = existing_alert.customer_code if existing_alert else None
    # Being handed a Critical alert is a different event from being handed an
    # Informational one; a route gating at High should see the first. Resolved
    # rather than read raw, so an alert whose source gave no severity uses the
    # deployment default instead of ranking below everything.
    alert_severity = severity_of(existing_alert) if existing_alert else None

    updated = await update_alert_assigned_to(assigned_to.alert_id, assigned_to.assigned_to, db)
    await SlaLifecycleRecorder().alert_action(
        assigned_to.alert_id,
        LifecycleAction.ASSIGNED,
        Actor.from_user(current_user),
        assignee=assigned_to.assigned_to,
    )

    if previous_assignee != assigned_to.assigned_to:
        emit(
            alert_assigned_event(
                alert_id=assigned_to.alert_id,
                title=alert_title,
                assignee=assigned_to.assigned_to,
                actor=current_user.username,
                customer_code=alert_customer,
                severity=alert_severity,
            ),
        )

    return AlertResponse(
        alert=updated,
        success=True,
        message="Alert assigned to user successfully",
    )


@incidents_db_operations_router.put(
    "/alerts/assigned-to",
    response_model=BulkAlertUpdateResponse,
    description="Assign every alert in a selection to the same user",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def bulk_update_assigned_to_endpoint(
    bulk_assigned_to: BulkAssignedToAlert,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Assign many alerts to one user at once (GitHub issue #1098).

    Scoped `admin|analyst`, matching the single-alert route and deliberately
    narrower than bulk status, which also admits `customer_user`.

    The assignee is validated once for the request rather than per alert -- an
    unknown username is a bad request, not a per-alert skip, and failing fast
    avoids assigning half a selection before noticing. Alert-level failures
    (missing, or a customer the caller is not entitled to) are still skipped and
    reported, so a selection spanning customers does the work it is allowed to do.

    One `ALERT_ASSIGNED` notification is emitted per alert that actually changed
    hands, exactly as the single-alert route does: each alert genuinely changed,
    and a route gating on severity should see each one. Alerts already assigned
    to that user stay silent. If the volume proves noisy in practice, an
    aggregated trigger is the follow-up -- that needs its own trigger, template
    variables and route config, so it is not smuggled in here.
    """
    all_users = await select_all_users()
    user_names = [user.username for user in all_users]
    if bulk_assigned_to.assigned_to not in user_names:
        raise HTTPException(status_code=400, detail="User does not exist")

    updated_alert_ids = []
    not_updated_alert_ids = []

    for alert_id in bulk_assigned_to.alert_ids:
        try:
            await _ensure_alert_access(alert_id, current_user, db)

            # Re-read as the ORM row rather than reusing what the access check
            # returned: that is an `AlertOut`, which carries no `severity`, so
            # `severity_of` would silently fall back to the deployment default
            # and every bulk assignment would notify at the wrong severity.
            #
            # Read BEFORE the mutation, as the single-alert route does: rewriting
            # the same assignee must stay silent.
            existing = await db.execute(select(Alert).where(Alert.id == alert_id))
            existing_alert = existing.scalars().first()
            previous_assignee = existing_alert.assigned_to
            alert_title = existing_alert.alert_name
            alert_customer = existing_alert.customer_code
            alert_severity = severity_of(existing_alert)

            await update_alert_assigned_to(alert_id, bulk_assigned_to.assigned_to, db)
            updated_alert_ids.append(alert_id)

            if previous_assignee != bulk_assigned_to.assigned_to:
                emit(
                    alert_assigned_event(
                        alert_id=alert_id,
                        title=alert_title,
                        assignee=bulk_assigned_to.assigned_to,
                        actor=current_user.username,
                        customer_code=alert_customer,
                        severity=alert_severity,
                    ),
                )
        except HTTPException as e:
            logger.info(f"Skipping alert {alert_id} in bulk assignment: {e.detail}")
            not_updated_alert_ids.append(alert_id)

    await SlaLifecycleRecorder().alerts_action(
        updated_alert_ids,
        LifecycleAction.ASSIGNED,
        Actor.from_user(current_user),
        assignee=bulk_assigned_to.assigned_to,
    )

    return BulkAlertUpdateResponse(
        message=f"Assigned {len(updated_alert_ids)} alert(s) to {bulk_assigned_to.assigned_to}",
        updated_alert_ids=updated_alert_ids,
        not_updated_alert_ids=not_updated_alert_ids,
        success=True,
    )


@incidents_db_operations_router.post(
    "/alert/context",
    response_model=AlertContextResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def create_alert_context_endpoint(alert_context: AlertContextCreate, db: AsyncSession = Depends(get_db)):
    return AlertContextResponse(
        alert_context=await create_alert_context(alert_context, db),
        success=True,
        message="Alert context created successfully",
    )


@incidents_db_operations_router.get(
    "/alert/context/{alert_context_id}",
    response_model=AlertContextResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_alert_context_by_id_endpoint(alert_context_id: int, db: AsyncSession = Depends(get_db)):
    return AlertContextResponse(
        alert_context=await get_alert_context_by_id(alert_context_id, db),
        success=True,
        message="Alert context retrieved successfully",
    )


@incidents_db_operations_router.post(
    "/alert/asset",
    response_model=AssetResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def create_asset_endpoint(
    asset: AssetCreate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # `alert_linked` is this schema's name for the alert id (#1102).
    await _ensure_alert_access(asset.alert_linked, current_user, db)
    return AssetResponse(asset=await create_asset(asset, db), success=True, message="Asset created successfully")


@incidents_db_operations_router.post(
    "/alert/ioc",
    response_model=AlertIoCResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def create_alert_ioc_endpoint(
    ioc: AlertIoCCreate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_alert_access(ioc.alert_id, current_user, db)
    return AlertIoCResponse(alert_ioc=await create_alert_ioc(ioc, db), success=True, message="Alert IoC created successfully")


@incidents_db_operations_router.get(
    "/alert/ioc/{ioc_value}",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_alerts_by_ioc_value_endpoint(
    ioc_value: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List alerts by IoC value with customer access filtering"""
    logger.info(f"Listing alerts by IoC {ioc_value} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get customer access filtering
    accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db)

    if "*" in accessible_customers:
        # Admin/analyst - no filtering needed
        alerts = await list_alerts_by_ioc(ioc_value, db, page, page_size)
        total = await alerts_total_by_ioc(db, ioc_value)
        open_alerts = await alerts_open_by_ioc(db, ioc_value)
        in_progress = await alerts_in_progress_by_ioc(db, ioc_value)
        closed = await alerts_closed_by_ioc(db, ioc_value)
    else:
        # Customer user - filter by accessible customers
        alerts = await list_alerts_multiple_filters(
            ioc_value=ioc_value,
            customer_codes=accessible_customers,
            db=db,
            page=page,
            page_size=page_size,
            order="desc",
        )
        total = await alert_total_by_customer_codes(db, accessible_customers)
        open_alerts = await alerts_open_by_customer_codes(db, accessible_customers)
        in_progress = await alerts_in_progress_by_customer_codes(db, accessible_customers)
        closed = await alerts_closed_by_customer_codes(db, accessible_customers)

    return AlertOutResponse(
        alerts=alerts,
        total=total,
        open=open_alerts,
        in_progress=in_progress,
        closed=closed,
        success=True,
        message="Alerts retrieved successfully",
    )


@incidents_db_operations_router.delete(
    "/alert/ioc",
    response_model=AlertIoCResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_alert_ioc_endpoint(
    ioc: AlertIoCDelete,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_alert_access(ioc.alert_id, current_user, db)
    return AlertIoCResponse(
        alert_ioc=await delete_alert_ioc(ioc=ioc, db=db),
        success=True,
        message="Alert IoC deleted successfully",
    )


@incidents_db_operations_router.post(
    "/alert/tag",
    response_model=AlertTagResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def create_alert_tag_endpoint(
    alert_tag: AlertTagCreate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_alert_access(alert_tag.alert_id, current_user, db)
    return AlertTagResponse(alert_tag=await create_alert_tag(alert_tag, db), success=True, message="Alert tag created successfully")


@incidents_db_operations_router.get(
    "/alert/tag/{tag}",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_alerts_by_tag_endpoint(
    tag: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    customer_codes: Optional[List[str]] = Query(None, description="Optional subset of customer codes to scope the results to"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List alerts by tag with customer access filtering"""
    logger.info(f"Listing alerts by tag {tag} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get customer access filtering (optionally narrowed to a requested subset)
    accessible_customers = await customer_access_handler.resolve_effective_customers(current_user, customer_codes, db)

    if "*" in accessible_customers:
        # Admin/analyst - no filtering needed
        alerts = await list_alerts_by_tag(tag, db, page, page_size)
        total = await alerts_total_by_tag(db, tag)
        open_alerts = await alerts_open_by_tag(db, tag)
        in_progress = await alerts_in_progress_by_tag(db, tag)
        closed = await alerts_closed_by_tag(db, tag)
    else:
        # Customer user - filter by accessible customers
        alerts = await list_alerts_multiple_filters(
            tags=[tag],
            customer_codes=accessible_customers,
            db=db,
            page=page,
            page_size=page_size,
            order="desc",
        )
        total = await alert_total_by_customer_codes(db, accessible_customers)
        open_alerts = await alerts_open_by_customer_codes(db, accessible_customers)
        in_progress = await alerts_in_progress_by_customer_codes(db, accessible_customers)
        closed = await alerts_closed_by_customer_codes(db, accessible_customers)

    return AlertOutResponse(
        alerts=alerts,
        total=total,
        open=open_alerts,
        in_progress=in_progress,
        closed=closed,
        success=True,
        message="Alert's tags retrieved successfully",
    )


@incidents_db_operations_router.delete(
    "/alert/tag",
    response_model=AlertTagResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_alert_tag_endpoint(
    alert_tag: AlertTagDelete,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Tags are not just labels: `user_tag_access` / `role_tag_access` gate which
    # alerts a user can see when tag ACLs are enabled, so removing the tag that
    # scopes an alert changes who can see it. That makes an unscoped tag delete an
    # access-control mutation rather than a cosmetic one (#1102).
    await _ensure_alert_access(alert_tag.alert_id, current_user, db)
    return AlertTagResponse(
        alert_tag=await delete_alert_tag(alert_tag.alert_id, alert_tag.tag_id, db),
        success=True,
        message="Alert tag deleted successfully",
    )


@incidents_db_operations_router.post(
    "/case/create",
    response_model=CaseResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def create_case_endpoint(
    case: CaseCreate,
    request: Request,
    template_id: Optional[int] = Query(
        None,
        description="Optional CaseTemplate id to apply on creation. Skips auto-selection (manual path has no alert source).",
    ),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Enforce ownership: a caller may only create a case under a customer they
    # are entitled to (GHSA-wjpw-xrg8-vmf9). Scoped callers cannot pass a blank
    # customer_code; admin/analyst keep wildcard access.
    await _ensure_customer_access(case.customer_code, current_user, db, write=True)

    created = await create_case(case, db, actor=current_user.username, template_id=template_id)

    await record_audit_event(
        action=AuditAction.CASE_CREATE,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        customer_code=case.customer_code,
        entity_type="case",
        entity_id=created.id,
        new_value={"case_name": created.case_name, "customer_code": case.customer_code},
        request=request,
    )

    # Phase 4 audit emit
    from app.incidents.schema.case_templates import CaseEventType
    from app.incidents.services.case_events import emit_case_event

    await emit_case_event(
        session=db,
        case_id=created.id,
        event_type=CaseEventType.CASE_CREATED,
        actor=current_user.username,
        payload={"source": "manual", "template_id": template_id},
        commit=True,
    )
    await SlaLifecycleRecorder().case_action(created.id, LifecycleAction.CREATED, Actor.from_user(current_user))

    return CaseResponse(case=created, success=True, message="Case created successfully")


@incidents_db_operations_router.post(
    "/case/alert-link",
    response_model=CaseAlertLinkResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def create_case_alert_link_endpoint(
    case_alert_link: CaseAlertLinkCreate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Enforce ownership on BOTH ends of the link (GHSA-wjpw-xrg8-vmf9): the
    # caller must be entitled to the case and to the alert being attached.
    await _ensure_case_access(case_alert_link.case_id, current_user, db, write=True)
    await _ensure_alert_access(case_alert_link.alert_id, current_user, db, write=True)

    link = await create_case_alert_link(case_alert_link, db, actor=current_user.username)

    from app.incidents.schema.case_templates import CaseEventType
    from app.incidents.services.case_events import emit_case_event
    from app.incidents.services.case_events import payload_alert_link

    await emit_case_event(
        session=db,
        case_id=case_alert_link.case_id,
        event_type=CaseEventType.ALERT_LINKED,
        actor=current_user.username,
        payload=payload_alert_link(alert_id=case_alert_link.alert_id),
        commit=True,
    )
    recorder = SlaLifecycleRecorder()
    await recorder.alert_action(case_alert_link.alert_id, LifecycleAction.LINKED_TO_CASE, Actor.from_user(current_user))
    await recorder.case_links_changed(case_alert_link.case_id)

    return CaseAlertLinkResponse(
        case_alert_link=link,
        success=True,
        message="Case alert link created successfully",
    )


@incidents_db_operations_router.post(
    "/case/alert-links",
    response_model=CaseAlertLinksResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def create_case_alert_links_endpoint(
    case_alert_links: CaseAlertLinksCreate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Both ends, as the single-alert `/case/alert-link` route does (#1102): the case
    # once for the request, then every alert being attached.
    #
    # Unlike bulk delete, a denied alert fails the request rather than being skipped.
    # There is no partial-success shape in this response to report a skip through, and
    # the caller builds the list from alerts it can already see -- so a denial here means
    # a bug or a probe, not an ordinary mixed selection.
    await _ensure_case_access(case_alert_links.case_id, current_user, db)
    for alert_id in case_alert_links.alert_ids:
        await _ensure_alert_access(alert_id, current_user, db)

    links = await create_case_alert_links_bulk(case_alert_links, db, actor=current_user.username)

    from app.incidents.schema.case_templates import CaseEventType
    from app.incidents.services.case_events import emit_case_event
    from app.incidents.services.case_events import payload_alert_links_bulk

    # One aggregated event for the bulk operation rather than N individual
    # ones — keeps the timeline readable when 50 alerts are bulk-attached.
    await emit_case_event(
        session=db,
        case_id=case_alert_links.case_id,
        event_type=CaseEventType.ALERT_LINKED,
        actor=current_user.username,
        payload=payload_alert_links_bulk(alert_ids=case_alert_links.alert_ids),
        commit=True,
    )
    recorder = SlaLifecycleRecorder()
    await recorder.alerts_action(case_alert_links.alert_ids, LifecycleAction.LINKED_TO_CASE, Actor.from_user(current_user))
    await recorder.case_links_changed(case_alert_links.case_id)

    return CaseAlertLinksResponse(
        case_alert_links=links,
        success=True,
        message="Case alert links created successfully",
    )


@incidents_db_operations_router.post(
    "/case/alert-unlink",
    response_model=CaseAlertUnLinkResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def case_alert_unlink_endpoint(
    case_alert_link: CaseAlertUnLink,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Enforce ownership: the caller must be entitled to the case being modified
    # (GHSA-wjpw-xrg8-vmf9).
    await _ensure_case_access(case_alert_link.case_id, current_user, db, write=True)

    response = await case_alert_unlink(case_alert_link, db)

    from app.incidents.schema.case_templates import CaseEventType
    from app.incidents.services.case_events import emit_case_event
    from app.incidents.services.case_events import payload_alert_link

    await emit_case_event(
        session=db,
        case_id=case_alert_link.case_id,
        event_type=CaseEventType.ALERT_UNLINKED,
        actor=current_user.username,
        payload=payload_alert_link(
            alert_id=case_alert_link.alert_id,
            tasks_orphaned=response.tasks_orphaned,
        ),
        commit=True,
    )
    await SlaLifecycleRecorder().case_links_changed(case_alert_link.case_id)

    return response


@incidents_db_operations_router.post(
    "/case/from-alert",
    response_model=CaseAlertLinkResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def create_case_from_alert_endpoint(
    alert_id: CaseCreateFromAlert,
    template_id: Optional[int] = Query(
        None,
        description=(
            "Optional CaseTemplate id to apply on creation. When omitted, the best matching "
            "template is auto-selected from the alert's (customer_code, source). The materialized "
            "tasks are stamped with the originating alert id so the Tasks UI can group them under "
            "that alert. Subsequent alerts linked to the case retrigger per-alert auto-apply against "
            "their own source — each linked alert gets its own task batch."
        ),
    ),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Enforce ownership: the new case inherits the alert's customer_code, so the
    # caller must be entitled to that alert (GHSA-wjpw-xrg8-vmf9).
    await _ensure_alert_access(alert_id.alert_id, current_user, db, write=True)

    case = await create_case_from_alert(
        alert_id.alert_id,
        db,
        actor=current_user.username,
        template_id=template_id,
    )
    if case is None:
        return CaseResponse(case=None, success=False, message="Case not created")
    # Like a case opened by hand: the customer's audit log shows who opened it (#1298).
    await record_incident_event(
        AuditAction.CASE_CREATE,
        current_user,
        customer_code=case.customer_code,
        entity_type="case",
        entity_id=case.id,
        new_value={"case_name": case.case_name, "customer_code": case.customer_code, "alert_id": alert_id.alert_id},
    )

    # ``create_case_from_alert`` above already auto-applied the template
    # against the originating alert and stamped its id on the tasks. Skip
    # the per-alert auto-apply on this link so we don't double-create tasks.
    link = await create_case_alert_link(
        CaseAlertLinkCreate(case_id=case.id, alert_id=alert_id.alert_id),
        db,
        actor=current_user.username,
        auto_apply_template=False,
    )

    # Phase 4 audit emits: case_created + alert_linked (the originating
    # alert is the first link). template_applied / task_added events are
    # already emitted by the apply_template_to_case service inside
    # create_case_from_alert, so we don't re-emit them here.
    from app.incidents.schema.case_templates import CaseEventType
    from app.incidents.services.case_events import emit_case_event
    from app.incidents.services.case_events import payload_alert_link

    await emit_case_event(
        session=db,
        case_id=case.id,
        event_type=CaseEventType.CASE_CREATED,
        actor=current_user.username,
        payload={"source": "from_alert", "alert_id": alert_id.alert_id, "template_id": template_id},
        commit=False,
    )
    await emit_case_event(
        session=db,
        case_id=case.id,
        event_type=CaseEventType.ALERT_LINKED,
        actor=current_user.username,
        payload=payload_alert_link(alert_id=alert_id.alert_id),
        commit=True,
    )
    # Order matters: the link first, so the case takes the alert's severity before the
    # creation is recorded as the SOC's response (#1187).
    recorder = SlaLifecycleRecorder()
    actor = Actor.from_user(current_user)
    await recorder.case_links_changed(case.id)
    await recorder.case_action(case.id, LifecycleAction.CREATED, actor)
    await recorder.alert_action(alert_id.alert_id, LifecycleAction.LINKED_TO_CASE, actor)

    return CaseAlertLinkResponse(
        case_alert_link=link,
        success=True,
        message="Case created from alert successfully",
    )


@incidents_db_operations_router.get(
    "/alerts/verdict-stats",
    response_model=VerdictStatsResponse,
    description="Aggregate false-positive / true-positive statistics for a period",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_verdict_stats_endpoint(
    customer_codes: Optional[List[str]] = Depends(customer_codes_query),
    date_from: Optional[datetime] = Query(None, description="Window start (naive UTC). Defaults to 30 days before date_to."),
    date_to: Optional[datetime] = Query(None, description="Window end (naive UTC). Defaults to now."),
    alert_name_limit: int = Query(15, ge=1, le=100),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """False-positive statistics for detection tuning and the monthly SOC review (#1085).

    Scoped admin/analyst to match the write path: these are SOC quality metrics, and a
    tenant reading its own false-positive rate is a customer-portal decision rather than
    something to fall out of this router by default.
    """
    # Naive UTC to match the incident_management_* columns, which default to datetime.utcnow.
    date_to = date_to or datetime.utcnow()
    date_from = date_from or (date_to - timedelta(days=30))
    if date_from > date_to:
        raise HTTPException(status_code=400, detail="date_from must not be after date_to")

    # Intersect the requested subset with what the user may see -- never widens scope.
    effective_customers = await customer_access_handler.resolve_effective_customers(current_user, customer_codes, db)

    # An empty resolution means "the requested customers resolve to nothing you may see".
    # It must short-circuit: the aggregations skip the tenant filter on a falsy list, so
    # passing [] down would drop the constraint entirely instead of matching no rows.
    if not effective_customers:
        return VerdictStatsResponse(
            total=0,
            reviewed=0,
            untriaged=0,
            true_positive=0,
            false_positive=0,
            success=True,
            message="No alerts found for the requested customers",
        )

    # ["*"] = wildcard access with no requested subset -> no tenant constraint at all.
    scoped_customers = None if "*" in effective_customers else effective_customers

    counts = await verdict_counts(db, scoped_customers, date_from, date_to)
    by_reason = await false_positives_by_reason(db, scoped_customers, date_from, date_to)
    by_alert_name = await top_false_positives_by_alert_name(db, scoped_customers, date_from, date_to, limit=alert_name_limit)
    by_customer = await false_positives_by_customer(db, scoped_customers, date_from, date_to)
    trend = await false_positive_trend(db, scoped_customers, date_from, date_to)

    return VerdictStatsResponse(
        **counts,
        by_reason=by_reason,
        by_alert_name=[
            FalsePositiveRuleStat(alert_name=name, false_positive=fp, reviewed=reviewed, false_positive_rate=rate)
            for name, fp, reviewed, rate in by_alert_name
        ],
        by_customer=[
            FalsePositiveCustomerStat(customer_code=code, false_positive=fp, reviewed=reviewed, false_positive_rate=rate)
            for code, fp, reviewed, rate in by_customer
        ],
        trend=[VerdictTrendPoint(**point) for point in trend],
        success=True,
        message="Verdict statistics retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/alerts/filter-options",
    response_model=AlertFilterOptionsResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def get_alert_filter_options_endpoint(
    include_assets: bool = Query(
        True,
        description="Include every asset name. Large tenants have thousands: use /alerts/filter-options/assets to search them.",
    ),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get distinct sources, assets, and tags available for alert filtering."""
    options = await get_alert_filter_options(current_user, db, include_assets=include_assets)
    return AlertFilterOptionsResponse(
        sources=options["sources"],
        assets=options["assets"],
        tags=options["tags"],
        success=True,
        message="Filter options retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/alerts/filter-options/assets",
    response_model=AlertAssetOptionsResponse,
    description="Asset names on the alerts the caller can see, matching a search, for a searchable filter",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def search_alert_asset_options_endpoint(
    search: Optional[str] = Query(None, description="Case-insensitive substring of the asset name"),
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    assets = await search_alert_asset_names(current_user, db, search, limit)
    return AlertAssetOptionsResponse(assets=assets, success=True, message=f"{len(assets)} assets found")


@incidents_db_operations_router.get(
    "/cases/filter-options",
    response_model=CaseFilterOptionsResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def get_case_filter_options_endpoint(
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get distinct case statuses and assigned_to values for filtering."""
    statuses, assigned_to = await get_case_filter_options(current_user, db)

    return CaseFilterOptionsResponse(
        statuses=statuses,
        assigned_to=assigned_to,
        success=True,
        message="Case filter options retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/alerts",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_alerts_endpoint(
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    customer_codes: Optional[List[str]] = Query(None, description="Optional subset of customer codes to scope the results to"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List alerts with automatic customer and tag filtering"""
    logger.info(f"Listing alerts for user: {current_user.username} with role_id: {current_user.role_id}")

    alerts = await list_alerts_for_user(current_user, db, page, page_size, order, customer_codes=customer_codes)

    # Totals with both customer and tag filtering, one grouped query
    counts = await alert_status_counts_for_user(current_user, db, customer_codes=customer_codes)

    return AlertOutResponse(
        alerts=alerts,
        total=counts.total,
        open=counts.open,
        in_progress=counts.in_progress,
        closed=counts.closed,
        pending_customer=counts.pending_customer,
        success=True,
        message="Alerts retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/alert/{alert_id}",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def get_alert_by_id_endpoint(
    alert_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get alert by ID with customer and tag access validation"""
    logger.info(f"Getting alert {alert_id} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get the alert with tag access check
    alert = await get_alert_by_id(alert_id, db, user=current_user)

    # Check if user has access to this alert's customer
    if not await customer_access_handler.check_customer_access(current_user, alert.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to alert {alert_id} - insufficient customer permissions")

    return AlertOutResponse(alerts=[alert], success=True, message="Alert retrieved successfully")


@incidents_db_operations_router.get(
    "/alert/{alert_id}/comment-authors",
    response_model=CommentAuthorsResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_alert_comment_authors_endpoint(
    alert_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """The role of each author of the alert's comments, for their role badges."""
    authors = await alert_comment_authors(alert_id, current_user, db)
    return CommentAuthorsResponse(authors=authors, success=True, message="Comment authors retrieved successfully")


@incidents_db_operations_router.get(
    "/alert/{alert_id}/asset-context",
    response_model=AlertAssetContextResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_alert_asset_context_endpoint(
    alert_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Each of the alert's assets with its agent's criticality and asset context (#1410), the agent
    found among the alert's own customer's agents only."""
    assets = await alert_asset_context(alert_id, current_user, db)
    return AlertAssetContextResponse(assets=assets, success=True, message="Asset context retrieved")


@incidents_db_operations_router.delete(
    "/alert/{alert_id}",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_alert_endpoint(
    alert_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete alert with customer and tag access validation"""
    logger.info(f"Deleting alert {alert_id} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get the alert first to check customer and tag access
    alert = await get_alert_by_id(alert_id, db, user=current_user)

    # Check if user has access to this alert's customer
    if not await customer_access_handler.check_customer_access(current_user, alert.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to alert {alert_id} - insufficient customer permissions")

    await is_alert_linked_to_case(alert_id, db)
    await delete_alert(alert_id, db)
    return {"message": "Alert deleted successfully", "success": True}


@incidents_db_operations_router.delete(
    "/alerts",
    response_model=DeleteAlertsResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_alerts_endpoint(
    request: DeleteAlertsRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Endpoint to delete alerts.

    This endpoint deletes alerts based on the provided list of alert IDs. If an alert is linked to a case, it will not be deleted and will be skipped.

    Access is checked per alert (#1099). The route is scoped `admin|analyst`, but an
    analyst is not necessarily deployment-wide -- `user_customer_access` narrows one to
    specific customers -- and this route previously took no `current_user` at all, so
    anyone holding the scope could delete any tenant's alerts by passing their ids.
    Deletion is unrecoverable and alert ids are sequential, which made that worth
    closing even without a report.

    A denied alert is skipped rather than 403ing the request, keeping the partial-success
    contract the UI already renders and matching how case-linked alerts are handled. It
    also avoids confirming which ids exist inside a tenant the caller cannot see.

    Args:
        request (DeleteAlertsRequest): Request object containing the list of alert IDs to be deleted.
        current_user (User): The authenticated caller, used for the per-alert access check.
        db (AsyncSession, optional): Database session dependency.

    Returns:
        DeleteAlertsResponse: Response object containing the status of the deletion process, including lists of successfully deleted alert IDs and those that were not deleted.

    Raises:
        HTTPException: If an error occurs during the deletion process that is not related to an alert being linked to a case, missing, or inaccessible.
    """
    deleted_alert_ids = []
    not_deleted_alert_ids = []
    for alert_id in request.alert_ids:
        try:
            await _ensure_alert_access(alert_id, current_user, db)
            await is_alert_linked_to_case(alert_id, db)
            await delete_alert(alert_id, db)
            deleted_alert_ids.append(alert_id)
        except HTTPException as e:
            # 400 linked to a case, 403 not the caller's customer, 404 already gone --
            # all three are "skip this one and carry on". Anything else is unexpected
            # and still fails the request loudly.
            if e.status_code in (400, 403, 404):
                logger.info(f"Alert {alert_id} skipped in bulk delete: {e.detail}")
                not_deleted_alert_ids.append(alert_id)
            else:
                raise e
    return DeleteAlertsResponse(
        message="Alerts processed successfully",
        deleted_alert_ids=deleted_alert_ids,
        not_deleted_alert_ids=not_deleted_alert_ids,
        success=True,
    )


@incidents_db_operations_router.delete(
    "/alerts/by-title/{title_filter}",
    response_model=DeleteAlertsResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_alerts_by_title_endpoint(
    title_filter: str,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Delete alerts matching a title filter.

    The title_filter will match any alert where the title contains the filter string.
    For example, filtering by "File" will match "File added to the system."

    Args:
        title_filter: The string to filter alert titles by (case-insensitive partial match)
        current_user: Current authenticated user
        db: Database session

    Returns:
        DeleteAlertsResponse with lists of deleted and not deleted alert IDs
    """
    logger.info(f"Deleting alerts with title filter '{title_filter}' for user: {current_user.username}")

    # Same customer + tag visibility as the list and the single-alert delete: a
    # tag-restricted analyst must not be able to bulk-delete alerts they cannot see.
    visibility = await alert_visibility_filters_for_user(current_user, db)
    matching_alerts = []
    if visibility is not None:
        query = select(Alert).where(Alert.alert_name.ilike(f"%{title_filter}%"), *visibility)
        result = await db.execute(query)
        matching_alerts = result.scalars().all()

    if not matching_alerts:
        return DeleteAlertsResponse(
            message=f"No alerts found matching title filter: {title_filter}",
            deleted_alert_ids=[],
            not_deleted_alert_ids=[],
            success=True,
        )

    deleted_alert_ids = []
    not_deleted_alert_ids = []

    for alert in matching_alerts:
        try:
            # Check if alert is linked to a case
            await is_alert_linked_to_case(alert.id, db)
            # Delete the alert
            await delete_alert(alert.id, db)
            deleted_alert_ids.append(alert.id)
        except HTTPException as e:
            if e.status_code == 400:
                logger.info(f"Alert {alert.id} is linked to a case and cannot be deleted. Skipping.")
                not_deleted_alert_ids.append(alert.id)
            else:
                raise e

    return DeleteAlertsResponse(
        message=f"Processed {len(matching_alerts)} alerts matching '{title_filter}'. Deleted: {len(deleted_alert_ids)}, Skipped: {len(not_deleted_alert_ids)}",
        deleted_alert_ids=deleted_alert_ids,
        not_deleted_alert_ids=not_deleted_alert_ids,
        success=True,
    )


@incidents_db_operations_router.get(
    "/alerts/status/{status}",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_alerts_by_status_endpoint(
    status: AlertStatus,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    customer_codes: Optional[List[str]] = Query(None, description="Optional subset of customer codes to scope the results to"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List alerts by status with customer access filtering"""
    if status not in AlertStatus:
        raise HTTPException(status_code=400, detail="Invalid status")

    logger.info(f"Listing alerts by status {status} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get customer access filtering (optionally narrowed to a requested subset)
    accessible_customers = await customer_access_handler.resolve_effective_customers(current_user, customer_codes, db)

    if "*" in accessible_customers:
        # Admin/analyst - no filtering needed
        alerts = await list_alert_by_status(status.value, db, page=page, page_size=page_size, order=order)
        total = await alert_total(db)
        open_alerts = await alerts_open(db)
        in_progress = await alerts_in_progress(db)
        closed = await alerts_closed(db)
    else:
        # Customer user - filter by accessible customers
        # We need to create filtered versions of these functions or use the existing filter functionality
        # For now, let's use the multiple filters function with customer codes
        alerts = await list_alerts_multiple_filters(
            status=status.value,
            customer_codes=accessible_customers,
            db=db,
            page=page,
            page_size=page_size,
            order=order,
        )
        total = await alert_total_by_customer_codes(db, accessible_customers)
        open_alerts = await alerts_open_by_customer_codes(db, accessible_customers)
        in_progress = await alerts_in_progress_by_customer_codes(db, accessible_customers)
        closed = await alerts_closed_by_customer_codes(db, accessible_customers)

    return AlertOutResponse(
        alerts=alerts,
        total=total,
        open=open_alerts,
        in_progress=in_progress,
        closed=closed,
        success=True,
        message="Alerts retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/alerts/assigned-to/{assigned_to}",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_alerts_by_assigned_to_endpoint(
    assigned_to: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List alerts by assigned user with customer access filtering"""
    logger.info(f"Listing alerts assigned to {assigned_to} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get customer access filtering
    accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db)

    if "*" in accessible_customers:
        # Admin/analyst - no filtering needed
        alerts = await list_alert_by_assigned_to(assigned_to, db, page=page, page_size=page_size, order=order)
        total = await alerts_total_by_assigned_to(db, assigned_to)
        open_alerts = await alerts_open_by_assigned_to(db, assigned_to)
        in_progress = await alerts_in_progress_by_assigned_to(db, assigned_to)
        closed = await alerts_closed_by_assigned_to(db, assigned_to)
    else:
        # Customer user - filter by accessible customers
        alerts = await list_alerts_multiple_filters(
            assigned_to=assigned_to,
            customer_codes=accessible_customers,
            db=db,
            page=page,
            page_size=page_size,
            order=order,
        )
        total = await alert_total_by_customer_codes(db, accessible_customers)
        open_alerts = await alerts_open_by_customer_codes(db, accessible_customers)
        in_progress = await alerts_in_progress_by_customer_codes(db, accessible_customers)
        closed = await alerts_closed_by_customer_codes(db, accessible_customers)

    return AlertOutResponse(
        alerts=alerts,
        total=total,
        open=open_alerts,
        in_progress=in_progress,
        closed=closed,
        success=True,
        message="Alerts retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/alerts/asset/{asset_name}",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_alerts_by_asset_name_endpoint(
    asset_name: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    customer_codes: Optional[List[str]] = Query(None, description="Optional subset of customer codes to scope the results to"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List alerts by asset name with customer access filtering"""
    logger.info(f"Listing alerts by asset {asset_name} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get customer access filtering (optionally narrowed to a requested subset)
    accessible_customers = await customer_access_handler.resolve_effective_customers(current_user, customer_codes, db)

    if "*" in accessible_customers:
        # Admin/analyst - no filtering needed
        alerts = await list_alerts_by_asset_name(asset_name, db, page=page, page_size=page_size, order=order)
        total = await alert_total_by_assest_name(db, asset_name)
        open_alerts = await alerts_open_by_assest_name(db, asset_name)
        in_progress = await alerts_in_progress_by_assest_name(db, asset_name)
        closed = await alerts_closed_by_asset_name(db, asset_name)
    else:
        # Customer user - filter by accessible customers
        alerts = await list_alerts_multiple_filters(
            asset_name=asset_name,
            customer_codes=accessible_customers,
            db=db,
            page=page,
            page_size=page_size,
            order=order,
        )
        total = await alert_total_by_customer_codes(db, accessible_customers)
        open_alerts = await alerts_open_by_customer_codes(db, accessible_customers)
        in_progress = await alerts_in_progress_by_customer_codes(db, accessible_customers)
        closed = await alerts_closed_by_customer_codes(db, accessible_customers)

    return AlertOutResponse(
        alerts=alerts,
        total=total,
        open=open_alerts,
        in_progress=in_progress,
        closed=closed,
        success=True,
        message="Alerts retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/alerts/title/{title}",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_alerts_by_title_endpoint(
    title: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List alerts by title with customer access filtering"""
    logger.info(f"Listing alerts by title {title} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get customer access filtering
    accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db)

    if "*" in accessible_customers:
        # Admin/analyst - no filtering needed
        alerts = await list_alerts_by_title(title, db, page=page, page_size=page_size, order=order)
        total = await alert_total_by_alert_title(db, title)
        open_alerts = await alerts_open_by_alert_title(db, title)
        in_progress = await alerts_in_progress_by_alert_title(db, title)
        closed = await alerts_closed_by_alert_title(db, title)
    else:
        # Customer user - filter by accessible customers
        alerts = await list_alerts_multiple_filters(
            alert_title=title,
            customer_codes=accessible_customers,
            db=db,
            page=page,
            page_size=page_size,
            order=order,
        )
        total = await alert_total_by_customer_codes(db, accessible_customers)
        open_alerts = await alerts_open_by_customer_codes(db, accessible_customers)
        in_progress = await alerts_in_progress_by_customer_codes(db, accessible_customers)
        closed = await alerts_closed_by_customer_codes(db, accessible_customers)

    return AlertOutResponse(
        alerts=alerts,
        total=total,
        open=open_alerts,
        in_progress=in_progress,
        closed=closed,
        success=True,
        message="Alerts retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/alerts/customer/{customer_code}",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_alerts_by_customer_code_endpoint(
    customer_code: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(customer_access_handler.require_customer_access()),
    db: AsyncSession = Depends(get_db),
):
    """List alerts for specific customer (with access validation)"""
    # Verify user has access to this specific customer
    if not await customer_access_handler.check_customer_access(current_user, customer_code, db):
        raise HTTPException(status_code=403, detail="Access denied to this customer")

    return AlertOutResponse(
        alerts=await list_alerts_by_customer_code(customer_code, db, page, page_size, order),
        total=await alerts_total_by_customer_code(db, customer_code),
        open=await alerts_open_by_customer_code(db, customer_code),
        in_progress=await alerts_in_progress_by_customer_code(db, customer_code),
        closed=await alerts_closed_by_customer_code(db, customer_code),
        success=True,
        message="Alerts retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/alerts/source/{source}",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_alerts_by_source_endpoint(
    source: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    customer_codes: Optional[List[str]] = Query(None, description="Optional subset of customer codes to scope the results to"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List alerts by source with customer access filtering"""
    logger.info(f"Listing alerts by source {source} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get customer access filtering (optionally narrowed to a requested subset)
    accessible_customers = await customer_access_handler.resolve_effective_customers(current_user, customer_codes, db)

    if "*" in accessible_customers:
        # Admin/analyst - no filtering needed
        alerts = await list_alerts_by_source(source, db, page=page, page_size=page_size, order=order)
        total = await alerts_total_by_source(db, source)
        open_alerts = await alerts_open_by_source(db, source)
        in_progress = await alerts_in_progress_by_source(db, source)
        closed = await alerts_closed_by_source(db, source)
    else:
        # Customer user - filter by accessible customers
        alerts = await list_alerts_multiple_filters(
            source=source,
            customer_codes=accessible_customers,
            db=db,
            page=page,
            page_size=page_size,
            order=order,
        )
        total = await alert_total_by_customer_codes(db, accessible_customers)
        open_alerts = await alerts_open_by_customer_codes(db, accessible_customers)
        in_progress = await alerts_in_progress_by_customer_codes(db, accessible_customers)
        closed = await alerts_closed_by_customer_codes(db, accessible_customers)

    return AlertOutResponse(
        alerts=alerts,
        total=total,
        open=open_alerts,
        in_progress=in_progress,
        closed=closed,
        success=True,
        message="Alerts retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/alerts/filter",
    response_model=AlertOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_alerts_multiple_filters_endpoint(
    assigned_to: Optional[str] = Query(None, description="Exact username, or UNASSIGNED for alerts nobody is assigned"),
    alert_title: Optional[str] = Query(None),
    customer_codes: Optional[List[str]] = Depends(customer_codes_query),
    source: Optional[str] = Query(None),
    asset_name: Optional[str] = Query(None),
    status: Optional[List[AlertStatus]] = Query(None, description="Any of these statuses (repeat the parameter)"),
    tags: Optional[List[str]] = Query(None),
    ioc_value: Optional[str] = Query(None),
    verdict: Optional[str] = Query(
        None,
        description="TRUE_POSITIVE, FALSE_POSITIVE, or UNTRIAGED for alerts with no verdict recorded yet",
    ),
    verdict_reason: Optional[str] = Query(None, description="False-positive reason; only meaningful alongside verdict=FALSE_POSITIVE"),
    severity: Optional[List[CaseSeverity]] = Query(
        None,
        description=(
            "Any of these severities (repeat the parameter). An alert whose source gave none counts as the "
            "deployment default, DEFAULT_ALERT_SEVERITY"
        ),
    ),
    escalated: Optional[bool] = Query(None, description="true: escalated alerts only; false: not escalated"),
    linked_to_case: Optional[bool] = Query(None, description="true: alerts linked to at least one case; false: to none"),
    date_from: Optional[datetime] = Query(None, description="Alerts created at or after this time (ISO 8601; without an offset, UTC)"),
    date_to: Optional[datetime] = Query(None, description="Alerts created at or before this time (ISO 8601; without an offset, UTC)"),
    alert_name: Optional[str] = Query(None, description="Exact alert name (alert_title searches instead)"),
    opened_from: Optional[datetime] = Query(
        None,
        description="Alerts that reached the SOC at or after this time: their SLA clock's opened_at, which ingest never moves",
    ),
    opened_before: Optional[datetime] = Query(None, description="Alerts that reached the SOC before this time (exclusive)"),
    priority: Optional[List[AlertPriority]] = Query(
        None,
        description=(
            "Any of these priorities (repeat the parameter): P1 (act first) to P5, from the alert's severity "
            "and the criticality of the agents its assets are"
        ),
    ),
    sort_by: AlertSortBy = Query(
        AlertSortBy.ID,
        description="id: by alert id (order says which way); priority: P1 first, newest first within each",
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Endpoint to list alerts with multiple filters and customer/tag access control.

    Every criterion combines with every other (AND); ``tags`` matches an alert carrying
    any of them. The page and ``total_filtered`` share one visibility definition
    (customers *and* tag RBAC), so the count never includes an alert the page hides.
    """
    logger.info(f"Listing alerts with filters for user: {current_user.username} with role_id: {current_user.role_id}")

    severity_levels = [level.value for level in severity] if severity else None
    statuses = [value.value for value in status] if status else None
    priorities = priority_numbers([value.value for value in priority] if priority else None)
    date_from, date_to = to_naive_utc(date_from), to_naive_utc(date_to)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must not be after date_to")
    opened_from, opened_before = to_naive_utc(opened_from), to_naive_utc(opened_before)
    if opened_from and opened_before and opened_from >= opened_before:
        raise HTTPException(status_code=422, detail="opened_from must be before opened_before")

    # Customers (the requested subset intersected with what the user may see — never
    # widened) and tag RBAC, built once for the page and its count.
    visibility = await alert_visibility_filters_for_user(current_user, db, customer_codes)

    # None means the user may see no alert at all: short-circuit rather than run a query.
    if visibility is None:
        return AlertOutResponse(
            alerts=[],
            total_filtered=0,
            **(await alert_status_counts_for_user(current_user, db))._asdict(),
            success=True,
            message="No alerts found for the requested customers",
        )

    alerts = await list_alerts_multiple_filters(
        assigned_to=assigned_to,
        alert_title=alert_title,
        source=source,
        asset_name=asset_name,
        status=statuses,
        tags=tags,
        ioc_value=ioc_value,
        verdict=verdict,
        verdict_reason=verdict_reason,
        severity=severity_levels,
        escalated=escalated,
        linked_to_case=linked_to_case,
        date_from=date_from,
        date_to=date_to,
        alert_name=alert_name,
        opened_from=opened_from,
        opened_before=opened_before,
        priority=priorities,
        sort_by=sort_by.value,
        db=db,
        page=page,
        page_size=page_size,
        order=order,
        visibility=visibility,
    )

    # Totals with both customer and tag filtering, one grouped query
    counts = await alert_status_counts_for_user(current_user, db)

    # Get filtered total
    total_filtered = await alerts_total_multiple_filters(
        assigned_to=assigned_to,
        alert_title=alert_title,
        source=source,
        asset_name=asset_name,
        status=statuses,
        tags=tags,
        ioc_value=ioc_value,
        verdict=verdict,
        verdict_reason=verdict_reason,
        severity=severity_levels,
        escalated=escalated,
        linked_to_case=linked_to_case,
        date_from=date_from,
        date_to=date_to,
        alert_name=alert_name,
        opened_from=opened_from,
        opened_before=opened_before,
        priority=priorities,
        visibility=visibility,
        db=db,
    )

    return AlertOutResponse(
        alerts=alerts,
        total_filtered=total_filtered,
        open=counts.open,
        in_progress=counts.in_progress,
        closed=counts.closed,
        pending_customer=counts.pending_customer,
        total=counts.total,
        success=True,
        message="Alerts retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/cases",
    response_model=CaseOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_cases_endpoint(
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    customer_codes: Optional[List[str]] = Query(None, description="Optional subset of customer codes to scope the results to"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List cases with automatic customer filtering and pagination"""
    logger.info(f"Listing cases for user: {current_user.username} with role_id: {current_user.role_id}")

    cases = await list_cases_for_user(current_user, db, page, page_size, order, customer_codes=customer_codes)

    counts = await case_status_counts_for_user(current_user, db, customer_codes=customer_codes)

    return CaseOutResponse(
        cases=cases,
        total=counts.total,
        open=counts.open,
        in_progress=counts.in_progress,
        closed=counts.closed,
        pending_customer=counts.pending_customer,
        success=True,
        message="Cases retrieved successfully",
    )


@incidents_db_operations_router.put(
    "/case/status",
    # Response can be either CaseOutResponse (normal close) or
    # CaseCloseWarningResponse (soft warning when mandatory tasks are
    # incomplete). FastAPI doesn't model Union responses cleanly under
    # Pydantic v1, so we drop response_model and document the contract
    # in the docstring + responses dict.
    response_model=None,
    responses={
        200: {
            "description": (
                "Either the updated case or a soft-warning payload when closing a case with "
                "incomplete mandatory tasks. See CaseCloseWarningResponse — re-submit with "
                "?force=true to confirm."
            ),
        },
    },
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def update_case_status_endpoint(
    case_status: UpdateCaseStatus,
    force: bool = Query(
        False,
        description=(
            "When closing a case, set force=true to bypass the soft warning that fires when "
            "mandatory tasks are not all marked DONE. Has no effect for non-CLOSED transitions."
        ),
    ),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update case status with customer access validation and auto-update linked alerts.

    Phase 3 (issue #792) adds a soft-warning gate: closing a case with
    incomplete mandatory tasks returns a CaseCloseWarningResponse and
    does NOT actually close the case. The caller re-submits with
    force=true to override.
    """
    logger.info(f"Updating case {case_status.case_id} status to {case_status.status} for user: {current_user.username}")
    ensure_customer_may_set_status(current_user, case_status.status)

    # Get the case first to check customer access
    case = await get_case_by_id(case_status.case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {case_status.case_id} - insufficient customer permissions")
    await ensure_may_write(current_user, case.customer_code, db)

    # Store the old status BEFORE updating - this is the actual current status from the database
    old_status = case.case_status

    # Convert new status enum to string value for comparison
    new_status_value = case_status.status.value if hasattr(case_status.status, "value") else str(case_status.status)

    logger.info(f"Case status transition: {old_status} -> {new_status_value}")

    # Phase 3 (issue #792) soft-warning gate: if the case is being closed
    # and any mandatory CaseTask is not DONE, return a warning payload
    # without performing the close. force=true overrides.
    if new_status_value == "CLOSED" and old_status != "CLOSED" and not force:
        from app.incidents.services.case_tasks import build_close_warning_response
        from app.incidents.services.case_tasks import get_incomplete_mandatory_tasks

        incomplete = await get_incomplete_mandatory_tasks(case_status.case_id, db)
        if incomplete:
            logger.info(
                f"Case {case_status.case_id} close blocked by soft warning: " f"{len(incomplete)} mandatory task(s) not DONE",
            )
            return build_close_warning_response(incomplete)

    try:
        # The linked alerts and their current status, BEFORE updating
        result = await db.execute(
            select(CaseAlertLink.alert_id, Alert.status)
            .join(Alert, Alert.id == CaseAlertLink.alert_id)
            .where(CaseAlertLink.case_id == case_status.case_id),
        )
        linked = result.all()

        logger.info(f"Found {len(linked)} alerts linked to case {case_status.case_id}")

        # What the transition does to the linked alerts (rules in services/status_cascade.py)
        cascade = cascade_for(old_status, new_status_value)
        new_alert_status = cascade.to_status if cascade else None
        alert_ids = [alert_id for alert_id, alert_status in linked if cascade and cascade.applies_to(alert_status)]
        if cascade:
            logger.info(f"Moving {len(alert_ids)} alerts linked to case {case_status.case_id} to {new_alert_status}")
        else:
            logger.info(f"No alert status change needed for transition from {old_status} to {new_status_value}")

        # Update alert statuses if needed (BEFORE updating the case)
        if new_alert_status:
            closed_count = 0
            failed_alerts = []

            for alert_id in alert_ids:
                try:
                    logger.debug(f"Updating alert {alert_id} to {new_alert_status}")
                    await update_alert_status(UpdateAlertStatus(alert_id=alert_id, status=new_alert_status), db)
                    closed_count += 1
                except Exception as e:
                    logger.error(f"Failed to update alert {alert_id}: {str(e)}")
                    failed_alerts.append(alert_id)

            logger.info(f"Successfully updated {closed_count}/{len(alert_ids)} alerts to {new_alert_status}")

            if failed_alerts:
                logger.warning(f"Failed to update alerts: {failed_alerts}")

        # NOW update the case status (after we've handled the alerts)
        await update_case_status(case_status, db)

        # Commit all changes
        await db.commit()

    except Exception as e:
        logger.error(f"Error updating case status: {str(e)}")
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update case status: {str(e)}")

    # SLA (#1187): the case's own transition, and each linked alert the cascade moved.
    recorder = SlaLifecycleRecorder()
    actor = Actor.from_user(current_user)
    await recorder.case_action(case_status.case_id, LifecycleAction.STATUS_CHANGED, actor, to_status=new_status_value)
    # The case only: the alerts the cascade moved are the case's, and one notice says it (#1282).
    if old_status != new_status_value:
        notify_status_change("case", [case_status.case_id], new_status_value, current_user.id)
    await record_status_changes("case", current_user, [(case_status.case_id, case.customer_code, old_status, new_status_value)])
    if new_alert_status:
        await recorder.alerts_action(
            [alert_id for alert_id in alert_ids if alert_id not in failed_alerts],
            LifecycleAction.STATUS_CHANGED,
            actor,
            to_status=new_alert_status,
        )

    # Phase 4 audit emit. Records the from/to status, plus a forced flag
    # when the soft-warning was bypassed so it shows up in the timeline.
    from app.incidents.schema.case_templates import CaseEventType as _ET
    from app.incidents.services.case_events import emit_case_event as _emit
    from app.incidents.services.case_events import payload_status_change as _psc

    await _emit(
        session=db,
        case_id=case_status.case_id,
        event_type=_ET.CASE_STATUS_CHANGED,
        actor=current_user.username,
        payload=_psc(
            from_status=old_status,
            to_status=new_status_value,
            forced=(force and new_status_value == "CLOSED"),
        ),
        commit=True,
    )

    # Re-fetch the case with full data structure
    updated_case = await get_case_by_id(case_status.case_id, db)

    message = "Case status updated successfully"
    if alert_ids and new_alert_status:
        message += f" and {len(alert_ids)} linked alerts updated to {new_alert_status}"

    return CaseOutResponse(cases=[updated_case], success=True, message=message)


@incidents_db_operations_router.put(
    "/case/escalated",
    response_model=CaseOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def update_case_escalated_endpoint(
    escalate_case: EscalateCase,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update case escalated status with customer access validation"""
    logger.info(
        f"Updating case {escalate_case.case_id} escalated status for user: {current_user.username} with role_id: {current_user.role_id}",
    )

    # Get the case first to check customer access
    case = await get_case_by_id(escalate_case.case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {escalate_case.case_id} - insufficient customer permissions")

    # Update the case escalated status
    await update_case_escalated(escalate_case.case_id, escalate_case.escalated, db)

    # Phase 4 audit emit
    from app.incidents.schema.case_templates import CaseEventType
    from app.incidents.services.case_events import emit_case_event
    from app.incidents.services.case_events import payload_escalation

    await emit_case_event(
        session=db,
        case_id=escalate_case.case_id,
        event_type=CaseEventType.CASE_ESCALATED,
        actor=current_user.username,
        payload=payload_escalation(escalated=escalate_case.escalated),
        commit=True,
    )
    await SlaLifecycleRecorder().case_action(escalate_case.case_id, LifecycleAction.ESCALATED, Actor.from_user(current_user))

    # Re-fetch the case with full data structure
    updated_case = await get_case_by_id(escalate_case.case_id, db)
    return CaseOutResponse(cases=[updated_case], success=True, message="Case escalated status updated successfully")


@incidents_db_operations_router.put(
    "/case/severity",
    response_model=CaseOutResponse,
    description="Set a case's severity, or clear it so the case follows its most severe linked alert",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def update_case_severity_endpoint(
    body: UpdateCaseSeverity,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Severity drives a case's SLA targets (#1187), so it is the SOC's call: admin and
    analyst only, like escalation. Changing it re-targets the clocks still running."""
    await _ensure_case_access(body.case_id, current_user, db)

    severity = body.severity.value if body.severity else None
    _, previous = await update_case_severity(body.case_id, severity, db)

    from app.incidents.schema.case_templates import CaseEventType
    from app.incidents.services.case_events import emit_case_event

    await emit_case_event(
        session=db,
        case_id=body.case_id,
        event_type=CaseEventType.CASE_SEVERITY_CHANGED,
        actor=current_user.username,
        payload={"from": previous, "to": severity},
        commit=True,
    )
    await SlaLifecycleRecorder().case_severity_changed(body.case_id, Actor.from_user(current_user))

    return CaseOutResponse(cases=[await get_case_by_id(body.case_id, db)], success=True, message="Case severity updated successfully")


@incidents_db_operations_router.put(
    "/case/assigned-to",
    response_model=CaseOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def update_case_assigned_to_endpoint(
    assigned_to: AssignedToCase,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update case assigned_to with customer access validation"""
    logger.info(f"Updating case {assigned_to.case_id} assigned_to for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get the case first to check customer access
    case = await get_case_by_id(assigned_to.case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {assigned_to.case_id} - insufficient customer permissions")
    await ensure_may_write(current_user, case.customer_code, db)

    all_users = await select_all_users()
    user_names = [user.username for user in all_users]
    if assigned_to.assigned_to not in user_names:
        raise HTTPException(status_code=400, detail="User does not exist")

    # Capture previous assignee BEFORE the mutation so the audit payload is accurate.
    previous_assignee = case.assigned_to

    # Update the case assigned_to
    await update_case_assigned_to(assigned_to.case_id, assigned_to.assigned_to, db)

    # Phase 4 audit emit
    from app.incidents.schema.case_templates import CaseEventType
    from app.incidents.services.case_events import emit_case_event
    from app.incidents.services.case_events import payload_assignment

    await emit_case_event(
        session=db,
        case_id=assigned_to.case_id,
        event_type=CaseEventType.CASE_ASSIGNED,
        actor=current_user.username,
        payload=payload_assignment(from_assignee=previous_assignee, to_assignee=assigned_to.assigned_to),
        commit=True,
    )
    await SlaLifecycleRecorder().case_action(
        assigned_to.case_id,
        LifecycleAction.ASSIGNED,
        Actor.from_user(current_user),
        assignee=assigned_to.assigned_to,
    )

    # Notification routes (#1006). Only when the assignee actually changed — a
    # PATCH rewriting the same value must not re-notify. Resolves against
    # internal-scope routes, so this never reaches the customer's channel.
    if previous_assignee != assigned_to.assigned_to:
        emit(
            case_assigned_event(
                case_id=assigned_to.case_id,
                title=getattr(case, "case_name", None),
                assignee=assigned_to.assigned_to,
                actor=current_user.username,
                customer_code=case.customer_code,
            ),
        )

    # Re-fetch the case with full data structure
    updated_case = await get_case_by_id(assigned_to.case_id, db)
    return CaseOutResponse(
        cases=[updated_case],
        success=True,
        message="Case assigned to user successfully",
    )


@incidents_db_operations_router.put(
    "/case/customer-code",
    response_model=CaseOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def update_case_customer_code_endpoint(
    case_id: int,
    customer_code: str,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update case customer_code with customer access validation"""
    logger.info(f"Updating case {case_id} customer_code for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get the case first to check current customer access
    case = await get_case_by_id(case_id, db)

    # Check if user has access to the current case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {case_id} - insufficient customer permissions")

    # Also check if user has access to the new customer code (for non-admin users)
    accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db)
    if "*" not in accessible_customers and customer_code not in accessible_customers:
        raise HTTPException(status_code=403, detail=f"Access denied - cannot assign case to customer {customer_code}")

    # Update the case customer code
    await update_case_customer_code(case_id, customer_code, db)

    # Re-fetch the case with full data structure
    updated_case = await get_case_by_id(case_id, db)
    return CaseOutResponse(
        cases=[updated_case],
        success=True,
        message="Case customer code updated successfully",
    )


@incidents_db_operations_router.delete(
    "/case/{case_id}",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_case_endpoint(
    case_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete case with customer access validation"""
    logger.info(f"Deleting case {case_id} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get the case first to check customer access
    case = await get_case_by_id(case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {case_id} - insufficient customer permissions")

    await delete_case(case_id, db)
    return {"message": "Case deleted successfully", "success": True}


@incidents_db_operations_router.get(
    "/case/status/{status}",
    response_model=CaseOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_cases_by_status_endpoint(
    status: AlertStatus,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    customer_codes: Optional[List[str]] = Query(None, description="Optional subset of customer codes to scope the results to"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List cases by status with customer access filtering and pagination"""
    if status not in AlertStatus:
        raise HTTPException(status_code=400, detail="Invalid status")

    logger.info(f"Listing cases by status {status} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get customer access filtering
    accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db)

    if "*" in accessible_customers:
        # Admin/analyst - no filtering needed
        cases = await list_cases_by_status(status.value, db, page=page, page_size=page_size, order=order)
    else:
        # Customer user - get paginated cases and filter by status
        all_user_cases = await list_cases_for_user(current_user, db, page, page_size, order, customer_codes=customer_codes)
        cases = [case for case in all_user_cases if case.case_status == status.value]

    counts = await case_status_counts_for_user(current_user, db, customer_codes=customer_codes)

    return CaseOutResponse(
        cases=cases,
        total=counts.total,
        open=counts.open,
        in_progress=counts.in_progress,
        closed=counts.closed,
        pending_customer=counts.pending_customer,
        success=True,
        message="Cases retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/case/name/{name}",
    response_model=CaseOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_cases_by_name_endpoint(
    name: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List cases whose name matches ``name`` (substring), with customer access filtering.

    Backs the global search palette's case lookup; cases have no other text-search route.
    """
    logger.info(f"Listing cases by name '{name}' for user: {current_user.username} with role_id: {current_user.role_id}")

    cases = await list_cases_by_name(name, db, page=page, page_size=page_size, order=order)

    # Cases carry a string customer_code with no FK — scope customer users in Python.
    accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db)
    if "*" not in accessible_customers:
        cases = [case for case in cases if case.customer_code in accessible_customers]

    open_cases = sum(1 for case in cases if case.case_status == "OPEN")
    in_progress = sum(1 for case in cases if case.case_status == "IN_PROGRESS")
    closed = sum(1 for case in cases if case.case_status == "CLOSED")
    pending_customer = sum(1 for case in cases if case.case_status == "PENDING_CUSTOMER")

    return CaseOutResponse(
        cases=cases,
        total=len(cases),
        open=open_cases,
        in_progress=in_progress,
        closed=closed,
        pending_customer=pending_customer,
        success=True,
        message="Cases retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/case/assigned-to/{assigned_to}",
    response_model=CaseOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_cases_by_assigned_to_endpoint(
    assigned_to: str,
    customer_codes: Optional[List[str]] = Query(None, description="Optional subset of customer codes to scope the results to"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List cases by assigned user with customer access filtering"""
    logger.info(f"Listing cases assigned to {assigned_to} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get customer access filtering
    accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db)

    if "*" in accessible_customers:
        # Admin/analyst - no filtering needed
        cases = await list_cases_by_assigned_to(assigned_to, db)
    else:
        # Customer user - filter by accessible customers
        all_user_cases = await list_cases_for_user(current_user, db, customer_codes=customer_codes)
        cases = [case for case in all_user_cases if case.assigned_to == assigned_to]

    return CaseOutResponse(cases=cases, success=True, message="Cases retrieved successfully")


@incidents_db_operations_router.get(
    "/case/asset/{asset_name}",
    response_model=CaseOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_cases_by_asset_name_endpoint(
    asset_name: str,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List cases by asset name with customer access filtering"""
    logger.info(f"Listing cases by asset {asset_name} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get customer access filtering
    accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db)

    if "*" in accessible_customers:
        # Admin/analyst - no filtering needed
        cases = await list_cases_by_asset_name(asset_name, db)
    else:
        # Customer user - filter by accessible customers and asset name
        all_user_cases = await list_cases_for_user(current_user, db)
        cases = []
        for case in all_user_cases:
            # Check if any alert in the case has the specified asset name
            for alert in case.alerts:
                if alert.assets and any(asset.asset_name == asset_name for asset in alert.assets):
                    cases.append(case)
                    break

    return CaseOutResponse(cases=cases, success=True, message="Cases retrieved successfully")


@incidents_db_operations_router.get(
    "/case/customer/{customer_code}",
    response_model=CaseOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def list_cases_by_customer_code_endpoint(
    customer_code: str,
    current_user: User = Depends(customer_access_handler.require_customer_access()),
    db: AsyncSession = Depends(get_db),
):
    """List cases for specific customer (with access validation)"""
    logger.info(f"Listing cases for customer {customer_code} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Verify user has access to this specific customer
    if not await customer_access_handler.check_customer_access(current_user, customer_code, db):
        raise HTTPException(status_code=403, detail="Access denied to this customer")

    return CaseOutResponse(cases=await list_cases_by_customer_code(customer_code, db), success=True, message="Cases retrieved successfully")


@incidents_db_operations_router.get(
    "/case/data-store",
    response_model=ListCaseDataStoreResponse,
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def list_all_case_data_store_files_endpoint(db: AsyncSession = Depends(get_db)):
    logger.info("Listing all files in the data store")
    return ListCaseDataStoreResponse(case_data_store=await list_all_files(db), success=True, message="Files retrieved successfully")


@incidents_db_operations_router.get(
    "/case/data-store/{case_id}",
    response_model=ListCaseDataStoreResponse,
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def list_case_data_store_files_endpoint(
    case_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List case data store files with customer access validation"""
    logger.info(f"Listing files for case {case_id} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get the case first to check customer access
    case = await get_case_by_id(case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {case_id} - insufficient customer permissions")

    return ListCaseDataStoreResponse(
        case_data_store=await list_files_by_case_id(case_id, db),
        success=True,
        message="Files retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/case/data-store/download/{case_id}/{file_name}",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def download_case_data_store_file_endpoint(
    case_id: int,
    file_name: str,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Download case data store file with customer access validation"""
    logger.info(f"Downloading file {file_name} from case {case_id} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get the case first to check customer access
    case = await get_case_by_id(case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {case_id} - insufficient customer permissions")

    file_bytes, file_content_type = await download_file_from_case(case_id, file_name, db)
    logger.info(f"Streaming file {file_name} from case {case_id}")
    output = io.BytesIO(file_bytes)
    output.seek(0)

    return StreamingResponse(output, media_type=file_content_type, headers={"Content-Disposition": f"attachment; filename={file_name}"})


@incidents_db_operations_router.post(
    "/case/data-store/upload",
    response_model=CaseDataStoreResponse,
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def upload_case_data_store_endpoint(
    case_id: int,
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Upload file to case data store with customer access validation"""
    logger.info(f"Uploading file {file.filename} to case {case_id} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get the case first to check customer access
    case = await get_case_by_id(case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {case_id} - insufficient customer permissions")
    await ensure_may_write(current_user, case.customer_code, db)

    if await file_exists(case_id, file.filename, db):
        raise HTTPException(status_code=400, detail="File name already exists for this case")

    result = await upload_file_to_case(case_id, file, db)

    await record_audit_event(
        action=AuditAction.DATASTORE_FILE_CREATE,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        customer_code=case.customer_code,
        entity_type="case_file",
        entity_id=file.filename,
        new_value={"case_id": case_id, "file_name": file.filename},
        request=request,
    )

    return CaseDataStoreResponse(
        case_data_store=result,
        success=True,
        message="File uploaded successfully",
    )


@incidents_db_operations_router.delete(
    "/case/data-store/{case_id}/{file_name}",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def delete_case_data_store_file_endpoint(
    case_id: int,
    file_name: str,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete case data store file with customer access validation"""
    logger.info(f"Deleting file {file_name} from case {case_id} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get the case first to check customer access
    case = await get_case_by_id(case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {case_id} - insufficient customer permissions")

    await delete_file_from_case(case_id, file_name, db)

    await record_audit_event(
        action=AuditAction.DATASTORE_FILE_DELETE,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        customer_code=case.customer_code,
        entity_type="case_file",
        entity_id=file_name,
        old_value={"case_id": case_id, "file_name": file_name},
        request=request,
    )
    return {"message": "File deleted successfully", "success": True}


@incidents_db_operations_router.get(
    "/case/{case_id}",
    response_model=CaseOutResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def get_case_by_id_endpoint(
    case_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get case by ID with customer access validation"""
    logger.info(f"Getting case {case_id} for user: {current_user.username} with role_id: {current_user.role_id}")

    # Get the case first
    case = await get_case_by_id(case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {case_id} - insufficient customer permissions")

    return CaseOutResponse(cases=[case], success=True, message="Case retrieved successfully")


@incidents_db_operations_router.get(
    "/case/{case_id}/comment-authors",
    response_model=CommentAuthorsResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_case_comment_authors_endpoint(
    case_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """The role of each author of the case's comments, for their role badges."""
    authors = await case_comment_authors(case_id, current_user, db)
    return CommentAuthorsResponse(authors=authors, success=True, message="Comment authors retrieved successfully")


@incidents_db_operations_router.post(
    "/case/notification",
    response_model=CaseNotificationResponse,
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def create_case_notification_endpoint(
    request: CaseNotificationCreate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Create case notification with customer access validation.

    This function collects the case details and then invokes the create_case_notification function to create a new case notification within the Shuffle Workflow.

    Args:
        request (CaseNotificationCreate): The request object containing the case details.
        current_user (User): Current authenticated user.
        db (AsyncSession, optional): The database session dependency.

    Returns:
        CaseNotificationResponse: The response object containing the created case notification.
    """
    logger.info(
        f"Creating case notification for case {request.case_id} for user: {current_user.username} with role_id: {current_user.role_id}",
    )

    case_details = await get_case_by_id(request.case_id, db)

    # Check if user has access to this case's customer
    if not await customer_access_handler.check_customer_access(current_user, case_details.customer_code, db):
        raise HTTPException(status_code=403, detail=f"Access denied to case {request.case_id} - insufficient customer permissions")

    case_alert_payloads = []
    for alert in case_details.alerts:
        # Fetch the stored alert context once and reuse it for both the payload
        # body and the derived rule_level/severity (issue #980).
        alert_context = (await get_alert_context_by_id(alert.assets[0].alert_context_id, db)).context if alert.assets else None
        # Non-Wazuh sources (e.g. firewall events) carry no rule level, so this
        # stays None rather than failing.
        rule_level = extract_rule_level(alert_context)
        case_alert_payloads.append(
            CreatedAlertPayload(
                alert_context_payload=alert_context,  # Populate with actual alert context data
                asset_payload=alert.assets[0].asset_name if alert.assets else "",  # Populate with actual asset data
                # The CoPilot alert-creation time is set from the configured Timefield during
                # ingest (see update_alert_creation_time), so it's the case-side equivalent of
                # the automatic alert payload's timefield_payload. Issue #979 Bug 1.
                timefield_payload=alert.alert_creation_time or "",
                alert_title_payload=alert.alert_name,  # Populate with actual alert title data
                ioc_payload={ioc.value: ioc.type for ioc in alert.iocs} if alert.iocs else {},  # Populate with actual IoC data if available
                source=alert.source,
                # Carry the CoPilot alert ID and the raw-event index pointer so downstream
                # notifications can deeplink back to the alert and pivot to the source event
                # in Graylog/OpenSearch. Issue #979 Bugs 2 & 3.
                alert_id=alert.id,
                index_name=alert.assets[0].index_name if alert.assets else None,
                index_id=alert.assets[0].index_id if alert.assets else None,
                # Default rule level + normalized severity (issue #980).
                rule_level=rule_level,
                severity=severity_from_rule_level(rule_level),
            ),
        )

    case_notification_payload = CreatedCaseNotificationPayload(
        case_name=case_details.case_name,
        case_description=case_details.case_description,
        case_creation_time=case_details.case_creation_time,
        alerts=case_alert_payloads,
    )

    logger.info(f"Creating case notification for case {case_notification_payload}")
    await handle_customer_notifications_case(customer_code=case_details.customer_code, case_payload=case_notification_payload, session=db)
    await increment_case_notification_count(request.case_id, db)
    return CaseNotificationResponse(success=True, message="Case notification created successfully")


@incidents_db_operations_router.get(
    "/case-report-template",
    response_model=CaseReportTemplateDataStoreListResponse,
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def list_case_report_template_data_store_files_endpoint(db: AsyncSession = Depends(get_db)):
    logger.info("Listing all files in the data store")
    return CaseReportTemplateDataStoreListResponse(
        case_report_template_data_store=await list_case_report_template_data_store_files(),
        success=True,
        message="Files retrieved successfully",
    )


@incidents_db_operations_router.get(
    "/case-report-template/do-default-template-exists",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def check_default_case_report_template_exists_endpoint(db: AsyncSession = Depends(get_db)):
    """
    Endpoint to check if any of the default case report template files exist in the data store.

    If any of them do, return True, else return False.

    Returns:
    - success (bool): Indicates if the operation was successful.
    - message (str): Success message.
    - default_template_exists (bool): Indicates if any of the default case report template files exist in the data store.
    """
    for template in DefaultReportTemplateFileNames:
        if await report_template_exists(template.value, db):
            return {"success": True, "message": "Default case report template exists", "default_template_exists": True}

    return {"success": True, "message": "No default case report templates exist", "default_template_exists": False}


@incidents_db_operations_router.post(
    "/case-report-template/default-template",
    response_model=CaseReportTemplateDataStoreListResponse,
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def create_default_case_report_template_endpoint(db: AsyncSession = Depends(get_db)):
    """
    Create a default case report template in the data store.

    Returns:
        CaseReportTemplateDataStoreListResponse: The response containing the created case report template data store.

    Raises:
        None
    """
    logger.info("Creating default file in the data store")
    return CaseReportTemplateDataStoreListResponse(
        case_report_template_data_store=await upload_report_template_to_data_store(db),
        success=True,
        message="Default file created successfully",
    )


@incidents_db_operations_router.get(
    "/case-report-template/download/{file_name}",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def download_case_report_template_endpoint(file_name: str, db: AsyncSession = Depends(get_db)) -> StreamingResponse:
    file_bytes, file_content_type = await download_report_template(file_name, db)
    logger.info(f"Streaming file {file_name}")
    output = io.BytesIO(file_bytes)
    output.seek(0)

    return StreamingResponse(output, media_type=file_content_type, headers={"Content-Disposition": f"attachment; filename={file_name}"})


@incidents_db_operations_router.post(
    "/case-report-template/upload",
    response_model=CaseReportTemplateDataStoreResponse,
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def upload_case_report_template_endpoint(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    # Validate by extension AND by actual file content, not just the
    # filename-guessed MIME type. The rendered template body is executed by a
    # Jinja2 engine when a privileged user later generates a report, so we must
    # ensure the uploaded bytes really are the file type they claim to be
    # (GHSA-7q83-228r-wfh5).
    file_name = file.filename or ""
    extension = os.path.splitext(file_name)[1].lower()
    if extension not in (".docx", ".html"):
        raise HTTPException(status_code=400, detail="Invalid file type. Only .docx and .html files are allowed.")

    header = await file.read(8)
    await file.seek(0)

    if extension == ".docx":
        # .docx is an OOXML package -> a ZIP archive (PK\x03\x04 / empty/spanned variants).
        if not header.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
            raise HTTPException(status_code=400, detail="File content does not match a valid .docx document.")
    else:  # .html
        # Reject binary/archive content masquerading as HTML.
        if header.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
            raise HTTPException(status_code=400, detail="File content does not match a valid .html document.")
        try:
            (await file.read()).decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="File content does not match a valid .html document.")
        finally:
            await file.seek(0)

    if await report_template_exists(file.filename, db):
        raise HTTPException(status_code=400, detail="File name already exists for this template")

    return CaseReportTemplateDataStoreResponse(
        case_report_template_data_store=await upload_report_template(file, db),
        success=True,
        message="File uploaded successfully",
    )


@incidents_db_operations_router.delete(
    "/case-report-template/{file_name}",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(refuse_talon_service_account_files_dependency),
    ],
)
async def delete_case_report_template_endpoint(file_name: str, db: AsyncSession = Depends(get_db)):
    await delete_report_template(file_name, db)
    return {"message": "File deleted successfully", "success": True}


# ============================================================================
# Case Tasks (Phase 3, issue #792)
#
# Customer portal users have read-only visibility on tasks (GET allowed),
# but creation, status updates, and deletion are restricted to admin/analyst.
# Customer access is enforced per-case using customer_access_handler.
# ============================================================================

# Authorization handles imported lazily here to avoid a circular import: the
# case_tasks service imports from this services/db_operations module too.
_admin_analyst_dep = Security(AuthHandler().require_any_scope("admin", "analyst"))
_all_scopes_dep = Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))


async def _ensure_case_access(case_id: int, current_user: User, db: AsyncSession, *, write: bool = False):
    """Shared helper: 404 if case missing, 403 if user lacks customer access. Returns the case.

    ``write``: the caller is about to change the case, so a portal user who may only read its
    customer's data is refused too (#1312).
    """
    case = await get_case_by_id(case_id, db)
    if not await customer_access_handler.check_customer_access(current_user, case.customer_code, db):
        raise HTTPException(
            status_code=403,
            detail=f"Access denied to case {case_id} - insufficient customer permissions",
        )
    if write:
        await ensure_may_write(current_user, case.customer_code, db)
    return case


async def _ensure_alert_access(alert_id: int, current_user: User, db: AsyncSession, *, write: bool = False):
    """Shared helper: 404 if alert missing, 403 if user lacks customer access. Returns the alert.

    ``write``: the caller is about to change the alert, so a portal user who may only read its
    customer's data is refused too (#1312).
    """
    alert = await get_alert_by_id(alert_id, db, user=current_user)
    if not await customer_access_handler.check_customer_access(current_user, alert.customer_code, db):
        raise HTTPException(
            status_code=403,
            detail=f"Access denied to alert {alert_id} - insufficient customer permissions",
        )
    if write:
        await ensure_may_write(current_user, alert.customer_code, db)
    return alert


async def _ensure_settings_customer(body_customer_code: str, checked: Customers, current_user: User, db: AsyncSession) -> None:
    """For the per-customer settings PUTs (``/ai_trigger``, ``/notification``): the customer the body changes.

    These routes take the customer twice. ``check_customer_exists`` reads the
    ``?customer_code=`` query parameter, but the row written is the body's
    ``customer_code``, which nothing checked. So: 403 unless the caller may act for the
    body's customer, and 400 unless it is the customer whose existence was checked.
    """
    await _ensure_customer_access(body_customer_code, current_user, db)
    if body_customer_code != checked.customer_code:
        raise HTTPException(status_code=400, detail="customer_code in the body does not match the customer_code query parameter")


async def _ensure_customer_access(customer_code: str, current_user: User, db: AsyncSession, *, write: bool = False) -> None:
    """Shared helper: 403 if the user lacks access to ``customer_code``.

    ``customer_code`` is taken from request input; this asserts the caller is
    actually entitled to that tenant. A None/blank code resolves to "no access"
    for any scoped caller — a customer_user, or an analyst who has been assigned
    specific customers. Admins, and analysts with no assignments, keep wildcard
    access; see ``CustomerAccessHandler.get_user_accessible_customers``.
    """
    if not await customer_access_handler.check_customer_access(current_user, customer_code, db):
        raise HTTPException(
            status_code=403,
            detail=f"Access denied to customer {customer_code} - insufficient customer permissions",
        )
    if write:
        # Something is about to be written under this customer (#1312).
        await ensure_may_write(current_user, customer_code, db)


@incidents_db_operations_router.get(
    "/case/{case_id}/tasks",
    description="List CaseTask rows for a case. Visible to admin, analyst, and customer_user (read-only).",
    dependencies=[_all_scopes_dep],
)
async def list_case_tasks_endpoint(
    case_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.incidents.services.case_tasks import list_case_tasks

    await _ensure_case_access(case_id, current_user, db)
    return await list_case_tasks(case_id, db)


@incidents_db_operations_router.post(
    "/case/{case_id}/tasks",
    description="Add a custom task to a case during investigation. Admin/analyst only.",
    dependencies=[_admin_analyst_dep],
)
async def add_case_task_endpoint(
    case_id: int,
    request: CaseTaskCreate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.incidents.services.case_tasks import add_case_task

    await _ensure_case_access(case_id, current_user, db)
    return await add_case_task(case_id, request, current_user.username, db)


@incidents_db_operations_router.patch(
    "/case/tasks/{task_id}",
    description=(
        "Update a CaseTask: change status (TODO/DONE/NOT_NECESSARY), attach an evidence "
        "comment, and/or set the assignee. NOT_NECESSARY is rejected for mandatory tasks. "
        "Pass assigned_to: null to unassign; omit the key to leave the assignee unchanged. "
        "Admin/analyst only."
    ),
    dependencies=[_admin_analyst_dep],
)
async def update_case_task_endpoint(
    task_id: int,
    request: CaseTaskUpdate,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.incidents.models import CaseTask
    from app.incidents.services.case_tasks import update_case_task

    # Resolve task -> case -> customer access. We do this here rather than
    # in the service so service layer stays auth-agnostic.
    result = await db.execute(select(CaseTask).where(CaseTask.id == task_id))
    task_row = result.scalar_one_or_none()
    if task_row is None:
        raise HTTPException(status_code=404, detail=f"Case task {task_id} not found")
    await _ensure_case_access(task_row.case_id, current_user, db)

    return await update_case_task(task_id, request, current_user.username, db)


@incidents_db_operations_router.delete(
    "/case/tasks/{task_id}",
    description="Delete a CaseTask (template-derived or custom). Admin/analyst only.",
    dependencies=[_admin_analyst_dep],
)
async def delete_case_task_endpoint(
    task_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.incidents.models import CaseTask
    from app.incidents.services.case_tasks import delete_case_task

    result = await db.execute(select(CaseTask).where(CaseTask.id == task_id))
    task_row = result.scalar_one_or_none()
    if task_row is None:
        raise HTTPException(status_code=404, detail=f"Case task {task_id} not found")
    await _ensure_case_access(task_row.case_id, current_user, db)

    return await delete_case_task(task_id, db)


@incidents_db_operations_router.post(
    "/case/{case_id}/apply-template/{template_id}",
    description=(
        "Manually apply a CaseTemplate to an existing case (snapshot-copies its tasks). "
        "Adds to existing tasks rather than replacing them — the analyst can apply multiple "
        "templates over the life of an investigation. When ``alert_id`` is given, the "
        "materialized tasks are stamped with that alert id so they group under that alert "
        "in the Tasks UI; the alert must already be linked to the case. Admin/analyst only."
    ),
    dependencies=[_admin_analyst_dep],
)
async def apply_template_to_case_endpoint(
    case_id: int,
    template_id: int,
    alert_id: Optional[int] = Query(
        None,
        description=(
            "Optional linked alert id to scope the materialized tasks to. Tasks without an "
            "alert_id appear in the case-wide / general group."
        ),
    ),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.incidents.services.case_tasks import apply_template_to_case
    from app.incidents.services.case_tasks import is_alert_linked_to_case

    await _ensure_case_access(case_id, current_user, db)
    if alert_id is not None and not await is_alert_linked_to_case(case_id, alert_id, db):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Alert id={alert_id} is not linked to case id={case_id}; " "link the alert first or omit alert_id to apply case-wide."
            ),
        )
    new_tasks = await apply_template_to_case(
        case_id=case_id,
        template_id=template_id,
        actor=current_user.username,
        session=db,
        alert_id=alert_id,
        commit=True,
    )
    return {
        "success": True,
        "message": f"Applied template id={template_id} to case id={case_id}: {len(new_tasks)} task(s) added",
        "tasks_added": len(new_tasks),
    }


# ============================================================================
# Case Timeline (Phase 4, issue #792)
#
# Append-only audit log of every meaningful case mutation. Visible to admin,
# analyst, and customer_user (read-only) — same scope as the case itself.
# ============================================================================


@incidents_db_operations_router.get(
    "/case/{case_id}/timeline",
    description=(
        "Return the case timeline (append-only audit log of mutations). "
        "Most-recent-first, paginated via limit/offset. Visible to admin, "
        "analyst, and customer_user (read-only)."
    ),
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user"))],
)
async def get_case_timeline_endpoint(
    case_id: int,
    limit: int = Query(500, ge=1, le=2000, description="Max events to return"),
    offset: int = Query(0, ge=0, description="Skip this many events from the top"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.incidents.services.case_events import list_case_events

    await _ensure_case_access(case_id, current_user, db)
    return await list_case_events(case_id, db, limit=limit, offset=offset)
