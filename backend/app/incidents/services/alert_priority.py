"""An alert's priority, from its severity and the criticality of its assets (#1412).

P1 (act first) to P5. The effective severity (``severity_of``: NULL reads as the deployment default)
gives the starting point: Critical P1, High P2, Medium P3, Low P4, Informational P5. The highest
criticality among the agents the alert's assets were matched to then moves it one step at most:

- a **Critical** asset raises it one step (P2 → P1; a P1 stays P1);
- a **Low** asset lowers it one step (P2 → P3; a P5 stays P5);
- High, Medium, Not set or no agent leave it where it is.

"Highest" ranks Not set and no agent above Low, so an alert is lowered only when every one of its
assets is an agent somebody assessed as Low: a host nobody has assessed, or one CoPilot can't find,
never makes an alert wait.

Only the **stored** match counts (``incident_management_asset.agent_row_id``, written by
``agent_match.store_match`` when the asset is created and by the matching job), and only while that
agent still belongs to the alert's customer: the Wazuh sync can move an agent, and its asset then
reads as unmatched until the job matches it again. The criticality itself is read live, so changing
an agent's level re-prioritises its alerts at once. The priority is never stored.

``decide`` is the rule in Python (what every alert response carries, with its reason) and
``priority_number_sql`` the same rule in SQL (sorting and filtering). They must agree on every cell:
the tests run both over the whole grid.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple

from sqlalchemy import LargeBinary
from sqlalchemy import and_
from sqlalchemy import case
from sqlalchemy import cast
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.agents.asset_context.utils.criticality import normalize_criticality
from app.db.universal_models import Agents
from app.incidents.models import Alert
from app.incidents.models import Asset
from app.incidents.schema.db_operations import AlertOut
from app.incidents.schema.db_operations import AssetBase
from app.incidents.schema.db_operations import CaseOut
from app.incidents.services.alert_severity import SEVERITY_LEVELS
from app.incidents.services.alert_severity import default_severity
from app.incidents.services.alert_severity import severity_rank

PRIORITIES = ("P1", "P2", "P3", "P4", "P5")
RAISED = "raised"
LOWERED = "lowered"

#: How much one asset's agent counts when an alert has several: the highest decides. Not set and no
#: agent sit above Low, so they never let an alert be lowered.
WEIGHT_LOW = 0
WEIGHT_NONE = 1
WEIGHT_MEDIUM = 2
WEIGHT_HIGH = 3
WEIGHT_CRITICAL = 4
_WEIGHTS = {"Low": WEIGHT_LOW, "Medium": WEIGHT_MEDIUM, "High": WEIGHT_HIGH, "Critical": WEIGHT_CRITICAL}

#: Alert ids per query when reading their assets.
_CHUNK = 500


def criticality_weight(criticality: Optional[str]) -> int:
    """An agent's weight by its level; Not set (or anything that isn't a level) is ``WEIGHT_NONE``."""
    level = normalize_criticality(criticality)
    return _WEIGHTS[level] if level is not None else WEIGHT_NONE


def starting_number(severity: Optional[str]) -> int:
    """1 for Critical down to 5 for Informational. Anything else reads as the deployment default,
    as ``severity_of`` does."""
    rank = severity_rank(severity)
    if rank < 0:
        rank = severity_rank(default_severity())
    return len(SEVERITY_LEVELS) - rank


def priority_number(severity: Optional[str], weight: int) -> int:
    """The rule: one step up for a Critical asset, one down for a Low one, within P1 to P5."""
    start = starting_number(severity)
    if weight == WEIGHT_CRITICAL:
        return max(1, start - 1)
    if weight == WEIGHT_LOW:
        return min(len(PRIORITIES), start + 1)
    return start


def same_customer(agent_customer: Optional[str], alert_customer: Optional[str]) -> bool:
    """Whether an agent still counts for an alert: the same customer code whatever its case; no
    customer is nobody's. ``priority_number_sql`` compares the same way (``_same_customer_sql``)."""
    return bool(agent_customer) and bool(alert_customer) and agent_customer.lower() == alert_customer.lower()


def _same_customer_sql(agent_customer, alert_customer):
    """``same_customer`` in SQL: ``lower`` on both sides, then compared byte for byte. The column's
    collation would call more codes equal than Python does (MySQL's default ignores accents, and its
    older ones trailing spaces)."""
    return and_(
        func.length(alert_customer) > 0,
        cast(func.lower(agent_customer), LargeBinary) == cast(func.lower(alert_customer), LargeBinary),
    )


@dataclass(frozen=True)
class AssetFact:
    """One of an alert's assets, as the priority sees it."""

    asset_id: int
    asset_name: str
    #: The agent's level; None for Not set, and for an asset with no agent.
    criticality: Optional[str]
    #: Matched (stored) to an agent that still belongs to the alert's customer.
    has_agent: bool
    #: Not matched yet: created before the match was stored, and the job hasn't reached it.
    pending: bool = False
    #: The agent's ids, for the alert's responses; None with no agent.
    agent_id: Optional[str] = None
    velociraptor_id: Optional[str] = None

    @property
    def weight(self) -> int:
        return criticality_weight(self.criticality) if self.has_agent else WEIGHT_NONE


