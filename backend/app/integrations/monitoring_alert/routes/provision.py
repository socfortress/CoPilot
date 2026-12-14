from typing import List

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Security
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.auth.routes.auth import AuthHandler
from app.connectors.graylog.routes.events import get_all_event_definitions
from app.connectors.graylog.schema.events import GraylogEventDefinitionsResponse
from app.connectors.graylog.services.streams import get_streams
from app.connectors.graylog.utils.routing import GraylogContext
from app.connectors.graylog.utils.routing import clear_graylog_context
from app.connectors.graylog.utils.routing import set_graylog_context
from app.customer_waf.services import alerts as waf_alerts
from app.db.db_session import get_db
from app.db.universal_models import CustomersMeta
from app.integrations.aws.services.account_lookup import (
    resolve_customer_code_from_aws_account,
)
from app.integrations.monitoring_alert.schema.provision import AvailableMonitoringAlerts
from app.integrations.monitoring_alert.schema.provision import (
    AvailableMonitoringAlertsResponse,
)
from app.integrations.monitoring_alert.schema.provision import (
    CustomMonitoringAlertProvisionModel,
)
from app.integrations.monitoring_alert.schema.provision import GraylogInstance
from app.integrations.monitoring_alert.schema.provision import (
    ProvisionMonitoringAlertRequest,
)
from app.integrations.monitoring_alert.schema.provision import (
    ProvisionWazuhMonitoringAlertResponse,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_acronis_edr_incident_new_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_acronis_protection_compromised_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_crowdstrike_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import provision_custom_alert
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_admin_user_created_from_public_ip_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_firewall_virus_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_fortiweb_path_traversal_vulnerability_exploitation_attempt_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_ips_botnet_activity_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_ips_malicious_url_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_suspicious_config_file_access_from_external_network_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_suspicious_super_admin_login_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_system_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_utm_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_wids_rogue_access_point_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_wids_wireless_asleap_attack_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_wids_wireless_eapol_packet_flooding_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_wids_wireless_invalid_mac_oui_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_wids_wireless_long_duration_attack_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_wids_wireless_management_flooding_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_wids_wireless_threat_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_wids_wireless_valid_client_misassociation_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_fortinet_wids_wireless_weak_encryption_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_anonymizer_url_accessed_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_compromised_site_url_accessed_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_executable_file_attachment_delivered_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_impersonation_email_delivered_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_malicious_email_attachment_delivered_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_malicious_email_link_accessed_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_malicious_outbound_email_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_malicious_rtf_attachment_delivered_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_p2p_file_sharing_url_accessed_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_phishing_email_delivered_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_source_code_file_in_email_attachment_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_mimecast_url_with_dangerous_file_type_accessed_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_office365_exchange_online_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_office365_threat_intel_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_paloalto_firewall_medium_severity_correlation_event_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_paloalto_firewall_tor_traffic_allowed_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_paloalto_firewall_traffic_to_malicious_url_allowed_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_paloalto_firewall_traffic_to_phishing_url_allowed_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_paloalto_firewall_virus_allowed_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_paloalto_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_sentinelone_analyst_verdict_changed_to_false_positive_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_sentinelone_analyst_verdict_changed_to_true_positive_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_sentinelone_new_active_threat_malicious_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_sentinelone_new_active_threat_suspicious_detected_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_sentinelone_new_exclusion_was_added_or_modified_by_user_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_sentinelone_new_mitigation_kill_performed_successfully_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_sentinelone_new_mitigation_quarantine_performed_successfully_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_sentinelone_new_path_exclusion_added_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_suricata_monitoring_alert,
)
from app.integrations.monitoring_alert.services.provision import (
    provision_wazuh_monitoring_alert,
)
from app.integrations.office365.services.tenant_lookup import (
    resolve_customer_code_from_office365_tenant,
)
from app.integrations.utils.event_shipper import event_shipper
from app.integrations.utils.schema import EventShipperPayload

monitoring_alerts_provision_router = APIRouter()


