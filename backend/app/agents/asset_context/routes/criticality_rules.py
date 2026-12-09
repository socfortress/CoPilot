"""The criticality rules (#1434), under ``/api/criticality_rules``. One list for the whole deployment, so they
are an admin's. Every change is previewed first, and made only as the preview showed it.
"""

from typing import Optional

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Query
from fastapi import Request
from fastapi import Security
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.schema.asset_context import AssetTag
from app.agents.asset_context.schema.criticality_rules import RuleChangeResponse
from app.agents.asset_context.schema.criticality_rules import RulePreviewBody
from app.agents.asset_context.schema.criticality_rules import RulePreviewResponse
from app.agents.asset_context.schema.criticality_rules import RuleSaveBody
from app.agents.asset_context.schema.criticality_rules import RulesResponse
from app.agents.asset_context.services import criticality_rules as svc
from app.agents.asset_context.services.asset_context import (
    refuse_talon_service_account_writes,
)
from app.agents.asset_context.utils.software import PUBLIC_IP
from app.agents.asset_context.utils.software import SOFTWARE
from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.db.db_session import get_db

criticality_rules_router = APIRouter()

ADMIN_ONLY = "Only an admin can see and change the criticality rules"


async def admin_only(current_user: User = Depends(AuthHandler().get_current_user)) -> None:
    """By the role in the database too: a token issued before a demotion still says admin."""
    if current_user.role_id != RoleEnum.admin:
        raise HTTPException(status_code=403, detail=ADMIN_ONLY)


ADMIN = [Security(AuthHandler().require_any_scope("admin")), Depends(admin_only)]
ADMIN_WRITE = ADMIN + [Depends(refuse_talon_service_account_writes)]


@criticality_rules_router.get(
    "",
    response_model=RulesResponse,
    description="The criticality rules, each with how many agents it matches and how many it sets, and every automatic tag there is.",
    dependencies=ADMIN,
)
async def get_criticality_rules(session: AsyncSession = Depends(get_db)) -> RulesResponse:
    rules = await svc.list_rules(session)
    automatic = [AssetTag(key=key, value=value) for key, value in [*(software.tag for software in SOFTWARE), PUBLIC_IP]]
    return RulesResponse(success=True, message=f"{len(rules)} rule(s)", rules=rules, automatic_tags=automatic)


@criticality_rules_router.post(
    "/preview",
    response_model=RulePreviewResponse,
    description=(
        "What saving, switching or deleting a rule would do to the agents and their open alerts. Writes nothing. "
        "A 409 means someone changed the rule since you read it."
    ),
    dependencies=ADMIN_WRITE,
)
async def preview_criticality_rule(body: RulePreviewBody, session: AsyncSession = Depends(get_db)) -> RulePreviewResponse:
    review = await svc.preview(body.rule_id, body.version, body.rule, session)
    return RulePreviewResponse(success=True, message=f"{review.changing} agent(s) would change level", review=review)


@criticality_rules_router.post(
    "",
    response_model=RuleChangeResponse,
    description="Add a rule, as the preview showed it. A 409 means nothing was saved: something changed since, or an agent is in use.",
    dependencies=ADMIN_WRITE,
)
async def create_criticality_rule(
    body: RuleSaveBody,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> RuleChangeResponse:
    return await _change(None, body, body.review, current_user, session, request)


@criticality_rules_router.put(
    "/{rule_id}",
    response_model=RuleChangeResponse,
    description="Replace a rule, or switch it on or off, as the preview showed it. A 409 means nothing was saved.",
    dependencies=ADMIN_WRITE,
)
async def update_criticality_rule(
    rule_id: int,
    body: RuleSaveBody,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> RuleChangeResponse:
    return await _change(rule_id, body, body.review, current_user, session, request)


@criticality_rules_router.delete(
    "/{rule_id}",
    response_model=RuleChangeResponse,
    description="Delete a rule, as the preview showed it. A 409 means nothing was deleted.",
    dependencies=ADMIN_WRITE,
)
async def delete_criticality_rule(
    rule_id: int,
    request: Request,
    review: str = Query(..., min_length=1, max_length=128, description="The preview's `review`"),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> RuleChangeResponse:
    return await _change(rule_id, None, review, current_user, session, request)


async def _change(
    rule_id: Optional[int],
    body: Optional[RuleSaveBody],
    review: str,
    user: User,
    session: AsyncSession,
    request: Request,
) -> RuleChangeResponse:
    saved_id, changed = await svc.change(rule_id, body.rule if body else None, review, user, session, request)
    message = f"Rule {'saved' if body else 'deleted'}: {changed} agent(s) changed level"
    return RuleChangeResponse(success=True, message=message, rule_id=saved_id, changed=changed)
