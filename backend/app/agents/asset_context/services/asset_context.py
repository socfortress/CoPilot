"""An agent's asset context (#1410): its role, hosted services, owner, business unit, notes and tags,
beside its criticality (``criticality.py``, the one writer of ``agents.criticality``).

Tenancy:

- **An agent is found among the caller's customers' agents** (``visible_agent``): another customer's
  is the same 404 as a missing one.
- **Context and tags count only while they are the agent's customer's.** Each row carries the customer
  it was written for. The Wazuh sync can move an agent to another customer; the new customer then never
  sees the old one's context, and the agent's next write removes it (``_purge_stale``).
- **An agent without a customer can't be given context** (409): there would be no customer to scope it
  to, and it would show to whichever customer the agent joins.
- **Lists and options are narrowed** with ``scoped_customer_codes``, where ``[]`` sees nothing.

Automatic tags (#1434) are read here beside the tags people add, by the same rules. Only the job writes them
(``automatic_tags.py``). The criticality rules go by both kinds, so they are applied to an agent as soon as
a person changes its tags.

Every write is audited with the old and new values, straight after its commit, and a save that changes
nothing writes nothing. ``version`` rises with every change of the context (not of its tags, which are
added and removed one at a time), so an edit made from a stale copy is a 409.
"""

from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

from fastapi import Depends
from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import and_
from sqlalchemy import case
from sqlalchemy import delete
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.agents.asset_context.schema.asset_context import AssetContextBody
from app.agents.asset_context.schema.asset_context import AssetContextOut
from app.agents.asset_context.schema.asset_context import AssetContextSummary
from app.agents.asset_context.schema.asset_context import AssetTag
from app.agents.asset_context.schema.asset_context import AssetTagBody
from app.agents.asset_context.schema.asset_context import AssetTagOut
from app.agents.asset_context.schema.asset_context import AutomaticTag
from app.agents.asset_context.schema.asset_context import KnowledgeRole
from app.agents.asset_context.schema.asset_context import TagOption
from app.agents.asset_context.services.criticality import follow_rules
from app.agents.asset_context.services.criticality import rule_behind
from app.agents.asset_context.utils import text
from app.agents.asset_context.utils.criticality import BAD_CRITICALITY_FILTER
from app.agents.asset_context.utils.criticality import NOT_SET
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.agents.asset_context.utils.criticality import requested_levels
from app.agents.asset_context.utils.software import FULL
from app.agents.asset_context.utils.software import UNCHECKED
from app.agents.asset_context.utils.software import describe
from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.talon.services.talon_service_account import is_talon_service_account
from app.db.db_session import get_db
from app.db.universal_models import AgentAssetContext
from app.db.universal_models import AgentAssetTag
from app.db.universal_models import AgentAutomaticTag
from app.db.universal_models import AgentInventoryCheck
from app.db.universal_models import Agents
from app.db.universal_models import CustomerKnowledgeItem
from app.middleware.customer_access import customer_access_handler
from app.middleware.customer_access import scoped_customer_codes
from app.time_utils import now_utc
from app.time_utils import to_naive_utc

MAX_TAGS = text.TAGS_MAX
MAX_TAG_FILTERS = text.MAX_TAG_FILTERS
#: The most values the options list per field, so a picker stays a picker.
MAX_OPTIONS = 500
#: Customer Knowledge's state for a fact talon-analyst reads (``customer_knowledge`` service).
KNOWLEDGE_APPROVED = "approved"
#: A check for automatic tags counts this long (the job runs every 30 minutes).
CHECK_COUNTS_FOR = timedelta(hours=3)

AGENT_NOT_FOUND = "Agent not found"
NO_CUSTOMER = "This agent has no customer yet: asset context is recorded per customer"
VERSION_CHANGED = "The asset context changed after you opened it: open it again to edit the latest version"
DUPLICATE_TAG = "This tag is already on the agent"
TOO_MANY_TAGS = f"An agent can hold at most {MAX_TAGS} tags: remove some first"
TAG_NOT_FOUND = "Tag not found"
BAD_TAG_FILTER = text.BAD_TAG_FILTER
TOO_MANY_TAG_FILTERS = text.TOO_MANY_TAG_FILTERS
TALON_REFUSED = "The Talon service account can't change an agent's criticality or asset context"


