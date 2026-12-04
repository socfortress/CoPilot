"""An alert's assets with their agents' asset context (#1410), for the alert's Overview.

The alert is checked as reading it is (``get_alert_by_id`` with the caller: its tags; then its
customer). Each asset is then matched to an agent **of the alert's customer only**. Ingest found an
asset's agent by host name across every customer (``incident_alert.retrieve_agent_details_from_db``),
so the agent id an asset carries can be another customer's agent's, and two customers can each have a
``web-01``. So here an agent id counts only together with the asset's host name; then the host name
alone; then the Velociraptor client id; always among the alert's customer's agents. Several matches
show nothing rather than a guess (``ambiguous``).

``resolve_assets`` is the one lookup from an alert's assets to their agents, so prioritization by
criticality (phase 2) reads the same agents the analyst sees on the alert.
"""

from typing import Iterable
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.schema.asset_context import AlertAssetContext
from app.agents.asset_context.schema.asset_context import AssetTag
from app.agents.asset_context.services.asset_context import knowledge_roles
from app.agents.asset_context.services.asset_context import same_customer
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.auth.models.users import User
from app.db.universal_models import AgentAssetContext
from app.db.universal_models import AgentAssetTag
from app.db.universal_models import Agents
from app.incidents.schema.db_operations import AssetBase
from app.incidents.services.db_operations import get_alert_by_id
from app.middleware.customer_access import customer_access_handler

MATCH_AGENT_ID = "agent_id"
MATCH_HOSTNAME = "hostname"
MATCH_VELOCIRAPTOR = "velociraptor_id"
MATCH_NONE = "none"
MATCH_AMBIGUOUS = "ambiguous"


def _client_id(value: Optional[str]) -> Optional[str]:
    """A Velociraptor client id (``C.`` and hex), never a placeholder two agents could share."""
    return value if isinstance(value, str) and value.startswith("C.") and len(value) > 2 else None


def _folded(value: Optional[str]) -> str:
    return value.casefold() if isinstance(value, str) else ""


async def _candidates(customer_code: str, assets: Sequence[AssetBase], session: AsyncSession) -> List[Agents]:
    ids = sorted({asset.agent_id for asset in assets if asset.agent_id})
    names = sorted({asset.asset_name.lower() for asset in assets if asset.asset_name})
    clients = sorted({client for client in (_client_id(asset.velociraptor_id) for asset in assets) if client})
    conditions = []
    if ids:
        conditions.append(Agents.agent_id.in_(ids))
    if names:
        conditions.append(func.lower(Agents.hostname).in_(names))
    if clients:
        conditions.append(Agents.velociraptor_id.in_(clients))
    if not conditions:
        return []
    query = select(Agents).where(Agents.customer_code == customer_code, or_(*conditions)).order_by(Agents.id)
    return list((await session.execute(query)).scalars().all())


def match_agent(asset: AssetBase, candidates: Iterable[Agents]) -> Tuple[Optional[Agents], str]:
    """The asset's agent among ``candidates`` (the alert's customer's agents), and how it was found."""
    agents = list(candidates)
    name = _folded(asset.asset_name)
    steps = []
    if asset.agent_id and name:
        steps.append((MATCH_AGENT_ID, [a for a in agents if a.agent_id == asset.agent_id and _folded(a.hostname) == name]))
    if name:
        steps.append((MATCH_HOSTNAME, [a for a in agents if _folded(a.hostname) == name]))
    client = _client_id(asset.velociraptor_id)
    if client:
        steps.append((MATCH_VELOCIRAPTOR, [a for a in agents if a.velociraptor_id == client]))
    for how, found in steps:
        if len(found) == 1:
            return found[0], how
        if len(found) > 1:
            return None, MATCH_AMBIGUOUS
    return None, MATCH_NONE


async def resolve_assets(
    customer_code: Optional[str],
    assets: Sequence[AssetBase],
    session: AsyncSession,
) -> List[Tuple[AssetBase, Optional[Agents], str]]:
    """Each asset with its agent (or None) and how it was found, among ``customer_code``'s agents only."""
    if not customer_code:
        return [(asset, None, MATCH_NONE) for asset in assets]
    candidates = await _candidates(customer_code, assets, session)
    return [(asset, *match_agent(asset, candidates)) for asset in assets]


async def alert_asset_context(alert_id: int, user: User, session: AsyncSession) -> List[AlertAssetContext]:
    """The alert's assets with their agents' criticality and context, after the checks of reading the
    alert. Notes are included: the route is the SOC's (admin and analyst)."""
    alert = await get_alert_by_id(alert_id, session, user=user)
    if not await customer_access_handler.check_customer_access(user, alert.customer_code, session):
        raise HTTPException(status_code=403, detail=f"Access denied to alert {alert_id} - insufficient customer permissions")
    resolved = await resolve_assets(alert.customer_code, alert.assets or [], session)
    agent_ids = [agent.id for _asset, agent, _how in resolved if agent is not None]
    contexts = {}
    tags = {}
    if agent_ids:
        for row in (await session.execute(select(AgentAssetContext).where(AgentAssetContext.agent_row_id.in_(agent_ids)))).scalars():
            contexts[row.agent_row_id] = row
        query = select(AgentAssetTag).where(AgentAssetTag.agent_row_id.in_(agent_ids)).order_by(AgentAssetTag.id)
        for row in (await session.execute(query)).scalars():
            tags.setdefault(row.agent_row_id, []).append(row)
    hosts = [asset.asset_name for asset, _agent, _how in resolved] + [agent.hostname for _asset, agent, _how in resolved if agent]
    roles = await knowledge_roles(alert.customer_code, hosts, session)

    entries = []
    for asset, agent, how in resolved:
        names = {_folded(asset.asset_name)}
        fields = {}
        if agent is not None:
            names.add(_folded(agent.hostname))
            fields = _agent_fields(agent, contexts.get(agent.id), tags.get(agent.id, []))
        entries.append(
            AlertAssetContext(
                asset_id=asset.id,
                asset_name=asset.asset_name,
                match=how,
                knowledge_roles=_roles_for(names, roles),
                **fields,
            ),
        )
    return entries


def _agent_fields(agent: Agents, context: Optional[AgentAssetContext], tags: List[AgentAssetTag]) -> dict:
    """What the alert shows of a matched agent: only what was written for its current customer."""
    if context is not None and not same_customer(context.customer_code, agent.customer_code):
        context = None
    return {
        "agent_id": agent.agent_id,
        "hostname": agent.hostname,
        "criticality": normalize_criticality(agent.criticality),
        "role": context.role if context else None,
        "services": list(context.services or []) if context else [],
        "owner": context.owner if context else None,
        "business_unit": context.business_unit if context else None,
        "notes": context.notes if context else None,
        "tags": [
            AssetTag(key=tag.tag_key, value=tag.tag_value or "") for tag in tags if same_customer(tag.customer_code, agent.customer_code)
        ],
    }


def _roles_for(names: Iterable[str], roles: dict) -> list:
    """The Customer Knowledge roles of any of these host names, each fact once."""
    found, seen = [], set()
    for name in sorted(names):
        for role in roles.get(name, []):
            if role.id not in seen:
                seen.add(role.id)
                found.append(role)
    return found
