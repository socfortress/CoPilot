from typing import Optional

from dotenv import load_dotenv
from fastapi import HTTPException
from loguru import logger

from app.connectors.graylog.routes.monitoring import get_all_event_notifications
from app.connectors.graylog.schema.management import UrlWhitelistEntryResponse
from app.connectors.graylog.schema.monitoring import GraylogEventNotificationsResponse
from app.connectors.graylog.services.collector import get_url_whitelist_entries
from app.connectors.graylog.utils.universal import send_post_request_create_entity
from app.connectors.graylog.utils.universal import send_put_request
from app.integrations.acronis.services.alert_source import ensure_acronis_alert_source
from app.integrations.monitoring_alert.schema.provision import (
    CustomMonitoringAlertProvisionModel,
)
from app.integrations.monitoring_alert.schema.provision import (
    GraylogAlertProvisionConfig,
)
from app.integrations.monitoring_alert.schema.provision import (
    GraylogAlertProvisionFieldSpecItem,
)
from app.integrations.monitoring_alert.schema.provision import (
    GraylogAlertProvisionModel,
)
from app.integrations.monitoring_alert.schema.provision import (
    GraylogAlertProvisionNotificationSettings,
)
from app.integrations.monitoring_alert.schema.provision import (
    GraylogAlertProvisionProvider,
)
from app.integrations.monitoring_alert.schema.provision import (
    GraylogAlertWebhookNotificationModel,
)
from app.integrations.monitoring_alert.schema.provision import (
    GraylogUrlWhitelistEntries,
)
from app.integrations.monitoring_alert.schema.provision import (
    GraylogUrlWhitelistEntryConfig,
)
from app.integrations.monitoring_alert.schema.provision import (
    ProvisionMonitoringAlertRequest,
)
from app.integrations.monitoring_alert.schema.provision import (
    ProvisionWazuhMonitoringAlertResponse,
)
from app.stack_provisioning.graylog.services.utils import get_graylog_version

load_dotenv()
import uuid


async def convert_seconds_to_milliseconds(seconds: int) -> int:
    """
    Convert seconds to milliseconds.

    Args:
        seconds (int): The seconds to convert.

    Returns:
        int: The milliseconds.
    """
    return seconds * 1000


async def generate_random_id() -> str:
    """
    Generate a random id.

    Returns:
        str: The random id.
    """
    return str(uuid.uuid4())


async def check_if_url_whitelist_entry_exists(url: str) -> bool:
    """
    Check if the url whitelist entry exists.

    Args:
        url (str): The url to check.

    Returns:
        bool: True if the url whitelist entry exists, False otherwise.
    """
    url_whitelist_entries_response = await get_url_whitelist_entries()
    if not url_whitelist_entries_response.success:
        raise HTTPException(
            status_code=500,
            detail="Failed to collect url whitelist entries",
        )
    url_whitelist_entries_response = UrlWhitelistEntryResponse(
        **url_whitelist_entries_response.model_dump(),
    )
    logger.info(
        f"Url whitelist entries collected: {url_whitelist_entries_response.url_whitelist_entries}",
    )
    if url in [url_whitelist_entry.value for url_whitelist_entry in url_whitelist_entries_response.url_whitelist_entries.entries]:
        logger.info(f"Url whitelist entry {url} already exists")
        return True
    return False


async def get_notification_id(notification_title: str) -> Optional[str]:
    """
    Get the notification id.

    Args:
        notification_title (str): The notification title.

    Returns:
        Optional[str]: The notification id if it exists, None otherwise.
    """
    event_notifications_response = await get_all_event_notifications()
    if not event_notifications_response.success:
        raise HTTPException(
            status_code=500,
            detail="Failed to collect event notifications",
        )
    event_notifications_response = GraylogEventNotificationsResponse(
        **event_notifications_response.model_dump(),
    )
    logger.info(
        f"Event notifications collected: {event_notifications_response.event_notifications}",
    )
    for event_notification in event_notifications_response.event_notifications.notifications:
        if event_notification.title == notification_title:
            return event_notification.id
    return None


async def build_url_whitelisted_entries(
    whitelist_url_model: GraylogUrlWhitelistEntryConfig,
) -> GraylogUrlWhitelistEntries:
    """
    Builds the URL Whitelisted Entries model.

    Returns:
        GraylogUrlWhitelistEntries: The URL Whitelisted Entries model.
    """
    url_whitelist_entries_response = await get_url_whitelist_entries()
    if not url_whitelist_entries_response.success:
        raise HTTPException(
            status_code=500,
            detail="Failed to collect url whitelist entries",
        )
    url_whitelist_entries_response = UrlWhitelistEntryResponse(
        **url_whitelist_entries_response.model_dump(),
    )
    logger.info(f"Url whitelist entries collected: {url_whitelist_entries_response}")
    url_whitelist_entries = url_whitelist_entries_response.url_whitelist_entries.entries
    url_whitelist_entries.append(whitelist_url_model)
    return GraylogUrlWhitelistEntries(
        entries=url_whitelist_entries,
        disabled=False,
    )


async def provision_webhook_url_whitelist(
    whitelist_url_model: GraylogUrlWhitelistEntries,
) -> bool:
    """
    Provisions a webhook URL for Graylog.

    Args:
        whitelist_url_model (GraylogUrlWhitelistEntryConfig): The webhook URL model.

    Returns:
        bool: True if the webhook URL was provisioned successfully, False otherwise.
    """
    logger.info(f"Provisioning URL Whitelist: {whitelist_url_model.model_dump()}")
    response = await send_put_request(
        endpoint="/api/system/urlwhitelist",
        data=whitelist_url_model.model_dump(),
    )
    logger.info(f"URL Whitelist provisioned: {response}")
    if response["success"]:
        return True
    raise HTTPException(status_code=500, detail="Failed to provision URL Whitelist")