async def get_customer_meta(customer_code: str, session: AsyncSession) -> CustomersMeta:
    """
    Get the customer meta for the given customer_code.

    Args:
        customer_code (str): The customer code.
        session (AsyncSession): The database session.

    Returns:
        CustomersMeta: The customer meta.
    """
    logger.info(f"Getting customer meta for customer_code: {customer_code}")

    customer_meta = await session.execute(
        select(CustomersMeta).where(CustomersMeta.customer_code == customer_code),
    )
    customer_meta = customer_meta.scalars().first()

    if not customer_meta:
        logger.info(f"Getting customer meta for customer_meta_office365_organization_id: {customer_code}")
        customer_meta = await session.execute(
            select(CustomersMeta).where(CustomersMeta.customer_meta_office365_organization_id == customer_code),
        )
        customer_meta = customer_meta.scalars().first()

    if not customer_meta:
        # The column above names only the customer's first Microsoft 365 tenant, so a later tenant's
        # organization ID is resolved through the credentials stored per Office365 instance.
        resolved_code = await resolve_customer_code_from_office365_tenant(customer_code, session)
        if resolved_code:
            customer_meta = await session.execute(
                select(CustomersMeta).where(CustomersMeta.customer_code == resolved_code),
            )
            customer_meta = customer_meta.scalars().first()

    if not customer_meta:
        # AWS alerts carry the AWS account ID, resolved through the AWS integration instances.
        resolved_code = await resolve_customer_code_from_aws_account(customer_code, session)
        if resolved_code:
            customer_meta = await session.execute(
                select(CustomersMeta).where(CustomersMeta.customer_code == resolved_code),
            )
            customer_meta = customer_meta.scalars().first()

    if not customer_meta:
        raise HTTPException(status_code=404, detail="Customer not found")

    return customer_meta


async def return_stream_ids(stream_names: List[str]) -> List[str]:
    """
    Return the stream IDs for the given stream names.

    Args:
        stream_names (List[str]): A list of stream names.

    Returns:
        List[str]: A list of stream IDs.
    """
    all_streams_response = await get_streams()
    all_streams = all_streams_response.streams
    stream_ids = [stream.id for stream in all_streams if stream.title in stream_names]
    logger.info(f"Stream IDs collected: {stream_ids}")
    return stream_ids


# Define your provision functions
async def invoke_provision_wazuh_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    # Provision the Wazuh monitoring alert
    await provision_wazuh_monitoring_alert(request)


async def invoke_provision_suricata_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    # Provision the Suricata monitoring alert
    await provision_suricata_monitoring_alert(request)


async def invoke_provision_office365_exchange_online_alert(
    request: ProvisionMonitoringAlertRequest,
):
    # Provision the Office365 Exchange Online monitoring alert
    await provision_office365_exchange_online_alert(request)


async def invoke_provision_office365_threat_intel_alert(
    request: ProvisionMonitoringAlertRequest,
):
    # Provision the Office365 Threat Intel monitoring alert
    await provision_office365_threat_intel_alert(request)


async def invoke_provision_socfortress_waf_blocked_alert(
    request: ProvisionMonitoringAlertRequest,
):
    # Per-event alert on WAF-blocked requests; see app/customer_waf/services/alerts.py.
    await waf_alerts.provision_blocked_alert(request.execute_every, request.search_within_last)


async def invoke_provision_socfortress_waf_brute_force_alert(
    request: ProvisionMonitoringAlertRequest,
):
    # Threshold alert (30 blocks from one IP in 5 min); window and threshold are fixed.
    await waf_alerts.provision_brute_force_alert()


async def invoke_provision_crowdstrike_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    # Provision the CrowdStrike monitoring alert
    await provision_crowdstrike_monitoring_alert(request)


async def invoke_provision_fortinet_system_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    # Provision the Fortinet System monitoring alert
    await provision_fortinet_system_monitoring_alert(request)


async def invoke_provision_fortinet_utm_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    # Provision the Fortinet UTM monitoring alert
    await provision_fortinet_utm_monitoring_alert(request)


async def invoke_provision_fortinet_fortiweb_path_traversal_vulnerability_exploitation_attempt_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_fortiweb_path_traversal_vulnerability_exploitation_attempt_monitoring_alert(
        request,
    )


async def invoke_provision_fortinet_wids_wireless_valid_client_misassociation_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_wids_wireless_valid_client_misassociation_detected_monitoring_alert(
        request,
    )


async def invoke_provision_fortinet_wids_wireless_management_flooding_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_wids_wireless_management_flooding_detected_monitoring_alert(
        request,
    )


async def invoke_provision_fortinet_wids_wireless_eapol_packet_flooding_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_wids_wireless_eapol_packet_flooding_detected_monitoring_alert(
        request,
    )


