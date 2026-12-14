"""Deploy the Acronis integration for a customer: Graylog index set and stream, Grafana, the
`acronis` alert source, and the integration's meta row.

Collection itself runs in the copilot-acronis-module container (see
`app/integrations/modules/routes/acronis.py`); its events reach Graylog through the Event Shipper
with `integration=acronis` and the customer's code, which is what the stream matches.
"""
from datetime import datetime
from typing import Awaitable
from typing import Callable
from typing import List
from typing import Optional

from fastapi import HTTPException
from loguru import logger
from sqlalchemy import and_
from sqlalchemy import delete
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.grafana.schema.dashboards import AcronisDashboard
from app.connectors.grafana.schema.dashboards import DashboardProvisionRequest
from app.connectors.grafana.services.dashboards import provision_dashboards
from app.connectors.grafana.services.folders import delete_folder
from app.connectors.grafana.utils.universal import create_grafana_client
from app.connectors.graylog.services.management import delete_index_by_id
from app.connectors.graylog.services.management import start_stream
from app.connectors.graylog.services.streams import delete_stream
from app.connectors.graylog.utils.universal import send_post_request
from app.connectors.graylog.utils.universal import send_post_request_create_entity
from app.connectors.wazuh_indexer.services.monitoring import (
    output_shard_number_to_be_set_based_on_nodes,
)
from app.customer_provisioning.schema.grafana import GrafanaDatasource
from app.customer_provisioning.schema.grafana import GrafanaDataSourceCreationResponse
from app.customer_provisioning.schema.graylog import GraylogIndexSetCreationResponse
from app.customer_provisioning.schema.graylog import StreamCreationResponse
from app.customer_provisioning.schema.graylog import TimeBasedIndexSet
from app.customer_provisioning.services.grafana import create_grafana_folder
from app.customer_provisioning.services.grafana import delete_grafana_datasource
from app.customer_provisioning.services.grafana import get_opensearch_version
from app.customers.routes.customers import get_customer
from app.customers.routes.customers import get_customer_meta
from app.integrations.acronis.schema.provision import AcronisEventStream
from app.integrations.acronis.schema.provision import ProvisionAcronisRequest
from app.integrations.acronis.schema.provision import ProvisionAcronisResponse
from app.integrations.acronis.services.alert_source import ensure_acronis_alert_source
from app.integrations.models.customer_integration_settings import CustomerIntegrations
from app.integrations.models.customer_integration_settings import (
    CustomerIntegrationsMeta,
)
from app.integrations.routes import create_integration_meta
from app.integrations.schema import CustomerIntegrationsMetaSchema
from app.utils import get_connector_attribute

INTEGRATION_NAME = "Acronis"
INTEGRATION_FIELD = "acronis"
LABEL = "ACRONIS"


def index_prefix(customer_code: str) -> str:
    # Graylog accepts only a lowercase prefix.
    return f"acronis-{customer_code.lower()}"


def index_pattern(customer_code: str) -> str:
    # The index set's indices are `<prefix>_<n>`; `<prefix>*` would also match another customer's
    # (`acronis-acme*` reads `acronis-acme2_0`).
    return f"{index_prefix(customer_code)}_*"


async def _customer_name(customer_code: str, session: AsyncSession) -> str:
    return (await get_customer(customer_code, session)).customer.customer_name


async def _grafana_org_id(customer_code: str, session: AsyncSession) -> int:
    return (await get_customer_meta(customer_code, session)).customer_meta.customer_meta_grafana_org_id


################## ! GRAYLOG ! ##################
async def build_index_set_config(customer_code: str, session: AsyncSession) -> TimeBasedIndexSet:
    return TimeBasedIndexSet(
        title=f"{await _customer_name(customer_code, session)} - {LABEL}",
        description=f"{customer_code} - {LABEL}",
        index_prefix=index_prefix(customer_code),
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
            "max_number_of_indices": 30,
        },
        creation_date=datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        index_analyzer="standard",
        shards=await output_shard_number_to_be_set_based_on_nodes(),
        replicas=0,
        index_optimization_max_num_segments=1,
        index_optimization_disabled=False,
        writable=True,
        field_type_refresh_interval=5000,
    )


