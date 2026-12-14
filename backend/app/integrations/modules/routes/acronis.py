from fastapi import APIRouter
from fastapi import Depends
from fastapi import Security
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import User
from app.auth.routes.auth import AuthHandler
from app.db.db_session import get_db
from app.integrations.modules.schema.acronis import AcronisAuthKeys
from app.integrations.modules.schema.acronis import CollectAcronis
from app.integrations.modules.schema.acronis import InvokeAcronisRequest
from app.integrations.modules.schema.acronis import InvokeAcronisResponse
from app.integrations.modules.services.acronis import post_to_copilot_acronis_module
from app.integrations.routes import find_customer_integration
from app.integrations.utils.utils import extract_auth_keys
from app.integrations.utils.utils import get_customer_integration_response
from app.middleware.customer_access import customer_access_handler
from app.utils import get_connector_attribute

module_acronis_router = APIRouter()


async def get_acronis_auth_keys(customer_integration) -> AcronisAuthKeys:
    return AcronisAuthKeys(**extract_auth_keys(customer_integration, service_name="Acronis"))


async def get_collect_acronis_data(
    acronis_request: InvokeAcronisRequest,
    session: AsyncSession,
    auth_keys: AcronisAuthKeys,
) -> CollectAcronis:
    return CollectAcronis(
        integration="acronis",
        customer_code=acronis_request.customer_code,
        graylog_host=await get_connector_attribute(connector_name="Event Shipper", column_name="connector_url", session=session),
        graylog_port=await get_connector_attribute(connector_name="Event Shipper", column_name="connector_extra_data", session=session),
        wazuh_indexer_host=await get_connector_attribute(connector_id=1, column_name="connector_url", session=session),
        wazuh_indexer_username=await get_connector_attribute(connector_id=1, column_name="connector_username", session=session),
        wazuh_indexer_password=await get_connector_attribute(connector_id=1, column_name="connector_password", session=session),
        base_url=auth_keys.BASE_URL,
        client_id=auth_keys.CLIENT_ID,
        client_secret=auth_keys.CLIENT_SECRET.get_secret_value(),
        time_range=acronis_request.time_range,
    )


async def collect_acronis_for_customer(acronis_request: InvokeAcronisRequest, session: AsyncSession) -> InvokeAcronisResponse:
    """
    Collect one customer's Acronis EDR incidents and alerts.

    No access check here: the scheduler calls this for every customer with the integration, and
    the route below checks its caller first.
    """
    try:
        customer_integration_response = await get_customer_integration_response(acronis_request.customer_code, session)
        customer_integration = await find_customer_integration(
            acronis_request.customer_code,
            acronis_request.integration_name,
            customer_integration_response,
        )
        auth_keys = await get_acronis_auth_keys(customer_integration)
        collect_acronis_data = await get_collect_acronis_data(acronis_request, session, auth_keys)
        logger.info(f"Collecting Acronis events for {acronis_request.customer_code}")
        counts = await post_to_copilot_acronis_module(data=collect_acronis_data)
    except Exception as e:
        logger.error(f"Acronis collection failed for {acronis_request.customer_code}: {e}")
        return InvokeAcronisResponse(success=False, message=str(e))

    return InvokeAcronisResponse(
        success=True,
        message="Acronis events collected successfully.",
        incidents=counts.get("incidents"),
        detections=counts.get("detections"),
        alerts=counts.get("alerts"),
    )


@module_acronis_router.post(
    "",
    response_model=InvokeAcronisResponse,
    description="Invoke the Acronis module.",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def collect_acronis_route(
    acronis_request: InvokeAcronisRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> InvokeAcronisResponse:
    """Collect one customer's Acronis EDR incidents and alerts."""
    # The customer is named in the body, where no route dependency can reach it: checked before the
    # stored credentials are read.
    await customer_access_handler.enforce_customer_access(current_user, acronis_request.customer_code, session)
    return await collect_acronis_for_customer(acronis_request, session)