async def invoke_provision_fortinet_wids_rogue_access_point_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_wids_rogue_access_point_detected_monitoring_alert(
        request,
    )


async def invoke_provision_fortinet_wids_wireless_long_duration_attack_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_wids_wireless_long_duration_attack_detected_monitoring_alert(
        request,
    )


async def invoke_provision_fortinet_firewall_virus_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_firewall_virus_detected_monitoring_alert(request)


async def invoke_provision_fortinet_wids_wireless_threat_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_wids_wireless_threat_detected_monitoring_alert(request)


async def invoke_provision_fortinet_wids_wireless_invalid_mac_oui_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_wids_wireless_invalid_mac_oui_detected_monitoring_alert(
        request,
    )


async def invoke_provision_fortinet_wids_wireless_asleap_attack_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_wids_wireless_asleap_attack_detected_monitoring_alert(
        request,
    )


async def invoke_provision_fortinet_ips_malicious_url_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_ips_malicious_url_detected_monitoring_alert(request)


async def invoke_provision_fortinet_ips_botnet_activity_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_ips_botnet_activity_detected_monitoring_alert(request)


async def invoke_provision_fortinet_admin_user_created_from_public_ip_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_admin_user_created_from_public_ip_monitoring_alert(request)


async def invoke_provision_fortinet_suspicious_config_file_access_from_external_network_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_suspicious_config_file_access_from_external_network_monitoring_alert(
        request,
    )


async def invoke_provision_fortinet_wids_wireless_weak_encryption_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_wids_wireless_weak_encryption_detected_monitoring_alert(
        request,
    )


async def invoke_provision_fortinet_suspicious_super_admin_login_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_fortinet_suspicious_super_admin_login_detected_monitoring_alert(
        request,
    )


async def invoke_provision_paloalto_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    # Provision the Palo Alto monitoring alert
    await provision_paloalto_monitoring_alert(request)


async def invoke_provision_paloalto_firewall_traffic_to_phishing_url_allowed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_paloalto_firewall_traffic_to_phishing_url_allowed_monitoring_alert(
        request,
    )


async def invoke_provision_paloalto_firewall_traffic_to_malicious_url_allowed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_paloalto_firewall_traffic_to_malicious_url_allowed_monitoring_alert(
        request,
    )


async def invoke_provision_paloalto_firewall_virus_allowed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_paloalto_firewall_virus_allowed_monitoring_alert(request)


async def invoke_provision_paloalto_firewall_tor_traffic_allowed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_paloalto_firewall_tor_traffic_allowed_monitoring_alert(request)


async def invoke_provision_paloalto_firewall_medium_severity_correlation_event_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_paloalto_firewall_medium_severity_correlation_event_detected_monitoring_alert(
        request,
    )


async def invoke_provision_sentinelone_new_active_threat_malicious_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_sentinelone_new_active_threat_malicious_detected_monitoring_alert(
        request,
    )


async def invoke_provision_sentinelone_new_active_threat_suspicious_detected_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_sentinelone_new_active_threat_suspicious_detected_monitoring_alert(
        request,
    )


async def invoke_provision_sentinelone_new_mitigation_kill_performed_successfully_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_sentinelone_new_mitigation_kill_performed_successfully_monitoring_alert(
        request,
    )


async def invoke_provision_sentinelone_new_mitigation_quarantine_performed_successfully_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_sentinelone_new_mitigation_quarantine_performed_successfully_monitoring_alert(
        request,
    )


async def invoke_provision_sentinelone_new_exclusion_was_added_or_modified_by_user_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_sentinelone_new_exclusion_was_added_or_modified_by_user_monitoring_alert(
        request,
    )


async def invoke_provision_sentinelone_new_path_exclusion_added_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_sentinelone_new_path_exclusion_added_monitoring_alert(
        request,
    )


async def invoke_provision_sentinelone_analyst_verdict_changed_to_true_positive_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_sentinelone_analyst_verdict_changed_to_true_positive_monitoring_alert(
        request,
    )


async def invoke_provision_sentinelone_analyst_verdict_changed_to_false_positive_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_sentinelone_analyst_verdict_changed_to_false_positive_monitoring_alert(
        request,
    )


async def invoke_provision_mimecast_compromised_site_url_accessed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_compromised_site_url_accessed_monitoring_alert(request)


async def invoke_provision_mimecast_executable_file_attachment_delivered_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_executable_file_attachment_delivered_monitoring_alert(request)