async def check_if_event_notification_exists(event_notification: str) -> bool:
    """
    Check if the event notification exists.

    Args:
        event_notification (str): The event notification to check.

    Returns:
        bool: True if the event notification exists, False otherwise.
    """
    event_notifications_response = await get_all_event_notifications()
    if not event_notifications_response.success:
        raise HTTPException(
            status_code=500,
            detail="Failed to collect event notifications",
        )
    event_notifications_response = GraylogEventNotificationsResponse(
        **event_notifications_response.model_dump(),
    )
    logger.info(
        f"Event notifications collected: {event_notifications_response.event_notifications}",
    )
    if event_notification in [
        event_notification.title for event_notification in event_notifications_response.event_notifications.notifications
    ]:
        return True
    return False


async def provision_webhook(
    webhook_model: GraylogAlertWebhookNotificationModel,
) -> Optional[str]:
    """
    Provisions a webhook for Graylog alerts.

    Args:
        webhook_model (GraylogAlertWebhookNotificationModel): The webhook model.

    Returns:
        bool: True if the webhook was provisioned successfully, False otherwise.
    """
    response = await send_post_request_create_entity(
        endpoint="/api/events/notifications",
        entity=webhook_model.model_dump(),
    )
    if response["success"]:
        logger.info(f"response: {response}")
        return response["data"]["id"]
    raise HTTPException(status_code=500, detail="Failed to provision webhook")


async def provision_alert_definition(
    alert_definition_model: GraylogAlertProvisionModel,
) -> bool:
    """
    Provisions an alert definition for Graylog.

    Args:
        alert_definition_model (GraylogAlertProvisionModel): The alert definition model.

    Returns:
        bool: True if the alert definition was provisioned successfully, False otherwise.
    """
    # If the graylog version is less than 5.2, remove the `event_limit` key from the config
    graylog_version = await get_graylog_version()
    logger.info(f"Graylog version: {graylog_version}")
    if graylog_version < "5.2":
        logger.info("Graylog version is less than 5.2. Removing event_limit from config")
        if hasattr(alert_definition_model.config, "event_limit"):
            delattr(alert_definition_model.config, "event_limit")

    response = await send_post_request_create_entity(
        endpoint="/api/events/definitions",
        entity=alert_definition_model.model_dump(),
    )
    logger.info(f"Graylog alert definition provisioned response: {response}")
    if response["success"]:
        return True
    raise HTTPException(status_code=500, detail="Failed to provision alert definition")


async def provision_wazuh_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Wazuh monitoring alerts.

    Returns:
        ProvisionWazuhMonitoringAlertResponse: The response indicating the success of provisioning the monitoring alerts.
    """
    #
    logger.info(
        f"Invoking provision_wazuh_monitoring_alert with request: {request.model_dump()}",
    )
    # ! TODO Commenting out for now since the plan is to pull from gl-events ! #
    # notification_exists = await check_if_event_notification_exists("SEND TO COPILOT")
    # if not notification_exists:
    #     # ! Unfortunately Graylog does not support disabling SSL verification when sending webhooks
    #     # ! Therefore, we need to send to API port of Copilot over HTTP
    #     url_whitelisted = await check_if_url_whitelist_entry_exists(
    #         f"http://{os.getenv('ALERT_FORWARDING_IP')}:5000/api/monitoring_alert/create",
    #     )
    #     if not url_whitelisted:
    #         logger.info("Provisioning URL Whitelist")
    #         whitelisted_urls = await build_url_whitelisted_entries(
    #             whitelist_url_model=GraylogUrlWhitelistEntryConfig(
    #                 id=await generate_random_id(),
    #                 value=f"http://{os.getenv('ALERT_FORWARDING_IP')}:5000/api/monitoring_alert/create",
    #                 title="SEND TO COPILOT",
    #                 type="literal",
    #             ),
    #         )
    #         await provision_webhook_url_whitelist(whitelisted_urls)

    #     logger.info("Provisioning SEND TO COPILOT Webhook")
    #     notification_id = await provision_webhook(
    #         GraylogAlertWebhookNotificationModel(
    #             title="SEND TO COPILOT",
    #             description="Send alert to Copilot",
    #             config={
    #                 "url": f"http://{os.getenv('ALERT_FORWARDING_IP')}:5000/api/monitoring_alert/create",
    #                 "type": "http-notification-v1",
    #             },
    #         ),
    #     )
    # notification_id = await get_notification_id("SEND TO COPILOT")
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="WAZUH SYSLOG LEVEL ALERT",
            description="Alert on Wazuh syslog level equal to ALERT",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_level:ALERT AND syslog_type:wazuh AND NOT (rule_group1:office365 OR rule_group1:vulnerability-detector)",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={
                    "expression": None,
                },
                search_within_ms=await convert_seconds_to_milliseconds(
                    request.search_within_last,
                ),
                execute_every_ms=await convert_seconds_to_milliseconds(
                    request.execute_every,
                ),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source._id}",
                            require_values=True,
                        ),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source.agent_labels_customer}",
                            require_values=True,
                        ),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="WAZUH",
                            require_values=True,
                        ),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="NONE",
                            require_values=True,
                        ),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(
                grace_period_ms=0,
                backlog_size=None,
            ),
            # notifications=[
            #     GraylogAlertProvisionNotification(
            #         notification_id=notification_id,
            #     ),
            # ],
            alert=True,
        ),
    )

    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Wazuh monitoring alerts provisioned successfully",
    )


async def provision_suricata_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Suricata monitoring alerts.

    Returns:
        ProvisionWazuhMonitoringAlertResponse: The response indicating the success of provisioning the monitoring alerts.
    """
    #
    logger.info(
        f"Invoking provision_suricata_monitoring_alert with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="SURICATA ALERT SEVERITY 1",
            description="Alert on Suricata alerts",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="alert_severity:1 AND syslog_type:suricata",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={
                    "expression": None,
                },
                search_within_ms=await convert_seconds_to_milliseconds(
                    request.search_within_last,
                ),
                execute_every_ms=await convert_seconds_to_milliseconds(
                    request.execute_every,
                ),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source._id}",
                            require_values=True,
                        ),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source.agent_labels_customer}",
                            require_values=True,
                        ),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="SURICATA",
                            require_values=True,
                        ),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="NONE",
                            require_values=True,
                        ),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(
                grace_period_ms=0,
                backlog_size=None,
            ),
            alert=True,
        ),
    )

    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Suricata monitoring alerts provisioned successfully",
    )


