import base64
import json
import os
import unicodedata
from datetime import datetime
from typing import List
from typing import Optional

import aiofiles
import httpx
from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import and_
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models.audit import AuditAction
from app.audit.models.audit import AuditResult
from app.audit.services.audit import record_audit_event
from app.connectors.grafana.schema.dashboards import BitdefenderDashboard
from app.connectors.grafana.schema.dashboards import DashboardProvisionRequest
from app.connectors.grafana.services.dashboards import provision_dashboards
from app.connectors.grafana.utils.universal import create_grafana_client
from app.connectors.graylog.services.collector import (
    get_content_pack_id_by_content_pack_name,
)
from app.connectors.graylog.services.collector import get_input_id_by_input_name
from app.connectors.graylog.services.collector import get_stream_id_by_stream_name
from app.connectors.graylog.services.management import start_stream
from app.connectors.graylog.services.streams import assign_stream_to_index
from app.connectors.graylog.utils.universal import send_post_request
from app.connectors.wazuh_indexer.services.monitoring import (
    output_shard_number_to_be_set_based_on_nodes,
)
from app.customer_provisioning.schema.grafana import GrafanaDatasource
from app.customer_provisioning.schema.grafana import GrafanaDataSourceCreationResponse
from app.customer_provisioning.schema.graylog import GraylogIndexSetCreationResponse
from app.customer_provisioning.schema.graylog import TimeBasedIndexSet
from app.customer_provisioning.schema.provision import ProvisionNewCustomer
from app.customer_provisioning.services.grafana import create_grafana_folder
from app.customer_provisioning.services.grafana import get_opensearch_version
from app.customers.routes.customers import get_customer_meta
from app.integrations.bitdefender.schema.provision import BitdefenderCustomerDetails
from app.integrations.bitdefender.schema.provision import (
    BitdefenderPushSettingsResponse,
)
from app.integrations.bitdefender.schema.provision import ProvisionBitdefenderAuthKeys
from app.integrations.bitdefender.schema.provision import ProvisionBitdefenderResponse
from app.integrations.models.customer_integration_settings import CustomerIntegrations
from app.network_connectors.models.network_connectors import (
    CustomerNetworkConnectorsMeta,
)
from app.stack_provisioning.graylog.schema.provision import ContentPackKeywords
from app.stack_provisioning.graylog.schema.provision import (
    ProvisionNetworkContentPackRequest,
)
from app.stack_provisioning.graylog.services.provision import (
    provision_content_pack_network_connector,
)
from app.utils import get_connector_attribute
from app.utils import get_customer_meta_attribute

#### ! GRAVITYZONE ! ####
#
# The push settings tell GravityZone's Event Push Service where to send a customer's events: the
# connector container provisioning sets up. GravityZone checks that the connector answers at that URL
# before it saves anything (an unreachable one gets "The web server with this URL must support TLS
# 1.2, at least", or keeps GravityZone waiting), so the settings are sent as a step of their own,
# once the operator has started the container and opened its port: never during provisioning, when
# the container cannot exist yet. Bitdefender's own guide has the same order.

GRAVITYZONE_HOST = "cloud.gravityzone.bitdefender.com"
GRAVITYZONE_PUSH_URL = f"https://{GRAVITYZONE_HOST}/api/v1.0/jsonrpc/push"
#: Long enough to hear GravityZone's reason when its check of the connector is slow, and short
#: enough that connecting and reading together stay under the 60 s the frontend's nginx gives a request.
GRAVITYZONE_CONNECT_SECONDS = 10.0
GRAVITYZONE_READ_SECONDS = 40.0
#: The longest piece of GravityZone's error text relayed to the operator.
MAX_REASON_CHARS = 300

#: The connector's files on the CoPilot host: the backend's `data` directory (UPLOAD_FOLDER below) is
#: mounted from there by docker-compose.yml, and the connector's compose template names it too.
HOST_DATA_DIR = "/opt/CoPilot/data/data"