# ── guards ───────────────────────────────────────────────────────────────────────────────────────


async def refuse_talon_service_account_writes(
    current_user: User = Depends(AuthHandler().get_current_user),
    session: AsyncSession = Depends(get_db),
) -> None:
    """A route dependency for every write here. talon-analyst only reads assets; criticality is meant
    to weigh on prioritization, so its service account never sets it, nor the context beside it."""
    if await is_talon_service_account(current_user, session):
        logger.warning(f"Refused the Talon service account {current_user.username} on an asset context write")
        raise HTTPException(status_code=403, detail=TALON_REFUSED)


async def visible_agent(agent_id: str, user: User, session: AsyncSession, customer_code: Optional[str] = None) -> Agents:
    """The agent by its agent id, among the caller's customers' agents; a 404 otherwise. Ordered by
    row id, as the agent page's own lookup reads it (an agent id is unique per Wazuh manager only).

    ``customer_code`` picks one customer's agent where two customers' agents share the id (the agent
    list shows both); it narrows the caller's access, never widens it."""
    query = select(Agents).where(Agents.agent_id == agent_id).order_by(Agents.id)
    if customer_code:
        query = query.where(Agents.customer_code == customer_code)
    query = await customer_access_handler.filter_query_by_customer_access(user, session, query, Agents.customer_code)
    agent = (await session.execute(query)).scalars().first()
    if agent is None:
        raise HTTPException(status_code=404, detail=AGENT_NOT_FOUND)
    return agent


def same_customer(written_for: Optional[str], agent_customer: Optional[str]) -> bool:
    """Whether a row written for one customer counts for the agent now. Codes compare as MySQL's
    collation does (case-insensitively); no customer is nobody's."""
    return bool(written_for) and bool(agent_customer) and written_for.casefold() == agent_customer.casefold()


def _require_customer(agent: Agents) -> str:
    if not agent.customer_code:
        raise HTTPException(status_code=409, detail=NO_CUSTOMER)
    return agent.customer_code


# ── reads ────────────────────────────────────────────────────────────────────────────────────────


async def current_context(agent: Agents, session: AsyncSession) -> Optional[AgentAssetContext]:
    row = await session.get(AgentAssetContext, agent.id)
    return row if row is not None and same_customer(row.customer_code, agent.customer_code) else None


async def current_tags(agent: Agents, session: AsyncSession) -> List[AgentAssetTag]:
    rows = (await session.execute(select(AgentAssetTag).where(AgentAssetTag.agent_row_id == agent.id).order_by(AgentAssetTag.id))).scalars()
    return [row for row in rows if same_customer(row.customer_code, agent.customer_code)]


def _aware(moment: datetime) -> datetime:
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment


def _iso(moment: Optional[datetime]) -> Optional[str]:
    return _aware(moment).isoformat() if moment is not None else None


async def knowledge_roles(
    customer_code: Optional[str],
    hostnames: Iterable[Optional[str]],
    session: AsyncSession,
) -> Dict[str, List[KnowledgeRole]]:
    """Customer Knowledge's ``asset_role`` facts for these hosts, by host name case-folded: approved and
    unexpired, of ``customer_code`` only. A customer holds at most 1,000 facts, so they are matched here
    rather than with a LIKE on the natural key, where ``_`` in a host name is a wildcard."""
    hosts = {name.casefold() for name in hostnames if isinstance(name, str) and name}
    if not customer_code or not hosts:
        return {}
    query = (
        select(CustomerKnowledgeItem)
        .where(
            CustomerKnowledgeItem.customer_code == customer_code,
            CustomerKnowledgeItem.kind == "asset_role",
            CustomerKnowledgeItem.status == KNOWLEDGE_APPROVED,
        )
        .order_by(CustomerKnowledgeItem.id)
    )
    now = now_utc()
    found: Dict[str, List[KnowledgeRole]] = {}
    for row in (await session.execute(query)).scalars():
        value = row.value if isinstance(row.value, dict) else {}
        host, role = value.get("host"), value.get("role")
        if not isinstance(host, str) or not isinstance(role, str) or host.casefold() not in hosts:
            continue
        if row.expires_at is not None and _aware(row.expires_at) <= now:
            continue
        owner = value.get("owner")
        found.setdefault(host.casefold(), []).append(
            KnowledgeRole(
                id=row.id,
                role=role,
                crown_jewel=value.get("crown_jewel") is True,
                owner=owner if isinstance(owner, str) else None,
                note=row.note,
            ),
        )
    return found