async def provision_office365_exchange_online_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Office365 Exchange Online monitoring alerts.

    Returns:
        ProvisionWazuhMonitoringAlertResponse: The response indicating the success of provisioning the monitoring alerts.
    """
    #
    logger.info(
        f"Invoking provision_office365_exchange_online_alert with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="OFFICE365 EXCHANGE ONLINE",
            description="Alert on Office365 Exchange Online alerts",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_level:ALERT AND data_office365_Subscription:Audit.Exchange",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={
                    "expression": None,
                },
                search_within_ms=await convert_seconds_to_milliseconds(
                    request.search_within_last,
                ),
                execute_every_ms=await convert_seconds_to_milliseconds(
                    request.execute_every,
                ),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source._id}",
                            require_values=True,
                        ),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source.data_office365_OrganizationId}",
                            require_values=True,
                        ),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="OFFICE365_EXCHANGE_ONLINE",
                            require_values=True,
                        ),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="NONE",
                            require_values=True,
                        ),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(
                grace_period_ms=0,
                backlog_size=None,
            ),
            alert=True,
        ),
    )

    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Office365 Exchange Online monitoring alerts provisioned successfully",
    )


async def provision_office365_threat_intel_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Office365 Threat Intel monitoring alerts.

    Returns:
        ProvisionWazuhMonitoringAlertResponse: The response indicating the success of provisioning the monitoring alerts.
    """
    #
    logger.info(
        f"Invoking provision_office365_threat_intel_alert with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="OFFICE365 THREAT INTEL",
            description="Alert on Office365 Threat Intel alerts",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_level:ALERT AND data_office365_UserId:ThreatIntel AND NOT data_office365_DeliveryAction:Blocked",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={
                    "expression": None,
                },
                search_within_ms=await convert_seconds_to_milliseconds(
                    request.search_within_last,
                ),
                execute_every_ms=await convert_seconds_to_milliseconds(
                    request.execute_every,
                ),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source._id}",
                            require_values=True,
                        ),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source.data_office365_OrganizationId}",
                            require_values=True,
                        ),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="OFFICE365_THREAT_INTEL",
                            require_values=True,
                        ),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="NONE",
                            require_values=True,
                        ),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(
                grace_period_ms=0,
                backlog_size=None,
            ),
            alert=True,
        ),
    )

    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Office365 Threat Intel monitoring alerts provisioned successfully",
    )


async def provision_crowdstrike_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Crowdstrike monitoring alerts.

    Returns:
        ProvisionWazuhMonitoringAlertResponse: The response indicating the success of provisioning the monitoring alerts.
    """
    #
    logger.info(
        f"Invoking provision_crowdstrike_monitoring_alert with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="CROWDSTRIKE ALERT",
            description="Alert on Crowdstrike alerts",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_type:crowdstrike AND (syslog_level:Alert OR syslog_level:Warning)",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={
                    "expression": None,
                },
                search_within_ms=await convert_seconds_to_milliseconds(
                    request.search_within_last,
                ),
                execute_every_ms=await convert_seconds_to_milliseconds(
                    request.execute_every,
                ),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source._id}",
                            require_values=True,
                        ),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source.syslog_customer}",
                            require_values=True,
                        ),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="CROWDSTRIKE",
                            require_values=True,
                        ),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="NONE",
                            require_values=True,
                        ),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(
                grace_period_ms=0,
                backlog_size=None,
            ),
            alert=True,
        ),
    )

    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Crowdstrike monitoring alerts provisioned successfully",
    )


ACRONIS_EDR_INCIDENT_NEW_QUERY = "integration:acronis AND acronis_event_type:edr_incident AND acronis_change:new"
ACRONIS_PROTECTION_COMPROMISED_QUERY = (
    "integration:acronis AND acronis_event_type:alert AND acronis_change:new "
    "AND acronis_alert_type:(ProtectionServiceNotWorking OR QuarantineFailed)"
)


async def _provision_acronis_alert(
    request: ProvisionMonitoringAlertRequest,
    title: str,
    description: str,
    query: str,
) -> ProvisionWazuhMonitoringAlertResponse:
    """One event per Acronis event the query matches, picked up by the gl-events collector.

    The customer is the event's own `customer_code` (the module sets it); the alert's source,
    `acronis`, is registered first so CoPilot accepts the alerts.
    """
    logger.info(f"Provisioning the {title} monitoring alert")
    await ensure_acronis_alert_source()

    def template(value: str) -> GraylogAlertProvisionFieldSpecItem:
        return GraylogAlertProvisionFieldSpecItem(
            data_type="string",
            providers=[GraylogAlertProvisionProvider(type="template-v1", template=value, require_values=True)],
        )

    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title=title,
            description=description,
            priority=3,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query=query,
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": template("${source._id}"),
                "CUSTOMER_CODE": template("${source.customer_code}"),
                "ALERT_SOURCE": template("ACRONIS"),
                "COPILOT_ALERT_ID": template("NONE"),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(success=True, message=f"{title} monitoring alert provisioned successfully")


async def provision_acronis_edr_incident_new_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    return await _provision_acronis_alert(
        request,
        title="ACRONIS EDR INCIDENT NEW",
        description="A new Acronis Cyber Protect Cloud EDR incident.",
        query=ACRONIS_EDR_INCIDENT_NEW_QUERY,
    )


async def provision_acronis_protection_compromised_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    return await _provision_acronis_alert(
        request,
        title="ACRONIS PROTECTION COMPROMISED",
        description="Acronis antimalware protection isn't working on an endpoint, or a quarantine failed.",
        query=ACRONIS_PROTECTION_COMPROMISED_QUERY,
    )


async def provision_fortinet_system_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet system monitoring alerts.

    Returns:
        ProvisionWazuhMonitoringAlertResponse: The response indicating the success of provisioning the monitoring alerts.
    """
    #
    logger.info(
        f"Invoking provision_fortinet_system_monitoring_alert with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET SYSTEM - CRITICAL EVENTS",
            description="FORTINET SYSTEM - CRITICAL EVENTS",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_type:fortinet AND subtype:system AND level:critical",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={
                    "expression": None,
                },
                search_within_ms=await convert_seconds_to_milliseconds(
                    request.search_within_last,
                ),
                execute_every_ms=await convert_seconds_to_milliseconds(
                    request.execute_every,
                ),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source._id}",
                            require_values=True,
                        ),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source.syslog_customer}",
                            require_values=True,
                        ),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="FORTINET",
                            require_values=True,
                        ),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="NONE",
                            require_values=True,
                        ),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(
                grace_period_ms=0,
                backlog_size=None,
            ),
            alert=True,
        ),
    )

    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet system monitoring alerts provisioned successfully",
    )