PUSH_EVENT_TYPES = (
    "adcloudgz",
    "antiexploit",
    "aph",
    "av",
    "avc",
    "dp",
    "endpoint-moved-in",
    "endpoint-moved-out",
    "exchange-malware",
    "exchange-user-credentials",
    "fw",
    "hd",
    "hwid-change",
    "install",
    "modules",
    "network-monitor",
    "network-sandboxing",
    "new-incident",
    "ransomware-mitigation",
    "registration",
    "supa-update-status",
    "sva",
    "sva-load",
    "task-status",
    "troubleshooting-activity",
    "uc",
    "uninstall",
)


class GravityZoneError(Exception):
    """GravityZone did not confirm the push settings. ``message`` tells the operator why and what to check."""

    #: Kinds after which GravityZone may still have saved the settings.
    OUTCOME_UNKNOWN = frozenset({"timeout", "connection_lost"})

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message

    @property
    def outcome_unknown(self) -> bool:
        return self.kind in self.OUTCOME_UNKNOWN


def basic_auth_header(username: str, password: str) -> str:
    """The connector's Basic credentials: GravityZone sends them, the connector's config.json expects them."""
    return f"Basic {base64.b64encode(f'{username}:{password}'.encode()).decode()}"


def receiver_url(keys: ProvisionBitdefenderAuthKeys) -> str:
    """Where GravityZone pushes events: the customer's connector, at the address GravityZone must reach."""
    return f"https://{keys.WEBSERVER_HOSTNAME}:{keys.WEBSERVER_PORT}/api"


def build_push_settings_request(keys: ProvisionBitdefenderAuthKeys) -> dict:
    """The ``setPushEventSettings`` call: every event type, as CEF, to the customer's connector."""
    return {
        "id": "1",
        "jsonrpc": "2.0",
        "method": "setPushEventSettings",
        "params": {
            "status": 1,
            "serviceType": "cef",
            "serviceSettings": {
                "url": receiver_url(keys),
                # The connector serves the self-signed certificate its image makes.
                "requireValidSslCertificate": False,
                "authorization": basic_auth_header(keys.BASIC_AUTH_USERNAME, keys.BASIC_AUTH_PASSWORD),
            },
            "subscribeToEventTypes": {event_type: True for event_type in PUSH_EVENT_TYPES},
        },
    }


def gravityzone_client() -> httpx.AsyncClient:
    """TLS verified (every request carries the API key) and no redirect followed (httpx's default)."""
    return httpx.AsyncClient(timeout=httpx.Timeout(GRAVITYZONE_READ_SECONDS, connect=GRAVITYZONE_CONNECT_SECONDS))


def _clean(value, secrets: tuple) -> Optional[str]:
    """Upstream text made safe to show: one line, no control characters, no secret, bounded."""
    if not isinstance(value, str):
        return None
    for secret in secrets:
        if secret:
            value = value.replace(secret, "[redacted]")
    text = " ".join("".join(ch if unicodedata.category(ch)[0] != "C" else " " for ch in value).split())
    if len(text) > MAX_REASON_CHARS:
        text = text[: MAX_REASON_CHARS - 1] + "…"
    return text or None


def _check_the_connector(url: str) -> str:
    return (
        f"GravityZone checks the connector at {url} before it saves anything: make sure the connector container is running "
        "and GravityZone can reach that address (port forwarded to the CoPilot host, GravityZone's IP addresses allowed)."
    )


def _jsonrpc_reason(body, secrets: tuple) -> Optional[str]:
    """The reason in a JSON-RPC ``error``, or None when the answer carries none."""
    error = body.get("error") if isinstance(body, dict) else None
    if error is None:
        return None
    if not isinstance(error, dict):
        return _clean(str(error), secrets) or "no reason given"
    data = error.get("data")
    parts = []
    for value in (error.get("message"), data.get("details") if isinstance(data, dict) else None):
        text = _clean(value, secrets)
        if text and text not in parts:
            parts.append(text)
    return ": ".join(parts) or "no reason given"