#: What a list shows of an agent, read without the whole row.
_AGENT = (Agents.id, Agents.agent_id, Agents.hostname, Agents.customer_code, Agents.criticality)


async def automatic_tags(session: AsyncSession, *where: Any) -> List[Tuple[Any, AutomaticTag]]:
    """The automatic tags these clauses match, each with its agent (``_AGENT``'s columns): only those found
    for the customer the agent has now."""
    tag = AgentAutomaticTag
    query = select(*_AGENT, tag.tag_key, tag.tag_value, tag.evidence, tag.found_at, tag.missing_days)
    query = query.join(tag, tag_join(tag)).where(*where).order_by(Agents.id, tag.tag_key, tag.tag_value)
    return [
        (
            row,
            AutomaticTag(
                key=row.tag_key,
                value=row.tag_value,
                evidence=describe(row.tag_key, row.tag_value, row.evidence, row.missing_days),
                found_at=_iso(row.found_at),
                missing_days=row.missing_days,
            ),
        )
        for row in (await session.execute(query)).all()
    ]


def _check_counts_from() -> datetime:
    return to_naive_utc(now_utc() - CHECK_COUNTS_FOR)


def not_fully_checked() -> Any:
    """Selects the agents that couldn't be fully checked for automatic tags, or not lately, with their
    ``inventory`` state."""
    check = AgentInventoryCheck
    state = case((check.checked_at >= _check_counts_from(), check.status), else_=UNCHECKED)
    query = select(*_AGENT, state.label("inventory")).outerjoin(check, check.agent_row_id == Agents.id)
    return query.where(Agents.customer_code != "", state != FULL)


def _tag_out(row: AgentAssetTag) -> AssetTagOut:
    return AssetTagOut(
        id=row.id,
        key=row.tag_key,
        value=row.tag_value or "",
        created_at=_iso(row.created_at),
        created_by=row.created_by_username,
    )


async def context_out(agent: Agents, session: AsyncSession) -> AssetContextOut:
    row = await current_context(agent, session)
    tags = await current_tags(agent, session)
    roles = await knowledge_roles(agent.customer_code, [agent.hostname], session)
    automatic = await automatic_tags(session, Agents.id == agent.id)
    check = await session.get(AgentInventoryCheck, agent.id)
    current = check is not None and to_naive_utc(check.checked_at) >= _check_counts_from()
    return AssetContextOut(
        agent_id=agent.agent_id,
        hostname=agent.hostname,
        customer_code=agent.customer_code,
        criticality=normalize_criticality(agent.criticality),
        critical_asset=bool(agent.critical_asset),
        criticality_rule=await rule_behind(agent, session),
        role=row.role if row else None,
        services=list(row.services or []) if row else [],
        owner=row.owner if row else None,
        business_unit=row.business_unit if row else None,
        notes=row.notes if row else None,
        tags=[_tag_out(tag) for tag in tags],
        version=row.version if row else 0,
        updated_at=_iso(row.updated_at) if row else None,
        updated_by=row.updated_by_username if row else None,
        knowledge_roles=roles.get(agent.hostname.casefold(), []) if agent.hostname else [],
        automatic_tags=[tag for _agent, tag in automatic],
        inventory=(check.status if current else UNCHECKED) if agent.customer_code else None,
        inventory_checked_at=_iso(check.checked_at) if check else None,
    )


async def get_context(agent_id: str, user: User, session: AsyncSession) -> AssetContextOut:
    agent = await visible_agent(agent_id, user, session)
    return await context_out(agent, session)


# ── writes ───────────────────────────────────────────────────────────────────────────────────────