async def provision_fortinet_utm_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet UTM monitoring alerts.

    Returns:
        ProvisionWazuhMonitoringAlertResponse: The response indicating the success of provisioning the monitoring alerts.
    """
    #
    logger.info(
        f"Invoking provision_fortinet_utm_monitoring_alert with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET UTM - HIGH SEVERITY EVENTS",
            description="FORTINET UTM - HIGH SEVERITY EVENTS",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_type:fortinet AND type:utm AND (severity:high OR severity:critical) AND !action:dropped AND !action:clear_session",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={
                    "expression": None,
                },
                search_within_ms=await convert_seconds_to_milliseconds(
                    request.search_within_last,
                ),
                execute_every_ms=await convert_seconds_to_milliseconds(
                    request.execute_every,
                ),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source._id}",
                            require_values=True,
                        ),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source.syslog_customer}",
                            require_values=True,
                        ),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="FORTINET",
                            require_values=True,
                        ),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="NONE",
                            require_values=True,
                        ),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(
                grace_period_ms=0,
                backlog_size=None,
            ),
            alert=True,
        ),
    )

    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet UTM monitoring alerts provisioned successfully",
    )


async def provision_fortinet_fortiweb_path_traversal_vulnerability_exploitation_attempt_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet FortiWeb Path Traversal Vulnerability Exploitation Attempt monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_fortiweb_path_traversal_vulnerability_exploitation_attempt_monitoring_alert "
        f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - FORTIWEB PATH TRAVERSAL VULNERABILITY EXPLOITATION ATTEMPT",
            description="FORTINET - FORTIWEB PATH TRAVERSAL VULNERABILITY EXPLOITATION ATTEMPT",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query=r"syslog_type:fortinet AND httpmethod:POST AND !action:blocked AND !action:block AND !action:reset AND !action:drop AND !action:dropped AND (url:/\/system\/admin%3F/ OR url:/\/cgi\-bin\/fwbcgi/)",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet FortiWeb path traversal vulnerability exploitation attempt monitoring alert provisioned successfully",
    )


async def provision_fortinet_wids_wireless_valid_client_misassociation_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet WIDS Wireless Valid Client Misassociation Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_wids_wireless_valid_client_misassociation_detected_monitoring_alert "
        f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - WIDS WIRELESS VALID CLIENT MISASSOCIATION DETECTED",
            description="FORTINET - WIDS WIRELESS VALID CLIENT MISASSOCIATION DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND logdesc:"Wireless valid_client_misassoc detected"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet WIDS wireless valid client misassociation detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_wids_wireless_management_flooding_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet WIDS Wireless Management Flooding Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_wids_wireless_management_flooding_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - WIDS WIRELESS MANAGEMENT FLOODING DETECTED",
            description="FORTINET - WIDS WIRELESS MANAGEMENT FLOODING DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND logdesc:"Wireless management flooding detected"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet WIDS wireless management flooding detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_wids_wireless_eapol_packet_flooding_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet WIDS Wireless EAPOL Packet Flooding Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_wids_wireless_eapol_packet_flooding_detected_monitoring_alert "
        f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - WIDS WIRELESS EAPOL PACKET FLOODING DETECTED",
            description="FORTINET - WIDS WIRELESS EAPOL PACKET FLOODING DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND logdesc:"Wireless EAPOL packet flooding detected"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet WIDS wireless EAPOL packet flooding detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_wids_rogue_access_point_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet WIDS Rogue Access Point Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_wids_rogue_access_point_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - WIDS ROGUE ACCESS POINT DETECTED",
            description="FORTINET - WIDS ROGUE ACCESS POINT DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND (logdesc:"Rogue AP detected" OR logdesc:"Rogue AP activity" OR logdesc:"Rogue AP on air" OR logdesc:"Fake AP on air" OR logdesc:"Fake AP detected" OR logdesc:"Offending AP on air" OR logdesc:"Offending AP detected")',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet WIDS rogue access point detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_wids_wireless_long_duration_attack_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet WIDS Wireless Long Duration Attack Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_wids_wireless_long_duration_attack_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - WIDS WIRELESS LONG DURATION ATTACK DETECTED",
            description="FORTINET - WIDS WIRELESS LONG DURATION ATTACK DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND logdesc:"Wireless long duration attack detected"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet WIDS wireless long duration attack detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_firewall_virus_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet Firewall Virus Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_firewall_virus_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - FIREWALL VIRUS DETECTED",
            description="FORTINET - FIREWALL VIRUS DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND subtype:"virus" AND !action:"blocked"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet firewall virus detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_wids_wireless_threat_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet WIDS Wireless Threat Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_wids_wireless_threat_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - WIDS WIRELESS THREAT DETECTED",
            description="FORTINET - WIDS WIRELESS THREAT DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND logdesc:"Wireless threat detected"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet WIDS wireless threat detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_wids_wireless_invalid_mac_oui_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet WIDS Wireless Invalid MAC OUI Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_wids_wireless_invalid_mac_oui_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - WIDS WIRELESS INVALID MAC OUI DETECTED",
            description="FORTINET - WIDS WIRELESS INVALID MAC OUI DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND logdesc:"Wireless invalid MAC OUI detected"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet WIDS wireless invalid MAC OUI detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_wids_wireless_asleap_attack_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet WIDS Wireless Asleap Attack Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_wids_wireless_asleap_attack_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - WIDS WIRELESS ASLEAP ATTACK DETECTED",
            description="FORTINET - WIDS WIRELESS ASLEAP ATTACK DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND logdesc:"Wireless Asleap attack detected"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet WIDS wireless Asleap attack detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_ips_malicious_url_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet IPS Malicious URL Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_ips_malicious_url_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - IPS MALICIOUS URL DETECTED",
            description="FORTINET - IPS MALICIOUS URL DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND subtype:"ips" AND attack:"malicious-url" AND action:"detected"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet IPS malicious URL detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_ips_botnet_activity_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet IPS Botnet Activity Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_ips_botnet_activity_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - IPS BOTNET ACTIVITY DETECTED",
            description="FORTINET - IPS BOTNET ACTIVITY DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND subtype:"ips" AND attack:"botnet" AND action:"detected"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet IPS botnet activity detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_admin_user_created_from_public_ip_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet Admin User Created from Public IP monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_admin_user_created_from_public_ip_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - ADMIN USER CREATED FROM PUBLIC IP",
            description="FORTINET - ADMIN USER CREATED FROM PUBLIC IP",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND subtype:"system" AND logdesc:"Object attribute configured" AND action:"Add" AND cfgpath:"system.admin"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet admin user created from public IP monitoring alert provisioned successfully",
    )


async def provision_fortinet_suspicious_config_file_access_from_external_network_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet Suspicious Config File Access from External Network monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_suspicious_config_file_access_from_external_network_monitoring_alert "
        f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - SUSPICIOUS CONFIG FILE ACCESS FROM EXTERNAL NETWORK",
            description="FORTINET - SUSPICIOUS CONFIG FILE ACCESS FROM EXTERNAL NETWORK",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND msg:"System config file has been downloaded" AND status:"success"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet suspicious config file access from external network monitoring alert provisioned successfully",
    )


async def provision_fortinet_wids_wireless_weak_encryption_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet WIDS Wireless Weak Encryption Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_wids_wireless_weak_encryption_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - WIDS WIRELESS WEAK ENCRYPTION DETECTED",
            description="FORTINET - WIDS WIRELESS WEAK ENCRYPTION DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND (logdesc:"Wireless risky_encryption detected" OR logdesc:"Wireless Weak WEP IV detected")',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet WIDS wireless weak encryption detected monitoring alert provisioned successfully",
    )


async def provision_fortinet_suspicious_super_admin_login_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Fortinet Suspicious Super Admin Login Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_fortinet_suspicious_super_admin_login_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="FORTINET - SUSPICIOUS SUPER ADMIN LOGIN DETECTED",
            description="FORTINET - SUSPICIOUS SUPER ADMIN LOGIN DETECTED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:fortinet AND subtype:"system" AND logdesc:"Admin login successful" AND profile:"super_admin" AND method:"jsconsole" AND status:"success" AND srcip_reserved_ip:false',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="FORTINET", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Fortinet suspicious super admin login detected monitoring alert provisioned successfully",
    )


# ! -- PaloAlto Monitoring Alerts -- ! #
async def provision_paloalto_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Palo Alto monitoring alerts.

    Returns:
        ProvisionWazuhMonitoringAlertResponse: The response indicating the success of provisioning the monitoring alerts.
    """
    #
    logger.info(
        f"Invoking provision_paloalto_monitoring_alert with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="PALO ALTO - HIGH SEVERITY EVENTS",
            description="PALO ALTO - HIGH SEVERITY EVENTS",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_type:palo_alto AND event_log_name:THREAT AND (vendor_alert_severity:high OR vendor_alert_severity:critical) AND !vendor_event_action:drop",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={
                    "expression": None,
                },
                search_within_ms=await convert_seconds_to_milliseconds(
                    request.search_within_last,
                ),
                execute_every_ms=await convert_seconds_to_milliseconds(
                    request.execute_every,
                ),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source._id}",
                            require_values=True,
                        ),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="${source.syslog_customer}",
                            require_values=True,
                        ),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="PALOALTO",
                            require_values=True,
                        ),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="NONE",
                            require_values=True,
                        ),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(
                grace_period_ms=0,
                backlog_size=None,
            ),
            alert=True,
        ),
    )

    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Palo Alto monitoring alerts provisioned successfully",
    )