def _read_answer(response: httpx.Response, keys: ProvisionBitdefenderAuthKeys, secrets: tuple) -> None:
    status = response.status_code
    if status == 401:
        raise GravityZoneError("rejected_key", "GravityZone rejected the API key (HTTP 401). Check API_KEY in this integration's settings.")
    if status == 403:
        raise GravityZoneError(
            "forbidden",
            "GravityZone refused the request (HTTP 403). Check that the API key has the Event Push Service API enabled.",
        )
    try:
        body = response.json()
    except ValueError:
        body = None
    reason = _jsonrpc_reason(body, secrets)
    if reason:
        message = f"GravityZone refused the push settings: {reason.rstrip('.')}."
        if "tls" in reason.lower() or "url" in reason.lower():
            message = f"{message} {_check_the_connector(receiver_url(keys))}"
        raise GravityZoneError("refused", message)
    if not 200 <= status < 300:
        raise GravityZoneError("refused", f"GravityZone answered HTTP {status}.")
    if not isinstance(body, dict):
        raise GravityZoneError("bad_answer", f"GravityZone's answer could not be read (HTTP {status}).")
    if body.get("result") is not True:
        raise GravityZoneError("bad_answer", "GravityZone did not confirm that it saved the push settings.")


async def push_settings_to_gravityzone(keys: ProvisionBitdefenderAuthKeys) -> None:
    """Send the push settings to GravityZone; raise ``GravityZoneError`` unless it confirms it saved them.

    Sending again is safe: the settings replace whatever push settings the GravityZone account had.
    """
    secrets = (keys.API_KEY, keys.BASIC_AUTH_PASSWORD, basic_auth_header(keys.BASIC_AUTH_USERNAME, keys.BASIC_AUTH_PASSWORD))
    try:
        async with gravityzone_client() as client:
            # Basic auth with the API key as the user and no password: base64("<API key>:").
            response = await client.post(GRAVITYZONE_PUSH_URL, auth=(keys.API_KEY, ""), json=build_push_settings_request(keys))
    except httpx.ConnectTimeout:
        raise GravityZoneError(
            "unreachable",
            f"CoPilot could not connect to GravityZone ({GRAVITYZONE_HOST}) within {GRAVITYZONE_CONNECT_SECONDS:.0f} seconds. "
            "Check this server's outbound HTTPS access.",
        )
    except httpx.TimeoutException:
        raise GravityZoneError(
            "timeout",
            f"GravityZone did not answer within {GRAVITYZONE_READ_SECONDS:.0f} seconds. {_check_the_connector(receiver_url(keys))} "
            "GravityZone may still save the settings once its check ends; sending them again is safe.",
        )
    except httpx.ConnectError as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e).upper():
            raise GravityZoneError(
                "tls",
                "CoPilot could not verify GravityZone's TLS certificate. If outbound HTTPS goes through a proxy that inspects "
                "TLS, the backend container must trust that proxy's CA.",
            )
        raise GravityZoneError(
            "unreachable",
            f"CoPilot could not connect to GravityZone ({GRAVITYZONE_HOST}): {_clean(str(e), secrets) or type(e).__name__}. "
            "Check this server's DNS and outbound HTTPS access.",
        )
    except httpx.HTTPError as e:
        raise GravityZoneError(
            "connection_lost",
            f"The connection to GravityZone failed ({type(e).__name__}). GravityZone may or may not have saved the settings; "
            "sending them again is safe.",
        )
    _read_answer(response, keys, secrets)


