"""External attack surface setup routes (#1468), under ``/api/attack_surface``.

Admins, analysts and responders read their own customers' setup. Changing it is an admin's, by the
token's scope and by the user's role in the database, and never the Talon service account's: a change
decides what CoPilot sends probes to. No customer portal route.
"""

from fastapi import APIRouter
from fastapi import BackgroundTasks
from fastapi import Depends
from fastapi import Request
from fastapi import Security
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.schema.attack_surface import Answer
from app.attack_surface.schema.attack_surface import ExclusionCreate
from app.attack_surface.schema.attack_surface import ExclusionListResponse
from app.attack_surface.schema.attack_surface import ExclusionResponse
from app.attack_surface.schema.attack_surface import GlobalResponse
from app.attack_surface.schema.attack_surface import GlobalUpdate
from app.attack_surface.schema.attack_surface import SeedCreate
from app.attack_surface.schema.attack_surface import SeedImport
from app.attack_surface.schema.attack_surface import SeedImportResponse
from app.attack_surface.schema.attack_surface import SeedListResponse
from app.attack_surface.schema.attack_surface import SeedResponse
from app.attack_surface.schema.attack_surface import SettingsResponse
from app.attack_surface.schema.attack_surface import SettingsUpdate
from app.attack_surface.schema.attack_surface import SuggestionListResponse
from app.attack_surface.services import exclusions
from app.attack_surface.services import hints
from app.attack_surface.services import seeds
from app.attack_surface.services import settings
from app.attack_surface.services.common import require_admin
from app.attack_surface.services.common import stored_customer_code
from app.attack_surface.services.lookups import lookups_enabled
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)
from app.db.db_session import get_db
from app.middleware.customer_access import verify_customer_code_access

attack_surface_router = APIRouter()

READ = [Security(AuthHandler().require_any_scope("admin", "analyst"))]
CHANGE = [
    Security(AuthHandler().require_any_scope("admin")),
    Depends(require_admin),
    Depends(refuse_talon_service_account_dependency),
]
OWN = [Depends(verify_customer_code_access)]


# --- the deployment's switch --------------------------------------------------------------------------


@attack_surface_router.get(
    "/global",
    response_model=GlobalResponse,
    description="Whether this CoPilot may scan any customer.",
    dependencies=READ,
)
async def get_global(session: AsyncSession = Depends(get_db)) -> GlobalResponse:
    return await settings.read_global(session)


