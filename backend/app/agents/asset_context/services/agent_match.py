"""Matching an alert's assets to agents (#1410), and storing the match (#1412).

Each asset is matched to an agent **of the alert's customer only**. The agent id an asset carries can
be another customer's agent's (ingest looked the host name up across every customer until
``incident_alert.retrieve_agent_details_from_db`` took the alert's customer, and an agent id is unique
per Wazuh manager only), and two customers can each have a ``web-01``. So an agent id counts only
together with the asset's host name; then the host name alone; then the Velociraptor client id; always
among the alert's customer's agents. Several matches give no agent rather than a guess (``ambiguous``).

The match is stored on the asset (``agent_row_id``, ``agent_match``, ``agent_matched_at``) so the
alert's priority (``app.incidents.services.alert_priority``) can be sorted and filtered in SQL; it is
also the agent every alert response names for the asset (``alert_priority.attach_priority``). This
module is the only writer of those columns: ``store_match`` when an asset is created (ingest and the
create route), ``rematch_assets`` from the ``invoke_alert_asset_matching`` job, which matches the
assets created before the columns existed and checks the assets of open alerts again (an agent
moved to another customer, renamed, deleted or enrolled since). The agent's criticality is never
copied: the priority reads it live.

Nothing here imports ``app.incidents.services.db_operations``, so it can call ``store_match``.
"""

from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Tuple

from loguru import logger
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.universal_models import Agents
from app.incidents.models import Alert
from app.incidents.models import Asset
from app.incidents.services.alert_priority import same_customer
from app.time_utils import now_utc
from app.time_utils import to_naive_utc

MATCH_AGENT_ID = "agent_id"
MATCH_HOSTNAME = "hostname"
MATCH_VELOCIRAPTOR = "velociraptor_id"
MATCH_NONE = "none"
MATCH_AMBIGUOUS = "ambiguous"
#: The ways an asset can have an agent; ``none`` and ``ambiguous`` carry none.
FOUND = frozenset({MATCH_AGENT_ID, MATCH_HOSTNAME, MATCH_VELOCIRAPTOR})

#: The job's batches: assets never matched (newest first) and assets of open alerts checked again
#: (longest unchecked first), each per run.
NEW_BATCH = 2000
OPEN_BATCH = 2000
#: An open alert's asset is checked again once its last match is this old.
RECHECK_AFTER = timedelta(minutes=10)
CLOSED = "CLOSED"
#: Asset ids per UPDATE.
_CHUNK = 500


def _client_id(value: Optional[str]) -> Optional[str]:
    """A Velociraptor client id (``C.`` and hex), never a placeholder two agents could share."""
    return value if isinstance(value, str) and value.startswith("C.") and len(value) > 2 else None


def _folded(value: Optional[str]) -> str:
    return value.casefold() if isinstance(value, str) else ""


def _now() -> datetime:
    return to_naive_utc(now_utc())


async def _candidates(customer_code: str, assets: Sequence[Any], session: AsyncSession) -> List[Agents]:
    """The customer's agents any of ``assets`` could be (anything with the stored ``agent_id``,
    ``asset_name`` and ``velociraptor_id``: an ``AssetBase``, an ``Asset`` or a row)."""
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


def match_agent(asset: Any, candidates: Iterable[Agents]) -> Tuple[Optional[Agents], str]:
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
    assets: Sequence[Any],
    session: AsyncSession,
) -> List[Tuple[Any, Optional[Agents], str]]:
    """Each asset with its agent (or None) and how it was found, among ``customer_code``'s agents only."""
    if not customer_code:
        return [(asset, None, MATCH_NONE) for asset in assets]
    candidates = await _candidates(customer_code, assets, session)
    return [(asset, *match_agent(asset, candidates)) for asset in assets]


async def store_match(asset: Asset, customer_code: Optional[str], session: AsyncSession) -> None:
    """Match a new asset (not flushed yet) and record the match on it; the caller commits.

    ``customer_code`` is the alert's. Never raises: a failure leaves the asset not matched
    (``agent_matched_at`` NULL), and the job matches it within minutes. Autoflush is off for the
    lookup, so nothing else pending in the session is written by it."""
    try:
        with session.no_autoflush:
            [(_asset, agent, how)] = await resolve_assets(customer_code, [asset], session)
    except Exception as e:  # noqa: BLE001 - the matching job tries again
        logger.warning(f"Alert {asset.alert_linked}: an asset could not be matched to an agent yet: {type(e).__name__}")
        return
    asset.agent_row_id = agent.id if agent is not None else None
    asset.agent_match = how
    asset.agent_matched_at = _now()


class StoredMatch(NamedTuple):
    """An asset's agent as the priority counts it, for the alert page."""

    agent: Optional[Agents]
    how: str
    #: Not matched yet: ``agent`` and ``how`` come from a lookup now, which the priority doesn't count.
    pending: bool