async def create_index_set(customer_code: str, session: AsyncSession) -> GraylogIndexSetCreationResponse:
    logger.info(f"Creating Acronis index set for customer {customer_code}")
    index_set = await build_index_set_config(customer_code, session)
    # Index sets are created flat on Graylog 6 and 7 alike.
    response_json = await send_post_request(endpoint="/api/system/indices/index_sets", data=index_set.model_dump())
    return GraylogIndexSetCreationResponse(**response_json)


async def build_event_stream_config(customer_code: str, index_set_id: str, session: AsyncSession) -> AcronisEventStream:
    name = await _customer_name(customer_code, session)
    return AcronisEventStream(
        title=f"{name} - {LABEL}",
        description=f"{name} - {LABEL}",
        index_set_id=index_set_id,
        rules=[
            {"field": "integration", "type": 1, "inverted": False, "value": INTEGRATION_FIELD},
            {"field": "customer_code", "type": 1, "inverted": False, "value": customer_code},
        ],
        matching_type="AND",
        remove_matches_from_default_stream=True,
        content_pack=None,
    )


async def create_event_stream(customer_code: str, index_set_id: str, session: AsyncSession) -> StreamCreationResponse:
    stream = await build_event_stream_config(customer_code, index_set_id, session)
    response_json = await send_post_request_create_entity(endpoint="/api/streams", entity=stream.model_dump())
    return StreamCreationResponse(**response_json)


#### ! GRAFANA ! ####
async def create_grafana_datasource(customer_code: str, session: AsyncSession) -> GrafanaDataSourceCreationResponse:
    logger.info("Creating Acronis Grafana datasource")
    grafana_client = await create_grafana_client("Grafana")
    grafana_client.user.switch_actual_user_organisation(await _grafana_org_id(customer_code, session))
    datasource_payload = GrafanaDatasource(
        name=LABEL,
        type="grafana-opensearch-datasource",
        typeName="OpenSearch",
        access="proxy",
        url=await get_connector_attribute(connector_id=1, column_name="connector_url", session=session),
        database=index_pattern(customer_code),
        basicAuth=True,
        basicAuthUser=await get_connector_attribute(connector_id=1, column_name="connector_username", session=session),
        secureJsonData={
            "basicAuthPassword": await get_connector_attribute(connector_id=1, column_name="connector_password", session=session),
        },
        isDefault=False,
        jsonData={
            "database": index_pattern(customer_code),
            "flavor": "opensearch",
            "includeFrozen": False,
            "logLevelField": "acronis_severity",
            "logMessageField": "message",
            "maxConcurrentShardRequests": 5,
            "pplEnabled": True,
            "timeField": "timestamp",
            "tlsSkipVerify": True,
            "version": await get_opensearch_version(),
        },
        readOnly=True,
    )
    results = grafana_client.datasource.create_datasource(datasource=datasource_payload.model_dump())
    return GrafanaDataSourceCreationResponse(**results)


class _ProvisioningRollback:
    """Undo whatever a failed deployment already did, newest first.

    Same contract as AWS's and Office365's: one failing undo never stops the rest, and the failures
    are reported so the operator knows what is left over.
    """

    def __init__(self):
        self._steps: List[tuple] = []

    def add(self, description: str, undo: Callable[[], Awaitable]) -> None:
        self._steps.append((description, undo))

    async def run(self) -> List[str]:
        failures = []
        for description, undo in reversed(self._steps):
            try:
                logger.info(f"Rolling back: {description}")
                await undo()
            except Exception as exc:  # noqa: BLE001
                logger.error(f"Could not roll back {description}: {exc}")
                failures.append(f"{description} ({getattr(exc, 'detail', None) or exc})")
        return failures


