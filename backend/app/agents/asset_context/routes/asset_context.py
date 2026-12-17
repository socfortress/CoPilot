"""An agent's asset context (#1410), under ``/api/agents``: its criticality, role, hosted services,
owner, business unit, tags and notes.

- Context, tags, summaries, options, the edit of many agents at once and the import of an asset list
  (#1430): admin and analyst (responders through the analyst scope), for the agents of their customers.
- Criticality: also a portal user, unless read-only on the agent's customer (#1312), as the older
  ``/critical`` and ``/noncritical`` routes allow.
- Every write refuses the Talon service account.

Included after the agents router, so none of these paths can shadow one of its routes.
"""

from typing import List
from typing import Optional

from fastapi import APIRouter
from fastapi import Depends
from fastapi import File
from fastapi import Form
from fastapi import Query
from fastapi import Request
from fastapi import Response
from fastapi import Security
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.schema.asset_context import AssetContextBody
from app.agents.asset_context.schema.asset_context import AssetContextOptionsResponse
from app.agents.asset_context.schema.asset_context import AssetContextResponse
from app.agents.asset_context.schema.asset_context import AssetContextSummariesResponse
from app.agents.asset_context.schema.asset_context import AssetTagBody
from app.agents.asset_context.schema.asset_context import CriticalityBody
from app.agents.asset_context.schema.asset_context import CriticalityResponse
from app.agents.asset_context.schema.asset_import import ImportPreviewResponse
from app.agents.asset_context.schema.asset_import import ImportResponse
from app.agents.asset_context.schema.bulk import BulkEditBody
from app.agents.asset_context.schema.bulk import BulkEditResponse
from app.agents.asset_context.schema.bulk import BulkPreviewBody
from app.agents.asset_context.schema.bulk import BulkPreviewResponse
from app.agents.asset_context.services import asset_context as svc
from app.agents.asset_context.services import asset_import
from app.agents.asset_context.services import bulk
from app.agents.asset_context.services.criticality import rule_behind
from app.agents.asset_context.services.criticality import set_criticality
from app.auth.models.users import SOC_ROLES
from app.auth.models.users import User
from app.auth.services.read_only import ensure_may_write
from app.auth.utils import AuthHandler
from app.db.db_session import get_db
from app.middleware.customer_access import verify_customer_code_access
from app.middleware.customer_query import customer_codes_query

asset_context_router = APIRouter()

SOC = [Security(AuthHandler().require_any_scope("admin", "analyst"))]
SOC_WRITE = SOC + [Depends(svc.refuse_talon_service_account_writes)]
#: The asset list's routes name their customer in ``?customer_code=``.
CUSTOMER = [Depends(verify_customer_code_access)]


