"""External attack surface scans and inventory routes (#1468), under ``/api/attack_surface``.

The lists cover every customer the caller may see, or those of them it names. One object, and everything
that changes one, is under its customer.

Analysts and responders act for their own customers: they cancel a scan, have an asset checked again, set
its triage and criticality, and say which agents answer on its ports. Starting a whole scan and dismissing
an asset are an admin's, as the setup is: they decide what CoPilot sends probes to. The Talon service
account only reads. No customer portal route.
"""

from typing import Annotated
from typing import List

from fastapi import APIRouter
from fastapi import Depends
from fastapi import Query
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.routes.attack_surface import CHANGE
from app.attack_surface.routes.attack_surface import OWN
from app.attack_surface.routes.attack_surface import READ
from app.attack_surface.schema.inventory import AgentsUpdate
from app.attack_surface.schema.inventory import AssetListResponse
from app.attack_surface.schema.inventory import AssetQuery
from app.attack_surface.schema.inventory import AssetResponse
from app.attack_surface.schema.inventory import CriticalityUpdate
from app.attack_surface.schema.inventory import Decision
from app.attack_surface.schema.inventory import Dismissal
from app.attack_surface.schema.inventory import EventListResponse
from app.attack_surface.schema.inventory import EventQuery
from app.attack_surface.schema.inventory import FindingListResponse
from app.attack_surface.schema.inventory import FindingQuery
from app.attack_surface.schema.inventory import FixListResponse
from app.attack_surface.schema.inventory import FixQuery
from app.attack_surface.schema.inventory import OverviewResponse
from app.attack_surface.schema.inventory import RunListResponse
from app.attack_surface.schema.inventory import RunnerResponse
from app.attack_surface.schema.inventory import RunQuery
from app.attack_surface.schema.inventory import ScanResponse
from app.attack_surface.schema.inventory import ScanStart
from app.attack_surface.schema.inventory import ServiceListResponse
from app.attack_surface.schema.inventory import ServiceQuery
from app.attack_surface.schema.inventory import ServiceResponse
from app.attack_surface.schema.inventory import TriageUpdate
from app.attack_surface.services import decisions
from app.attack_surface.services import fixes
from app.attack_surface.services import inventory
from app.attack_surface.services import scans
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.common import stored_customer_code
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)
from app.db.db_session import get_db

inventory_router = APIRouter()

ACT = [*READ, Depends(refuse_talon_service_account_dependency)]


# --- every customer the caller may see ----------------------------------------------------------------


@inventory_router.get(
    "/runner",
    response_model=RunnerResponse,
    description="Whether copilot-easm, the scan host, can take scans, and where its probes come from.",
    dependencies=READ,
)
async def get_runner() -> RunnerResponse:
    return await inventory.read_runner()


