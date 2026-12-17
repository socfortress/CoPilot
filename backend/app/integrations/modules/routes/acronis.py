from typing import Optional

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Security
from loguru import logger
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import User
from app.auth.routes.auth import AuthHandler
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)
from app.db.db_session import get_db
from app.integrations.models.customer_integration_settings import CustomerIntegrations
from app.integrations.modules.schema.acronis import AcronisAuthKeys
from app.integrations.modules.schema.acronis import CollectAcronis
from app.integrations.modules.schema.acronis import InvokeAcronisRequest
from app.integrations.modules.schema.acronis import InvokeAcronisResponse
from app.integrations.modules.services.acronis import AcronisModuleError
from app.integrations.modules.services.acronis import collection_lock
from app.integrations.modules.services.acronis import collection_running
from app.integrations.modules.services.acronis import post_to_copilot_acronis_module
from app.integrations.routes import find_customer_integration
from app.integrations.utils.utils import extract_auth_keys
from app.integrations.utils.utils import get_customer_integration_response
from app.middleware.customer_access import customer_access_handler
from app.utils import get_connector_attribute

module_acronis_router = APIRouter()

INTEGRATION_NAME = "Acronis"

# What a failed collection answers: fixed texts, or names of fields and keys. Never an exception's
# own text, which can carry SQL, hosts or a credential's end; that goes to the log.
NO_INTEGRATION = "The customer has no Acronis integration."
NO_AUTH_KEYS = "The customer's Acronis integration has no auth keys."
INVALID_AUTH_KEYS = "The customer's Acronis auth keys are not valid: {}."
MISSING_SETTINGS = "CoPilot's connectors are missing settings the collection needs: {}."
UNEXPECTED = "The Acronis collection failed unexpectedly; the reason is in CoPilot's log."
ALREADY_RUNNING = "A collection of this customer's Acronis events is under way or has just ended. Try again later."


async def get_acronis_auth_keys(customer_integration) -> AcronisAuthKeys:
    return AcronisAuthKeys(**extract_auth_keys(customer_integration, service_name=INTEGRATION_NAME))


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


async def _acronis_integration(customer_code: str, session: AsyncSession) -> Optional[CustomerIntegrations]:
    try:
        customer_integration_response = await get_customer_integration_response(customer_code, session)
    except HTTPException as exc:
        if exc.status_code == 404:  # the customer has no integration at all
            return None
        raise
    return await find_customer_integration(customer_code, INTEGRATION_NAME, customer_integration_response)


def _fields(exc: ValidationError) -> str:
    # The names of the fields only: an error's input can be a credential.
    return ", ".join(sorted({str(error["loc"][0]) for error in exc.errors() if error.get("loc")}))


def _failed(customer_code: str, message: str) -> InvokeAcronisResponse:
    logger.error(f"Acronis collection failed for {customer_code}: {message}")
    return InvokeAcronisResponse(success=False, message=message)


async def collect_acronis_for_customer(acronis_request: InvokeAcronisRequest, session: AsyncSession) -> InvokeAcronisResponse:
    """
    Collect one customer's Acronis EDR incidents and alerts.

    No access check here: the scheduler calls this for every customer with the integration, and
    the route below checks its caller first. It never raises: a failure is `success=False` with a
    message that can be shown (see the texts above).
    """
    customer_code = acronis_request.customer_code
    try:
        customer_integration = await _acronis_integration(customer_code, session)
        if customer_integration is None:
            return _failed(customer_code, NO_INTEGRATION)
        try:
            auth_keys = await get_acronis_auth_keys(customer_integration)
        except HTTPException:  # extract_auth_keys: none stored for Acronis
            return _failed(customer_code, NO_AUTH_KEYS)
        except ValidationError as exc:
            return _failed(customer_code, INVALID_AUTH_KEYS.format(_fields(exc)))
        try:
            collect_acronis_data = await get_collect_acronis_data(acronis_request, session, auth_keys)
        except ValidationError as exc:
            return _failed(customer_code, MISSING_SETTINGS.format(_fields(exc)))
        logger.info(f"Collecting Acronis events for {customer_code}")
        counts = await post_to_copilot_acronis_module(data=collect_acronis_data)
        return InvokeAcronisResponse(
            success=True,
            message="Acronis events collected successfully.",
            incidents=counts["incidents"],
            detections=counts["detections"],
            alerts=counts["alerts"],
        )
    except AcronisModuleError as exc:
        return _failed(customer_code, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Acronis collection failed for {customer_code} ({type(exc).__name__}): {exc}")
        return InvokeAcronisResponse(success=False, message=UNEXPECTED)


@module_acronis_router.post(
    "",
    response_model=InvokeAcronisResponse,
    description="Invoke the Acronis module.",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        # It acts with the customer's Acronis credentials.
        Depends(refuse_talon_service_account_dependency),
    ],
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
    # Also while the module may still be collecting a request CoPilot stopped waiting for.
    if collection_running(acronis_request.customer_code):
        raise HTTPException(status_code=409, detail=ALREADY_RUNNING)
    async with collection_lock(acronis_request.customer_code):
        return await collect_acronis_for_customer(acronis_request, session)
