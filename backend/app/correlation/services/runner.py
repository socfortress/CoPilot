"""The scheduled correlation run: every customer's trailing week of alerts, correlated and hunted, every hour.

The scheduler job ``invoke_correlation_engine`` calls ``run_engine``. It is **off unless
``CORRELATION_ENGINE_ENABLED`` is set** (``true``, ``1``, ``yes``, ``on``): turned on, every hour it
reads each customer's processed ``gl-events`` of the last ``CORRELATION_ENGINE_WINDOW_DAYS`` (7)
and their originals, correlates them (the noise model comes from that week, which is long enough
for FLEET and RECURRING), hunts around the incidents worth it and stores the run in MinIO. That
is real load on the indexer, which is why a deployment opts in.

Per customer, in order (``run_customer``):

1. ``collect_alert_facts``: the customer's processed events, newest first, at most
   ``CORRELATION_ENGINE_MAX_EVENTS`` (20,000; past it the week is cut short and the run says so).
2. ``load_identities``: the agent roster, plus Wazuh's inventory of the customer's own agents.
3. ``customer_filter_for``: the clause every hunt search is filtered by, so a hunt only ever reads
   the customer's own documents (the alert indices hold every customer's logs).
4. ``CorrelationStore.latest_followups``: the newest run's hunts, so an incident whose searches are
   unchanged and whose windows had closed keeps its hunt instead of searching again.
5. ``run_tick``, with at most ``CORRELATION_ENGINE_MAX_HUNTS`` (25) hunts that search the
   indexer, most urgent first; the rest wait for the next tick.
6. ``prune_runs``: the newest ``KEEP_RECENT_RUNS`` runs and the newest run of each day for
   ``CORRELATION_ENGINE_RETENTION_DAYS`` (30) are kept.

A customer's failure is logged and the next customer goes on; three in a row (the indexer is
down) end the run. One CoPilot replica runs at a time (a MySQL named lock). It only reads
CoPilot's database and the indexer, and writes only its own bucket.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timezone
from typing import Any
from typing import Dict
from typing import List
from typing import Mapping
from typing import Optional

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.correlation.domain.followup import CorpusRule
from app.correlation.services.collect import collect_alert_facts
from app.correlation.services.followup import ALERT_INDEX_PATTERN
from app.correlation.services.followup import build_corpus
from app.correlation.services.identity_source import load_identities
from app.correlation.services.persistence import CorrelationStore
from app.correlation.services.persistence import MinioObjectStore
from app.correlation.services.tick import TickPolicy
from app.correlation.services.tick import run_tick
from app.db import named_lock

ENABLED_ENV = "CORRELATION_ENGINE_ENABLED"
WINDOW_ENV = "CORRELATION_ENGINE_WINDOW_DAYS"
MAX_EVENTS_ENV = "CORRELATION_ENGINE_MAX_EVENTS"
MAX_HUNTS_ENV = "CORRELATION_ENGINE_MAX_HUNTS"
RETENTION_ENV = "CORRELATION_ENGINE_RETENTION_DAYS"

#: How often the job runs (scheduler.py's ``known_jobs`` entry), for the alert page's wording.
INTERVAL_MINUTES = 60

LOCK_PREFIX = "copilot.correlation:"

#: The processed Graylog events: the alerts CoPilot created, each pointing at its original log.
EVENT_INDICES = ("gl-events*",)

#: Runs kept whatever their day, besides one a day: the newest is the one every alert page reads.
KEEP_RECENT_RUNS = 3

#: Consecutive customers failing that end a run (the indexer is down, not one customer's data).
MAX_CONSECUTIVE_FAILURES = 3


def engine_enabled() -> bool:
    """Off unless ``CORRELATION_ENGINE_ENABLED`` says ``true``, ``1``, ``yes`` or ``on``."""
    return (os.getenv(ENABLED_ENV) or "").strip().lower() in ("1", "true", "yes", "on")


def _bounded_int(name: str, default: int, low: int, high: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning(f"Correlation engine: {name}={raw!r} is not a whole number; using {default}")
        return default
    if not low <= value <= high:
        logger.warning(f"Correlation engine: {name}={value} is outside {low}-{high}; using {default}")
        return default
    return value


@dataclass(frozen=True)
class EngineSettings:
    window_days: int = 7
    max_events: int = 20000
    max_hunts: int = 25
    retention_days: int = 30

    @classmethod
    def from_env(cls) -> "EngineSettings":
        return cls(
            window_days=_bounded_int(WINDOW_ENV, cls.window_days, 1, 30),
            max_events=_bounded_int(MAX_EVENTS_ENV, cls.max_events, 1000, 100000),
            max_hunts=_bounded_int(MAX_HUNTS_ENV, cls.max_hunts, 0, 500),
            retention_days=_bounded_int(RETENTION_ENV, cls.retention_days, 1, 365),
        )


@dataclass
class CustomerRun:
    customer_code: str
    run_id: Optional[str] = None
    events: int = 0
    #: The week held more events than ``max_events``: only the newest were correlated.
    capped: bool = False
    incidents: int = 0
    hunted: int = 0
    reused: int = 0
    deferred: int = 0
    pruned: int = 0
    #: The exception's class when this customer failed (its text stays in the log).
    error: Optional[str] = None


@dataclass
class EngineRun:
    #: ``off`` (not enabled), ``locked`` (another replica runs), ``done`` or ``failed`` (nothing could start).
    outcome: str
    customers: List[CustomerRun] = field(default_factory=list)
    #: The run stopped early after ``MAX_CONSECUTIVE_FAILURES`` customers failed in a row.
    stopped_early: bool = False


# --- the pieces a test replaces -----------------------------------------------
def get_store() -> CorrelationStore:
    return CorrelationStore(MinioObjectStore())


def new_session() -> AsyncSession:
    from app.db.db_session import async_engine

    return AsyncSession(async_engine)


async def open_indexer():
    from app.connectors.wazuh_indexer.utils.universal import (
        create_wazuh_indexer_client_async,
    )

    return await create_wazuh_indexer_client_async("Wazuh-Indexer")


async def customer_codes(session: AsyncSession) -> List[str]:
    from app.db.universal_models import Customers

    rows = await session.execute(select(Customers.customer_code).order_by(Customers.customer_code))
    return [code for code in rows.scalars().all() if code]


async def customer_filter(codes: List[str], session: AsyncSession) -> Dict[str, Any]:
    from app.middleware.document_access import customer_filter_for

    return await customer_filter_for(codes, session, ALERT_INDEX_PATTERN)


async def load_rule_caches() -> None:
    """Make sure CoPilot Searches' rules and the MITRE matrix are in memory before the corpus is built.

    The catalog job keeps both fresh; a process that has not loaded them yet (just started) waits
    for one load. When that fails (no Internet), the corpus is what is loaded, maybe nothing: the
    incidents are still stored, only without hunts.
    """
    from app.integrations.copilot_searches.services.copilot_searches import rules_cache
    from app.integrations.copilot_searches.services.mitre_coverage import mitre_matrix

    try:
        if rules_cache.rules_count == 0:
            await rules_cache.ensure_loaded()
        else:
            await rules_cache.ensure_fresh_nonblocking()
    except Exception as e:  # noqa: BLE001 - the incidents still go on, without hunts
        logger.warning(f"Correlation engine: CoPilot Searches rules could not be loaded ({type(e).__name__}); hunts have no corpus")
    try:
        if not mitre_matrix.techniques:
            await mitre_matrix.ensure_loaded()
    except Exception as e:  # noqa: BLE001 - tactics only rank the related searches
        logger.warning(f"Correlation engine: the MITRE matrix could not be loaded ({type(e).__name__})")


def corpus_for(customer_code: str) -> Dict[str, CorpusRule]:
    """The catalog's rules and this customer's own custom rules, never another customer's (``rule_visible``)."""
    from app.integrations.copilot_searches.services.copilot_searches import rules_cache
    from app.integrations.copilot_searches.services.detection_catalog import (
        _resolve_tactics_for_mitre_ids,
    )

    return build_corpus(rules_cache.get_all_rules(owners=[customer_code]), _resolve_tactics_for_mitre_ids)