async def invoke_provision_mimecast_malicious_email_attachment_delivered_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_malicious_email_attachment_delivered_monitoring_alert(request)


async def invoke_provision_mimecast_malicious_email_link_accessed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_malicious_email_link_accessed_monitoring_alert(request)


async def invoke_provision_mimecast_p2p_file_sharing_url_accessed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_p2p_file_sharing_url_accessed_monitoring_alert(request)


async def invoke_provision_mimecast_anonymizer_url_accessed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_anonymizer_url_accessed_monitoring_alert(request)


async def invoke_provision_mimecast_impersonation_email_delivered_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_impersonation_email_delivered_monitoring_alert(request)


async def invoke_provision_mimecast_malicious_outbound_email_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_malicious_outbound_email_monitoring_alert(request)


async def invoke_provision_mimecast_malicious_rtf_attachment_delivered_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_malicious_rtf_attachment_delivered_monitoring_alert(request)


async def invoke_provision_mimecast_phishing_email_delivered_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_phishing_email_delivered_monitoring_alert(request)


async def invoke_provision_mimecast_source_code_file_in_email_attachment_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_source_code_file_in_email_attachment_monitoring_alert(request)


async def invoke_provision_mimecast_url_with_dangerous_file_type_accessed_monitoring_alert(
    request: ProvisionMonitoringAlertRequest,
):
    await provision_mimecast_url_with_dangerous_file_type_accessed_monitoring_alert(request)


async def invoke_provision_custom_monitoring_alert(
    request: CustomMonitoringAlertProvisionModel,
):
    # Provision the custom monitoring alert
    await provision_custom_alert(request)


