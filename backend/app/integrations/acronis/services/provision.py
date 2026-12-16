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
from grafana_client.client import GrafanaClientError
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
from app.integrations.acronis.services.collection_cursor import start_over
from app.integrations.models.customer_integration_settings import CustomerIntegrations
from app.integrations.models.customer_integration_settings import (
    CustomerIntegrationsMeta,
)
from app.integrations.routes import create_integration_meta
from app.integrations.schema import CustomerIntegrationsMetaSchema
from app.utils import get_connector_attribute
from app.utils import get_customer_default_settings_attribute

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


def utcnow() -> datetime:
    return datetime.utcnow()


async def _customer_name(customer_code: str, session: AsyncSession) -> str:
    return (await get_customer(customer_code, session)).customer.customer_name


async def _grafana_org_id(customer_code: str, session: AsyncSession) -> int:
    return (await get_customer_meta(customer_code, session)).customer_meta.customer_meta_grafana_org_id


async def _dashboard_links(session: AsyncSession) -> dict:
    """Where the dashboards' links go: the deployment's Grafana, from the customer provisioning
    defaults, in place of the `https://grafana.company.local` every dashboard names (Office365's Deploy
    does the same). Not set, the links are left as they are."""
    grafana_url = await get_customer_default_settings_attribute(column_name="grafana_url", session=session)
    return {"grafana_url": grafana_url.rstrip("/")} if grafana_url else {}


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

    Same contract as AWS's and Office365's: one failing undo never stops the rest, and what is left
    over is reported so the operator can remove it. Why an undo failed goes to the log only.
    """

    def __init__(self):
        self._steps: List[tuple] = []

    @property
    def created(self) -> bool:
        return bool(self._steps)

    def add(self, description: str, undo: Callable[[], Awaitable]) -> None:
        self._steps.append((description, undo))

    async def run(self) -> List[str]:
        """Undo every step; returns the descriptions of what could not be removed."""
        left = []
        for description, undo in reversed(self._steps):
            try:
                logger.info(f"Rolling back: {description}")
                await undo()
            except Exception as exc:  # noqa: BLE001
                logger.error(f"Could not roll back {description}: {getattr(exc, 'detail', None) or exc}")
                left.append(description)
        return left


def _deploy_failure_status(exc: Exception) -> int:
    """The status a failed Deploy answers with: never a 401 or 403, whoever raised it.

    An `HTTPException` keeps its status (CoPilot's own refusals, and the Graylog helpers, which wrap
    Graylog's failures as 500). Any other exception is a 502: grafana_client's errors carry Grafana's
    own status, and a Grafana 401 passed on as CoPilot's would sign the analyst out (the frontend reads
    a 401 from CoPilot's API as the session ending).
    """
    if isinstance(exc, HTTPException) and exc.status_code not in (401, 403):
        return exc.status_code
    return 502


def _deploy_failure_message(step: str, exc: Exception, created: bool, left: List[str]) -> str:
    """What the browser is told about a failed Deploy: the step, and what is left over.

    Never what Graylog, Grafana or the database said: their texts can name internal hosts, ports and
    SQL. That goes to the log. Grafana refusing CoPilot's credentials is said, since it is what the
    operator has to fix, and only on grafana_client's own error: CoPilot's Graylog and Grafana helpers
    answer their failures as a 500, and the datasource step also asks the indexer, whose refusal
    carries a 401 too. What is left over is this customer's: the shared `acronis` alert source and the
    collection job stay by design.
    """
    message = f"Acronis deployment failed while {step}"
    if isinstance(exc, GrafanaClientError) and exc.status_code in (401, 403):
        message += ": Grafana refused CoPilot's credentials"
    message += "."
    if not created:
        return message + " Nothing was created."
    if left:
        return message + (
            " Everything else it had created for this customer was removed; these could not be and must be deleted by hand: "
            + "; ".join(left)
            + "."
        )
    return message + " Everything it had created for this customer was removed."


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
    step = "reading the customer's Grafana organization"  # what is under way, for the failure message

    try:
        # Read before anything is created: a customer never provisioned leaves nothing to roll back.
        org_id = await _grafana_org_id(customer_code, session)

        step = "creating the Graylog index set"
        index_set_id = (await create_index_set(customer_code, session)).data.id
        rollback.add(f"Graylog index set {index_set_id}", lambda: delete_index_by_id(index_id=index_set_id))

        step = "creating the Graylog stream"
        stream_id = (await create_event_stream(customer_code, index_set_id, session)).data.stream_id
        rollback.add(f"Graylog stream {stream_id}", lambda: delete_stream(stream_id=stream_id))
        step = "starting the Graylog stream"
        await start_stream(stream_id=stream_id)

        step = "creating the Grafana datasource"
        datasource_uid = (await create_grafana_datasource(customer_code, session)).datasource.uid
        rollback.add(
            f"Grafana datasource {datasource_uid}",
            lambda: delete_grafana_datasource(organization_id=org_id, datasource_uid=datasource_uid),
        )

        step = "creating the Grafana folder"
        folder_id = (await create_grafana_folder(organization_id=org_id, folder_title=LABEL)).id
        # Deleting the folder deletes the dashboards in it.
        rollback.add(f"Grafana folder {folder_id}", lambda: delete_folder(org_id, folder_id))
        step = "provisioning the Grafana dashboards"
        dashboards = await provision_dashboards(
            DashboardProvisionRequest(
                dashboards=[dashboard.name for dashboard in AcronisDashboard],
                organizationId=org_id,
                folderId=folder_id,
                datasourceUid=datasource_uid,
                **await _dashboard_links(session),
            ),
        )
        if not dashboards.success:
            raise HTTPException(status_code=502, detail="Grafana did not take every Acronis dashboard.")

        step = "adding the acronis alert source"
        await ensure_acronis_alert_source()

        # Written before the integration is flagged as deployed: the UI hides Deploy once it is.
        step = "storing the integration's metadata"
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

        step = "scheduling the collection"
        if schedule is not None:
            await schedule()

        # The index set is new: the customer's collection starts again from the last day, and the run
        # says so once a day no longer reaches back to the Deploy.
        step = "marking the integration deployed"
        await start_over(session, customer_code, deployed_at=utcnow())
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
        logger.error(
            f"Acronis provisioning failed for customer {customer_code} while {step} ({type(exc).__name__}): {detail}. Rolling back.",
        )
        await session.rollback()
        left = await rollback.run()
        raise HTTPException(
            status_code=_deploy_failure_status(exc),
            detail=_deploy_failure_message(step, exc, created=rollback.created, left=left),
        )

    return ProvisionAcronisResponse(success=True, message="Acronis integration provisioned successfully.")