# --- the run --------------------------------------------------------------------
async def run_customer(
    customer_code: str,
    *,
    es,
    store: CorrelationStore,
    corpus: Mapping[str, CorpusRule],
    settings: EngineSettings,
    now: datetime,
) -> CustomerRun:
    """One customer's tick: collect, identities and filter, reuse, correlate and hunt, retention."""
    result = CustomerRun(customer_code)
    facts = await collect_alert_facts(
        es,
        EVENT_INDICES,
        gte=f"now-{settings.window_days}d",
        customer_codes=[customer_code],
        max_events=settings.max_events,
    )
    result.events = len(facts)
    result.capped = len(facts) >= settings.max_events
    if result.capped:
        logger.warning(
            f"Correlation engine: {customer_code} has more than {settings.max_events} alert events in {settings.window_days} days; "
            f"only the newest were correlated ({MAX_EVENTS_ENV})",
        )
    if facts:
        # The database only for these reads, closed before the hunts (which take a while)
        async with new_session() as session:
            identities = await load_identities(session, es, [customer_code])
            clause = await customer_filter([customer_code], session)
        previous = await store.latest_followups(customer_code)
        tick = await run_tick(
            facts=facts,
            identities=identities,
            corpus=corpus,
            es=es,
            store=store,
            customer_filters={customer_code: clause},
            previous=previous,
            policy=TickPolicy(max_hunts=settings.max_hunts),
            now=now,
        )
        result.run_id = tick.run_id
        result.incidents = tick.incident_count
        result.hunted = tick.hunted
        result.reused = tick.reused
        result.deferred = tick.deferred
    result.pruned = await store.prune_runs(customer_code, keep_recent=KEEP_RECENT_RUNS, keep_days=settings.retention_days, now=now)
    return result