# Create a dictionary that maps alert names to provision functions
PROVISION_FUNCTIONS = {
    "WAZUH_SYSLOG_LEVEL_ALERT": invoke_provision_wazuh_monitoring_alert,
    "SURICATA_ALERT_SEVERITY_1": invoke_provision_suricata_monitoring_alert,
    "OFFICE365_EXCHANGE_ONLINE": invoke_provision_office365_exchange_online_alert,
    "OFFICE365_THREAT_INTEL": invoke_provision_office365_threat_intel_alert,
    "CROWDSTRIKE_ALERT": invoke_provision_crowdstrike_monitoring_alert,
    "ACRONIS_EDR_INCIDENT_NEW": provision_acronis_edr_incident_new_alert,
    "ACRONIS_PROTECTION_COMPROMISED": provision_acronis_protection_compromised_alert,
    "SOCFORTRESS_WAF_BLOCKED": invoke_provision_socfortress_waf_blocked_alert,
    "SOCFORTRESS_WAF_BRUTE_FORCE": invoke_provision_socfortress_waf_brute_force_alert,
    "FORTINET_SYSTEM": invoke_provision_fortinet_system_monitoring_alert,
    "FORTINET_UTM": invoke_provision_fortinet_utm_monitoring_alert,
    "FORTINET_FORTIWEB_PATH_TRAVERSAL_VULNERABILITY_EXPLOITATION_ATTEMPT": invoke_provision_fortinet_fortiweb_path_traversal_vulnerability_exploitation_attempt_monitoring_alert,
    "FORTINET_WIDS_WIRELESS_VALID_CLIENT_MISASSOCIATION_DETECTED": invoke_provision_fortinet_wids_wireless_valid_client_misassociation_detected_monitoring_alert,
    "FORTINET_WIDS_WIRELESS_MANAGEMENT_FLOODING_DETECTED": invoke_provision_fortinet_wids_wireless_management_flooding_detected_monitoring_alert,
    "FORTINET_WIDS_WIRELESS_EAPOL_PACKET_FLOODING_DETECTED": invoke_provision_fortinet_wids_wireless_eapol_packet_flooding_detected_monitoring_alert,
    "FORTINET_WIDS_ROGUE_ACCESS_POINT_DETECTED": invoke_provision_fortinet_wids_rogue_access_point_detected_monitoring_alert,
    "FORTINET_WIDS_WIRELESS_LONG_DURATION_ATTACK_DETECTED": invoke_provision_fortinet_wids_wireless_long_duration_attack_detected_monitoring_alert,
    "FORTINET_FIREWALL_VIRUS_DETECTED": invoke_provision_fortinet_firewall_virus_detected_monitoring_alert,
    "FORTINET_WIDS_WIRELESS_THREAT_DETECTED": invoke_provision_fortinet_wids_wireless_threat_detected_monitoring_alert,
    "FORTINET_WIDS_WIRELESS_INVALID_MAC_OUI_DETECTED": invoke_provision_fortinet_wids_wireless_invalid_mac_oui_detected_monitoring_alert,
    "FORTINET_WIDS_WIRELESS_ASLEAP_ATTACK_DETECTED": invoke_provision_fortinet_wids_wireless_asleap_attack_detected_monitoring_alert,
    "FORTINET_IPS_MALICIOUS_URL_DETECTED": invoke_provision_fortinet_ips_malicious_url_detected_monitoring_alert,
    "FORTINET_IPS_BOTNET_ACTIVITY_DETECTED": invoke_provision_fortinet_ips_botnet_activity_detected_monitoring_alert,
    "FORTINET_ADMIN_USER_CREATED_FROM_PUBLIC_IP": invoke_provision_fortinet_admin_user_created_from_public_ip_monitoring_alert,
    "FORTINET_SUSPICIOUS_CONFIG_FILE_ACCESS_FROM_EXTERNAL_NETWORK": invoke_provision_fortinet_suspicious_config_file_access_from_external_network_monitoring_alert,
    "FORTINET_WIDS_WIRELESS_WEAK_ENCRYPTION_DETECTED": invoke_provision_fortinet_wids_wireless_weak_encryption_detected_monitoring_alert,
    "FORTINET_SUSPICIOUS_SUPER_ADMIN_LOGIN_DETECTED": invoke_provision_fortinet_suspicious_super_admin_login_detected_monitoring_alert,
    "PALOALTO_ALERT": invoke_provision_paloalto_monitoring_alert,
    "PALOALTO_FIREWALL_TRAFFIC_TO_PHISHING_URL_ALLOWED": invoke_provision_paloalto_firewall_traffic_to_phishing_url_allowed_monitoring_alert,
    "PALOALTO_FIREWALL_TRAFFIC_TO_MALICIOUS_URL_ALLOWED": invoke_provision_paloalto_firewall_traffic_to_malicious_url_allowed_monitoring_alert,
    "PALOALTO_FIREWALL_VIRUS_ALLOWED": invoke_provision_paloalto_firewall_virus_allowed_monitoring_alert,
    "PALOALTO_FIREWALL_TOR_TRAFFIC_ALLOWED": invoke_provision_paloalto_firewall_tor_traffic_allowed_monitoring_alert,
    "PALOALTO_FIREWALL_MEDIUM_SEVERITY_CORRELATION_EVENT_DETECTED": invoke_provision_paloalto_firewall_medium_severity_correlation_event_detected_monitoring_alert,
    "SENTINELONE_NEW_ACTIVE_THREAT_MALICIOUS_DETECTED": invoke_provision_sentinelone_new_active_threat_malicious_detected_monitoring_alert,
    "SENTINELONE_NEW_ACTIVE_THREAT_SUSPICIOUS_DETECTED": invoke_provision_sentinelone_new_active_threat_suspicious_detected_monitoring_alert,
    "SENTINELONE_NEW_MITIGATION_KILL_PERFORMED_SUCCESSFULLY": invoke_provision_sentinelone_new_mitigation_kill_performed_successfully_monitoring_alert,
    "SENTINELONE_NEW_MITIGATION_QUARANTINE_PERFORMED_SUCCESSFULLY": invoke_provision_sentinelone_new_mitigation_quarantine_performed_successfully_monitoring_alert,
    "SENTINELONE_NEW_EXCLUSION_WAS_ADDED_OR_MODIFIED_BY_USER": invoke_provision_sentinelone_new_exclusion_was_added_or_modified_by_user_monitoring_alert,
    "SENTINELONE_NEW_PATH_EXCLUSION_ADDED": invoke_provision_sentinelone_new_path_exclusion_added_monitoring_alert,
    "SENTINELONE_ANALYST_VERDICT_CHANGED_TO_TRUE_POSITIVE": invoke_provision_sentinelone_analyst_verdict_changed_to_true_positive_monitoring_alert,
    "SENTINELONE_ANALYST_VERDICT_CHANGED_TO_FALSE_POSITIVE": invoke_provision_sentinelone_analyst_verdict_changed_to_false_positive_monitoring_alert,
    "MIMECAST_COMPROMISED_SITE_URL_ACCESSED": invoke_provision_mimecast_compromised_site_url_accessed_monitoring_alert,
    "MIMECAST_EXECUTABLE_FILE_ATTACHMENT_DELIVERED": invoke_provision_mimecast_executable_file_attachment_delivered_monitoring_alert,
    "MIMECAST_MALICIOUS_EMAIL_ATTACHMENT_DELIVERED": invoke_provision_mimecast_malicious_email_attachment_delivered_monitoring_alert,
    "MIMECAST_MALICIOUS_EMAIL_LINK_ACCESSED": invoke_provision_mimecast_malicious_email_link_accessed_monitoring_alert,
    "MIMECAST_P2P_FILE_SHARING_URL_ACCESSED": invoke_provision_mimecast_p2p_file_sharing_url_accessed_monitoring_alert,
    "MIMECAST_ANONYMIZER_URL_ACCESSED": invoke_provision_mimecast_anonymizer_url_accessed_monitoring_alert,
    "MIMECAST_IMPERSONATION_EMAIL_DELIVERED": invoke_provision_mimecast_impersonation_email_delivered_monitoring_alert,
    "MIMECAST_MALICIOUS_OUTBOUND_EMAIL": invoke_provision_mimecast_malicious_outbound_email_monitoring_alert,
    "MIMECAST_MALICIOUS_RTF_ATTACHMENT_DELIVERED": invoke_provision_mimecast_malicious_rtf_attachment_delivered_monitoring_alert,
    "MIMECAST_PHISHING_EMAIL_DELIVERED": invoke_provision_mimecast_phishing_email_delivered_monitoring_alert,
    "MIMECAST_SOURCE_CODE_FILE_IN_EMAIL_ATTACHMENT": invoke_provision_mimecast_source_code_file_in_email_attachment_monitoring_alert,
    "MIMECAST_URL_WITH_DANGEROUS_FILE_TYPE_ACCESSED": invoke_provision_mimecast_url_with_dangerous_file_type_accessed_monitoring_alert,
    "CUSTOM": invoke_provision_custom_monitoring_alert,
    # Add more alert names and functions as needed
}


