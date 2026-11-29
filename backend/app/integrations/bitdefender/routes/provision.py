from typing import Dict
from typing import Tuple

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Request
from fastapi import Security
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)
from app.db.db_session import get_db
from app.integrations.bitdefender.schema.provision import BitdefenderCustomerDetails
from app.integrations.bitdefender.schema.provision import BitdefenderPushSettingsRequest
from app.integrations.bitdefender.schema.provision import (
    BitdefenderPushSettingsResponse,
)
from app.integrations.bitdefender.schema.provision import ProvisionBitdefenderAuthKeys
from app.integrations.bitdefender.schema.provision import ProvisionBitdefenderRequest
from app.integrations.bitdefender.schema.provision import ProvisionBitdefenderResponse
from app.integrations.bitdefender.services.provision import provision_bitdefender
from app.integrations.bitdefender.services.provision import send_push_settings
from app.integrations.routes import find_customer_integration
from app.integrations.routes import get_customer_integrations_by_customer_code
from app.integrations.schema import CustomerIntegrations
from app.integrations.schema import CustomerIntegrationsResponse
from app.middleware.customer_access import customer_access_handler

integration_bitdefender_router = APIRouter()

BITDEFENDER_INTEGRATION_NAME = "BitDefender"


async def get_customer_integration_response(
    customer_code: str,
    session: AsyncSession,
) -> CustomerIntegrationsResponse:
    """
    Retrieves the integration response for a customer.

    Args:
        customer_code (str): The code of the customer.
        session (AsyncSession): The async session object for database operations.

    Returns:
        CustomerIntegrationsResponse: The integration response for the customer.

    Raises:
        HTTPException: If the customer integration settings are not found.
    """
    customer_integration_response = await get_customer_integrations_by_customer_code(
        customer_code,
        session,
    )
    if customer_integration_response.available_integrations == []:
        raise HTTPException(
            status_code=404,
            detail="Customer integration settings not found.",
        )
    return customer_integration_response


def extract_bitdefender_auth_keys(
    customer_integration: CustomerIntegrations,
) -> Dict[str, str]:
    """
    Extracts the authentication keys for Bitdefender integration from the given customer integration.

    Args:
        customer_integration (CustomerIntegrations): The customer integration object.

    Returns:
        Dict[str, str]: A dictionary containing the authentication keys for Bitdefender integration.

    Raises:
        HTTPException: If no authentication keys are found for Bitdefender integration.
    """
    bitdefender_auth_keys = {}
    for subscription in customer_integration.integration_subscriptions:
        if subscription.integration_service.service_name == BITDEFENDER_INTEGRATION_NAME:
            for auth_key in subscription.integration_auth_keys:
                bitdefender_auth_keys[auth_key.auth_key_name] = auth_key.auth_value
    if not bitdefender_auth_keys:
        raise HTTPException(
            status_code=404,
            detail="No auth keys found for Bitdefender integration. Please create auth keys for Bitdefender integration.",
        )
    return bitdefender_auth_keys


def parse_bitdefender_auth_keys(auth_keys: Dict[str, str]) -> ProvisionBitdefenderAuthKeys:
    """Validate the stored auth keys, naming each bad field without echoing any value."""
    try:
        return ProvisionBitdefenderAuthKeys(**auth_keys)
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(str(part) for part in error['loc']) or 'auth keys'}: {error['msg']}" for error in e.errors())
        raise HTTPException(status_code=400, detail=f"The Bitdefender integration's auth keys are not valid: {problems}")


async def load_bitdefender_integration(
    customer_code: str,
    session: AsyncSession,
) -> Tuple[CustomerIntegrations, ProvisionBitdefenderAuthKeys]:
    """The customer's Bitdefender integration and its validated auth keys (404 when there is none)."""
    customer_integration = await find_customer_integration(
        customer_code,
        BITDEFENDER_INTEGRATION_NAME,
        await get_customer_integration_response(customer_code, session),
    )
    if customer_integration is None:
        raise HTTPException(status_code=404, detail=f"No Bitdefender integration found for customer {customer_code}.")
    return customer_integration, parse_bitdefender_auth_keys(extract_bitdefender_auth_keys(customer_integration))


@integration_bitdefender_router.post(
    "/provision",
    response_model=ProvisionBitdefenderResponse,
    description=(
        "Provision Bitdefender integration for a customer: the Graylog input, stream and index set, the Grafana "
        "dashboards and the connector's compose file. GravityZone's push settings are sent afterwards, by /push-settings."
    ),
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def provision_bitdefender_route(
    provision_bitdefender_request: ProvisionBitdefenderRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ProvisionBitdefenderResponse:
    """
    Provisions Bitdefender integration for a customer.

    Args:
        provision_bitdefender_request (ProvisionBitdefenderRequest): The request object containing the necessary information for provisioning.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        ProvisionBitdefenderResponse: The response object containing the result of the provisioning.
    """
    # The customer is named in the body, where no route dependency can reach it.
    await customer_access_handler.enforce_customer_access(current_user, provision_bitdefender_request.customer_code, session)

    customer_integration, auth_keys = await load_bitdefender_integration(provision_bitdefender_request.customer_code, session)

    return await provision_bitdefender(
        customer_details=BitdefenderCustomerDetails(
            customer_code=provision_bitdefender_request.customer_code,
            customer_name=customer_integration.customer_name,
            protocal_type="Tcp",
            syslog_port=int(auth_keys.GRAYLOG_PORT),
            hot_data_retention=provision_bitdefender_request.hot_data_retention,
            index_replicas=provision_bitdefender_request.index_replicas,
        ),
        keys=auth_keys,
        session=session,
    )


@integration_bitdefender_router.post(
    "/push-settings",
    response_model=BitdefenderPushSettingsResponse,
    description=(
        "Send the push settings to the customer's GravityZone, so that it pushes events to the Bitdefender connector. "
        "GravityZone checks the connector first: run this once the connector container is running and reachable. "
        "Sending again is safe; it replaces the account's push settings."
    ),
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        # It acts with the customer's GravityZone credentials.
        Depends(refuse_talon_service_account_dependency),
    ],
)
async def push_settings_route(
    body: BitdefenderPushSettingsRequest,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> BitdefenderPushSettingsResponse:
    # The customer is named in the body, where no route dependency can reach it.
    await customer_access_handler.enforce_customer_access(current_user, body.customer_code, session)

    customer_integration, auth_keys = await load_bitdefender_integration(body.customer_code, session)
    if not customer_integration.deployed:
        raise HTTPException(
            status_code=409,
            detail="Deploy the Bitdefender integration first: the push settings point GravityZone at the connector it sets up.",
        )

    actor_user_id, actor_username = current_user.id, current_user.username
    # GravityZone can take tens of seconds to answer: hold no database connection meanwhile.
    await session.close()
    return await send_push_settings(
        customer_code=body.customer_code,
        integration_id=customer_integration.id,
        keys=auth_keys,
        actor_user_id=actor_user_id,
        actor_username=actor_username,
        request=request,
    )