@inventory_router.get(
    "/overview",
    response_model=OverviewResponse,
    description="Every customer in a line: whether it is scanned, what is exposed, and what changed lately.",
    dependencies=READ,
)
async def get_overview(
    customer_codes: Annotated[List[str], Query(description="Customers to look at. None named is every one the caller may see")] = [],
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> OverviewResponse:
    codes = await inventory.visible_codes(session, current_user, customer_codes)
    found = await inventory.read_overview(session, codes, naive_now())
    return OverviewResponse(message=f"{len(found)} customer(s)", customers=found, changes_days=inventory.CHANGES_DAYS)


@inventory_router.get(
    "/scans",
    response_model=RunListResponse,
    description="Runs of scans with their jobs, newest first.",
    dependencies=READ,
)
async def get_scans(
    query: Annotated[RunQuery, Query()],
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> RunListResponse:
    codes = await inventory.visible_codes(session, current_user, query.customer_codes)
    found, more = await inventory.list_runs(session, codes, query)
    return RunListResponse(message=f"{len(found)} run(s)", runs=found, more=more)


@inventory_router.get(
    "/assets",
    response_model=AssetListResponse,
    description="Addresses and names, those in scope unless another scope is asked for.",
    dependencies=READ,
)
async def get_assets(
    query: Annotated[AssetQuery, Query()],
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> AssetListResponse:
    codes = await inventory.visible_codes(session, current_user, query.customer_codes)
    found, total = await inventory.list_assets(session, codes, query, naive_now())
    return AssetListResponse(message=f"{total} asset(s)", assets=found, total=total)


@inventory_router.get(
    "/services",
    response_model=ServiceListResponse,
    description="The ports of the assets in scope, and what answers on them.",
    dependencies=READ,
)
async def get_services(
    query: Annotated[ServiceQuery, Query()],
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> ServiceListResponse:
    codes = await inventory.visible_codes(session, current_user, query.customer_codes)
    found, total = await inventory.list_services(session, codes, query)
    return ServiceListResponse(message=f"{total} service(s)", services=found, total=total)


@inventory_router.get(
    "/findings",
    response_model=FindingListResponse,
    description="Exposures, the worst first, with what to do about each.",
    dependencies=READ,
)
async def get_findings(
    query: Annotated[FindingQuery, Query()],
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> FindingListResponse:
    codes = await inventory.visible_codes(session, current_user, query.customer_codes)
    found, total, severities, rules = await inventory.list_findings(session, codes, query)
    return FindingListResponse(message=f"{total} finding(s)", findings=found, total=total, severities=severities, rules=rules)


@inventory_router.get(
    "/fixes",
    response_model=FixListResponse,
    description="What to fix first: exposures and vulnerable software in one list, by how bad each is and how critical what it is on.",
    dependencies=READ,
)
async def get_fixes(
    query: Annotated[FixQuery, Query()],
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> FixListResponse:
    codes = await inventory.visible_codes(session, current_user, query.customer_codes)
    found = await fixes.list_fixes(session, codes, query, naive_now())
    return FixListResponse(
        message=f"{found.total} thing(s) to fix",
        fixes=found.fixes,
        total=found.total,
        priorities=found.priorities,
        open_ports=found.ports.total,
        unknown_ports=found.ports.unknown,
        unscanned_ports=found.ports.unscanned,
        has_epss=found.has_epss,
        has_kev=found.has_kev,
    )


@inventory_router.get(
    "/events",
    response_model=EventListResponse,
    description="What changed, newest first. What a first look found is left out unless it is asked for.",
    dependencies=READ,
)
async def get_events(
    query: Annotated[EventQuery, Query()],
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> EventListResponse:
    codes = await inventory.visible_codes(session, current_user, query.customer_codes)
    found, more = await inventory.list_events(session, codes, query)
    return EventListResponse(message=f"{len(found)} event(s)", events=found, more=more)


# --- a customer's scans -------------------------------------------------------------------------------


@inventory_router.post(
    "/{customer_code}/scans",
    response_model=ScanResponse,
    description="Scan the customer now, outside its windows too (admin). A customer's first scan is a small sample.",
    dependencies=CHANGE + OWN,
)
async def post_scan(
    body: ScanStart,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> ScanResponse:
    job = await decisions.start_scan(session, code, body.profile, current_user, request)
    return ScanResponse(message="Scan queued", scan=inventory.scan_detail(job))


@inventory_router.get(
    "/{customer_code}/scans/{scan_id}",
    response_model=ScanResponse,
    description="One job: what the scan host was asked, and what came of it.",
    dependencies=READ + OWN,
)
async def get_scan(
    scan_id: int,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
) -> ScanResponse:
    return ScanResponse(message="Scan", scan=await inventory.read_scan(session, code, scan_id))


@inventory_router.post(
    "/{customer_code}/scans/{scan_id}/cancel",
    response_model=ScanResponse,
    description="Stop a job and what would have followed it.",
    dependencies=ACT + OWN,
)
async def cancel_scan(
    scan_id: int,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> ScanResponse:
    scan = inventory.scan_detail(await scans.cancel(session, code, scan_id, current_user, request))
    return ScanResponse(message="Stopping the scan" if scan.stopping else "Scan cancelled", scan=scan)


# --- a customer's assets ------------------------------------------------------------------------------


@inventory_router.get(
    "/{customer_code}/assets/{asset_id}",
    response_model=AssetResponse,
    description="An address or a name: how it was found, its ports, its findings, and what people decided about it.",
    dependencies=READ + OWN,
)
async def get_asset(
    asset_id: int,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
) -> AssetResponse:
    return await _asset(session, code, asset_id, "Asset")


async def _asset(session: AsyncSession, code: str, asset_id: int, message: str) -> AssetResponse:
    return AssetResponse(message=message, asset=await inventory.read_asset(session, code, asset_id, naive_now()))


@inventory_router.post(
    "/{customer_code}/assets/{asset_id}/recheck",
    response_model=ScanResponse,
    description="Look at an asset again now, to see whether a fix worked. TCP ports only.",
    dependencies=ACT + OWN,
)
async def recheck_asset(
    asset_id: int,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> ScanResponse:
    job = await decisions.recheck(session, code, asset_id, current_user, request)
    return ScanResponse(message="Check queued", scan=inventory.scan_detail(job))


@inventory_router.put(
    "/{customer_code}/assets/{asset_id}/triage",
    response_model=AssetResponse,
    description="Set an asset's triage status, who looks after it, and a note.",
    dependencies=ACT + OWN,
)
async def put_triage(
    asset_id: int,
    body: TriageUpdate,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> AssetResponse:
    await decisions.set_triage(session, code, asset_id, body, current_user, request)
    return await _asset(session, code, asset_id, "Triage saved")


@inventory_router.put(
    "/{customer_code}/assets/{asset_id}/criticality",
    response_model=AssetResponse,
    description="Set how critical an asset is, or null for Not set.",
    dependencies=ACT + OWN,
)
async def put_criticality(
    asset_id: int,
    body: CriticalityUpdate,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> AssetResponse:
    await decisions.set_criticality(session, code, asset_id, body, current_user, request)
    return await _asset(session, code, asset_id, "Criticality saved")


@inventory_router.put(
    "/{customer_code}/assets/{asset_id}/agents",
    response_model=AssetResponse,
    description="Say which agents answer on one port of an asset or on every port, and which don't. CoPilot goes by it.",
    dependencies=ACT + OWN,
)
async def put_agents(
    asset_id: int,
    body: AgentsUpdate,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> AssetResponse:
    await decisions.set_agents(session, code, asset_id, body, current_user, request)
    return await _asset(session, code, asset_id, "Agents saved")


@inventory_router.post(
    "/{customer_code}/assets/{asset_id}/dismiss",
    response_model=AssetResponse,
    description="Never look at an asset again, with the reason (admin). Its open findings are resolved.",
    dependencies=CHANGE + OWN,
)
async def dismiss_asset(
    asset_id: int,
    body: Dismissal,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> AssetResponse:
    await decisions.dismiss(session, code, asset_id, body, current_user, request)
    return await _asset(session, code, asset_id, "Asset dismissed")


@inventory_router.post(
    "/{customer_code}/assets/{asset_id}/restore",
    response_model=AssetResponse,
    description="Take a dismissal back (admin). The seeds decide again whether the asset is in scope.",
    dependencies=CHANGE + OWN,
)
async def restore_asset(
    asset_id: int,
    body: Decision,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> AssetResponse:
    await decisions.restore(session, code, asset_id, body, current_user, request)
    return await _asset(session, code, asset_id, "Asset restored")


# --- a customer's services ----------------------------------------------------------------------------


@inventory_router.get(
    "/{customer_code}/services/{service_id}",
    response_model=ServiceResponse,
    description="One port with everything the last scan that recognised it read from it, its scripts' output included.",
    dependencies=READ + OWN,
)
async def get_service(
    service_id: int,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
) -> ServiceResponse:
    return ServiceResponse(message="Service", service=await inventory.read_service(session, code, service_id, naive_now()))