async def _purge_stale(agent: Agents, code: str, session: AsyncSession) -> int:
    """Remove what was written for the agent's previous customer (the sync moved it). Returns how many
    rows went: they were never shown, and are never kept."""
    gone = 0
    for model in (AgentAssetContext, AgentAssetTag):
        stale = (model.agent_row_id == agent.id, func.lower(model.customer_code) != code.lower())
        # Looked for first: on MySQL a DELETE that finds none locks the gap where the next agent's go, and two
        # people adding a tag there at once would deadlock.
        if (await session.execute(select(func.count()).select_from(model).where(*stale))).scalar():
            gone += (await session.execute(delete(model).where(*stale))).rowcount or 0
    if gone:
        logger.info(f"Removed {gone} asset context row(s) of agent {agent.agent_id} written for a previous customer")
    return gone


def _fields(row: Optional[AgentAssetContext]) -> Dict[str, Any]:
    if row is None:
        return {"role": None, "services": [], "owner": None, "business_unit": None, "notes": None}
    return {
        "role": row.role,
        "services": list(row.services or []),
        "owner": row.owner,
        "business_unit": row.business_unit,
        "notes": row.notes,
    }


async def _audit(
    action: AuditAction,
    agent: Agents,
    user: User,
    request: Optional[Request],
    old: Optional[Dict[str, Any]],
    new: Optional[Dict[str, Any]],
    details: Optional[str] = None,
) -> None:
    await record_audit_event(
        action=action,
        actor_user_id=user.id,
        actor_username=user.username,
        customer_code=agent.customer_code,
        entity_type="agent",
        entity_id=agent.agent_id,
        old_value=old,
        new_value=new,
        details=details,
        request=request,
    )


STALE_DETAILS = "context written for the agent's previous customer removed"


async def save_context(
    agent_id: str,
    body: AssetContextBody,
    user: User,
    session: AsyncSession,
    request: Optional[Request] = None,
) -> AssetContextOut:
    agent = await visible_agent(agent_id, user, session)
    code = _require_customer(agent)
    purged = await _purge_stale(agent, code, session)
    locked = select(AgentAssetContext).where(AgentAssetContext.agent_row_id == agent.id).with_for_update()
    row = (await session.execute(locked)).scalars().first()
    if body.expected_version != (row.version if row else 0):
        raise HTTPException(status_code=409, detail=VERSION_CHANGED)
    new = {"role": body.role, "services": body.services, "owner": body.owner, "business_unit": body.business_unit, "notes": body.notes}
    old = _fields(row)
    if new == old:
        await session.commit()  # the purge, if any; nothing else to write
        return await context_out(agent, session)
    now = now_utc()
    if row is None:
        row = AgentAssetContext(agent_row_id=agent.id, customer_code=code, version=1, created_at=now, **new)
        session.add(row)
    else:
        for field, value in new.items():
            setattr(row, field, value)
        row.version += 1
    row.updated_at = now
    row.updated_by_user_id = user.id
    row.updated_by_username = user.username
    try:
        await session.commit()
    except IntegrityError:  # another first save of this agent's context won
        await session.rollback()
        raise HTTPException(status_code=409, detail=VERSION_CHANGED) from None
    await _audit(
        AuditAction.AGENT_ASSET_CONTEXT_UPDATE,
        agent,
        user,
        request,
        old if old != _fields(None) else None,
        new,
        STALE_DETAILS if purged else None,
    )
    logger.info(f"Asset context of agent {agent.agent_id} saved by {user.username} (version {row.version})")
    return await context_out(agent, session)