async def send_push_settings(
    *,
    customer_code: str,
    integration_id: int,
    keys: ProvisionBitdefenderAuthKeys,
    actor_user_id: int,
    actor_username: str,
    request: Optional[Request] = None,
) -> BitdefenderPushSettingsResponse:
    """Push the settings to GravityZone for a deployed integration, audited either way.

    A GravityZone failure is a 502 with its reason, never a 401/403 (the frontend would read that as
    the analyst's own session ending).
    """
    url = receiver_url(keys)
    audit = {
        "action": AuditAction.BITDEFENDER_PUSH_SETTINGS,
        "actor_user_id": actor_user_id,
        "actor_username": actor_username,
        "customer_code": customer_code,
        "entity_type": "customer_integration",
        "entity_id": integration_id,
        "new_value": {"receiver_url": url},
        "request": request,
    }
    try:
        await push_settings_to_gravityzone(keys)
    except GravityZoneError as e:
        logger.warning(f"GravityZone did not confirm the Bitdefender push settings for customer {customer_code}: {e.kind}")
        await record_audit_event(**audit, result=AuditResult.UNKNOWN if e.outcome_unknown else AuditResult.FAILURE, details=e.message)
        raise HTTPException(status_code=502, detail=e.message)
    logger.info(f"GravityZone saved the Bitdefender push settings for customer {customer_code}")
    await record_audit_event(**audit, result=AuditResult.SUCCESS)
    return BitdefenderPushSettingsResponse(
        success=True,
        message=f"GravityZone saved the push settings: events go to {url}. They can take several minutes to start arriving.",
        receiver_url=url,
    )


#### ! GRAYLOG ! ####
async def build_index_set_config(request: BitdefenderCustomerDetails) -> TimeBasedIndexSet:
    """
    Build the configuration for a time-based index set.

    Args:
        request (BitdefenderCustomerDetails): The request object containing customer information.

    Returns:
        TimeBasedIndexSet: The configured time-based index set.
    """
    return TimeBasedIndexSet(
        title=f"{request.customer_name} - BITDEFENDER EVENTS",
        description=f"{request.customer_name} - BITDEFENDER EVENTS",
        index_prefix=f"bitdefender-{request.customer_code}",
        rotation_strategy_class="org.graylog2.indexer.rotation.strategies.TimeBasedRotationStrategy",
        rotation_strategy={
            "type": "org.graylog2.indexer.rotation.strategies.TimeBasedRotationStrategyConfig",
            "rotation_period": "P1D",
            "rotate_empty_index_set": False,
            "max_rotation_period": None,
        },
        retention_strategy_class="org.graylog2.indexer.retention.strategies.DeletionRetentionStrategy",
        retention_strategy={
            "type": "org.graylog2.indexer.retention.strategies.DeletionRetentionStrategyConfig",
            "max_number_of_indices": request.hot_data_retention,
        },
        creation_date=datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        index_analyzer="standard",
        shards=await output_shard_number_to_be_set_based_on_nodes(),
        replicas=request.index_replicas,
        index_optimization_max_num_segments=1,
        index_optimization_disabled=False,
        writable=True,
        field_type_refresh_interval=5000,
    )


# Function to send the POST request and handle the response
async def send_index_set_creation_request(
    index_set: TimeBasedIndexSet,
) -> GraylogIndexSetCreationResponse:
    """
    Sends a request to create an index set in Graylog.

    Args:
        index_set (TimeBasedIndexSet): The index set to be created.

    Returns:
        GraylogIndexSetCreationResponse: The response from Graylog after creating the index set.
    """
    json_index_set = json.dumps(index_set.model_dump())
    logger.info(f"json_index_set set: {json_index_set}")
    response_json = await send_post_request(
        endpoint="/api/system/indices/index_sets",
        data=index_set.model_dump(),
    )
    return GraylogIndexSetCreationResponse(**response_json)


# Refactored create_index_set function
async def create_index_set(
    request: ProvisionNewCustomer,
) -> GraylogIndexSetCreationResponse:
    """
    Creates an index set for a new customer.

    Args:
        request (ProvisionNewCustomer): The request object containing the customer information.

    Returns:
        GraylogIndexSetCreationResponse: The response object containing the result of the index set creation.
    """
    logger.info(f"Creating index set for customer {request.customer_name}")
    index_set_config = await build_index_set_config(request)
    return await send_index_set_creation_request(index_set_config)


