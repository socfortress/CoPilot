"""An alert's assets with their agents' asset context (#1410), for the alert's Overview.

The alert is checked as reading it is (``get_alert_by_id`` with the caller: its tags; then its
customer). Each asset shows the agent stored for it (``agent_match``: among the alert's customer's
agents only, and only while the agent is still that customer's), which is the agent the alert's
priority counts (#1412); the entries whose agents' criticality the priority went by say so
(``decides_priority``: the highest level among them, every asset when they lowered it).
An asset not matched yet (created before the match was stored, until the job reaches it) is looked up
now and marked ``match_pending``: the priority doesn't count it until it is stored.
"""

from typing import Iterable
from typing import List
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.schema.asset_context import AlertAssetContext
from app.agents.asset_context.schema.asset_context import AssetTag
from app.agents.asset_context.services.agent_match import stored_matches
from app.agents.asset_context.services.asset_context import automatic_tags
from app.agents.asset_context.services.asset_context import knowledge_roles
from app.agents.asset_context.services.asset_context import same_customer
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.auth.models.users import User
from app.db.universal_models import AgentAssetContext
from app.db.universal_models import AgentAssetTag
from app.db.universal_models import Agents
from app.incidents.services.alert_priority import WEIGHT_NONE
from app.incidents.services.alert_priority import AssetFact
from app.incidents.services.db_operations import get_alert_by_id
from app.middleware.customer_access import customer_access_handler


async def alert_asset_context(alert_id: int, user: User, session: AsyncSession) -> List[AlertAssetContext]:
    """The alert's assets with their agents' criticality and context, after the checks of reading the
    alert. Notes are included: the route is the SOC's (admin and analyst)."""
    alert = await get_alert_by_id(alert_id, session, user=user)
    if not await customer_access_handler.check_customer_access(user, alert.customer_code, session):
        raise HTTPException(status_code=403, detail=f"Access denied to alert {alert_id} - insufficient customer permissions")
    assets = alert.assets or []
    matches = await stored_matches(alert.customer_code, assets, session)
    agent_ids = [match.agent.id for match in matches.values() if match.agent is not None]
    contexts = {}
    tags = {}
    automatic = {}
    if agent_ids:
        for agent, tag in await automatic_tags(session, Agents.id.in_(agent_ids)):
            automatic.setdefault(agent.id, []).append(tag)
        for row in (await session.execute(select(AgentAssetContext).where(AgentAssetContext.agent_row_id.in_(agent_ids)))).scalars():
            contexts[row.agent_row_id] = row
        query = select(AgentAssetTag).where(AgentAssetTag.agent_row_id.in_(agent_ids)).order_by(AgentAssetTag.id)
        for row in (await session.execute(query)).scalars():
            tags.setdefault(row.agent_row_id, []).append(row)
    hosts = [asset.asset_name for asset in assets] + [match.agent.hostname for match in matches.values() if match.agent is not None]
    roles = await knowledge_roles(alert.customer_code, hosts, session)

    # The priority's own rule over the same stored matches: the assets at the highest criticality it went
    # by. When they lowered it every asset is one of them, since it takes them all being Low.
    facts = [
        AssetFact(
            asset_id=asset.id,
            asset_name=asset.asset_name,
            criticality=normalize_criticality(matches[asset.id].agent.criticality) if _counted(matches[asset.id]) else None,
            has_agent=_counted(matches[asset.id]),
            pending=matches[asset.id].pending,
        )
        for asset in sorted(assets, key=lambda asset: asset.id)
    ]
    top = max((fact.weight for fact in facts), default=WEIGHT_NONE)
    deciding = {fact.asset_id for fact in facts if fact.has_agent and fact.weight == top} if top != WEIGHT_NONE else set()

    entries = []
    for asset in assets:
        match = matches[asset.id]
        names = {_folded(asset.asset_name)}
        fields = {}
        if match.agent is not None:
            names.add(_folded(match.agent.hostname))
            fields = _agent_fields(match.agent, contexts.get(match.agent.id), tags.get(match.agent.id, []))
        entries.append(
            AlertAssetContext(
                asset_id=asset.id,
                asset_name=asset.asset_name,
                match=match.how,
                match_pending=match.pending,
                decides_priority=asset.id in deciding,
                knowledge_roles=_roles_for(names, roles),
                automatic_tags=automatic.get(match.agent.id, []) if match.agent is not None else [],
                **fields,
            ),
        )
    return entries


def _counted(match) -> bool:
    """Whether the priority counts this asset's agent: a stored match, not a lookup made now."""
    return match.agent is not None and not match.pending


def _folded(value: Optional[str]) -> str:
    return value.casefold() if isinstance(value, str) else ""


def _agent_fields(agent: Agents, context: Optional[AgentAssetContext], tags: List[AgentAssetTag]) -> dict:
    """What the alert shows of a matched agent: only what was written for its current customer."""
    if context is not None and not same_customer(context.customer_code, agent.customer_code):
        context = None
    return {
        "agent_id": agent.agent_id,
        "hostname": agent.hostname,
        "customer_code": agent.customer_code,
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
