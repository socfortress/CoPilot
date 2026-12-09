"""The per-customer automation policy, the global automation switch and the dry-run route
(talon-analyst plan AP-2; SPEC D85, D86; ``services/talon_automation.py``), mounted at
``/api/talon/v2``:

- ``GET``/``PUT /automation/{customer_code}``: admin by token scope and by the database role; the
  Talon service account refused whatever its role. Whatever "Talon v2" says: it is how the policy
  is set before the start route is turned on. ``no-store``.
- ``GET``/``PUT /settings/automation``: the global switch, the same rules.
- ``POST /automation/dry-run``: admin or analyst by token, then "Talon v2" (404 while off), then the
  Talon service account only. The start route's body; nothing starts.

The agreement gate for levels 2-4 (talon-analyst plan AP-2b, SPEC D104; ``talon_automation_gate``):

- ``POST /automation/{customer_code}/promote``: the policy ``PUT``'s rules (admin, whatever "Talon
  v2" says). Turns ``auto`` on for a level whose target is ``auto``, on evidence or with
  ``acknowledge_no_evidence``.
- ``GET /automation/{customer_code}/starts``: admin or analyst by token (a responder's token carries
  analyst), admin, analyst or responder by role, the customer's own, then "Talon v2". The automated
  starts and dry runs with their judgments.
- ``PUT /automation/starts/{start_id}/judgment``: admin or responder by token and by role (D47, D76),
  the row's customer's own (else 404), then "Talon v2". A person's judgment: the gate's evidence.
- ``GET /automation/{customer_code}/verdicts``: admin by token and by role, the service account
  refused, then "Talon v2". The verdict context beside the score (D104 b), counted by talon-analyst
  (its FR-API-47) and relayed (``talon_automation_verdicts``); context only.
"""
from typing import Literal
from typing import Optional

from fastapi import APIRouter
from fastapi import Depends
from fastapi import Path
from fastapi import Query
from fastapi import Request
from fastapi import Security
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.schema.talon_automation import TalonAutomationDryRunResponse
from app.connectors.talon.schema.talon_automation import TalonAutomationJudgmentResponse
from app.connectors.talon.schema.talon_automation import TalonAutomationJudgmentUpdate
from app.connectors.talon.schema.talon_automation import TalonAutomationPolicyResponse
from app.connectors.talon.schema.talon_automation import TalonAutomationPolicyUpdate
from app.connectors.talon.schema.talon_automation import TalonAutomationPromote
from app.connectors.talon.schema.talon_automation import TalonAutomationStartsResponse
from app.connectors.talon.schema.talon_automation import TalonAutomationSwitchResponse
from app.connectors.talon.schema.talon_automation import TalonAutomationSwitchUpdate
from app.connectors.talon.schema.talon_automation import TalonAutomationVerdicts
from app.connectors.talon.schema.talon_collections import CollectStartBody
from app.connectors.talon.services import talon_automation as service
from app.connectors.talon.services import talon_automation_verdicts
from app.connectors.talon.services import talon_collections
from app.connectors.talon.services.talon_v2 import NO_STORE
from app.connectors.talon.services.talon_v2 import require_talon_v2
from app.db.db_session import get_db

talon_automation_router = APIRouter()

CUSTOMER_CODE = Path(..., min_length=1, max_length=64, description="The customer's code, exactly as CoPilot has it")