async def provision_content_pack(customer_details):
    """
    Provisions a content pack for a customer.

    Args:
        customer_details (CustomerDetails): The details of the customer.

    Returns:
        ContentPack: The provisioned content pack.
    """
    return await provision_content_pack_network_connector(
        content_pack_request=ProvisionNetworkContentPackRequest(
            content_pack_name="BITDEFENDER",
            keywords=ContentPackKeywords(
                customer_name=customer_details.customer_name,
                customer_code=customer_details.customer_code,
                protocol_type=customer_details.protocal_type,
                syslog_port=customer_details.syslog_port,
            ),
        ),
    )


async def get_stream_and_index_ids(customer_details):
    """
    Retrieves the stream ID and index ID for a given customer.

    Args:
        customer_details (CustomerDetails): The details of the customer.

    Returns:
        tuple: A tuple containing the stream ID and index ID.
    """
    stream_id = await get_stream_id_by_stream_name(stream_name=f"{customer_details.customer_name} - BITDEFENDER LOGS AND EVENTS")
    index_id = (await create_index_set(request=customer_details)).data.id
    content_pack_stream_id = await get_content_pack_id_by_content_pack_name(
        content_pack_name=f"{customer_details.customer_name}_BITDEFENDER_STREAM",
    )
    if customer_details.protocal_type == "Tcp":
        content_pack_input_id = await get_content_pack_id_by_content_pack_name(
            content_pack_name=f"{customer_details.customer_name}_BITDEFENDER_INPUT_TCP",
        )
    elif customer_details.protocal_type == "UDP":
        content_pack_input_id = await get_content_pack_id_by_content_pack_name(
            content_pack_name=f"{customer_details.customer_name}_BITDEFENDER_INPUT_SYSLOG_UDP",
        )
    return stream_id, index_id, content_pack_stream_id, content_pack_input_id


#### ! GRAFANA ! ####
async def create_grafana_datasource(
    customer_code: str,
    session: AsyncSession,
) -> GrafanaDataSourceCreationResponse:
    """
    Creates a Grafana datasource for the specified customer.

    Args:
        customer_code (str): The customer code.
        session (AsyncSession): The async session.

    Returns:
        GrafanaDataSourceCreationResponse: The response containing the created datasource details.
    """
    logger.info("Creating Grafana datasource")
    grafana_client = await create_grafana_client("Grafana")
    # Switch to the newly created organization
    grafana_client.user.switch_actual_user_organisation(
        (await get_customer_meta(customer_code, session)).customer_meta.customer_meta_grafana_org_id,
    )
    datasource_payload = GrafanaDatasource(
        name="BITDEFENDER",
        type="grafana-opensearch-datasource",
        typeName="OpenSearch",
        access="proxy",
        url=await get_connector_attribute(
            connector_id=1,
            column_name="connector_url",
            session=session,
        ),
        database=f"bitdefender-{customer_code}*",
        basicAuth=True,
        basicAuthUser=await get_connector_attribute(
            connector_id=1,
            column_name="connector_username",
            session=session,
        ),
        secureJsonData={
            "basicAuthPassword": await get_connector_attribute(
                connector_id=1,
                column_name="connector_password",
                session=session,
            ),
        },
        isDefault=False,
        jsonData={
            "database": f"bitdefender-{customer_code}*",
            "flavor": "opensearch",
            "includeFrozen": False,
            "logLevelField": "severity",
            "logMessageField": "summary",
            "maxConcurrentShardRequests": 5,
            "pplEnabled": True,
            "timeField": "timestamp",
            "tlsSkipVerify": True,
            "version": await get_opensearch_version(),
        },
        readOnly=True,
    )
    results = grafana_client.datasource.create_datasource(
        datasource=datasource_payload.model_dump(),
    )
    return GrafanaDataSourceCreationResponse(**results)


