import io
from typing import List
from typing import Literal
from typing import Optional

from fastapi import APIRouter
from fastapi import BackgroundTasks
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Query
from fastapi import Security
from fastapi.responses import StreamingResponse
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.agents.asset_context.services.asset_context import requested_criticality
from app.agents.asset_context.services.asset_context import requested_tags
from app.agents.vulnerabilities.schema.vulnerabilities import (
    AgentVulnerabilitiesResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilityDeleteResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilityReportGenerateRequest,
)
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilityReportGenerateResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilityReportListResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilitySearchResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilitySort
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilityStatsResponse
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilitySummaryResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilitySyncRequest
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilitySyncResponse
from app.agents.vulnerabilities.services.findings import FindingFilters
from app.agents.vulnerabilities.services.findings import search_findings
from app.agents.vulnerabilities.services.findings import summarize_findings
from app.agents.vulnerabilities.services.vulnerabilities import check_report_customer
from app.agents.vulnerabilities.services.vulnerabilities import delete_vulnerabilities
from app.agents.vulnerabilities.services.vulnerabilities import (
    generate_vulnerability_csv_report,
)
from app.agents.vulnerabilities.services.vulnerabilities import (
    get_vulnerabilities_by_agent,
)
from app.agents.vulnerabilities.services.vulnerabilities import (
    get_vulnerability_report_download,
)
from app.agents.vulnerabilities.services.vulnerabilities import (
    get_vulnerability_statistics,
)
from app.agents.vulnerabilities.services.vulnerabilities import (
    list_vulnerability_reports,
)
from app.agents.vulnerabilities.services.vulnerabilities import new_report
from app.agents.vulnerabilities.services.vulnerabilities import sync_all_vulnerabilities
from app.agents.vulnerabilities.services.vulnerabilities import (
    sync_vulnerabilities_for_agent,
)
from app.auth.models.users import User
from app.auth.routes.auth import AuthHandler
from app.db.db_session import get_db
from app.db.db_session import get_db_session
from app.db.universal_models import VulnerabilityReport
from app.middleware.customer_access import customer_access_handler
from app.middleware.customer_access import verify_agent_id_access
from app.middleware.customer_access import verify_customer_code_access
from app.middleware.customer_access import verify_optional_customer_code_access
from app.middleware.customer_query import customer_codes_query

# Create router for vulnerability endpoints
vulnerabilities_router = APIRouter()


@vulnerabilities_router.post(
    "/sync",
    response_model=VulnerabilitySyncResponse,
    description="Sync vulnerabilities from Wazuh Indexer indices to database for all agents with performance options",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst", "scheduler"))],
    deprecated=True,  # Marking this endpoint as deprecated in favor of more specific ones
)
async def sync_vulnerabilities(
    sync_request: Optional[VulnerabilitySyncRequest] = None,
    batch_size: int = Query(100, description="Batch size for processing (1-1000)", ge=1, le=1000),
    use_bulk_mode: bool = Query(False, description="Use ultra-fast bulk mode for large datasets"),
    db: AsyncSession = Depends(get_db),
) -> VulnerabilitySyncResponse:
    """
    Sync vulnerabilities from Wazuh Indexer indices to the database for all agents.

    This endpoint fetches vulnerability data from the 'wazuh-states-vulnerabilities-*'
    indices for all agents in the database, processes them, and stores them in the
    agent_vulnerabilities table.

    **Performance Modes:**
    - **Batch Mode** (default): Processes vulnerabilities in configurable batches with individual error handling
    - **Bulk Mode**: Ultra-fast processing using bulk database operations for large datasets

    The endpoint automatically discovers all agents from the database and syncs
    vulnerabilities for each one using their hostname and customer_code.

    Args:
        sync_request: Optional request parameters for vulnerability sync
        batch_size: Number of vulnerabilities to process per batch (1-1000, default: 100)
        use_bulk_mode: Enable ultra-fast bulk processing mode for large datasets
        db: Database session

    Returns:
        VulnerabilitySyncResponse: Status of the sync operation
    """
    logger.info(f"Starting vulnerability sync for all agents from database (batch_size={batch_size}, bulk_mode={use_bulk_mode})")

    try:
        # Use the standalone function directly with performance options
        result = await sync_all_vulnerabilities(db_session=db, customer_code=None, batch_size=batch_size, use_bulk_mode=use_bulk_mode)
        return result

    except Exception as e:
        logger.error(f"Error in vulnerability sync endpoint: {e}")
        raise HTTPException(status_code=500, detail=f"Vulnerability sync failed: {e}")