# Alerts pinned to one Graylog regardless of the requested instance. The SOCFortress WAF
# deployment always ingests on the default Graylog (forwarding creates its inputs through
# the default connector), so its alerts must live there too — a definition on the
# network Graylog would search indices that never receive WAF events and never fire. The
# Acronis module's events arrive through the Event Shipper, whose input is on the default
# Graylog too.
PINNED_TO_DEFAULT_GRAYLOG = frozenset(
    {
        "SOCFORTRESS_WAF_BLOCKED",
        "SOCFORTRESS_WAF_BRUTE_FORCE",
        "ACRONIS_EDR_INCIDENT_NEW",
        "ACRONIS_PROTECTION_COMPROMISED",
    },
)


def effective_graylog_instance(alert_name: str, requested: GraylogInstance) -> GraylogInstance:
    """The instance an alert is actually provisioned on: pinned alerts ignore ``requested``."""
    if alert_name in PINNED_TO_DEFAULT_GRAYLOG:
        if requested != GraylogInstance.DEFAULT:
            logger.info(f"{alert_name} is pinned to the default Graylog; ignoring requested instance '{requested.value}'")
        return GraylogInstance.DEFAULT
    return requested


def graylog_context_for_instance(instance: GraylogInstance) -> GraylogContext:
    """
    Map the requested Graylog instance to its connector context.

    Network sources (Fortinet/SonicWall/syslog) are ingested by Graylog02, so
    their event definitions must be provisioned on the Graylog-Network connector
    or they never fire. Everything else defaults to Graylog01.

    Args:
        instance (GraylogInstance): The requested target instance.

    Returns:
        GraylogContext: The Graylog connector context to use for the request.
    """
    if instance == GraylogInstance.NETWORK:
        return GraylogContext.NETWORK
    return GraylogContext.WAZUH