async def create_customer_network_connector_meta(
    customer_details,
    stream_id,
    index_id,
    content_pack_stream_id,
    content_pack_input_id,
    session,
):
    """
    Create a CustomerNetworkConnectorsMeta object with the provided details.

    Args:
        customer_details (CustomerDetails): Details of the customer.
        stream_id (int): ID of the Graylog stream.
        index_id (int): ID of the Graylog index.
        session (Session): Database session.

    Returns:
        CustomerNetworkConnectorsMeta: The created CustomerNetworkConnectorsMeta object.
    """
    return CustomerNetworkConnectorsMeta(
        customer_code=customer_details.customer_code,
        network_connector_name="BITDEFENDER",
        graylog_stream_id=stream_id,
        graylog_input_id=(await get_input_id_by_input_name(input_name=f"{customer_details.customer_name} - BITDEFENDER LOGS AND EVENTS")),
        graylog_pipeline_id="NONE",
        graylog_content_pack_input_id=content_pack_input_id,
        graylog_content_pack_stream_id=content_pack_stream_id,
        grafana_org_id=(
            await get_customer_meta_attribute(
                session=session,
                customer_code=customer_details.customer_code,
                column_name="customer_meta_grafana_org_id",
            )
        ),
        graylog_index_id=index_id,
        grafana_dashboard_folder_id=None,
        grafana_datasource_uid=None,
    )


async def validate_grafana_organization_id(customer_code, session):
    """
    Validate the Grafana organization ID for the customer.

    Args:
        customer_code (str): The customer code.
        session (Session): Database session.

    Returns:
        int: The Grafana organization ID.
    """
    return await get_customer_meta_attribute(session=session, customer_code=customer_code, column_name="customer_meta_grafana_org_id")


async def provision_bitdefender(
    customer_details: BitdefenderCustomerDetails,
    keys: ProvisionBitdefenderAuthKeys,
    session: AsyncSession,
) -> ProvisionBitdefenderResponse:
    """
    Provisions a Bitdefender customer:
    1. The Graylog input and stream (content packs), the index set, the stream routed to it and started.
    2. The Grafana datasource, folder and dashboards.
    3. The customer network connector metadata row.
    4. The connector's docker compose file and config.json, and the integration marked deployed.

    GravityZone is not asked anything here: its push settings point at the connector, which only runs
    once the operator starts it from the compose file, and GravityZone checks the connector before it
    saves them. They are sent afterwards, by ``send_push_settings``.

    Args:
        customer_details (BitdefenderCustomerDetails): The details of the Bitdefender customer.
        keys (ProvisionBitdefenderAuthKeys): The keys required for provisioning.
        session (AsyncSession): The database session.

    Returns:
        ProvisionBitdefenderResponse: the compose file to start, the URL GravityZone must reach, and
        anything that needs a hand.
    """
    # If customer name contains a space, replace it with a _
    if " " in customer_details.customer_name:
        customer_details.customer_name = customer_details.customer_name.replace(" ", "_")
    if await validate_grafana_organization_id(customer_details.customer_code, session) is None:
        raise HTTPException(status_code=404, detail="Grafana organization ID not found. Please provision Grafana for the customer first.")
    await provision_content_pack(customer_details)
    stream_id, index_id, content_pack_stream_id, content_pack_input_id = await get_stream_and_index_ids(customer_details)
    customer_network_connector_meta = await create_customer_network_connector_meta(
        customer_details,
        stream_id,
        index_id,
        content_pack_stream_id,
        content_pack_input_id,
        session,
    )
    await assign_stream_to_index(stream_id=stream_id, index_id=index_id)
    warnings: List[str] = []
    if not await start_bitdefender_stream(stream_id):
        warnings.append(
            f'Graylog did not start the stream "{customer_details.customer_name} - BITDEFENDER LOGS AND EVENTS". '
            "Start it in Graylog, or its events stay in All messages.",
        )
    # ! Commenting out the pipeline ID retrieval for now since I don't have the pipeline template ! #
    #   pipeline_id = await get_pipeline_id(subscription="BITDEFENDER")
    #   await connect_stream_to_pipeline(stream_and_pipeline=StreamConnectionToPipelineRequest(stream_id=stream_id, pipeline_ids=pipeline_id))
    # Grafana Deployment
    customer_network_connector_meta.grafana_datasource_uid = (
        await create_grafana_datasource(
            customer_code=customer_details.customer_code,
            session=session,
        )
    ).datasource.uid
    grafana_folder = await create_grafana_folder(
        organization_id=(
            await get_customer_meta(
                customer_details.customer_code,
                session,
            )
        ).customer_meta.customer_meta_grafana_org_id,
        folder_title="BITDEFENDER",
    )
    await provision_dashboards(
        DashboardProvisionRequest(
            dashboards=[dashboard.name for dashboard in BitdefenderDashboard],
            organizationId=(
                await get_customer_meta(
                    customer_details.customer_code,
                    session,
                )
            ).customer_meta.customer_meta_grafana_org_id,
            folderId=grafana_folder.id,
            datasourceUid=customer_network_connector_meta.grafana_datasource_uid,
        ),
    )
    customer_network_connector_meta.grafana_dashboard_folder_id = grafana_folder.uid
    await insert_into_customer_network_connectors_meta_table(
        customer_network_connectors_meta=customer_network_connector_meta,
        session=session,
    )
    await create_customer_directory_if_needed(customer_name=customer_details.customer_name)
    file = await load_and_replace_docker_compose(customer_name=customer_details.customer_name, port=keys.WEBSERVER_PORT)
    await save_uploaded_file(
        file=file,
        filename=f"{customer_details.customer_name}_bitdefender_docker-compose.yml",
        customer_name=customer_details.customer_name,
    )
    await load_and_replace_config_json(customer_details=customer_details, keys=keys, session=session)
    await update_customer_integration_table(
        customer_code=customer_details.customer_code,
        session=session,
    )

    name = customer_details.customer_name
    return ProvisionBitdefenderResponse(
        message="Bitdefender provisioned. Start the connector, then send the push settings to GravityZone.",
        success=True,
        compose_file=f"{HOST_DATA_DIR}/{name}/{name}_bitdefender_docker-compose.yml",
        receiver_url=receiver_url(keys),
        warnings=warnings,
    )


