from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Query
from fastapi import Request
from fastapi import Security
from loguru import logger
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.active_response.services.sysmon_stats.sharing import on_customer_deleted
from app.agents.services.agent_rows import release_customer_files
from app.attack_surface.services import offboarding
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)

# App specific imports
from app.customers.schema.customers import AgentModel
from app.customers.schema.customers import AgentsResponse
from app.customers.schema.customers import CustomerFullResponse
from app.customers.schema.customers import CustomerMetaOut
from app.customers.schema.customers import CustomerMetaRequestBody
from app.customers.schema.customers import CustomerMetaResponse
from app.customers.schema.customers import CustomerOut
from app.customers.schema.customers import CustomerRequestBody
from app.customers.schema.customers import CustomerResponse
from app.customers.schema.customers import CustomersResponse
from app.customers.schema.customers import DeleteCustomerResponse
from app.customers.schema.section_status import CustomerSectionStatusResponse
from app.customers.services.section_status import get_section_status
from app.db.db_session import get_db
from app.db.universal_models import Agents
from app.db.universal_models import Customers
from app.db.universal_models import CustomersMeta
from app.healthchecks.agents.schema.agents import AgentHealthCheckResponse
from app.healthchecks.agents.schema.agents import TimeCriteriaModel
from app.healthchecks.agents.schema.unhealthy_delete import HealthcheckSource
from app.healthchecks.agents.schema.unhealthy_delete import UnhealthyAgentsDeleteRequest
from app.healthchecks.agents.schema.unhealthy_delete import (
    UnhealthyAgentsDeleteResponse,
)
from app.healthchecks.agents.schema.unhealthy_delete import (
    UnhealthyAgentsPreviewRequest,
)
from app.healthchecks.agents.schema.unhealthy_delete import (
    UnhealthyAgentsPreviewResponse,
)
from app.healthchecks.agents.services.agents import velociraptor_agents_healthcheck
from app.healthchecks.agents.services.agents import wazuh_agents_healthcheck
from app.healthchecks.agents.services.unhealthy_delete import delete_unhealthy_agents
from app.healthchecks.agents.services.unhealthy_delete import preview_unhealthy_agents
from app.middleware.customer_access import customer_access_handler
from app.middleware.customer_access import verify_customer_code_access
from app.middleware.license import get_license_seat_allowance
from app.middleware.license import is_feature_enabled
from app.middleware.search_query import SearchParams
from app.middleware.search_query import apply_search_limit
from app.middleware.search_query import search_query

customers_router = APIRouter()


async def verify_unique_customer_code(
    session: AsyncSession,
    customer: CustomerRequestBody,
):
    """
    Verifies if the given customer code is unique in the database.

    Args:
        session (AsyncSession): The database session.
        customer (CustomerRequestBody): The customer data to be verified.

    Raises:
        HTTPException: If a customer with the same customer code already exists in the database.
    """
    stmt = select(Customers).filter(Customers.customer_code == customer.customer_code)
    result = await session.execute(stmt)
    existing_customer = result.scalars().first()
    if existing_customer:
        raise HTTPException(
            status_code=400,
            detail="Customer with this customer_code already exists",
        )


# async def mssp_license_check(session: AsyncSession):
#     """
#     Check if the current number of provisioned customers is within the allowed range based on the MSSP license type.
#     Customer 0 is free, 1-5 customers require an "MSSP 1-5" license, and 6-10 customers require an "MSSP 6-10" license.

#     Args:
#         session (AsyncSession): The database session.

#     Raises:
#         HTTPException: If the MSSP is not allowed to provision more customers.
#     """
#     # Select all customers to check the number of provisioned customers
#     stmt = select(Customers)
#     result = await session.execute(stmt)
#     customers = result.scalars().all()
#     provisioned_customers = len(customers)
#     logger.info(f"Provisioned customers: {provisioned_customers}")