@vulnerabilities_router.post(
    "/sync/background",
    response_model=dict,
    description="Start background vulnerability sync for all agents",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
    deprecated=True,  # Marking this endpoint as deprecated in favor of more specific ones
)
async def sync_vulnerabilities_background(
    background_tasks: BackgroundTasks,
    sync_request: Optional[VulnerabilitySyncRequest] = None,
    db: AsyncSession = Depends(get_db),
):
    """
    Start vulnerability sync as a background task for all agents in the database.

    This endpoint automatically discovers all agents from the database and starts
    a background task to sync vulnerabilities for each one. This is useful for
    large sync operations that might take a long time.

    Args:
        background_tasks: FastAPI background tasks
        sync_request: Optional request parameters
        db: Database session
    """
    logger.info("Starting background vulnerability sync for all agents from database")

    async def background_sync():
        try:
            # Create a new database session for the background task
            async with get_db_session() as bg_db:
                # Use the standalone function directly with default performance settings
                await sync_all_vulnerabilities(db_session=bg_db, customer_code=None, batch_size=100, use_bulk_mode=False)
        except Exception as e:
            logger.error(f"Background vulnerability sync failed: {e}")

    background_tasks.add_task(background_sync)

    return {"success": True, "message": "Vulnerability sync started in background for all agents"}


@vulnerabilities_router.get(
    "/agent/{agent_id}",
    response_model=AgentVulnerabilitiesResponse,
    description="Get vulnerabilities for a specific agent",
    # The agent id is a tenant's object: its customer must be one of the caller's.
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst")), Depends(verify_agent_id_access)],
    deprecated=True,  # Marking this endpoint as deprecated in favor of more specific ones
)
async def get_agent_vulnerabilities(
    agent_id: str,
    severity: Optional[List[str]] = Query(None, description="Filter by severity levels"),
    db: AsyncSession = Depends(get_db),
) -> AgentVulnerabilitiesResponse:
    """
    Retrieve vulnerabilities for a specific agent from the database.

    Args:
        agent_id: ID of the agent to get vulnerabilities for
        severity: Optional list of severity levels to filter by (Critical, High, Medium, Low)
        db: Database session

    Returns:
        AgentVulnerabilitiesResponse: List of vulnerabilities for the agent
    """
    logger.info(f"Getting vulnerabilities for agent: {agent_id}")

    try:
        # Use the standalone function directly
        return await get_vulnerabilities_by_agent(db_session=db, agent_id=agent_id, severity_filter=severity)

    except Exception as e:
        logger.error(f"Error getting vulnerabilities for agent {agent_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get vulnerabilities for agent {agent_id}: {e}")


@vulnerabilities_router.get(
    "/stats",
    response_model=VulnerabilityStatsResponse,
    description="Get vulnerability statistics",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_optional_customer_code_access),
    ],
    deprecated=True,  # Marking this endpoint as deprecated in favor of more specific ones
)
async def get_vulnerability_stats(
    customer_code: Optional[str] = Query(None, description="Filter by customer code"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VulnerabilityStatsResponse:
    """
    Get vulnerability statistics across all agents or for a specific customer.

    Args:
        customer_code: Optional customer code to filter statistics by
        db: Database session

    Returns:
        VulnerabilityStatsResponse: Vulnerability statistics
    """
    logger.info(f"Getting vulnerability statistics for customer: {customer_code}")

    try:
        # Use the standalone function directly
        accessible = await customer_access_handler.get_user_accessible_customers(current_user, db)
        return await get_vulnerability_statistics(db_session=db, customer_code=customer_code, accessible_customers=accessible)

    except Exception as e:
        logger.error(f"Error getting vulnerability statistics: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get vulnerability statistics: {e}")


@vulnerabilities_router.post(
    "/sync/customer/{customer_code}",
    response_model=VulnerabilitySyncResponse,
    description="Sync vulnerabilities for all agents of a specific customer",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_customer_code_access),
    ],
    deprecated=True,  # Marking this endpoint as deprecated in favor of more specific ones
)
async def sync_customer_vulnerabilities(
    customer_code: str,
    background_tasks: BackgroundTasks,
    force_refresh: bool = Query(False, description="Force refresh of existing vulnerabilities"),
    batch_size: int = Query(100, description="Batch size for processing vulnerabilities"),
    use_bulk_mode: bool = Query(False, description="Use ultra-fast bulk operations for large datasets"),
    db: AsyncSession = Depends(get_db),
) -> VulnerabilitySyncResponse:
    """
    Sync vulnerabilities for all agents belonging to a specific customer with performance options.

    Args:
        customer_code: Customer code to sync vulnerabilities for
        background_tasks: FastAPI background tasks
        force_refresh: Whether to force refresh of existing vulnerabilities
        batch_size: Number of vulnerabilities to process in each batch
        use_bulk_mode: Use ultra-fast bulk operations for large datasets
        db: Database session

    Returns:
        VulnerabilitySyncResponse: Status of the sync operation
    """
    logger.info(f"Starting vulnerability sync for customer: {customer_code} (batch_size={batch_size}, bulk_mode={use_bulk_mode})")

    try:
        # Use the standalone function directly with performance options
        result = await sync_all_vulnerabilities(
            db_session=db,
            customer_code=customer_code,
            batch_size=batch_size,
            use_bulk_mode=use_bulk_mode,
        )
        return result

    except Exception as e:
        logger.error(f"Error syncing vulnerabilities for customer {customer_code}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to sync vulnerabilities for customer {customer_code}: {e}")