async def _delete_integration_meta(customer_code: str, session: AsyncSession) -> None:
    await session.execute(
        delete(CustomerIntegrationsMeta).where(
            and_(
                CustomerIntegrationsMeta.customer_code == customer_code,
                CustomerIntegrationsMeta.integration_name == INTEGRATION_NAME,
            ),
        ),
    )
    await session.commit()


async def provision_acronis(
    request: ProvisionAcronisRequest,
    session: AsyncSession,
    schedule: Optional[Callable[[], Awaitable]] = None,
) -> ProvisionAcronisResponse:
    """Deploy the Acronis integration for a customer.

    Every step that creates something registers its undo; a failure anywhere rolls back what this
    run created, newest first, so the Deploy can simply be tried again (a leftover index set would
    make Graylog refuse the next one, whose prefix it already holds). The `acronis` alert source is
    shared by every customer and is never removed. The integration is flagged as deployed last.
    """
    customer_code = request.customer_code
    logger.info(f"Provisioning Acronis integration for customer {customer_code}.")
    rollback = _ProvisioningRollback()

    try:
        index_set_id = (await create_index_set(customer_code, session)).data.id
        rollback.add(f"Graylog index set {index_set_id}", lambda: delete_index_by_id(index_id=index_set_id))

        stream_id = (await create_event_stream(customer_code, index_set_id, session)).data.stream_id
        rollback.add(f"Graylog stream {stream_id}", lambda: delete_stream(stream_id=stream_id))
        await start_stream(stream_id=stream_id)

        org_id = await _grafana_org_id(customer_code, session)
        datasource_uid = (await create_grafana_datasource(customer_code, session)).datasource.uid
        rollback.add(
            f"Grafana datasource {datasource_uid}",
            lambda: delete_grafana_datasource(organization_id=org_id, datasource_uid=datasource_uid),
        )

        folder_id = (await create_grafana_folder(organization_id=org_id, folder_title=LABEL)).id
        # Deleting the folder deletes the dashboards in it.
        rollback.add(f"Grafana folder {folder_id}", lambda: delete_folder(org_id, folder_id))
        dashboards = await provision_dashboards(
            DashboardProvisionRequest(
                dashboards=[dashboard.name for dashboard in AcronisDashboard],
                organizationId=org_id,
                folderId=folder_id,
                datasourceUid=datasource_uid,
            ),
        )
        if not dashboards.success:
            raise HTTPException(status_code=502, detail="Grafana did not take every Acronis dashboard.")

        await ensure_acronis_alert_source()

        # Written before the integration is flagged as deployed: the UI hides Deploy once it is.
        meta = await create_integration_meta(
            CustomerIntegrationsMetaSchema(
                customer_code=customer_code,
                integration_name=INTEGRATION_NAME,
                graylog_input_id=None,
                graylog_index_id=index_set_id,
                graylog_stream_id=stream_id,
                grafana_org_id=org_id,
                grafana_dashboard_folder_id=folder_id,
                grafana_datasource_uid=datasource_uid,
            ),
            session,
        )
        if not meta.success:
            raise HTTPException(status_code=500, detail="The integration's metadata could not be stored.")
        rollback.add("the integration's metadata", lambda: _delete_integration_meta(customer_code, session))

        if schedule is not None:
            await schedule()

        await session.execute(
            update(CustomerIntegrations)
            .where(
                and_(
                    CustomerIntegrations.customer_code == customer_code,
                    CustomerIntegrations.integration_service_name == INTEGRATION_NAME,
                ),
            )
            .values(deployed=True),
        )
        await session.commit()
    except Exception as exc:
        detail = getattr(exc, "detail", None) or str(exc)
        logger.error(f"Acronis provisioning failed for customer {customer_code}: {detail}. Rolling back.")
        await session.rollback()
        failures = await rollback.run()
        message = f"Acronis deployment failed and was rolled back: {detail}"
        if failures:
            message += " Some resources could not be removed automatically: " + "; ".join(failures) + "."
        raise HTTPException(status_code=getattr(exc, "status_code", 500), detail=message)

    return ProvisionAcronisResponse(success=True, message="Acronis integration provisioned successfully.")