async def delete_context(agent_id: str, user: User, session: AsyncSession, request: Optional[Request] = None) -> AssetContextOut:
    """Clear the agent's role, services, owner, business unit, notes and tags. The automatic tags stay, and
    so does the criticality, unless a rule gave it for one of the tags."""
    agent = await visible_agent(agent_id, user, session)
    row = await current_context(agent, session)
    tags = await current_tags(agent, session)
    old = {**_fields(row), "tags": [{"key": tag.tag_key, "value": tag.tag_value} for tag in tags]}
    result = await session.execute(delete(AgentAssetContext).where(AgentAssetContext.agent_row_id == agent.id))
    removed = result.rowcount or 0
    result = await session.execute(delete(AgentAssetTag).where(AgentAssetTag.agent_row_id == agent.id))
    removed += result.rowcount or 0
    await session.commit()
    if row is not None or tags:
        await _audit(AuditAction.AGENT_ASSET_CONTEXT_DELETE, agent, user, request, old, None)
        logger.info(f"Asset context of agent {agent.agent_id} cleared by {user.username}")
    elif removed:
        logger.info(f"Removed {removed} asset context row(s) of agent {agent.agent_id} written for a previous customer")
    if tags:
        await follow_rules(agent, session)
    return await context_out(agent, session)


async def add_tag(
    agent_id: str,
    body: AssetTagBody,
    user: User,
    session: AsyncSession,
    request: Optional[Request] = None,
) -> AssetContextOut:
    agent = await visible_agent(agent_id, user, session)
    code = _require_customer(agent)
    purged = await _purge_stale(agent, code, session)
    tags = (await session.execute(select(AgentAssetTag).where(AgentAssetTag.agent_row_id == agent.id))).scalars().all()
    key, value = body.key, body.value or ""
    if any(tag.tag_key.casefold() == key.casefold() and (tag.tag_value or "").casefold() == value.casefold() for tag in tags):
        raise HTTPException(status_code=422, detail=DUPLICATE_TAG)
    if len(tags) >= MAX_TAGS:
        raise HTTPException(status_code=422, detail=TOO_MANY_TAGS)
    session.add(
        AgentAssetTag(
            agent_row_id=agent.id,
            customer_code=code,
            tag_key=key,
            tag_value=value,
            created_at=now_utc(),
            created_by_username=user.username,
        ),
    )
    try:
        await session.commit()
    except IntegrityError:  # the same tag, added at the same time (or as the collation reads it)
        await session.rollback()
        raise HTTPException(status_code=422, detail=DUPLICATE_TAG) from None
    await _audit(
        AuditAction.AGENT_ASSET_TAG_ADD,
        agent,
        user,
        request,
        None,
        {"key": key, "value": value},
        STALE_DETAILS if purged else None,
    )
    await follow_rules(agent, session)
    return await context_out(agent, session)


async def remove_tag(agent_id: str, tag_id: int, user: User, session: AsyncSession, request: Optional[Request] = None) -> AssetContextOut:
    agent = await visible_agent(agent_id, user, session)
    tag = await session.get(AgentAssetTag, tag_id)
    # Another agent's tag, or this agent's from a previous customer, is the same 404 as none.
    if tag is None or tag.agent_row_id != agent.id or not same_customer(tag.customer_code, agent.customer_code):
        raise HTTPException(status_code=404, detail=TAG_NOT_FOUND)
    old = {"key": tag.tag_key, "value": tag.tag_value}
    await session.delete(tag)
    await session.commit()
    await _audit(AuditAction.AGENT_ASSET_TAG_REMOVE, agent, user, request, old, None)
    await follow_rules(agent, session)
    return await context_out(agent, session)


# ── lists ────────────────────────────────────────────────────────────────────────────────────────


def _context_join():
    return and_(AgentAssetContext.agent_row_id == Agents.id, AgentAssetContext.customer_code == Agents.customer_code)


def tag_join(tag: Any = AgentAssetTag, agent: Any = Agents):
    """``tag``: ``AgentAssetTag`` or ``AgentAutomaticTag``."""
    return and_(tag.agent_row_id == agent.id, tag.customer_code == agent.customer_code)


async def visible_agents(user: User, session: AsyncSession, customer_codes: Optional[List[str]] = None) -> Optional[list]:
    """WHERE clauses for the agents the caller may see; None when there are none."""
    scope = await scoped_customer_codes(user, customer_codes, session)
    if scope is None:
        return []
    return [Agents.customer_code.in_(scope)] if scope else None


async def _context_rows(visible: list, session: AsyncSession) -> Tuple[list, list]:
    """The agents' contexts and the tags people added, each with its agent."""
    contexts = select(Agents, AgentAssetContext).join(AgentAssetContext, _context_join()).where(*visible).order_by(Agents.id)
    tags = select(Agents, AgentAssetTag).join(AgentAssetTag, tag_join()).where(*visible).order_by(AgentAssetTag.id)
    return list((await session.execute(contexts)).all()), list((await session.execute(tags)).all())