@vulnerabilities_router.post(
    "/sync/agent/{agent_name}",
    response_model=VulnerabilitySyncResponse,
    description="Sync vulnerabilities for a specific agent with performance options",
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst")),
        Depends(verify_optional_customer_code_access),
    ],
    deprecated=True,  # Marking this endpoint as deprecated in favor of more specific ones
)
async def sync_agent_vulnerabilities(
    agent_name: str,
    customer_code: Optional[str] = Query(None, description="Override customer code"),
    batch_size: int = Query(100, description="Batch size for processing (1-1000)", ge=1, le=1000),
    use_bulk_mode: bool = Query(False, description="Use ultra-fast bulk mode for large datasets"),
    db: AsyncSession = Depends(get_db),
) -> VulnerabilitySyncResponse:
    """
    Sync vulnerabilities for a specific agent with performance optimization options.

    **Performance Modes:**
    - **Batch Mode** (default): Processes vulnerabilities in configurable batches with individual error handling
    - **Bulk Mode**: Ultra-fast processing using bulk database operations for large datasets

    Args:
        agent_name: Name/hostname of the agent to sync vulnerabilities for
        customer_code: Optional customer code override
        batch_size: Number of vulnerabilities to process per batch (1-1000, default: 100)
        use_bulk_mode: Enable ultra-fast bulk processing mode for large datasets
        db: Database session

    Returns:
        VulnerabilitySyncResponse: Status of the sync operation
    """
    logger.info(f"Starting vulnerability sync for agent: {agent_name} (batch_size={batch_size}, bulk_mode={use_bulk_mode})")

    try:
        # Use the standalone function directly with performance options
        result = await sync_vulnerabilities_for_agent(
            db_session=db,
            agent_name=agent_name,
            customer_code=customer_code,
            batch_size=batch_size,
            use_bulk_mode=use_bulk_mode,
        )
        return result

    except Exception as e:
        logger.error(f"Error syncing vulnerabilities for agent {agent_name}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to sync vulnerabilities for agent {agent_name}: {e}")


@vulnerabilities_router.delete(
    "/delete",
    response_model=VulnerabilityDeleteResponse,
    description="Delete vulnerabilities based on scope",
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
)
async def delete_vulnerabilities_endpoint(
    agent_name: Optional[str] = Query(None, description="Delete vulnerabilities for specific agent"),
    customer_code: Optional[str] = Query(None, description="Delete vulnerabilities for specific customer"),
    confirm_delete_all: bool = Query(False, description="Required confirmation to delete ALL vulnerabilities"),
    db: AsyncSession = Depends(get_db),
) -> VulnerabilityDeleteResponse:
    """
    Delete vulnerabilities based on scope:

    - If neither agent_name nor customer_code provided: Delete ALL vulnerabilities (requires confirm_delete_all=true)
    - If agent_name provided: Delete vulnerabilities for that specific agent
    - If customer_code provided: Delete vulnerabilities for all agents of that customer

    **WARNING**: Deleting all vulnerabilities is irreversible. Use with caution.

    Args:
        agent_name: Optional agent name to delete vulnerabilities for
        customer_code: Optional customer code to delete vulnerabilities for
        confirm_delete_all: Required confirmation when deleting ALL vulnerabilities
        db: Database session

    Returns:
        VulnerabilityDeleteResponse: Status of the delete operation
    """

    # Safety check for deleting all vulnerabilities
    if not agent_name and not customer_code:
        if not confirm_delete_all:
            raise HTTPException(status_code=400, detail="To delete ALL vulnerabilities, you must set confirm_delete_all=true")
        logger.warning("Request to delete ALL vulnerabilities received with confirmation")

    # Validate that both agent_name and customer_code are not provided
    if agent_name and customer_code:
        raise HTTPException(status_code=400, detail="Cannot specify both agent_name and customer_code. Choose one scope.")

    try:
        result = await delete_vulnerabilities(db_session=db, agent_name=agent_name, customer_code=customer_code)
        return result

    except Exception as e:
        logger.error(f"Error in delete vulnerabilities endpoint: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to delete vulnerabilities: {e}")