@dataclass(frozen=True)
class Priority:
    priority: str
    #: The level of the agent that decided it; None when no assessed agent did (Not set, no agent).
    asset_criticality: Optional[str]
    #: The asset whose agent decided it; None with ``asset_criticality``.
    asset_id: Optional[int]
    change: Optional[str]
    reason: str


def decide(severity: Optional[str], assets: Sequence[AssetFact]) -> Priority:
    """The alert's priority and why, from its effective severity and its assets."""
    level = severity if severity_rank(severity) >= 0 else default_severity()
    start = starting_number(level)
    top = max((asset.weight for asset in assets), default=WEIGHT_NONE)
    number = priority_number(level, top)
    change = RAISED if number < start else LOWERED if number > start else None
    deciding = next((asset for asset in assets if asset.has_agent and asset.weight == top), None) if top != WEIGHT_NONE else None
    criticality = normalize_criticality(deciding.criticality) if deciding else None
    return Priority(
        priority=PRIORITIES[number - 1],
        asset_criticality=criticality,
        asset_id=deciding.asset_id if deciding else None,
        change=change,
        reason=_reason(level, start, number, top, deciding, assets),
    )


def _reason(severity: str, start: int, number: int, top: int, deciding: Optional[AssetFact], assets: Sequence[AssetFact]) -> str:
    begin = f"P{start} from {severity} severity"
    if deciding is not None:
        name, level = deciding.asset_name, normalize_criticality(deciding.criticality)
        if top == WEIGHT_LOW:
            why = f"{name} is a Low asset" if len(assets) == 1 else "every asset is Low"
        else:
            why = f"{name} is a {level} asset"
        if number < start:
            return f"Raised from P{start} ({severity} severity): {why}."
        if number > start:
            return f"Lowered from P{start} ({severity} severity): {why}."
        return f"{begin}; {why}."
    if not assets:
        return f"{begin}; the alert has no asset."
    # What kept it where it is: an agent nobody assessed first (the one thing to do about it), then
    # an asset not matched yet, then one with no agent.
    holding = [asset for asset in assets if asset.weight == WEIGHT_NONE]
    first = next((a for a in holding if a.has_agent), None) or next((a for a in holding if a.pending), None) or holding[0]
    if first.has_agent:
        return f"{begin}; {first.asset_name}'s criticality isn't set."
    if first.pending:
        if all(asset.pending for asset in assets) and len(assets) > 1:
            return f"{begin}; its assets aren't matched to agents yet."
        return f"{begin}; {first.asset_name} isn't matched to an agent yet."
    if len(assets) > 1 and not any(asset.has_agent or asset.pending for asset in assets):
        return f"{begin}; no asset matches an agent."
    return f"{begin}; {first.asset_name} matches no agent."


def priority_number_sql(alert=Alert):
    """``priority_number(severity_of(alert), <highest weight>)`` as a SQL expression correlated to
    ``alert`` (the entity, or an alias of it): 1 to 5. The query it goes in must select from ``alert``.

    The weight is one correlated aggregate over the alert's assets and their stored agents, evaluated
    once per row (``CASE <weight> WHEN …``); each branch is a lookup on the severity."""
    asset = aliased(Asset)
    agent = aliased(Agents)
    counts = and_(agent.id.is_not(None), _same_customer_sql(agent.customer_code, alert.customer_code))
    by_level = case(
        {level.lower(): weight for level, weight in _WEIGHTS.items()},
        value=func.lower(func.trim(agent.criticality)),
        else_=WEIGHT_NONE,
    )
    highest = (
        select(func.max(case((counts, by_level), else_=WEIGHT_NONE)))
        .select_from(asset)
        .outerjoin(agent, agent.id == asset.agent_row_id)
        .where(asset.alert_linked == alert.id)
        .correlate(alert)
        .scalar_subquery()
    )
    weight = func.coalesce(highest, WEIGHT_NONE)
    severity = func.lower(func.trim(alert.severity))
    fallback = default_severity()

    def numbers(weight_value: int):
        return case(
            {level.lower(): priority_number(level, weight_value) for level in SEVERITY_LEVELS},
            value=severity,
            else_=priority_number(fallback, weight_value),
        )

    return case(
        {WEIGHT_CRITICAL: numbers(WEIGHT_CRITICAL), WEIGHT_LOW: numbers(WEIGHT_LOW)},
        value=weight,
        else_=numbers(WEIGHT_NONE),
    )


def priority_numbers(priorities: Optional[Iterable[str]]) -> Optional[List[int]]:
    """``["P1", "P3"]`` → ``[1, 3]`` for the filter; None (or nothing) for no filter."""
    if not priorities:
        return None
    return sorted({PRIORITIES.index(value) + 1 for value in priorities})


