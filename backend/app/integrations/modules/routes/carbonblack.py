from fastapi import APIRouter
from fastapi import Depends
from fastapi import Security
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import User
from app.auth.routes.auth import AuthHandler
from app.db.db_session import get_db
from app.integrations.modules.schema.carbonblack import CarbonBlackAuthKeys
from app.integrations.modules.schema.carbonblack import CollectCarbonBlack
from app.integrations.modules.schema.carbonblack import InvokeCarbonBlackRequest
from app.integrations.modules.schema.carbonblack import InvokeCarbonBlackResponse
from app.integrations.modules.services.carbonblack import (
    post_to_copilot_carbonblack_module,
)
from app.integrations.routes import find_customer_integration
from app.integrations.utils.utils import extract_auth_keys
from app.integrations.utils.utils import get_customer_integration_response
from app.middleware.customer_access import customer_access_handler
from app.middleware.license import get_license
from app.utils import get_connector_attribute

module_carbonblack_router = APIRouter()


async def get_carbonblack_auth_keys(customer_integration) -> CarbonBlackAuthKeys:
    """
    Extract the Huntress authentication keys from the CustomerIntegration.

    Args:
        customer_integration (CustomerIntegration): The CustomerIntegration containing the
            Huntress authentication keys.

    Returns:
        CarbonBlackAuthKeys: The extracted Huntress authentication keys.
    """
    carbonblack_auth_keys = extract_auth_keys(
        customer_integration,
        service_name="CarbonBlack",
    )
    # Key names only: the values are the customer's CarbonBlack credentials.
    logger.info(f"CarbonBlack auth keys found: {sorted(carbonblack_auth_keys)}")

    return CarbonBlackAuthKeys(
        carbonblack_api_url=carbonblack_auth_keys["API_URL"],
        carbonblack_api_key=carbonblack_auth_keys["API_KEY"],
        carbonblack_api_id=carbonblack_auth_keys["API_ID"],
        carbonblack_org_key=carbonblack_auth_keys["ORGANIZATION_KEY"],
    )


async def get_collect_carbonblack_data(carbonblack_request, session, auth_keys):
    return CollectCarbonBlack(
        integration="carbonblack",
        customer_code=carbonblack_request.customer_code,
        graylog_host=await get_connector_attribute(
            connector_name="Event Shipper",
            column_name="connector_url",
            session=session,
        ),
        graylog_port=await get_connector_attribute(
            connector_name="Event Shipper",
            column_name="connector_extra_data",
            session=session,
        ),
        carbonblack_api_url=auth_keys.carbonblack_api_url,
        carbonblack_api_key=auth_keys.carbonblack_api_key,
        carbonblack_api_id=auth_keys.carbonblack_api_id,
        carbonblack_org_key=auth_keys.carbonblack_org_key,
        time_range=getattr(auth_keys, "time_range", "-15m"),
    )


async def collect_carbonblack_for_customer(
    carbonblack_request: InvokeCarbonBlackRequest,
    session: AsyncSession,
) -> InvokeCarbonBlackResponse:
    """
    Pull down CarbonBlack Events.

    No access check here: the scheduler calls this for every customer with the integration, and
    the route below checks its caller first.
    """
    try:
        customer_integration_response = await get_customer_integration_response(
            carbonblack_request.customer_code,
            session,
        )

        customer_integration = await find_customer_integration(
            carbonblack_request.customer_code,
            carbonblack_request.integration_name,
            customer_integration_response,
        )

        auth_keys = await get_carbonblack_auth_keys(customer_integration)

        collect_carbonblack_data = await get_collect_carbonblack_data(carbonblack_request, session, auth_keys)

        license = await get_license(session)

        await post_to_copilot_carbonblack_module(data=collect_carbonblack_data, license_key=license.license_key)

    except Exception as e:
        logger.error(f"Error during DB session: {str(e)}")
        return InvokeCarbonBlackResponse(success=False, message=str(e))

    return InvokeCarbonBlackResponse(success=True, message="CarbonBlack Events collected successfully.")


@module_carbonblack_router.post(
    "",
    response_model=InvokeCarbonBlackResponse,
    description="Invoke the CarbonBlack module.",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def collect_carbonblack_route(
    carbonblack_request: InvokeCarbonBlackRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> InvokeCarbonBlackResponse:
    """Pull down CarbonBlack Events."""
    # The customer is named in the body, where no route dependency can reach it: checked before the
    # stored credentials are read.
    await customer_access_handler.enforce_customer_access(current_user, carbonblack_request.customer_code, session)
    return await collect_carbonblack_for_customer(carbonblack_request, session)