def finding_filters(
    customer_codes: Optional[List[str]] = Depends(customer_codes_query),
    agent_name: Optional[str] = Query(None, description="Filter by agent hostname"),
    severity: Optional[str] = Query(None, description="Filter by severity (Critical, High, Medium, Low)"),
    cve_id: Optional[str] = Query(None, description="Filter by specific CVE ID"),
    package_name: Optional[str] = Query(None, description="Filter by package name (supports partial matching)"),
    criticality: Optional[List[str]] = Query(
        None,
        description="Only on agents of these criticalities: Low, Medium, High, Critical, or not_set for none (repeatable)",
    ),
    tag: Optional[List[str]] = Query(
        None,
        description="Only on agents with every one of these tags, added by a person or automatic: key or key=value "
        "(repeatable, at most 10)",
    ),
    epss_min: Optional[float] = Query(None, description="Only CVEs with at least this EPSS score", ge=0, le=1, allow_inf_nan=False),
) -> FindingFilters:
    """The filters the search and its summary share. A criticality or tag filter that isn't one is a 400."""
    return FindingFilters(
        customer_codes=customer_codes,
        agent_name=agent_name,
        severity=severity,
        cve_id=cve_id,
        package_name=package_name,
        criticality=requested_criticality(criticality),
        tags=requested_tags(tag) or None,
        epss_min=epss_min,
    )