async def provision_paloalto_firewall_traffic_to_phishing_url_allowed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions PaloAlto Firewall Traffic to Phishing URL Allowed monitoring alert.
    """
    logger.info(
        "Invoking provision_paloalto_firewall_traffic_to_phishing_url_allowed_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="PALOALTO - FIREWALL TRAFFIC TO PHISHING URL ALLOWED",
            description=(
                "Detects when the Palo Alto Networks firewall does not block traffic to a URL known to be used in phishing "
                "attacks. "
                "An adversary can abuse this by directing victims to the phishing site, potentially stealing credentials, "
                "deploying malware, or conducting other malicious activities."
            ),
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query=(
                    "syslog_type:palo_alto_fw AND event_log_name:THREAT AND pan_log_subtype:url AND alert_category:phishing "
                    "AND (event_severity:critical OR event_severity:high OR event_severity:medium) "
                    "AND !vendor_event_action:deny AND !vendor_event_action:drop AND !vendor_event_action:reset AND !vendor_event_action:block"
                ),
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="PALOALTO", require_values=True),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="PaloAlto firewall traffic to phishing URL allowed monitoring alert provisioned successfully",
    )


async def provision_paloalto_firewall_traffic_to_malicious_url_allowed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions PaloAlto Firewall Traffic to Malicious URL Allowed monitoring alert.
    """
    logger.info(
        "Invoking provision_paloalto_firewall_traffic_to_malicious_url_allowed_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="PALOALTO - FIREWALL TRAFFIC TO MALICIOUS URL ALLOWED",
            description=(
                "Detects when the Palo Alto Networks firewall does not block traffic to a URL associated with malware "
                "distribution or operation. "
                "This typically indicates a lapse in the firewall's threat intelligence or a misconfiguration. "
                "An adversary can abuse this by using the unblocked URL to download malware onto a target system, establish "
                "a command and control channel, or exfiltrate data."
            ),
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query=(
                    "syslog_type:palo_alto_fw AND event_log_name:THREAT AND pan_log_subtype:url AND alert_category:malware "
                    "AND (event_severity:critical OR event_severity:high OR event_severity:medium) "
                    "AND !vendor_event_action:deny AND !vendor_event_action:drop AND !vendor_event_action:reset AND !vendor_event_action:block"
                ),
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="PALOALTO", require_values=True),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="PaloAlto firewall traffic to malicious URL allowed monitoring alert provisioned successfully",
    )