#     if 1 <= provisioned_customers <= 5:
#         # Check the license of the MSSP if the number of provisioned customers is between 1 and 5
#         try:
#             await is_feature_enabled(
#                 "MSSP 5",
#                 session,
#                 message="You have reached the maximum number of customers allowed for your license type. Please upgrade your license to provision more customers.",
#             )
#         except HTTPException as e:
#             if e.status_code == 400:
#                 # If MSSP 1-5 license check fails, check for MSSP 6-10 or MSSP Unlimited license
#                 try:
#                     await is_feature_enabled(
#                         "MSSP 10",
#                         session,
#                         message="You have reached the maximum number of customers allowed for your license type. Please upgrade your license to provision more customers.",
#                     )
#                 except HTTPException as e2:
#                     if e2.status_code == 400:
#                         await is_feature_enabled(
#                             "MSSP Unlimited",
#                             session,
#                             message="You have reached the maximum number of customers allowed for your license type. Please upgrade your license to provision more customers.",
#                         )
#                     else:
#                         raise e2
#             else:
#                 raise e
#     elif 6 <= provisioned_customers <= 10:
#         # Check the license of the MSSP if the number of provisioned customers is between 6 and 10
#         await is_feature_enabled(
#             "MSSP 10",
#             session,
#             message="You have reached the maximum number of customers allowed for your license type. Please upgrade your license to provision more customers.",
#         )
#     elif provisioned_customers > 10:
#         await is_feature_enabled(
#             "MSSP Unlimited",
#             session,
#             message="You have reached the maximum number of customers allowed for your license type. Please upgrade your license to provision more customers.",
#         )


async def mssp_license_check(session: AsyncSession):
    """
    Check if the current number of provisioned customers is within the allowed range based on the MSSP license type.
    - First customer is free (no license check)
    - Preferred: numeric "MSSP Seats" allowance (supports stacked seat packs, e.g. two MSSP 10 packs -> 20 seats)
      and "MSSP Unlimited" (no limit).
    - Legacy fallback (licenses provisioned before seat packs): boolean MSSP tiers
      - MSSP 10: Up to 10 customers (0-9 current customers)
      - MSSP 5: Up to 5 customers (0-4 current customers)
    """
    stmt = select(Customers)
    result = await session.execute(stmt)
    customers = result.scalars().all()
    provisioned_customers = len(customers)
    logger.info(f"Provisioned customers: {provisioned_customers}")

    # Skip license check for first customer
    if provisioned_customers == 0:
        return

    error_message = "You have reached the maximum number of customers allowed for your license type. Please upgrade your license to provision more customers."

    # Preferred path: numeric seat allowance. None means this license predates
    # seat packs, so fall through to the legacy boolean tier ladder below.
    seat_allowance = await get_license_seat_allowance(session)
    if seat_allowance is not None:
        if provisioned_customers < seat_allowance:
            return
        raise HTTPException(
            status_code=400,
            detail=(
                f"You have reached your licensed customer limit ({provisioned_customers}/{int(seat_allowance)} seats). "
                "Please purchase additional MSSP seats to provision more customers."
            ),
        )

    # Try most permissive license first
    try:
        await is_feature_enabled("MSSP Unlimited", session, message=error_message)
        return  # License check passed
    except HTTPException as e:
        if e.status_code != 400:
            raise e

    # Check MSSP 10 license - adding new customer must not exceed 10
    if provisioned_customers < 10:
        try:
            await is_feature_enabled("MSSP 10", session, message=error_message)
            return  # License check passed
        except HTTPException as e:
            if e.status_code != 400:
                raise e

    # Check MSSP 5 license - adding new customer must not exceed 5
    if provisioned_customers < 5:
        try:
            await is_feature_enabled("MSSP 5", session, message=error_message)
            return  # License check passed
        except HTTPException as e:
            if e.status_code != 400:
                raise e

    raise HTTPException(status_code=400, detail=error_message)


@customers_router.post(
    "",
    response_model=CustomerResponse,
    description="Create a new customer",
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
)
async def create_customer(
    customer: CustomerRequestBody,
    session: AsyncSession = Depends(get_db),
) -> CustomerResponse:
    """
    Create a new customer.

    Args:
        customer (CustomerRequestBody): The customer data to be created.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        CustomerResponse: The response containing the created customer data.

    Raises:
        None
    """
    await mssp_license_check(session)
    await verify_unique_customer_code(session, customer)
    logger.info(f"Creating new customer: {customer}")
    new_customer = Customers(**customer.model_dump())
    session.add(new_customer)
    await session.commit()
    return CustomerResponse(
        customer=CustomerOut.model_validate(customer),
        success=True,
        message="Customer created successfully",
    )