async def start_bitdefender_stream(stream_id: str) -> bool:
    """Start the stream the content pack installed, which Graylog leaves paused (``disabled: true``).

    A paused stream matches nothing, so the customer's events would stay in All messages. A failure
    here doesn't undo the deploy: the operator is told to start it in Graylog.
    """
    try:
        return (await start_stream(stream_id=stream_id)).success
    except Exception as e:  # noqa: BLE001 - everything else is deployed; the response says what to do
        logger.warning(f"Could not start Graylog stream {stream_id}: {e}")
        return False


async def insert_into_customer_network_connectors_meta_table(
    customer_network_connectors_meta: CustomerNetworkConnectorsMeta,
    session: AsyncSession,
) -> None:
    """
    Insert the customer network connectors meta into the database.

    Args:
        customer_network_connectors_meta (CustomerNetworkConnectorsMeta): The customer network connectors meta to insert.
        session (AsyncSession): The async session object for database operations.

    Returns:
        None
    """
    logger.info("Inserting customer network connectors meta into the database")
    session.add(customer_network_connectors_meta)
    await session.commit()
    logger.info("Customer network connectors meta inserted successfully")
    return None


# ! Add the docker-compose.yml file to the `data` folder
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
UPLOAD_FOLDER = os.path.join(project_root, "data")


async def create_customer_directory_if_needed(customer_name: str):
    """
    Create a directory for the customer in the UPLOAD_FOLDER if it doesn't exist.

    Args:
        customer_name (str): The name of the customer.
    """
    # Create the path to the customer's directory
    # If customer name contains a space, replace it with a _
    if " " in customer_name:
        customer_name = customer_name.replace(" ", "_")
    customer_directory = os.path.join(UPLOAD_FOLDER, customer_name)
    # Check if the directory exists
    if not os.path.exists(customer_directory):
        # If it doesn't exist, create it
        os.makedirs(customer_directory)