async def provision_paloalto_firewall_virus_allowed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions PaloAlto Firewall Virus Allowed monitoring alert.
    """
    logger.info(
        "Invoking provision_paloalto_firewall_virus_allowed_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="PALOALTO - FIREWALL VIRUS ALLOWED",
            description=(
                "Detects active network communication associated with known malware that is being allowed by the Palo Alto "
                "Networks firewall. "
                "This may indicate an ongoing security threat, where malicious traffic is bypassing firewall protections, "
                "potentially leading to system compromise, data exfiltration, or further infiltration within the network."
            ),
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query=(
                    "syslog_type:palo_alto_fw AND event_log_name:THREAT AND pan_log_subtype:virus "
                    "AND !vendor_event_action:deny AND !vendor_event_action:drop AND !vendor_event_action:reset AND !vendor_event_action:block"
                ),
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="PALOALTO", require_values=True),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="PaloAlto firewall virus allowed monitoring alert provisioned successfully",
    )


async def provision_paloalto_firewall_tor_traffic_allowed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions PaloAlto Firewall TOR Traffic Allowed monitoring alert.
    """
    logger.info(
        "Invoking provision_paloalto_firewall_tor_traffic_allowed_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="PALOALTO - FIREWALL TOR TRAFFIC ALLOWED",
            description=(
                "Detects allowed network traffic to the TOR network. Adversaries can use TOR to anonymize their network "
                "activity, bypass security controls, and evade detection while conducting malicious operations. "
                "This could lead to unauthorized access, data exfiltration, and compliance violations if deemed malicious."
            ),
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_type:palo_alto_fw AND event_log_name:TRAFFIC AND application_name:tor AND vendor_event_action:allow",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="PALOALTO", require_values=True),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="PaloAlto firewall TOR traffic allowed monitoring alert provisioned successfully",
    )


async def provision_paloalto_firewall_medium_severity_correlation_event_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions PaloAlto Firewall Medium Severity Correlation Event Detected monitoring alert.
    """
    logger.info(
        "Invoking provision_paloalto_firewall_medium_severity_correlation_event_detected_monitoring_alert "
        f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="PALOALTO - FIREWALL MEDIUM SEVERITY CORRELATION EVENT DETECTED",
            description=(
                "Detects medium severity correlation events generated by Palo Alto Networks firewall's automated correlation "
                "engine. "
                "The correlation engine connects isolated network events and looks for patterns that indicate a more "
                "significant event. "
                "This helps identify suspicious traffic patterns and network anomalies which, when correlated, indicate with "
                "a high probability that a host on the network has been compromised."
            ),
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_type:palo_alto_fw AND event_log_name:CORRELATION AND vendor_alert_severity:medium",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True),
                    ],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="PALOALTO", require_values=True),
                    ],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="PaloAlto firewall medium severity correlation event detected monitoring alert provisioned successfully",
    )


# ! SentinelOne Monitoring Alerts -- ! #
async def provision_sentinelone_new_active_threat_malicious_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions SentinelOne: New Active Threat Malicious Detected.
    """
    logger.info(
        "Invoking provision_sentinelone_new_active_threat_malicious_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="SENTINELONE - NEW ACTIVE THREAT MALICIOUS DETECTED",
            description="Threat with confidence level malicious detected",
            priority=3,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_type:sentinelone AND cat:MALWARE AND threatConfidenceLevel:malicious",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="SENTINELONE", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="SentinelOne new active threat malicious detected monitoring alert provisioned successfully",
    )


async def provision_sentinelone_new_active_threat_suspicious_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions SentinelOne: New Active Threat Suspicious Detected.
    """
    logger.info(
        "Invoking provision_sentinelone_new_active_threat_suspicious_detected_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="SENTINELONE - NEW ACTIVE THREAT SUSPICIOUS DETECTED",
            description="Threat with confidence level suspicious detected",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_type:sentinelone AND cat:MALWARE AND threatConfidenceLevel:suspicious",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="SENTINELONE", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="SentinelOne new active threat suspicious detected monitoring alert provisioned successfully",
    )


async def provision_sentinelone_new_mitigation_kill_performed_successfully_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions SentinelOne: New Mitigation, Kill performed successfully.
    """
    logger.info(
        "Invoking provision_sentinelone_new_mitigation_kill_performed_successfully_monitoring_alert "
        f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="SENTINELONE - NEW MITIGATION KILL PERFORMED SUCCESSFULLY",
            description="Kill performed successfully",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:sentinelone AND cat:MITIGATION AND eventDesc:"Kill performed successfully"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="SENTINELONE", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="SentinelOne mitigation kill performed successfully monitoring alert provisioned successfully",
    )


async def provision_sentinelone_new_mitigation_quarantine_performed_successfully_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions SentinelOne: New Mitigation, Quarantine performed successfully.
    """
    logger.info(
        "Invoking provision_sentinelone_new_mitigation_quarantine_performed_successfully_monitoring_alert "
        f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="SENTINELONE - NEW MITIGATION QUARANTINE PERFORMED SUCCESSFULLY",
            description="Quarantine performed successfully",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:sentinelone AND cat:MITIGATION AND eventDesc:"Quarantine performed successfully"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="SENTINELONE", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="SentinelOne mitigation quarantine performed successfully monitoring alert provisioned successfully",
    )


async def provision_sentinelone_new_exclusion_was_added_or_modified_by_user_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions SentinelOne: New Exclusion was added/modified by user.
    """
    logger.info(
        "Invoking provision_sentinelone_new_exclusion_was_added_or_modified_by_user_monitoring_alert "
        f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="SENTINELONE - NEW EXCLUSION WAS ADDED OR MODIFIED BY USER",
            description="Exclusion was added/modified by user",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:sentinelone AND cat:WHITELISTBLACKLIST AND eventDesc:"Exclusion was added/modified by user"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="SENTINELONE", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="SentinelOne exclusion added/modified by user monitoring alert provisioned successfully",
    )