@attack_surface_router.put(
    "/global",
    response_model=GlobalResponse,
    description="Switch external scanning on or off for every customer (admin).",
    dependencies=CHANGE,
)
async def put_global(
    body: GlobalUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> GlobalResponse:
    return await settings.save_global(session, body, current_user, request)


# --- settings -----------------------------------------------------------------------------------------


@attack_surface_router.get(
    "/{customer_code}/settings",
    response_model=SettingsResponse,
    description="What is scanned for the customer and when, who confirmed its approval, and why it isn't scanned if it isn't.",
    dependencies=READ + OWN,
)
async def get_settings(code: str = Depends(stored_customer_code), session: AsyncSession = Depends(get_db)) -> SettingsResponse:
    return await settings.read_settings(session, code)


@attack_surface_router.put(
    "/{customer_code}/settings",
    response_model=SettingsResponse,
    description="Save the customer's scan settings (admin). Switching scanning on needs the approval text to be confirmed.",
    dependencies=CHANGE + OWN,
)
async def put_settings(
    body: SettingsUpdate,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> SettingsResponse:
    return await settings.save_settings(session, code, body, current_user, request)


# --- seeds --------------------------------------------------------------------------------------------


@attack_surface_router.get(
    "/{customer_code}/seeds",
    response_model=SeedListResponse,
    description="The domains, names and ranges declared as the customer's, with what suggests they are or aren't.",
    dependencies=READ + OWN,
)
async def get_seeds(
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> SeedListResponse:
    found = await seeds.list_seeds(session, code, current_user)
    return SeedListResponse(message=f"{len(found)} seed(s)", seeds=found, limit=seeds.MAX_SEEDS, lookups_enabled=lookups_enabled())


@attack_surface_router.post(
    "/{customer_code}/seeds",
    response_model=SeedResponse,
    description="Declare a domain, a name or a public range as the customer's (admin).",
    dependencies=CHANGE + OWN,
)
async def post_seed(
    body: SeedCreate,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> SeedResponse:
    return SeedResponse(message="Seed added", seed=await seeds.create_seed(session, code, body, current_user, request))


@attack_surface_router.get(
    "/{customer_code}/seeds/suggestions",
    response_model=SuggestionListResponse,
    description="What Customer Knowledge and the customer's WAFs already say is the customer's (admin). Asks the WAFs.",
    dependencies=CHANGE + OWN,
)
async def get_seed_suggestions(
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
) -> SuggestionListResponse:
    found, unread = await seeds.suggest(session, code)
    return SuggestionListResponse(message=f"{len(found)} suggestion(s)", suggestions=found, unread_wafs=unread)


@attack_surface_router.post(
    "/{customer_code}/seeds/import",
    response_model=SeedImportResponse,
    description="Add suggestions as seeds (admin). Each source is read again, and what it no longer says is refused.",
    dependencies=CHANGE + OWN,
)
async def import_seeds(
    body: SeedImport,
    request: Request,
    background: BackgroundTasks,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> SeedImportResponse:
    results, added = await seeds.import_seeds(session, code, body, current_user, request)
    background.add_task(hints.refresh_later, added)
    return SeedImportResponse(message=f"{len(added)} of {len(results)} added", results=results)


@attack_surface_router.post(
    "/{customer_code}/seeds/{seed_id}/check",
    response_model=SeedResponse,
    description="Ask the internet registries or Microsoft about a seed again (admin).",
    dependencies=CHANGE + OWN,
)
async def check_seed(
    seed_id: int,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> SeedResponse:
    return SeedResponse(message="Checked", seed=await seeds.check_seed(session, code, seed_id, current_user))


@attack_surface_router.delete(
    "/{customer_code}/seeds/{seed_id}",
    response_model=Answer,
    description="Take a seed out of the customer's scope (admin).",
    dependencies=CHANGE + OWN,
)
async def delete_seed(
    seed_id: int,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> Answer:
    await seeds.delete_seed(session, code, seed_id, current_user, request)
    return Answer(message="Seed removed")


# --- exclusions ---------------------------------------------------------------------------------------


@attack_surface_router.get(
    "/{customer_code}/exclusions",
    response_model=ExclusionListResponse,
    description="What is never scanned for the customer, and why. Expired exclusions no longer apply.",
    dependencies=READ + OWN,
)
async def get_exclusions(
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
) -> ExclusionListResponse:
    found = await exclusions.list_exclusions(session, code)
    return ExclusionListResponse(message=f"{len(found)} exclusion(s)", exclusions=found, limit=exclusions.MAX_EXCLUSIONS)


@attack_surface_router.post(
    "/{customer_code}/exclusions",
    response_model=ExclusionResponse,
    description="Never scan an address, a range, or a name and everything under it (admin).",
    dependencies=CHANGE + OWN,
)
async def post_exclusion(
    body: ExclusionCreate,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> ExclusionResponse:
    return ExclusionResponse(message="Excluded", exclusion=await exclusions.create_exclusion(session, code, body, current_user, request))


@attack_surface_router.delete(
    "/{customer_code}/exclusions/{exclusion_id}",
    response_model=Answer,
    description="Let an excluded address, range or name be scanned again (admin).",
    dependencies=CHANGE + OWN,
)
async def delete_exclusion(
    exclusion_id: int,
    request: Request,
    code: str = Depends(stored_customer_code),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> Answer:
    await exclusions.delete_exclusion(session, code, exclusion_id, current_user, request)
    return Answer(message="Exclusion removed")