async def summaries(user: User, session: AsyncSession, customer_codes: Optional[List[str]] = None) -> List[AssetContextSummary]:
    """Every visible agent with a context or a tag, and every one that couldn't be fully checked for
    automatic tags, for the agent list (no notes)."""
    visible = await visible_agents(user, session, customer_codes)
    if visible is None:
        return []
    contexts, tags = await _context_rows(visible, session)
    by_agent: Dict[int, AssetContextSummary] = {}

    def entry(agent: Any) -> AssetContextSummary:
        if agent.id not in by_agent:
            by_agent[agent.id] = AssetContextSummary(
                agent_id=agent.agent_id,
                hostname=agent.hostname,
                customer_code=agent.customer_code,
                criticality=normalize_criticality(agent.criticality),
            )
        return by_agent[agent.id]

    for agent, row in contexts:
        summary = entry(agent)
        summary.role, summary.services, summary.owner, summary.business_unit = (
            row.role,
            list(row.services or []),
            row.owner,
            row.business_unit,
        )
    for agent, tag in tags:
        entry(agent).tags.append(AssetTag(key=tag.tag_key, value=tag.tag_value or ""))
    for agent, automatic in await automatic_tags(session, *visible):
        entry(agent).automatic_tags.append(automatic)
    for agent in (await session.execute(not_fully_checked().where(*visible))).all():
        entry(agent).inventory = agent.inventory
    return [by_agent[row_id] for row_id in sorted(by_agent)]


async def report_contexts(customer_code: str, session: AsyncSession) -> Dict[int, Tuple[Optional[str], ...]]:
    """Role, owner and business unit of a customer's agents, by ``agents.id``, for a report: never notes."""
    context = AgentAssetContext
    query = select(context.agent_row_id, context.role, context.owner, context.business_unit).join(Agents, _context_join())
    rows = await session.execute(query.where(Agents.customer_code == customer_code))
    return {row_id: (role, owner, business_unit) for row_id, role, owner, business_unit in rows.all()}


async def report_tags(customer_code: str, session: AsyncSession) -> Dict[int, List[str]]:
    """Every tag of a customer's agents, added by a person or automatic, by ``agents.id``: as ``key`` or
    ``key=value``, each once whatever its case (a person's spelling first), sorted. Only the tags written
    or found for the customer the agent has now."""
    found: Dict[int, Dict[str, str]] = {}
    for tag in (AgentAssetTag, AgentAutomaticTag):
        query = select(Agents.id, tag.tag_key, tag.tag_value).join(tag, tag_join(tag)).where(Agents.customer_code == customer_code)
        for row_id, key, value in (await session.execute(query.order_by(tag.id))).all():
            written = f"{key}={value}" if value else key
            found.setdefault(row_id, {}).setdefault(written.casefold(), written)
    return {row_id: sorted(texts.values(), key=str.casefold) for row_id, texts in found.items()}


def _distinct(values: Iterable[Optional[str]]) -> List[str]:
    """Each value once, case-insensitively (the first spelling kept), sorted, at most ``MAX_OPTIONS``."""
    kept: Dict[str, str] = {}
    for value in values:
        if isinstance(value, str) and value and value.casefold() not in kept:
            kept[value.casefold()] = value
    return sorted(kept.values(), key=str.casefold)[:MAX_OPTIONS]


async def options(user: User, session: AsyncSession, customer_codes: Optional[List[str]] = None) -> Dict[str, Any]:
    """The roles, services, owners, business units and tags in use on the visible agents."""
    visible = await visible_agents(user, session, customer_codes)
    if visible is None:
        return {}
    contexts, tags = await _context_rows(visible, session)
    automatic = select(AgentAutomaticTag.tag_key, AgentAutomaticTag.tag_value).join(Agents, tag_join(AgentAutomaticTag))
    return {
        "roles": _distinct(row.role for _agent, row in contexts),
        "services": _distinct(service for _agent, row in contexts for service in (row.services or [])),
        "owners": _distinct(row.owner for _agent, row in contexts),
        "business_units": _distinct(row.business_unit for _agent, row in contexts),
        "tags": _tag_options((tag.tag_key, tag.tag_value) for _agent, tag in tags),
        "automatic_tags": _tag_options((await session.execute(automatic.where(*visible).distinct())).all()),
    }


