"""The SOCFortress Wazuh rule packs (#1447), under ``/api/wazuh_rule_packs``. The release and the manager are the
deployment's, so every route is an admin's, by the token and by the role in the database. Nothing here changes the
Wazuh manager: these routes fetch, verify and compare.
"""

from fastapi import APIRouter
from fastapi import Depends
from fastapi import File
from fastapi import HTTPException
from fastapi import Path
from fastapi import Query
from fastapi import Request
from fastapi import Security
from fastapi import UploadFile

from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)
from app.wazuh_rule_packs.domain.bundle import MAX_BUNDLE_BYTES
from app.wazuh_rule_packs.schema.manifest import FILE_NAME
from app.wazuh_rule_packs.schema.manifest import PACK_ID
from app.wazuh_rule_packs.schema.packs import FileDiff
from app.wazuh_rule_packs.schema.packs import PacksOverview
from app.wazuh_rule_packs.schema.packs import SyncCheck
from app.wazuh_rule_packs.schema.packs import SyncOutcome
from app.wazuh_rule_packs.schema.packs import SyncStatus
from app.wazuh_rule_packs.services import packs as packs_service
from app.wazuh_rule_packs.services import sync

wazuh_rule_packs_router = APIRouter()

ADMIN_ONLY = "Only an admin can see and manage the SOCFortress Wazuh rule packs"


async def admin_only(current_user: User = Depends(AuthHandler().get_current_user)) -> None:
    """By the role in the database too: a token issued before a demotion still says admin."""
    if current_user.role_id != RoleEnum.admin:
        raise HTTPException(status_code=403, detail=ADMIN_ONLY)


ADMIN = [Security(AuthHandler().require_any_scope("admin")), Depends(admin_only)]
ADMIN_WRITE = ADMIN + [Depends(refuse_talon_service_account_dependency)]
PackId = Path(..., pattern=PACK_ID, max_length=64)


@wazuh_rule_packs_router.get(
    "/status",
    response_model=SyncStatus,
    dependencies=ADMIN,
    description="Whether this CoPilot checks for SOCFortress releases, the release it holds, and the last check.",
)
async def get_status() -> SyncStatus:
    return await sync.get_status()


@wazuh_rule_packs_router.get(
    "/packs",
    response_model=PacksOverview,
    dependencies=ADMIN,
    description="Every pack of the stored release against the Wazuh manager's files. Read only.",
)
async def get_packs(refresh: bool = Query(False, description="Read the manager again instead of the last minute's read")) -> PacksOverview:
    if refresh:
        packs_service.forget_manager_cache()
    return await packs_service.overview(refresh=refresh)


@wazuh_rule_packs_router.post(
    "/sync",
    response_model=SyncCheck,
    dependencies=ADMIN_WRITE,
    description="Check for a newer release now. 409 while a check or an upload is under way.",
)
async def check_now(request: Request, current_user: User = Depends(AuthHandler().get_current_user)) -> SyncCheck:
    if sync.check_running():
        raise HTTPException(status_code=409, detail="A check for a release is already under way.")
    return await sync.run_sync(trigger="manual", actor=current_user, request=request)


@wazuh_rule_packs_router.post(
    "/bundle",
    response_model=SyncCheck,
    dependencies=ADMIN_WRITE,
    description="Upload a release bundle.json (for a CoPilot that can't reach GitHub): verified and stored as a fetched one is.",
)
async def upload_bundle(
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(AuthHandler().get_current_user),
) -> SyncCheck:
    if sync.check_running():
        raise HTTPException(status_code=409, detail="A check for a release is already under way.")
    raw = await file.read(MAX_BUNDLE_BYTES + 1)
    if len(raw) > MAX_BUNDLE_BYTES:
        raise HTTPException(status_code=413, detail=f"A release bundle is at most {MAX_BUNDLE_BYTES // (1024 * 1024)} MiB.")
    check = await sync.upload_release(raw, current_user, request)
    if check.outcome not in (SyncOutcome.STORED, SyncOutcome.UP_TO_DATE):
        raise HTTPException(status_code=400 if check.outcome != SyncOutcome.STORAGE_ERROR else 502, detail=check.message)
    return check


@wazuh_rule_packs_router.post(
    "/packs/{pack_id}/ignore",
    dependencies=ADMIN_WRITE,
    description="Dismiss a pack's update until the pack changes again.",
)
async def ignore_pack(request: Request, pack_id: str = PackId, current_user: User = Depends(AuthHandler().get_current_user)) -> dict:
    return await packs_service.set_ignored(pack_id, True, current_user, request)


@wazuh_rule_packs_router.delete(
    "/packs/{pack_id}/ignore",
    dependencies=ADMIN_WRITE,
    description="Show a dismissed pack's update again.",
)
async def unignore_pack(request: Request, pack_id: str = PackId, current_user: User = Depends(AuthHandler().get_current_user)) -> dict:
    return await packs_service.set_ignored(pack_id, False, current_user, request)


@wazuh_rule_packs_router.get(
    "/packs/{pack_id}/files/{file_name}/diff",
    response_model=FileDiff,
    dependencies=ADMIN,
    description="The manager's copy of one of a pack's files against the release's, as a unified diff.",
)
async def get_file_diff(
    pack_id: str = PackId,
    file_name: str = Path(..., pattern=FILE_NAME, max_length=255),
) -> FileDiff:
    return await packs_service.file_diff(pack_id, file_name)