async def load_and_replace_docker_compose(customer_name: str, port: str):
    """
    Load the docker-compose.yml file and replace the placeholder with the customer name.

    Args:
        customer_name (str): The name of the customer.

    Returns:
        str: The content of the docker-compose.yml file with the placeholder replaced.
    """
    # Get the current directory:
    current_directory = os.path.dirname(os.path.abspath(__file__))
    # Go up one level
    parent_directory = os.path.dirname(current_directory)
    # If customer name contains a space, replace it with a _
    if " " in customer_name:
        customer_name = customer_name.replace(" ", "_")
    # Open the docker-compose.yml file and read the content
    with open(os.path.join(parent_directory, "templates", "docker-compose.yml"), "r") as file:
        data = file.read()
    data = data.replace("CUSTOMER_NAME", customer_name)
    data = data.replace("PORT", port)
    return data


async def save_uploaded_file(file, filename, customer_name):
    """
    Save the uploaded file to the server.

    Args:
        file: The file to save.
        filename: The name of the file.

    Returns:
        str: The path to the saved file.
    """
    # If customer name contains a space, replace it with a _
    if " " in customer_name:
        customer_name = customer_name.replace(" ", "_")
    customer_upload_folder = os.path.join(UPLOAD_FOLDER, customer_name)
    async with aiofiles.open(os.path.join(customer_upload_folder, filename), "wb") as f:
        await f.write(file.encode())
    return os.path.join(customer_upload_folder, filename)


async def base64_auth_header_generator(username: str, password: str):
    """
    Generate the basic authentication header for the given username and password.

    Args:
        username (str): The username.
        password (str): The password.

    Returns:
        str: The basic authentication header.
    """
    return basic_auth_header(username, password)


async def load_and_replace_config_json(
    customer_details: BitdefenderCustomerDetails,
    keys: ProvisionBitdefenderAuthKeys,
    session: AsyncSession,
):
    """
    Load the config.json file and replace the placeholders with the customer details.

    Args:
        customer_details (BitdefenderCustomerDetails): The details of the customer.
        keys (ProvisionBitdefenderAuthKeys): The authentication keys for Bitdefender.

    Returns:
        str: The path to the modified config.json file.
    """
    connector_url = str(await get_connector_attribute(connector_id=3, column_name="connector_url", session=session))
    connector_url = connector_url.replace("https://", "").replace("http://", "").replace(":9000", "")
    encoded_string = await base64_auth_header_generator(keys.BASIC_AUTH_USERNAME, keys.BASIC_AUTH_PASSWORD)

    # Define the JSON structure
    data = {
        "port": int(keys.WEBSERVER_PORT),
        "syslog_port": int(keys.GRAYLOG_PORT),
        "transport": customer_details.protocal_type,
        "target": connector_url,
        "authentication_string": encoded_string,
        "secure": {
            "enabled": True,
            "key": "api/config/server.key",
            "cert": "api/config/server.crt",
        },
    }

    # If customer name contains a space, replace it with a _
    if " " in customer_details.customer_name:
        customer_details.customer_name = customer_details.customer_name.replace(" ", "_")

    customer_upload_folder = os.path.join(UPLOAD_FOLDER, customer_details.customer_name)
    os.makedirs(customer_upload_folder, exist_ok=True)

    # Save the modified content back to the config.json file
    config_path = os.path.join(customer_upload_folder, "config.json")
    async with aiofiles.open(config_path, "w") as f:
        await f.write(json.dumps(data, indent=4))

    return config_path


async def update_customer_integration_table(
    customer_code: str,
    session: AsyncSession,
) -> None:
    """
    Updates the `customer_integrations` table to set the `deployed` column to True where the `customer_code`
    matches the given customer code and the `integration_service_name` is "Bitdefender".

    Args:
        customer_code (str): The customer code.
        session (AsyncSession): The async session object for making HTTP requests.
    """
    logger.info(f"Updating customer integrations table for customer {customer_code}")
    await session.execute(
        update(CustomerIntegrations)
        .where(
            and_(
                CustomerIntegrations.customer_code == customer_code,
                CustomerIntegrations.integration_service_name == "BitDefender",
            ),
        )
        .values(deployed=True),
    )
    await session.commit()

    return None