def _tag_options(tags: Iterable[Tuple[str, Optional[str]]]) -> List[TagOption]:
    """Each key with its values, sorted, whatever the case they were written in (the first spelling kept)."""
    keys: Dict[str, str] = {}  # folded key -> its first spelling
    key_values: Dict[str, Dict[str, str]] = {}  # folded key -> folded value -> its first spelling
    for key, value in tags:
        folded = key.casefold()
        keys.setdefault(folded, key)
        spellings = key_values.setdefault(folded, {})
        if value:
            spellings.setdefault(value.casefold(), value)
    found = [TagOption(key=keys[folded], values=sorted(key_values[folded].values(), key=str.casefold)[:MAX_OPTIONS]) for folded in keys]
    return sorted(found, key=lambda option: option.key.casefold())[:MAX_OPTIONS]


# ── filters for GET /agents ──────────────────────────────────────────────────────────────────────


def requested_criticality(requested: Optional[List[str]]) -> List[str]:
    """``requested_levels``, with a 400 for a value that isn't one."""
    try:
        return requested_levels(requested)
    except ValueError:
        raise HTTPException(status_code=400, detail=BAD_CRITICALITY_FILTER) from None


def _criticality_clause(requested: List[str]):
    wanted = requested_criticality(requested)
    levels = [level for level in wanted if level != NOT_SET]
    options = []
    if levels:
        options.append(Agents.criticality.in_(levels))
    if NOT_SET in wanted:
        options.append(Agents.criticality.is_(None))
    return or_(*options) if options else None


def requested_tags(requested: Optional[List[str]]) -> List[str]:
    """``text.tag_filters``, with a 400 for a filter that isn't one, or too many."""
    try:
        return text.tag_filters(requested)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None


def tag_clauses(tags: List[str]) -> list:
    """WHERE clauses on ``Agents``: every one of these tags (``requested_tags``'), added by a person or
    automatic, and only while it is the agent's customer's."""
    return [_tag_clause(tag) for tag in requested_tags(tags)]


def _tag_clause(raw: str):
    key, value = text.tag_filter(raw)

    def agents_with(tag: Any):
        agent = aliased(Agents)
        found = select(tag.agent_row_id).join(agent, tag_join(tag, agent)).where(func.lower(tag.tag_key) == key.lower())
        return found.where(func.lower(tag.tag_value) == value.lower()) if value else found

    # Not two EXISTS: just after many tags were added, MySQL went through all of them for each agent
    # (a minute and a half for 25,000 agents).
    either = union_all(agents_with(AgentAssetTag), agents_with(AgentAutomaticTag)).subquery()
    return Agents.id.in_(select(either.c.agent_row_id))


def attribute_filters(criticality: Optional[List[str]] = None, role: Optional[str] = None, tags: Optional[List[str]] = None) -> list:
    """WHERE clauses for ``GET /agents``: ``criticality`` (any of the levels given, ``not_set`` for
    none), ``role`` (exactly, ignoring case), and every ``tag`` (``key``, or ``key=value``), added by a
    person or automatic. A context or tag counts only while it is the agent's customer's. Raises a 400 with
    a fixed text."""
    clauses = []
    if criticality:
        clause = _criticality_clause(criticality)
        if clause is not None:
            clauses.append(clause)
    if role and role.strip():
        if len(role.strip()) > text.ROLE_MAX:
            raise HTTPException(status_code=400, detail=f"role {text.too_long(text.ROLE_MAX)}")
        clauses.append(
            select(AgentAssetContext.agent_row_id)
            .where(_context_join(), func.lower(AgentAssetContext.role) == role.strip().lower())
            .correlate(Agents)
            .exists(),
        )
    clauses.extend(tag_clauses(tags or []))
    return clauses