async def run_engine(*, now: Optional[datetime] = None) -> EngineRun:
    """One scheduled run over every customer. Never raises: what failed is in the result and the log."""
    if not engine_enabled():
        return EngineRun("off")
    settings = EngineSettings.from_env()
    try:
        async with named_lock.mysql_named_lock(LOCK_PREFIX, "Correlation engine") as held:
            if not held:
                return EngineRun("locked")
            return await _run_all(settings, now)
    except Exception as e:  # noqa: BLE001 - the next run tries again
        logger.error(f"Correlation engine: the run failed ({type(e).__name__}: {e})")
        return EngineRun("failed")


async def _run_all(settings: EngineSettings, now: Optional[datetime]) -> EngineRun:
    async with new_session() as session:
        codes = await customer_codes(session)
    await load_rule_caches()
    store = get_store()
    es = await open_indexer()
    run = EngineRun("done")
    failures = 0
    try:
        for code in codes:
            moment = now or datetime.now(timezone.utc)
            try:
                result = await run_customer(code, es=es, store=store, corpus=corpus_for(code), settings=settings, now=moment)
                failures = 0
            except Exception as e:  # noqa: BLE001 - one customer's failure never stops the others
                logger.error(f"Correlation engine: {code} failed ({type(e).__name__}: {e})")
                result = CustomerRun(code, error=type(e).__name__)
                failures += 1
            run.customers.append(result)
            if failures >= MAX_CONSECUTIVE_FAILURES:
                logger.error(f"Correlation engine: {failures} customers failed in a row; the rest wait for the next run")
                run.stopped_early = True
                break
    finally:
        try:
            await es.close()
        except Exception:  # noqa: BLE001 - closing is best effort
            pass
    return run