@vulnerabilities_router.get(
    "/search",
    response_model=VulnerabilitySearchResponse,
    description="Search vulnerabilities directly from Wazuh indexer with filtering, sorting and pagination",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def search_vulnerabilities(
    filters: FindingFilters = Depends(finding_filters),
    sort_by: Optional[VulnerabilitySort] = Query(
        None,
        description="epss (then criticality, CVSS), criticality (then EPSS, CVSS), cvss or detected_at; "
        "without it epss, or detected_at with include_epss=false",
    ),
    group_by: Optional[Literal["cve"]] = Query(None, description="cve: one row per CVE, with its hosts per criticality"),
    page: int = Query(1, description="Page number for pagination", ge=1),
    page_size: int = Query(50, description="Number of vulnerabilities per page", ge=1, le=1000),
    include_epss: bool = Query(True, description="Include EPSS scores"),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VulnerabilitySearchResponse:
    """
    Search vulnerabilities directly from Wazuh indexer without storing them in database.

    Filters, order and counts are the indexer's own over everything the caller may see, so the order
    holds across pages (#1424, ``services/findings.py``). Admins see every customer's vulnerabilities,
    analysts their customers'.

    - A CVE EPSS doesn't know comes after every scored one, and never passes ``epss_min``.
    - An agent nobody has given a criticality comes after Low. ``agents_without_criticality`` says how
      many such agents the ``criticality`` filter left out.
    - ``epss_date`` is the day of the scores. While CoPilot has none it is null, and ``epss`` sorts by
      criticality, then CVSS.
    - At most 10,000 results can be paged through; a CSV report has all of them.
    """
    logger.info(f"Searching vulnerabilities: {filters.applied()}, sort_by={sort_by}, group_by={group_by}, page={page}, size={page_size}")
    return await search_findings(
        user=current_user,
        session=db,
        filters=filters,
        sort_by=sort_by or (VulnerabilitySort.EPSS if include_epss else VulnerabilitySort.DETECTED_AT),
        by_cve=group_by == "cve",
        page=page,
        page_size=page_size,
        include_epss=include_epss,
    )


@vulnerabilities_router.get(
    "/search/summary",
    response_model=VulnerabilitySummaryResponse,
    description="Count everything a vulnerability search matches, and list the packages with the highest EPSS scores",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def summarize_vulnerabilities(
    filters: FindingFilters = Depends(finding_filters),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VulnerabilitySummaryResponse:
    """The vulnerabilities, CVEs, agents, packages and customers behind ``GET /search`` with the same filters."""
    return await summarize_findings(current_user, db, filters)


@vulnerabilities_router.post(
    "/reports/generate",
    response_model=VulnerabilityReportGenerateResponse,
    description="Generate a CSV vulnerability report for a specific customer",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def generate_report(
    request: VulnerabilityReportGenerateRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VulnerabilityReportGenerateResponse:
    """
    Generate a CSV vulnerability report for a specific customer.

    The report will include all vulnerabilities matching the specified filters
    and will be stored in MinIO for later retrieval.

    **Features:**
    - Generates comprehensive CSV report with all vulnerability details
    - Applies same filtering as search endpoint
    - Stores report in MinIO for persistent access
    - Tracks report metadata in database
    - Optional EPSS scoring inclusion

    **Report Contents:**
    - CVE ID, Severity, Title
    - Agent Name, Customer Code
    - Package details (name, version, architecture)
    - Detection and publication dates
    - EPSS scores (if enabled)
    - References
    - The agent's criticality, role, owner and business unit, and its tags (if enabled)

    A report that can't read every vulnerability fails rather than come out short.

    Args:
        request: Report generation request with filters
        current_user: Current authenticated user
        db: Database session

    Returns:
        VulnerabilityReportGenerateResponse with report details and download URL
    """
    return await generate_vulnerability_csv_report(db, current_user, request)


@vulnerabilities_router.post(
    "/reports/generate/background",
    response_model=dict,
    description="Generate a CSV vulnerability report as a background task (recommended for large datasets)",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def generate_report_background(
    request: VulnerabilityReportGenerateRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Generate a CSV vulnerability report as a background task.

    This endpoint is recommended for large datasets that may take significant time
    to process. The report will be generated asynchronously and can be retrieved
    later via the list/download endpoints.

    **Workflow:**
    1. Submit report generation request (returns immediately with report_id)
    2. Poll the `/reports` endpoint to check for completion
    3. Download the completed report via `/reports/{report_id}/download`

    **Features:**
    - Non-blocking operation (immediate response)
    - Generates comprehensive CSV report with all vulnerability details
    - Applies same filtering as search endpoint
    - Stores report in MinIO for later retrieval
    - Tracks report metadata and status in database
    - Handles large datasets efficiently

    **Status Tracking:**
    - Reports are created with status "processing"
    - Check status via `/reports` endpoint
    - Status changes to "completed" when done
    - If errors occur, status becomes "failed" with error message

    Args:
        request: Report generation request with filters
        background_tasks: FastAPI background tasks
        current_user: Current authenticated user
        db: Database session

    Returns:
        dict: Confirmation with queued report details
    """
    logger.info(f"Queueing vulnerability report generation for customer: {request.customer_code}")

    # Before the try, and before a row is written for the customer
    await check_report_customer(db, current_user, request.customer_code)

    try:
        # Create a "processing" report record immediately
        report_record = new_report(request, current_user)
        report_name = report_record.report_name

        db.add(report_record)
        await db.commit()
        await db.refresh(report_record)

        report_id = report_record.id

        # Define the background task
        async def generate_report_task():
            try:
                # Create a new database session for the background task
                async with get_db_session() as bg_db:
                    result = await generate_vulnerability_csv_report(bg_db, current_user, request, report_id=report_id)

                    if result.success:
                        logger.info(f"Successfully completed background report generation (ID: {report_id})")
                    else:
                        logger.error(f"Background report generation failed (ID: {report_id}): {result.error}")

            except Exception as e:
                logger.error(f"Background report generation failed (ID: {report_id}): {e}")
                # Update report status to failed
                try:
                    async with get_db_session() as bg_db:
                        stmt = select(VulnerabilityReport).filter(VulnerabilityReport.id == report_id)
                        result_db = await bg_db.execute(stmt)
                        report = result_db.scalars().first()
                        if report:
                            report.status = "failed"
                            report.error_message = str(e)
                            await bg_db.commit()
                except Exception as update_error:
                    logger.error(f"Failed to update report status: {update_error}")

        # Add the task to background tasks
        background_tasks.add_task(generate_report_task)

        return {
            "success": True,
            "message": "Report generation queued successfully",
            "report_id": report_id,
            "report_name": report_name,
            "customer_code": request.customer_code,
            "status": "processing",
            "check_status_url": "/api/v1/vulnerabilities/reports",
            "download_url": f"/api/v1/vulnerabilities/reports/{report_id}/download",
        }

    except Exception as e:
        logger.error(f"Error queueing report generation: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to queue report generation: {e}")


@vulnerabilities_router.get(
    "/reports",
    response_model=VulnerabilityReportListResponse,
    description="List available vulnerability reports",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def list_reports(
    customer_codes: Optional[List[str]] = Depends(customer_codes_query),
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VulnerabilityReportListResponse:
    """
    List all available vulnerability reports.

    Reports are filtered based on user access permissions.

    **Features:**
    - Lists all reports accessible to the user
    - Includes report metadata and statistics
    - Provides download URLs for each report
    - Filters by customer if specified

    Args:
        customer_codes: Optional filter by one or more customer codes
        current_user: Current authenticated user
        db: Database session

    Returns:
        VulnerabilityReportListResponse with list of available reports
    """
    return await list_vulnerability_reports(db, current_user, customer_codes)


@vulnerabilities_router.get(
    "/reports/{report_id}/download",
    description="Download a vulnerability report CSV file",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def download_report(
    report_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Download a vulnerability report CSV file.

    **Features:**
    - Retrieves report from MinIO storage
    - Verifies user has access to the customer
    - Returns CSV file as downloadable attachment

    Args:
        report_id: ID of the report to download
        current_user: Current authenticated user
        db: Database session

    Returns:
        StreamingResponse with CSV file
    """
    report_data = await get_vulnerability_report_download(db, current_user, report_id)

    return StreamingResponse(
        io.BytesIO(report_data["file_content"]),
        media_type=report_data["content_type"],
        headers={"Content-Disposition": f'attachment; filename="{report_data["file_name"]}"'},
    )


@vulnerabilities_router.delete(
    "/reports/{report_id}",
    response_model=dict,
    description="Delete a vulnerability report",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def delete_report(
    report_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Delete a vulnerability report and its associated file from MinIO.

    This endpoint removes both the database record and the CSV file stored in MinIO.
    Users can only delete reports for customers they have access to.

    **Features:**
    - Deletes report metadata from database
    - Removes CSV file from MinIO storage
    - Verifies user has access to the customer
    - Provides detailed error messages

    **Access Control:**
    - Admin/analyst users: Can delete reports for customers they have access to
    - Customer users: Can only delete reports for their assigned customers

    Args:
        report_id: ID of the report to delete
        current_user: Current authenticated user
        db: Database session

    Returns:
        dict: Confirmation of successful deletion
    """
    from app.data_store.data_store_operations import delete_file_from_minio
    from app.middleware.customer_access import customer_access_handler

    try:
        # Get the report record
        stmt = select(VulnerabilityReport).filter(VulnerabilityReport.id == report_id)
        result = await db.execute(stmt)
        report = result.scalars().first()

        if not report:
            raise HTTPException(status_code=404, detail=f"Report with ID {report_id} not found")

        # Verify customer access
        accessible_customers = await customer_access_handler.get_user_accessible_customers(current_user, db)

        if "*" not in accessible_customers and report.customer_code not in accessible_customers:
            raise HTTPException(status_code=403, detail=f"Access denied to delete report for customer {report.customer_code}")

        logger.info(f"Deleting vulnerability report ID {report_id} for customer {report.customer_code}")

        # Delete file from MinIO
        minio_result = await delete_file_from_minio(
            bucket_name=report.bucket_name,
            object_key=report.object_key,
        )

        if not minio_result["success"]:
            logger.warning(
                f"Failed to delete file from MinIO for report {report_id}: {minio_result.get('error')}. "
                "Proceeding with database deletion.",
            )

        # Delete database record
        await db.delete(report)
        await db.commit()

        logger.info(f"Successfully deleted vulnerability report ID {report_id}")

        return {
            "success": True,
            "message": f"Report '{report.report_name}' deleted successfully",
            "report_id": report_id,
            "report_name": report.report_name,
            "customer_code": report.customer_code,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting vulnerability report {report_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to delete report: {e}")