@talon_automation_router.post(
    "/automation/dry-run",
    response_model=TalonAutomationDryRunResponse,
    description=(
        "The Talon service account's dry run of POST /api/artifacts/collect/start: the same body and checks (the level on "
        "shadow or auto), the verdict recorded; nothing starts"
    ),
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst")), Depends(require_talon_v2())],
)
async def automation_dry_run(
    body: CollectStartBody,
    request: Request,
    response: Response,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TalonAutomationDryRunResponse:
    response.headers.update(NO_STORE)
    return await talon_collections.dry_run(current_user, body, request, session)


@talon_automation_router.get(
    "/automation/{customer_code}",
    response_model=TalonAutomationPolicyResponse,
    description="A customer's automation policy (no row: every level off)",
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
)
async def get_automation_policy(
    response: Response,
    customer_code: str = CUSTOMER_CODE,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TalonAutomationPolicyResponse:
    response.headers.update(NO_STORE)
    return await service.get_policy(current_user, session, customer_code)


@talon_automation_router.put(
    "/automation/{customer_code}",
    response_model=TalonAutomationPolicyResponse,
    description="Replace a customer's automation policy: any mode per level; raising level 3 or 4 needs acknowledge_risk",
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
)
async def put_automation_policy(
    body: TalonAutomationPolicyUpdate,
    request: Request,
    response: Response,
    customer_code: str = CUSTOMER_CODE,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TalonAutomationPolicyResponse:
    response.headers.update(NO_STORE)
    return await service.update_policy(current_user, session, customer_code, body, request)


@talon_automation_router.post(
    "/automation/{customer_code}/promote",
    response_model=TalonAutomationPolicyResponse,
    description=(
        "Turn auto on for a level 2-4 whose mode is auto: on evidence (the level is earned) or with acknowledge_no_evidence "
        "(recorded as an override). talon-analyst SPEC D104"
    ),
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
)
async def promote_automation_level(
    body: TalonAutomationPromote,
    request: Request,
    response: Response,
    customer_code: str = CUSTOMER_CODE,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TalonAutomationPolicyResponse:
    response.headers.update(NO_STORE)
    return await service.promote_level(current_user, session, customer_code, body, request)


@talon_automation_router.get(
    "/automation/{customer_code}/starts",
    response_model=TalonAutomationStartsResponse,
    description="A customer's automated starts and dry runs, newest first, with people's judgments of them",
    # A responder's token carries "analyst" too (#1219), so naming it here would add nothing.
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst")), Depends(require_talon_v2())],
)
async def list_automation_starts(
    response: Response,
    customer_code: str = CUSTOMER_CODE,
    alert_id: Optional[int] = Query(None, ge=1, le=2147483647),
    level: Optional[int] = Query(None, ge=1, le=4),
    mode: Optional[Literal["auto", "shadow"]] = Query(None),
    judged: Optional[bool] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    before_id: Optional[int] = Query(None, ge=1),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TalonAutomationStartsResponse:
    response.headers.update(NO_STORE)
    return await service.list_starts(
        current_user,
        session,
        customer_code,
        alert_id=alert_id,
        level=level,
        mode=mode,
        judged=judged,
        limit=limit,
        before_id=before_id,
    )


@talon_automation_router.get(
    "/automation/{customer_code}/verdicts",
    response_model=TalonAutomationVerdicts,
    description=(
        "The verdict context beside the agreement gate's score (D104 b): Talon's severity against people's TRUE_POSITIVE and "
        "FALSE_POSITIVE verdicts, testing-suspected reports left out, counted by talon-analyst. Context only"
    ),
    dependencies=[Security(AuthHandler().require_any_scope("admin")), Depends(require_talon_v2())],
)
async def get_automation_verdicts(
    response: Response,
    customer_code: str = CUSTOMER_CODE,
    days: int = Query(talon_automation_verdicts.DAYS_DEFAULT, ge=1, le=talon_automation_verdicts.DAYS_MAX),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
):
    response.headers.update(NO_STORE)
    return await talon_automation_verdicts.verdict_context(current_user, session, customer_code, days)


@talon_automation_router.put(
    "/automation/starts/{start_id}/judgment",
    response_model=TalonAutomationJudgmentResponse,
    description=(
        "A person's judgment of an automated start or dry run: agree ('would run', 'appropriate'), disagree with a reason "
        "('would not run', 'should not have run'), or null to clear. talon-analyst SPEC D104"
    ),
    dependencies=[Security(AuthHandler().require_any_scope("admin", "responder")), Depends(require_talon_v2())],
)
async def judge_automation_start(
    body: TalonAutomationJudgmentUpdate,
    request: Request,
    response: Response,
    start_id: int = Path(..., ge=1, le=2147483647),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TalonAutomationJudgmentResponse:
    response.headers.update(NO_STORE)
    return await service.judge(current_user, session, start_id, body, request)


@talon_automation_router.get(
    "/settings/automation",
    response_model=TalonAutomationSwitchResponse,
    description=(
        "The global automation switch: off, every automated start by the Talon service account is refused, and a single "
        "file not kept yet is cancelled"
    ),
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
)
async def get_automation_switch(
    response: Response,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TalonAutomationSwitchResponse:
    response.headers.update(NO_STORE)
    return await service.get_switch(current_user, session)


@talon_automation_router.put(
    "/settings/automation",
    response_model=TalonAutomationSwitchResponse,
    description="Turn automated starts on or off for every customer",
    dependencies=[Security(AuthHandler().require_any_scope("admin"))],
)
async def put_automation_switch(
    body: TalonAutomationSwitchUpdate,
    request: Request,
    response: Response,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TalonAutomationSwitchResponse:
    response.headers.update(NO_STORE)
    return await service.update_switch(current_user, session, body.automation_enabled, request)