async def provision_sentinelone_new_path_exclusion_added_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions SentinelOne: New Path Exclusion added.
    """
    logger.info(
        "Invoking provision_sentinelone_new_path_exclusion_added_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="SENTINELONE - NEW PATH EXCLUSION ADDED",
            description="Path Exclusion added",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='syslog_type:sentinelone AND cat:WHITELISTBLACKLIST AND eventDesc:"Path Exclusion added"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="SENTINELONE", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="SentinelOne path exclusion added monitoring alert provisioned successfully",
    )


async def provision_sentinelone_analyst_verdict_changed_to_true_positive_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions SentinelOne: Analyst verdict changed to True Positive.
    """
    logger.info(
        "Invoking provision_sentinelone_analyst_verdict_changed_to_true_positive_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title='SENTINELONE - ANALYST VERDICT CHANGED TO "TRUE POSITIVE"',
            description="A management user changed the analyst verdict to True positive.",
            priority=3,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_type:sentinelone AND cat:THREATMANAGEMENT AND data_newAnalystVerdict:true_positive",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="SENTINELONE", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message='SentinelOne analyst verdict changed to "True Positive" monitoring alert provisioned successfully',
    )


async def provision_sentinelone_analyst_verdict_changed_to_false_positive_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions SentinelOne: Analyst verdict changed to False Positive.
    """
    logger.info(
        "Invoking provision_sentinelone_analyst_verdict_changed_to_false_positive_monitoring_alert "
        f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title='SENTINELONE - ANALYST VERDICT CHANGED TO "FALSE POSITIVE"',
            description="A management user changed the analyst verdict to False Positive.",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="syslog_type:sentinelone AND cat:THREATMANAGEMENT AND data_newAnalystVerdict:false_positive",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="SENTINELONE", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message='SentinelOne analyst verdict changed to "False Positive" monitoring alert provisioned successfully',
    )


# ! --- Mimecast Monitoring Alerts --- ! #
async def provision_mimecast_compromised_site_url_accessed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast Compromised Site URL Accessed monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_compromised_site_url_accessed_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - COMPROMISED SITE URL ACCESSED",
            description="MIMECAST - COMPROMISED SITE URL ACCESSED",
            priority=3,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND (category:"Compromised" OR category:"Botnets" OR category:"Attacker Controlled Infrastructure") AND !action:"hold" AND !action:"block" AND !action:"bounce" AND !actions:"Hold" AND !actions:"Block" AND !adminOverride:"Hold" AND !adminOverride:"Block" AND !adminOverride:"Bounce"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast compromised site URL accessed monitoring alert provisioned successfully",
    )


async def provision_mimecast_executable_file_attachment_delivered_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast Executable File Attachment Delivered monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_executable_file_attachment_delivered_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - EXECUTABLE FILE ATTACHMENT DELIVERED",
            description="MIMECAST - EXECUTABLE FILE ATTACHMENT DELIVERED",
            priority=3,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND (Route:"Inbound" OR Dir:"Inbound" OR route:"inbound") AND (file_type:"application/x-dosexec" OR file_type:"application/x-msdownload" OR file_type:"application/x-executable" OR file_type:"application/vnd.microsoft.portable-executable") AND !actionTriggered:"Hold" AND !actionTriggered:"Block" AND !actionTriggered:"Bounce"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast executable file attachment delivered monitoring alert provisioned successfully",
    )


async def provision_mimecast_malicious_email_attachment_delivered_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast Malicious Email Attachment Delivered monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_malicious_email_attachment_delivered_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - MALICIOUS EMAIL ATTACHMENT DELIVERED",
            description="MIMECAST - MALICIOUS EMAIL ATTACHMENT DELIVERED",
            priority=3,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND scanResult:"malicious" AND (Route:"Inbound" OR Dir:"Inbound" OR route:"inbound") AND !actionTriggered:"Hold" AND !actionTriggered:"Block" AND !actionTriggered:"Bounce"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast malicious email attachment delivered monitoring alert provisioned successfully",
    )


async def provision_mimecast_malicious_email_link_accessed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast Malicious Email Link Accessed monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_malicious_email_link_accessed_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - MALICIOUS EMAIL LINK ACCESSED",
            description="MIMECAST - MALICIOUS EMAIL LINK ACCESSED",
            priority=3,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND scanResult:"malicious" AND !action:"block"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast malicious email link accessed monitoring alert provisioned successfully",
    )


async def provision_mimecast_p2p_file_sharing_url_accessed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast P2P File Sharing URL Accessed monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_p2p_file_sharing_url_accessed_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - P2P FILE SHARING URL ACCESSED",
            description="MIMECAST - P2P FILE SHARING URL ACCESSED",
            priority=3,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND category:"Peer-to-Peer" AND !action:"hold" AND !action:"block" AND !action:"bounce" AND !actions:"Hold" AND !actions:"Block" AND !adminOverride:"Hold" AND !adminOverride:"Block" AND !adminOverride:"Bounce"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast P2P file sharing URL accessed monitoring alert provisioned successfully",
    )


async def provision_mimecast_anonymizer_url_accessed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast Anonymizer URL Accessed monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_anonymizer_url_accessed_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - ANONYMIZER URL ACCESSED",
            description="MIMECAST - ANONYMIZER URL ACCESSED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND category:"Anonymizers" AND !action:"hold" AND !action:"block" AND !action:"bounce" AND !actions:"Hold" AND !actions:"Block" AND !adminOverride:"Hold" AND !adminOverride:"Block" AND !adminOverride:"Bounce"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast anonymizer URL accessed monitoring alert provisioned successfully",
    )


async def provision_mimecast_impersonation_email_delivered_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast Impersonation Email Delivered monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_impersonation_email_delivered_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - IMPERSONATION EMAIL DELIVERED",
            description="MIMECAST - IMPERSONATION EMAIL DELIVERED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND taggedMalicious:true AND !action:"hold" AND !action:"block" AND !action:"bounce" AND !actions:"Hold" AND !actions:"Block"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast impersonation email delivered monitoring alert provisioned successfully",
    )


async def provision_mimecast_malicious_outbound_email_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast Malicious Outbound Email monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_malicious_outbound_email_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - MALICIOUS OUTBOUND EMAIL",
            description="MIMECAST - MALICIOUS OUTBOUND EMAIL",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND Dir:"Outbound" AND category:"Malware" AND scanResult:"malicious" AND !action:"hold" AND !action:"block" AND !action:"bounce" AND !actions:"Hold" AND !actions:"Block" AND !adminOverride:"Hold" AND !adminOverride:"Block" AND !adminOverride:"Bounce"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast malicious outbound email monitoring alert provisioned successfully",
    )


async def provision_mimecast_malicious_rtf_attachment_delivered_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast Malicious RTF Attachment Delivered monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_malicious_rtf_attachment_delivered_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - MALICIOUS RTF ATTACHMENT DELIVERED",
            description="MIMECAST - MALICIOUS RTF ATTACHMENT DELIVERED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND scanResult:"malicious" AND fileName:/\\.rtf$/ AND !actionTriggered:"Hold" AND !actionTriggered:"Block" AND !actionTriggered:"Bounce"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast malicious RTF attachment delivered monitoring alert provisioned successfully",
    )


async def provision_mimecast_phishing_email_delivered_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast Phishing Email Delivered monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_phishing_email_delivered_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - PHISHING EMAIL DELIVERED",
            description="MIMECAST - PHISHING EMAIL DELIVERED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND category:"Phishing & Fraud" AND (Route:"Inbound" OR Dir:"Inbound" OR route:"inbound") AND !action:"hold" AND !action:"block" AND !action:"bounce" AND !actions:"Hold" AND !actions:"Block"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast phishing email delivered monitoring alert provisioned successfully",
    )


async def provision_mimecast_source_code_file_in_email_attachment_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast Source Code File In Email Attachment monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_source_code_file_in_email_attachment_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - SOURCE CODE FILE IN EMAIL ATTACHMENT",
            description="MIMECAST - SOURCE CODE FILE IN EMAIL ATTACHMENT",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query="integration:mimecast AND (AttNames:/\\.py$/ OR AttNames:/\\.java$/ OR AttNames:/\\.c$/ OR AttNames:/\\.cs$/ OR AttNames:/\\.cpp$/ OR AttNames:/\\.jsp$/ OR AttNames:/\\.vba$/ OR AttNames:/\\.class$/)",
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast source code file in email attachment monitoring alert provisioned successfully",
    )


async def provision_mimecast_url_with_dangerous_file_type_accessed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions Mimecast URL with Dangerous File Type Accessed monitoring alert.
    """
    logger.info(
        "Invoking provision_mimecast_url_with_dangerous_file_type_accessed_monitoring_alert " f"with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title="MIMECAST - URL WITH DANGEROUS FILE TYPE ACCESSED",
            description="MIMECAST - URL WITH DANGEROUS FILE TYPE ACCESSED",
            priority=2,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query='integration:mimecast AND category:"Dangerous file extension" AND !action:"hold" AND !action:"block" AND !action:"bounce" AND !actions:"Hold" AND !actions:"Block" AND !adminOverride:"Hold" AND !adminOverride:"Block" AND !adminOverride:"Bounce"',
                query_parameters=[],
                streams=[],
                group_by=[],
                series=[],
                conditions={"expression": None},
                search_within_ms=await convert_seconds_to_milliseconds(request.search_within_last),
                execute_every_ms=await convert_seconds_to_milliseconds(request.execute_every),
                event_limit=1000,
            ),
            field_spec={
                "ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="${source._id}", require_values=True)],
                ),
                "CUSTOMER_CODE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(type="template-v1", template="${source.syslog_customer}", require_values=True),
                    ],
                ),
                "ALERT_SOURCE": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="MIMECAST", require_values=True)],
                ),
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[GraylogAlertProvisionProvider(type="template-v1", template="NONE", require_values=True)],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(grace_period_ms=0, backlog_size=None),
            alert=True,
        ),
    )
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Mimecast URL with dangerous file type accessed monitoring alert provisioned successfully",
    )