async def check_if_event_definition_exists(event_definition: str) -> bool:
    """
    Check if the event definition exists.

    Args:
        event_definition (str): The event definition to check.

    Returns:
        bool: True if the event definition exists, False otherwise.
    """
    event_definitions_response = await get_all_event_definitions()
    if not event_definitions_response.success:
        raise HTTPException(
            status_code=500,
            detail="Failed to collect event definitions",
        )
    event_definitions_response = GraylogEventDefinitionsResponse(
        **event_definitions_response.model_dump(),
    )
    logger.info(
        f"Event definitions collected: {event_definitions_response.event_definitions}",
    )
    if event_definition in [event_definition.title for event_definition in event_definitions_response.event_definitions]:
        raise HTTPException(
            status_code=400,
            detail=f"Event definition {event_definition} already exists",
        )
    return False


@monitoring_alerts_provision_router.get(
    "/available",
    response_model=AvailableMonitoringAlertsResponse,
    description="Get the available monitoring alerts.",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_available_monitoring_alerts_route() -> AvailableMonitoringAlertsResponse:
    """
    Get the available monitoring alerts.
    """
    alerts = [{"name": alert.name.replace("_", " "), "value": alert.value} for alert in AvailableMonitoringAlerts]
    return AvailableMonitoringAlertsResponse(
        success=True,
        message="Alerts retrieved successfully",
        available_monitoring_alerts=alerts,
    )


@monitoring_alerts_provision_router.post(
    "/provision",
    response_model=ProvisionWazuhMonitoringAlertResponse,
    description="Provisions monitoring alerts.",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def provision_monitoring_alert_route(
    request: ProvisionMonitoringAlertRequest,
) -> ProvisionWazuhMonitoringAlertResponse:
    # Route every downstream Graylog call (existence check + event-definition
    # creation) to the requested instance. Network sources land on Graylog02; alerts
    # in PINNED_TO_DEFAULT_GRAYLOG always go to the default Graylog.
    set_graylog_context(graylog_context_for_instance(effective_graylog_instance(request.alert_name, request.graylog_instance)))
    try:
        await check_if_event_definition_exists(request.alert_name.replace("_", " "))

        # Look up the provision function based on request.alert_name
        provision_function = PROVISION_FUNCTIONS.get(request.alert_name)

        if provision_function is None:
            raise HTTPException(
                status_code=400,
                detail=f"No provision function found for alert name {request.alert_name}",
            )

        # Invoke the provision function
        await provision_function(request)
    finally:
        clear_graylog_context()

    return ProvisionWazuhMonitoringAlertResponse(success=True, message=f"Monitoring alert {request.alert_name} provisioned successfully.")


@monitoring_alerts_provision_router.post(
    "/provision/custom",
    response_model=ProvisionWazuhMonitoringAlertResponse,
    description="Provisions custom monitoring alerts.",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def provision_custom_monitoring_alert_route(
    request: CustomMonitoringAlertProvisionModel,
    session: AsyncSession = Depends(get_db),
) -> ProvisionWazuhMonitoringAlertResponse:
    # Route every downstream Graylog call (existence check + event-definition
    # creation) to the requested instance. Network sources land on Graylog02.
    set_graylog_context(graylog_context_for_instance(request.graylog_instance))
    try:
        await check_if_event_definition_exists(request.alert_name.replace("_", " "))
        # ! This is commented out because it is not used in the code. Will revisit later ! #
        # customer_code = next((field.value for field in request.custom_fields if field.name == "CUSTOMER_CODE"), None)
        # await get_customer_meta(customer_code=customer_code, session=session)
        # Look up the provision function based on request.alert_name
        provision_function = PROVISION_FUNCTIONS.get("CUSTOM")

        logger.info(f"Provisioning custom alert {request}")

        if provision_function is None:
            raise HTTPException(
                status_code=400,
                detail=f"No provision function found for alert name {request.alert_name}",
            )

        # Invoke the provision function
        await provision_function(request)
    finally:
        clear_graylog_context()

    return ProvisionWazuhMonitoringAlertResponse(success=True, message=f"Monitoring alert {request.alert_name} provisioned successfully.")


@monitoring_alerts_provision_router.post(
    "/provision/testing",
    response_model=ProvisionWazuhMonitoringAlertResponse,
    description="Used for testing purposes. To test, upload a JSON document.",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def provision_monitoring_alert_testing_route(
    request: dict,
) -> ProvisionWazuhMonitoringAlertResponse:
    """
    Used for testing purposes.
    """
    message = EventShipperPayload(
        customer_code="00002",
        integration="testing",
        version="1.0",
        **request,
    )
    await event_shipper(message)
    return ProvisionWazuhMonitoringAlertResponse(
        success=True,
        message="Event sent to log shipper successfully.",
    )