@asset_context_router.get(
    "/asset-context/summaries",
    response_model=AssetContextSummariesResponse,
    description=(
        "Every visible agent with asset context or tags: criticality, role, services, owner, business unit, tags and automatic tags (no "
        "notes). Also every agent that couldn't be fully checked for automatic tags, with the reason in `inventory`."
    ),
    dependencies=SOC,
)
async def get_asset_context_summaries(
    customer_codes: Optional[List[str]] = Depends(customer_codes_query),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AssetContextSummariesResponse:
    found = await svc.summaries(current_user, session, customer_codes)
    return AssetContextSummariesResponse(success=True, message=f"{len(found)} agent(s)", summaries=found)


@asset_context_router.get(
    "/asset-context/options",
    response_model=AssetContextOptionsResponse,
    description="The roles, services, owners, business units, tags and automatic tags in use on the agents you can see.",
    dependencies=SOC,
)
async def get_asset_context_options(
    customer_codes: Optional[List[str]] = Depends(customer_codes_query),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AssetContextOptionsResponse:
    found = await svc.options(current_user, session, customer_codes)
    return AssetContextOptionsResponse(success=True, message="Asset context options", **found)


@asset_context_router.post(
    "/asset-context/bulk/preview",
    response_model=BulkPreviewResponse,
    description="What an edit of many agents would change, for a person to review. Writes nothing.",
    dependencies=SOC_WRITE,
)
async def preview_bulk_edit(
    body: BulkPreviewBody,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> BulkPreviewResponse:
    review = await bulk.preview(body, current_user, session)
    return BulkPreviewResponse(success=True, message=f"{review.changing} of {review.agents} agent(s) would change", review=review)


@asset_context_router.post(
    "/asset-context/bulk",
    response_model=BulkEditResponse,
    description=(
        "Edit the criticality, role, owner, business unit, services and tags of many agents, as the preview showed it: all of it or nothing. "
        "A field left out stays as it is, and null clears it. A 409 means nothing was saved: an agent changed since the preview, or is in use."
    ),
    dependencies=SOC_WRITE,
)
async def apply_bulk_edit(
    body: BulkEditBody,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> BulkEditResponse:
    return await bulk.apply(body, current_user, session, request)


@asset_context_router.get(
    "/asset-context/import/template",
    response_class=Response,
    description=(
        "The customer's agents as an asset list to fill in (CSV): host name, agent ID, criticality, role, services, owner and business unit, "
        "as recorded now. No tags or notes, so it can be sent to the customer."
    ),
    dependencies=SOC + CUSTOMER,
)
async def get_asset_list_template(
    customer_code: str = Query(..., max_length=64),
    session: AsyncSession = Depends(get_db),
) -> Response:
    name, content = await asset_import.template(customer_code, session)
    headers = {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"}
    return Response(content=content, media_type="text/csv; charset=utf-8", headers=headers)


@asset_context_router.post(
    "/asset-context/import/preview",
    response_model=ImportPreviewResponse,
    description=(
        "What an asset list (CSV) would change on the customer's agents, and the rows it leaves out, by line, for a person to review. "
        "Writes nothing."
    ),
    dependencies=SOC_WRITE + CUSTOMER,
)
async def preview_asset_import(
    customer_code: str = Query(..., max_length=64),
    file: UploadFile = File(..., description="The asset list: a CSV with a hostname column"),
    only_missing: bool = Form(False, description="Keep the criticality, role, owner and business unit an agent already has"),
    session: AsyncSession = Depends(get_db),
) -> ImportPreviewResponse:
    review = await asset_import.preview(customer_code, await asset_import.read_upload(file), only_missing, session)
    return ImportPreviewResponse(success=True, message=f"{review.changing} of {review.agents} agent(s) would change", review=review)


@asset_context_router.post(
    "/asset-context/import",
    response_model=ImportResponse,
    description=(
        "Import an asset list (CSV) as the preview showed it: all of it or nothing. An empty cell changes nothing, and services and tags are "
        "only added. A 409 means nothing was saved: an agent changed since the preview, or is in use."
    ),
    dependencies=SOC_WRITE + CUSTOMER,
)
async def apply_asset_import(
    request: Request,
    customer_code: str = Query(..., max_length=64),
    file: UploadFile = File(..., description="The same file as the preview"),
    only_missing: bool = Form(False),
    review: str = Form(..., min_length=1, max_length=128, description="The preview's `review`"),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ImportResponse:
    data = await asset_import.read_upload(file)
    return await asset_import.apply(customer_code, data, only_missing, review, current_user, session, request)


@asset_context_router.get(
    "/{agent_id}/asset-context",
    response_model=AssetContextResponse,
    description=(
        "The agent's criticality, role, services, owner, business unit, notes and tags, the automatic tags for the software it runs, and "
        "the host's Customer Knowledge roles."
    ),
    dependencies=SOC,
)
async def get_asset_context(
    agent_id: str,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AssetContextResponse:
    found = await svc.get_context(agent_id, current_user, session)
    return AssetContextResponse(success=True, message="Asset context retrieved", asset_context=found)


@asset_context_router.put(
    "/{agent_id}/asset-context",
    response_model=AssetContextResponse,
    description="Replace the agent's role, services, owner, business unit and notes. A 409 means it changed after you read it.",
    dependencies=SOC_WRITE,
)
async def put_asset_context(
    agent_id: str,
    body: AssetContextBody,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AssetContextResponse:
    saved = await svc.save_context(agent_id, body, current_user, session, request)
    return AssetContextResponse(success=True, message="Asset context saved", asset_context=saved)


@asset_context_router.delete(
    "/{agent_id}/asset-context",
    response_model=AssetContextResponse,
    description=(
        "Clear the agent's role, services, owner, business unit, notes and tags. Its automatic tags stay, and so does its criticality, "
        "unless a rule gave it for one of the tags."
    ),
    dependencies=SOC_WRITE,
)
async def delete_asset_context(
    agent_id: str,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AssetContextResponse:
    cleared = await svc.delete_context(agent_id, current_user, session, request)
    return AssetContextResponse(success=True, message="Asset context cleared", asset_context=cleared)


@asset_context_router.post(
    "/{agent_id}/asset-context/tags",
    response_model=AssetContextResponse,
    description="Add a tag: a label, or a key and a value.",
    dependencies=SOC_WRITE,
)
async def add_asset_tag(
    agent_id: str,
    body: AssetTagBody,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AssetContextResponse:
    saved = await svc.add_tag(agent_id, body, current_user, session, request)
    return AssetContextResponse(success=True, message="Tag added", asset_context=saved)


@asset_context_router.delete(
    "/{agent_id}/asset-context/tags/{tag_id}",
    response_model=AssetContextResponse,
    description="Remove a tag.",
    dependencies=SOC_WRITE,
)
async def remove_asset_tag(
    agent_id: str,
    tag_id: int,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AssetContextResponse:
    saved = await svc.remove_tag(agent_id, tag_id, current_user, session, request)
    return AssetContextResponse(success=True, message="Tag removed", asset_context=saved)


@asset_context_router.put(
    "/{agent_id}/criticality",
    response_model=CriticalityResponse,
    description=(
        "Set the agent's criticality: Low, Medium, High or Critical, or null for Not set. Not set hands the agent to the criticality "
        "rules: when one matches it, the answer carries the level it gives."
    ),
    dependencies=[
        Security(AuthHandler().require_any_scope("admin", "analyst", "customer_user")),
        Depends(svc.refuse_talon_service_account_writes),
    ],
)
async def put_criticality(
    agent_id: str,
    body: CriticalityBody,
    request: Request,
    customer_code: Optional[str] = Query(
        None,
        max_length=50,
        description="The agent's customer, where two customers' agents share this agent id",
    ),
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> CriticalityResponse:
    agent = await svc.visible_agent(agent_id, current_user, session, customer_code=customer_code)
    # Criticality is the customer's data: a portal user who may only read it is refused (#1312).
    await ensure_may_write(current_user, agent.customer_code, session)
    changed = await set_criticality(agent, body.criticality, current_user, session, request)
    by_rule = body.criticality is None and agent.criticality is not None
    return CriticalityResponse(
        success=True,
        message="A criticality rule sets this agent's level" if by_rule else "Criticality updated" if changed else "Criticality unchanged",
        agent_id=agent.agent_id,
        criticality=agent.criticality,
        critical_asset=agent.critical_asset,
        criticality_rule=await rule_behind(agent, session) if by_rule and current_user.role_id in SOC_ROLES else None,
    )