async def asset_facts(customers: Dict[int, str], session: AsyncSession) -> Dict[int, List[AssetFact]]:
    """Each alert's assets as the priority sees them. ``customers``: alert id → the alert's customer."""
    facts: Dict[int, List[AssetFact]] = {alert_id: [] for alert_id in customers}
    ids = sorted(customers)
    for index in range(0, len(ids), _CHUNK):
        query = (
            select(
                Asset.alert_linked,
                Asset.id,
                Asset.asset_name,
                Asset.agent_matched_at,
                Agents.agent_id,
                Agents.velociraptor_id,
                Agents.customer_code,
                Agents.criticality,
            )
            .select_from(Asset)
            .outerjoin(Agents, Agents.id == Asset.agent_row_id)
            .where(Asset.alert_linked.in_(ids[index : index + _CHUNK]))
            .order_by(Asset.id)
        )
        for alert_id, asset_id, name, matched_at, agent_id, client, agent_customer, criticality in (await session.execute(query)).all():
            has_agent = same_customer(agent_customer, customers[alert_id])
            facts[alert_id].append(
                AssetFact(
                    asset_id=asset_id,
                    asset_name=name,
                    criticality=normalize_criticality(criticality) if has_agent else None,
                    has_agent=has_agent,
                    pending=matched_at is None,
                    agent_id=agent_id if has_agent else None,
                    velociraptor_id=client if has_agent else None,
                ),
            )
    return facts


async def count_moved(levels: Dict[int, Optional[str]], session: AsyncSession) -> Tuple[int, int]:
    """How many alerts that aren't closed would move up, and how many down, if these agents (by
    ``agents.id``) had these levels."""
    agent_ids = sorted(levels)
    alert_ids: Set[int] = set()
    for index in range(0, len(agent_ids), _CHUNK):
        linked = select(Asset.alert_linked).join(Alert, Alert.id == Asset.alert_linked)
        linked = linked.where(Asset.agent_row_id.in_(agent_ids[index : index + _CHUNK]), Alert.status != "CLOSED")
        alert_ids.update((await session.execute(linked.distinct())).scalars())
    up = down = 0
    ids = sorted(alert_ids)
    for index in range(0, len(ids), _CHUNK):
        query = (
            select(Alert.id, Alert.severity, Alert.customer_code, Agents.id, Agents.customer_code, Agents.criticality)
            .join(Asset, Asset.alert_linked == Alert.id)
            .outerjoin(Agents, Agents.id == Asset.agent_row_id)
            .where(Alert.id.in_(ids[index : index + _CHUNK]))
        )
        severities: Dict[int, Optional[str]] = {}
        weights: Dict[int, List[Tuple[int, int]]] = defaultdict(list)
        for alert_id, severity, customer, agent_id, agent_customer, criticality in (await session.execute(query)).all():
            severities[alert_id] = severity
            now = then = WEIGHT_NONE
            if same_customer(agent_customer, customer):
                now, then = criticality_weight(criticality), criticality_weight(levels.get(agent_id, criticality))
            weights[alert_id].append((now, then))
        for alert_id, severity in severities.items():
            now, then = (priority_number(severity, max(side)) for side in zip(*weights[alert_id]))
            up += then < now
            down += then > now
    return up, down


async def attach_priority(alerts: List[AlertOut], session: AsyncSession) -> List[AlertOut]:
    """Fill in each alert's priority, change, deciding level and reason (one query for them all), and
    each asset's agent (``_attach_agents``)."""
    if not alerts:
        return alerts
    facts = await asset_facts({alert.id: alert.customer_code for alert in alerts}, session)
    for alert in alerts:
        decision = decide(alert.severity, facts.get(alert.id, []))
        alert.priority = decision.priority
        alert.priority_change = decision.change
        alert.asset_criticality = decision.asset_criticality
        alert.priority_reason = decision.reason
    await _attach_agents(alerts, facts, session)
    return alerts


async def _attach_agents(alerts: List[AlertOut], facts: Dict[int, List[AssetFact]], session: AsyncSession) -> None:
    """Each asset's ``agent_id`` and ``velociraptor_id``: those of the agent it is matched to, the alert's
    own customer's, or None. The stored ones are what ingest found, and it used to look the host name up
    across every customer. An asset not matched yet is looked up now, as the alert's asset card does."""
    # Imported here: agent_match imports this module.
    from app.agents.asset_context.services.agent_match import resolve_assets

    pending: Dict[str, List[AssetBase]] = {}
    for alert in alerts:
        matched = {fact.asset_id: fact for fact in facts.get(alert.id, []) if not fact.pending}
        for asset in alert.assets:
            if asset.id in matched:
                asset.agent_id, asset.velociraptor_id = matched[asset.id].agent_id, matched[asset.id].velociraptor_id
            else:
                pending.setdefault(alert.customer_code, []).append(asset)
    for customer_code, assets in pending.items():
        for asset, agent, _how in await resolve_assets(customer_code, assets, session):
            asset.agent_id = agent.agent_id if agent is not None else None
            asset.velociraptor_id = agent.velociraptor_id if agent is not None else None


async def attach_case_priority(cases: List[CaseOut], session: AsyncSession) -> List[CaseOut]:
    """The same for every alert of these cases."""
    await attach_priority([alert for case_out in cases for alert in case_out.alerts], session)
    return cases