@customers_router.get(
    "",
    response_model=CustomersResponse,
    description="Get all customers",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_customers(
    search_params: SearchParams = Depends(search_query),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> CustomersResponse:
    """
    Fetches customers from the database.

    ``search``/``limit`` (see ``search_query``) narrow the result to customers whose
    code or name contains the string and cap the count — so the global search palette
    never pulls the whole customer list to filter client-side.

    The result is scoped to the caller's customer access, which makes this the source
    of truth for every customer picker in the UI: an analyst assigned to one customer
    cannot pick, or even see, another one.

    Args:
        session (AsyncSession): The async session object used to interact with the database.

    Returns:
        CustomersResponse: The response containing the list of customers fetched successfully.
    """
    logger.info(f"Fetching customers (search={search_params.search or 'none'})")

    query = apply_search_limit(select(Customers), search_params, Customers.customer_code, Customers.customer_name)
    query = await customer_access_handler.filter_query_by_customer_access(
        current_user,
        session,
        query,
        Customers.customer_code,
    )
    # `is_provisioned` used to cost a second statement that read the whole
    # customers_meta table just to build a set of codes. Measured (#1072 level 2),
    # every statement on this deployment costs ~135ms regardless of what it does,
    # so the saving is a round-trip, not a table scan — folded into the same query
    # as a correlated EXISTS.
    provisioned = (
        select(CustomersMeta.customer_code).where(CustomersMeta.customer_code == Customers.customer_code).exists().label("is_provisioned")
    )

    result = await session.execute(query.add_columns(provisioned))

    customers_list = []
    for customer, is_provisioned in result.all():
        customer_data = CustomerOut.model_validate(customer)
        customer_data.is_provisioned = bool(is_provisioned)
        customers_list.append(customer_data)

    return CustomersResponse(
        customers=customers_list,
        success=True,
        message="Customers fetched successfully",
    )


@customers_router.get(
    "/{customer_code}",
    response_model=CustomerResponse,
    description="Get customer by customer_code",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def get_customer(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
) -> CustomerResponse:
    """
    Get customer by customer_code.

    Args:
        customer_code (str): The code of the customer to retrieve.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        CustomerResponse: The response containing the customer data.

    Raises:
        HTTPException: If the customer with the specified code is not found.
    """
    logger.info(f"Fetching customer with customer_code: {customer_code}")

    # Asynchronous query to fetch customer
    result = await session.execute(
        select(Customers).filter(Customers.customer_code == customer_code),
    )
    customer = result.scalars().first()

    if not customer:
        raise HTTPException(
            status_code=404,
            detail=f"Customer with customer_code {customer_code} not found",
        )

    # Convert ORM object to Pydantic model
    customer_data = CustomerOut.model_validate(customer)
    return CustomerResponse(
        customer=customer_data,
        success=True,
        message="Customer fetched successfully",
    )


@customers_router.put(
    "/{customer_code}",
    response_model=CustomerResponse,
    description="Update customer by customer_code",
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
)
async def update_customer(
    customer_code: str,
    customer: CustomerRequestBody,
    session: AsyncSession = Depends(get_db),
) -> CustomerResponse:
    """
    Update a customer with the given customer_code.

    Args:
        customer_code (str): The code of the customer to be updated.
        customer (CustomerRequestBody): The updated customer data.
        session (AsyncSession, optional): The asynchronous database session. Defaults to Depends(get_db).

    Returns:
        CustomerResponse: The response containing the updated customer data.

    Raises:
        HTTPException: If the customer with the given customer_code is not found.
    """
    logger.info(f"Updating customer with customer_code: {customer_code}")

    # Asynchronous query to find the existing customer
    result = await session.execute(
        select(Customers).filter(Customers.customer_code == customer_code),
    )
    existing_customer = result.scalars().first()

    if not existing_customer:
        raise HTTPException(
            status_code=404,
            detail=f"Customer with customer_code {customer_code} not found",
        )

    # Update model instance with input data
    for key, value in customer.model_dump(exclude={"is_provisioned"}).items():
        setattr(existing_customer, key, value)

    await session.commit()  # Commit changes asynchronously

    return CustomerResponse(
        customer=CustomerOut.model_validate(customer),
        success=True,
        message="Customer updated successfully",
    )


# ! TODO - Add a check to ensure that the customer_code is not being used by any agents
@customers_router.delete(
    "/{customer_code}",
    response_model=DeleteCustomerResponse,
    description="Delete customer by customer_code",
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
)
async def delete_customer(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
) -> DeleteCustomerResponse:
    """
    Delete a customer by customer_code.

    Args:
        customer_code (str): The code of the customer to be deleted.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        DeleteCustomerResponse: The response containing the deletion status.

    Raises:
        HTTPException: If the customer with the given customer_code is not found or has associated users.
    """
    logger.info(f"Deleting customer with customer_code: {customer_code}")

    result = await session.execute(
        select(Customers).filter(Customers.customer_code == customer_code),
    )
    existing_customer = result.scalars().first()

    if not existing_customer:
        raise HTTPException(
            status_code=404,
            detail=f"Customer with customer_code {customer_code} not found",
        )

    try:
        # Its agents are left without a customer, and so are the files collected from them
        await release_customer_files(session, existing_customer.customer_code)
        # Its external scans go with the row: what copilot-easm and MinIO still hold of them would stay
        scanned = await offboarding.elsewhere(session, existing_customer.customer_code)

        # Delete the customer
        await session.delete(existing_customer)
        await session.flush()  # Flush to trigger any constraint violations
        await session.commit()  # Commit the transaction
        await session.close()  # Close the session
        offboarding.clear(scanned)

        # Only once it is gone: ask SOCFortress to delete the customer's Sysmon noise reports, by its pseudonym (queued;
        # best effort). Its sharing setting cascaded away with the row. A refused deletion withdraws nothing.
        await on_customer_deleted(customer_code)

        logger.info(f"Successfully deleted customer with customer_code: {customer_code}")
        return DeleteCustomerResponse(
            success=True,
            message=f"Customer '{customer_code}' deleted successfully",
        )

    except IntegrityError as e:
        await session.rollback()
        error_message = str(e.orig)

        # Check if it's the user_customer_access foreign key constraint
        if "user_customer_access" in error_message and "FOREIGN KEY" in error_message:
            logger.error(f"Cannot delete customer {customer_code}: users are still assigned to this customer")
            raise HTTPException(
                status_code=400,
                detail=f"Cannot delete customer '{customer_code}'. There are still users assigned to this customer. Please remove all user assignments before deleting the customer.",
            )

        # For other integrity errors
        logger.error(f"Integrity error deleting customer {customer_code}: {error_message}")
        raise HTTPException(
            status_code=400,
            detail="Cannot delete customer due to existing dependencies. Please ensure all related data is removed first.",
        )

    except Exception as e:
        await session.rollback()
        logger.error(f"Error deleting customer {customer_code}: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"An error occurred while deleting the customer: {str(e)}",
        )


@customers_router.post(
    "/{customer_code}/meta",
    response_model=CustomerMetaResponse,
    description="Add new customer meta",
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
    deprecated=True,
)
async def add_customer_meta(
    customer_code: str,
    customer_meta: CustomerMetaRequestBody,
    session: AsyncSession = Depends(get_db),
) -> CustomerMetaResponse:
    """
    Add new customer meta.

    Args:
        customer_code (str): The code of the customer.
        customer_meta (CustomerMetaRequestBody): The meta information of the customer.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        CustomerMetaResponse: The response containing the added customer meta.

    Raises:
        HTTPException: If the customer with the given customer_code is not found.
    """
    logger.info(f"Adding new customer meta: {customer_meta}")

    result = await session.execute(
        select(Customers).filter(Customers.customer_code == customer_code),
    )
    existing_customer = result.scalars().first()

    if not existing_customer:
        raise HTTPException(
            status_code=404,
            detail=f"Customer with customer_code {customer_code} not found",
        )

    logger.info(f"Got existing customer: {existing_customer}")
    new_customer_meta = CustomersMeta(**customer_meta.model_dump())
    new_customer_meta.customer_code = existing_customer.customer_code
    new_customer_meta.customer_name = existing_customer.customer_name

    session.add(new_customer_meta)
    await session.commit()  # Use await to perform the commit operation asynchronously

    return CustomerMetaResponse(
        customer_meta=CustomerMetaOut.model_validate(customer_meta),
        success=True,
        message="Customer meta added successfully",
    )


@customers_router.get(
    "/{customer_code}/meta",
    response_model=CustomerMetaResponse,
    description="Get customer meta by customer_code",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
    deprecated=True,
)
async def get_customer_meta(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
) -> CustomerMetaResponse:
    """
    Retrieve customer meta data by customer_code.

    Args:
        customer_code (str): The customer code.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        CustomerMetaResponse: The response containing the customer meta data.

    Raises:
        HTTPException: If the customer meta data is not found.
    """
    logger.info(f"Fetching customer meta with customer_code: {customer_code}")

    result = await session.execute(
        select(CustomersMeta).filter(CustomersMeta.customer_code == customer_code),
    )
    customer_meta = result.scalars().first()

    if not customer_meta:
        raise HTTPException(
            status_code=404,
            detail=f"Customer meta with customer_code {customer_code} not found",
        )

    customer_meta_data = CustomerMetaOut.model_validate(customer_meta)
    return CustomerMetaResponse(
        customer_meta=customer_meta_data,
        success=True,
        message="Customer meta fetched successfully",
    )


@customers_router.put(
    "/{customer_code}/meta",
    response_model=CustomerMetaResponse,
    description="Update customer meta by customer_code",
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
    deprecated=True,
)
async def update_customer_meta(
    customer_code: str,
    customer_meta: CustomerMetaRequestBody,
    session: AsyncSession = Depends(get_db),
) -> CustomerMetaResponse:
    """
    Update customer meta by customer_code.

    Args:
        customer_code (str): The customer code.
        customer_meta (CustomerMetaRequestBody): The updated customer meta.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        CustomerMetaResponse: The updated customer meta response.

    Raises:
        HTTPException: If the customer meta with the given customer_code is not found.
    """
    logger.info(f"Updating customer meta with customer_code: {customer_code}")

    result = await session.execute(
        select(CustomersMeta).filter(CustomersMeta.customer_code == customer_code),
    )
    existing_customer_meta = result.scalars().first()

    if not existing_customer_meta:
        raise HTTPException(
            status_code=404,
            detail=f"Customer meta with customer_code {customer_code} not found",
        )

    # Update the existing record with new values
    for key, value in customer_meta.model_dump(exclude_unset=True).items():
        setattr(existing_customer_meta, key, value)

    await session.commit()  # Commit the changes to the database asynchronously

    # Return the updated customer_meta
    return CustomerMetaResponse(
        customer_meta=CustomerMetaOut.model_validate(customer_meta),
        success=True,
        message="Customer meta updated successfully",
    )


@customers_router.delete(
    "/{customer_code}/meta",
    response_model=CustomerMetaResponse,
    description="Delete customer meta by customer_code",
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
    deprecated=False,
)
async def delete_customer_meta(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
) -> CustomerMetaResponse:
    """
    Delete customer meta by customer_code.

    Args:
        customer_code (str): The code of the customer meta to be deleted.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        CustomerMetaResponse: The response containing the deleted customer meta data.

    Raises:
        HTTPException: If the customer meta with the given customer_code is not found.
    """
    logger.info(f"Deleting customer meta with customer_code: {customer_code}")

    result = await session.execute(
        select(CustomersMeta).filter(CustomersMeta.customer_code == customer_code),
    )
    existing_customer_meta = result.scalars().first()

    if not existing_customer_meta:
        raise HTTPException(
            status_code=404,
            detail=f"Customer meta with customer_code {customer_code} not found",
        )

    # Store customer meta data for response before deleting
    customer_meta_data = CustomerMetaOut.model_validate(existing_customer_meta)

    await session.delete(existing_customer_meta)
    await session.flush()  # Optional: Flush the changes to the database
    await session.commit()  # Ensure to await commit
    # Close the session
    await session.close()

    return CustomerMetaResponse(
        customer_meta=customer_meta_data,
        success=True,
        message="Customer meta deleted successfully",
    )


@customers_router.get(
    "/{customer_code}/sections/status",
    response_model=CustomerSectionStatusResponse,
    description="What each section of the customer's page holds, for the navigation's status lights",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def get_customer_section_status(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
) -> CustomerSectionStatusResponse:
    sections = await get_section_status(customer_code, session)
    return CustomerSectionStatusResponse(
        success=True,
        message="Customer section status fetched successfully",
        customer_code=customer_code,
        sections=sections,
    )


@customers_router.get(
    "/{customer_code}/full",
    response_model=CustomerFullResponse,
    description="Get customer and customer meta by customer_code",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def get_customer_full(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
) -> CustomerFullResponse:
    """
    Retrieve the customer and customer meta information based on the customer code.

    Args:
        customer_code (str): The code of the customer to retrieve.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        CustomerFullResponse: The response containing the customer and customer meta information.

    Raises:
        HTTPException: If the customer with the specified code is not found.

    """
    logger.info(
        f"Fetching customer and customer meta with customer_code: {customer_code}",
    )

    customer_result = await session.execute(
        select(Customers).filter(Customers.customer_code == customer_code),
    )
    customer = customer_result.scalars().first()
    if not customer:
        raise HTTPException(
            status_code=404,
            detail=f"Customer with customer_code {customer_code} not found",
        )

    customer_meta_result = await session.execute(
        select(CustomersMeta).filter(CustomersMeta.customer_code == customer_code),
    )
    customer_meta = customer_meta_result.scalars().first()
    if not customer_meta:
        return CustomerFullResponse(
            customer=CustomerOut.model_validate(customer),
            success=True,
            message="Customer fetched successfully but customer meta not found",
        )

    return CustomerFullResponse(
        customer=CustomerOut.model_validate(customer),
        customer_meta=CustomerMetaOut.model_validate(customer_meta),
        success=True,
        message="Customer and customer meta fetched successfully",
    )


@customers_router.get(
    "/{customer_code}/agents",
    response_model=AgentsResponse,
    description="Get agents for the given customer_code",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def get_agents(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
) -> AgentsResponse:
    """
    Fetches agents for the given customer_code.

    Args:
        customer_code (str): The code of the customer.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).

    Returns:
        AgentsResponse: The response containing the fetched agents.
    """
    logger.info(f"Fetching agents for customer_code: {customer_code}")

    # Check if the customer exists
    customer_result = await session.execute(
        select(Customers).filter(Customers.customer_code == customer_code),
    )
    customer = customer_result.scalars().first()
    if not customer:
        raise HTTPException(
            status_code=404,
            detail=f"Customer with customer_code {customer_code} not found",
        )

    # Asynchronously fetch all agents for the customer
    agents_result = await session.execute(
        select(Agents).filter(Agents.customer_code == customer_code),
    )
    agents = agents_result.scalars().all()

    # Convert ORM objects to Pydantic models
    agents_list = [AgentModel.from_orm(agent) for agent in agents]
    return AgentsResponse(
        agents=agents_list,
        success=True,
        message="Agents fetched successfully",
    )


@customers_router.get(
    "/{customer_code}/agents/healthcheck/wazuh",
    response_model=AgentHealthCheckResponse,
    description="Get agents healthcheck for the given customer_code",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def get_wazuh_agents_healthcheck(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
    minutes: int = Query(
        60,
        description="Number of minutes within which the agent should have been last seen to be considered healthy.",
    ),
    hours: int = Query(
        0,
        description="Number of hours within which the agent should have been last seen to be considered healthy.",
    ),
    days: int = Query(
        0,
        description="Number of days within which the agent should have been last seen to be considered healthy.",
    ),
) -> AgentHealthCheckResponse:
    """
    Get agents healthcheck for the given customer_code.

    Args:
        customer_code (str): The code of the customer.

    Returns:
        AgentHealthCheckResponse: The response containing the healthcheck information for the agents.
    """
    logger.info(f"Fetching agents for customer_code: {customer_code}")

    # Asynchronously fetch customer and agents
    customer_result = await session.execute(
        select(Customers).filter(Customers.customer_code == customer_code),
    )
    customer = customer_result.scalars().first()
    if not customer:
        raise HTTPException(
            status_code=404,
            detail=f"Customer with customer_code {customer_code} not found",
        )

    agents_result = await session.execute(
        select(Agents).filter(Agents.customer_code == customer_code),
    )
    agents = agents_result.scalars().all()

    # Convert ORM objects to Pydantic models

    # Explode the agents list into a list of Agent objects
    agents = [AgentModel.parse_obj(agent.__dict__) for agent in agents]
    time_criteria = TimeCriteriaModel(minutes=minutes, hours=hours, days=days)
    return await wazuh_agents_healthcheck(agents, time_criteria)


@customers_router.get(
    "/{customer_code}/agents/healthcheck/velociraptor",
    response_model=AgentHealthCheckResponse,
    description="Get agents healthcheck for the given customer_code",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def get_velociraptor_agents_healthcheck(
    customer_code: str,
    session: AsyncSession = Depends(get_db),
    minutes: int = Query(
        60,
        description="Number of minutes within which the agent should have been last seen to be considered healthy.",
    ),
    hours: int = Query(
        0,
        description="Number of hours within which the agent should have been last seen to be considered healthy.",
    ),
    days: int = Query(
        0,
        description="Number of days within which the agent should have been last seen to be considered healthy.",
    ),
) -> AgentHealthCheckResponse:
    """
    Fetches the healthcheck of agents for the given customer_code.

    Args:
        customer_code (str): The code of the customer.
        session (AsyncSession, optional): The database session. Defaults to Depends(get_db).
        minutes (int, optional): Number of minutes within which the agent should have been last seen to be considered healthy. Defaults to 60.
        hours (int, optional): Number of hours within which the agent should have been last seen to be considered healthy. Defaults to 0.
        days (int, optional): Number of days within which the agent should have been last seen to be considered healthy. Defaults to 0.

    Returns:
        AgentHealthCheckResponse: The response containing the healthcheck of agents.
    """
    logger.info(f"Fetching agents for customer_code: {customer_code}")

    # Asynchronously fetch customer
    customer_result = await session.execute(
        select(Customers).filter(Customers.customer_code == customer_code),
    )
    customer = customer_result.scalars().first()
    if not customer:
        raise HTTPException(
            status_code=404,
            detail=f"Customer with customer_code {customer_code} not found",
        )

    # Asynchronously fetch all agents for the customer
    agents_result = await session.execute(
        select(Agents).filter(Agents.customer_code == customer_code),
    )
    agents = agents_result.scalars().all()
    agents = [AgentModel.parse_obj(agent.__dict__) for agent in agents]
    time_criteria = TimeCriteriaModel(minutes=minutes, hours=hours, days=days)
    return await velociraptor_agents_healthcheck(agents, time_criteria)


@customers_router.post(
    "/{customer_code}/agents/healthcheck/{source}/delete/preview",
    response_model=UnhealthyAgentsPreviewResponse,
    description="Judge which of the customer's unhealthy agents a deletion would remove; changes nothing",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
)
async def preview_unhealthy_agents_deletion(
    customer_code: str,
    source: HealthcheckSource,
    body: UnhealthyAgentsPreviewRequest,
    session: AsyncSession = Depends(get_db),
) -> UnhealthyAgentsPreviewResponse:
    """
    Judge each listed agent as the deletion would, at the threshold the user chose (#1291).

    Args:
        customer_code (str): The customer whose agents are listed.
        source (str): The healthcheck list: ``wazuh`` or ``velociraptor``.
        body (UnhealthyAgentsPreviewRequest): The agents and the threshold.

    Returns:
        UnhealthyAgentsPreviewResponse: Each agent's verdict and the counts.
    """
    return await preview_unhealthy_agents(session, customer_code, source, body)


@customers_router.post(
    "/{customer_code}/agents/healthcheck/{source}/delete",
    response_model=UnhealthyAgentsDeleteResponse,
    description="Delete the customer's agents unseen for longer than the chosen threshold, from Wazuh, Velociraptor and CoPilot",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
        Depends(refuse_talon_service_account_dependency),
    ],
)
async def delete_unhealthy_agents_route(
    customer_code: str,
    source: HealthcheckSource,
    body: UnhealthyAgentsDeleteRequest,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> UnhealthyAgentsDeleteResponse:
    """
    Delete the listed agents that are still unhealthy at the threshold the user chose (#1291).

    Each agent is judged again before it is deleted; one no longer stale, unknown or another
    customer's is skipped, not an error. Every deletion is audited as ``agent.delete``.

    Args:
        customer_code (str): The customer whose agents are deleted.
        source (str): The healthcheck list: ``wazuh`` or ``velociraptor``.
        body (UnhealthyAgentsDeleteRequest): The agents (at most 50), the threshold and whether to
            include agents the other tool still sees.

    Returns:
        UnhealthyAgentsDeleteResponse: What happened to each agent and the counts.
    """
    return await delete_unhealthy_agents(session, customer_code, source, body, actor=current_user, request=request)
