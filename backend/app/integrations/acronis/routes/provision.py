from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Security
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import User
from app.auth.routes.auth import AuthHandler
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)
from app.db.db_session import get_db
from app.integrations.acronis.schema.provision import ProvisionAcronisRequest
from app.integrations.acronis.schema.provision import ProvisionAcronisResponse
from app.integrations.acronis.services.provision import provision_acronis
from app.integrations.routes import find_customer_integration
from app.integrations.utils.utils import get_customer_integration_response
from app.middleware.customer_access import customer_access_handler
from app.schedulers.models.scheduler import CreateSchedulerRequest
from app.schedulers.scheduler import add_scheduler_jobs
from app.schedulers.scheduler import get_scheduler_instance

integration_acronis_provision_scheduler_router = APIRouter()


@integration_acronis_provision_scheduler_router.post(
    "/provision",
    response_model=ProvisionAcronisResponse,
    description="Provision an Acronis integration.",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        # It creates Graylog and Grafana objects and starts collecting with the customer's credentials.
        Depends(refuse_talon_service_account_dependency),
    ],
)
async def provision_acronis_route(
    provision_acronis_request: ProvisionAcronisRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ProvisionAcronisResponse:
    """Deploy the Acronis integration for a customer and schedule its collection."""
    # The customer is named in the body, where no route dependency can reach it.
    await customer_access_handler.enforce_customer_access(current_user, provision_acronis_request.customer_code, session)
    # The customer must have an Acronis integration: any other integration passes the lookup, and a
    # Deploy then would create everything and mark nothing deployed.
    customer_integration_response = await get_customer_integration_response(provision_acronis_request.customer_code, session)
    if await find_customer_integration(provision_acronis_request.customer_code, "Acronis", customer_integration_response) is None:
        raise HTTPException(status_code=404, detail="The customer has no Acronis integration.")

    async def schedule():
        # One job collects every deployed customer, so it is never removed by a rollback: with no
        # customer deployed it collects nothing. The first Deploy creates it; after that it is left as
        # it is: a Deploy for one customer must not change how often every customer is collected, nor
        # start a job an admin paused (it is admin-only in the Scheduler).
        if (await get_scheduler_instance()).get_job("invoke_acronis_integration_collect") is not None:
            return
        await add_scheduler_jobs(
            CreateSchedulerRequest(
                function_name="invoke_acronis_integration_collect",
                time_interval=provision_acronis_request.time_interval,
                job_id="invoke_acronis_integration_collect",
            ),
        )

    return await provision_acronis(provision_acronis_request, session, schedule=schedule)