async def provision_custom_alert(request: CustomMonitoringAlertProvisionModel) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Provisions custom monitoring alerts.

    Returns:
        ProvisionWazuhMonitoringAlertResponse: The response indicating the success of provisioning the monitoring alerts.
    """
    #
    logger.info(
        f"Invoking provision_custom_alert with request: {request.model_dump()}",
    )
    await provision_alert_definition(
        GraylogAlertProvisionModel(
            title=request.alert_name,
            description=request.alert_description,
            priority=request.alert_priority.value,
            config=GraylogAlertProvisionConfig(
                type="aggregation-v1",
                query=f"{request.search_query}",
                query_parameters=[],
                streams=request.streams,
                group_by=[],
                series=[],
                conditions={
                    "expression": None,
                },
                search_within_ms=request.search_within_ms,
                execute_every_ms=request.execute_every_ms,
                event_limit=1000,
            ),
            field_spec={
                "COPILOT_ALERT_ID": GraylogAlertProvisionFieldSpecItem(
                    data_type="string",
                    providers=[
                        GraylogAlertProvisionProvider(
                            type="template-v1",
                            template="NONE",
                            require_values=True,
                        ),
                    ],
                ),
            },
            key_spec=[],
            notification_settings=GraylogAlertProvisionNotificationSettings(
                grace_period_ms=0,
                backlog_size=None,
            ),
            alert=True,
        ),
    )

    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Custom monitoring alerts provisioned successfully",
    )