async def stored_matches(customer_code: Optional[str], assets: Sequence[Any], session: AsyncSession) -> Dict[int, StoredMatch]:
    """Each asset's stored agent (by asset id), counted only while it is still ``customer_code``'s, as
    the priority counts it. An asset not matched yet is looked up now, from its stored row (an alert
    response's asset already names the agent it matched), and marked ``pending``."""
    ids = [asset.id for asset in assets]
    if not ids:
        return {}
    query = select(
        Asset.id,
        Asset.asset_name,
        Asset.agent_id,
        Asset.velociraptor_id,
        Asset.agent_row_id,
        Asset.agent_match,
        Asset.agent_matched_at,
    ).where(Asset.id.in_(ids))
    rows = {row.id: row for row in (await session.execute(query)).all()}
    pending = [row for row in rows.values() if row.agent_matched_at is None]
    live = {row.id: (agent, how) for row, agent, how in await resolve_assets(customer_code, pending, session)}
    agent_ids = sorted({row.agent_row_id for row in rows.values() if row.agent_matched_at is not None and row.agent_row_id is not None})
    agents = {}
    if agent_ids:
        agents = {agent.id: agent for agent in (await session.execute(select(Agents).where(Agents.id.in_(agent_ids)))).scalars()}

    matches = {}
    for asset in assets:
        if asset.id in live:
            agent, how = live[asset.id]
            matches[asset.id] = StoredMatch(agent, how, True)
            continue
        row = rows.get(asset.id)
        if row is None:  # deleted since it was read
            matches[asset.id] = StoredMatch(None, MATCH_NONE, False)
            continue
        agent = agents.get(row.agent_row_id) if row.agent_row_id is not None else None
        if agent is not None and not same_customer(agent.customer_code, customer_code):
            agent = None
        if agent is not None:
            matches[asset.id] = StoredMatch(agent, row.agent_match if row.agent_match in FOUND else MATCH_NONE, False)
        else:
            # Moved to another customer, or deleted since (the foreign key set the row id to NULL).
            matches[asset.id] = StoredMatch(None, MATCH_AMBIGUOUS if row.agent_match == MATCH_AMBIGUOUS else MATCH_NONE, False)
    return matches


async def alert_agents(alert_id: int, session: AsyncSession) -> List[Agents]:
    """The agents an alert's assets are matched to (``stored_matches``): its own customer's only."""
    customer_code = (await session.execute(select(Alert.customer_code).where(Alert.id == alert_id))).scalars().first()
    assets = (await session.execute(select(Asset.id).where(Asset.alert_linked == alert_id).order_by(Asset.id))).all()
    matches = await stored_matches(customer_code, assets, session)
    return [match.agent for match in matches.values() if match.agent is not None]


class RematchResult(NamedTuple):
    checked: int
    changed: int
    failed: int


async def rematch_assets(
    session: AsyncSession,
    *,
    now: Optional[datetime] = None,
    new_batch: int = NEW_BATCH,
    open_batch: int = OPEN_BATCH,
) -> RematchResult:
    """One run of the matching job: the assets never matched, newest first, then the assets of alerts
    not closed whose match is older than ``RECHECK_AFTER``, longest unchecked first. Each customer's
    assets are matched among its agents and committed on their own, so one customer's failure (an
    agent deleted between the lookup and the write) leaves the others written; it is tried again on
    the next run."""
    now = now or _now()
    columns = (
        Asset.id,
        Asset.asset_name,
        Asset.agent_id,
        Asset.velociraptor_id,
        Asset.agent_row_id,
        Asset.agent_match,
        Alert.customer_code,
    )
    never = (
        select(*columns)
        .join(Alert, Alert.id == Asset.alert_linked)
        .where(Asset.agent_matched_at.is_(None))
        .order_by(Asset.id.desc())
        .limit(new_batch)
    )
    rows = list((await session.execute(never)).all())
    if open_batch > 0:
        stale = (
            select(*columns)
            .join(Alert, Alert.id == Asset.alert_linked)
            .where(Alert.status != CLOSED, Asset.agent_matched_at < now - RECHECK_AFTER)
            .order_by(Asset.agent_matched_at, Asset.id)
            .limit(open_batch)
        )
        rows += list((await session.execute(stale)).all())
    await session.commit()

    by_customer: Dict[str, list] = {}
    for row in rows:
        by_customer.setdefault(row.customer_code or "", []).append(row)

    checked = changed = failed = 0
    for customer_code, customer_rows in sorted(by_customer.items()):
        try:
            resolved = await resolve_assets(customer_code or None, customer_rows, session)
            same, different = [], []
            for row, agent, how in resolved:
                agent_row_id = agent.id if agent is not None else None
                if row.agent_row_id == agent_row_id and row.agent_match == how:
                    same.append(row.id)
                else:
                    different.append((row.id, agent_row_id, how))
            for index in range(0, len(same), _CHUNK):
                await session.execute(
                    update(Asset)
                    .where(Asset.id.in_(same[index : index + _CHUNK]))
                    .values(agent_matched_at=now)
                    .execution_options(synchronize_session=False),
                )
            for asset_id, agent_row_id, how in different:
                await session.execute(
                    update(Asset)
                    .where(Asset.id == asset_id)
                    .values(agent_row_id=agent_row_id, agent_match=how, agent_matched_at=now)
                    .execution_options(synchronize_session=False),
                )
            await session.commit()
            checked += len(customer_rows)
            changed += len(different)
        except Exception as e:  # noqa: BLE001 - this customer's assets are tried again on the next run
            await session.rollback()
            failed += len(customer_rows)
            logger.warning(f"Alert asset matching: {len(customer_rows)} asset(s) of one customer not matched this run: {type(e).__name__}")
    return RematchResult(checked=checked, changed=changed, failed=failed)
