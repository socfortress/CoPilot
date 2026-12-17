"""One correlation tick: collect → correlate → hunt → persist.

This is the orchestration the scheduler job (``services/runner.py``) or a replay runs: read the
alerts of a window, correlate them into incidents, run the follow-up hunt around the incidents
worth it, and store the whole run. It owns no algorithm — the domain does the correlation and
scoring, the services do the I/O — it only sequences them and decides *which* incidents get a
hunt (by score band, so the fleet's background never triggers a fan-out of searches).

The core, ``run_tick``, takes its dependencies as parameters (facts, identities, corpus, an ES
client, a store), so it is unit-tested with fakes — no indexer, no MinIO. ``collect_and_run_tick``
reads the facts first. A tick is safe to call repeatedly: each call is its own run (a fresh
``run_id``), and one incident's follow-up failure never sinks the tick (the hunt fails open).

**Every hunt is its customer's.** ``customer_filters`` gives each customer the clause that keeps a
search to its documents (``document_access.customer_filter_for``); an incident whose customer has
none is stored without a hunt. **A finished hunt is reused**: ``previous`` holds the last run's
hunts by what they searched (``HuntPlan.inputs``), and an incident whose plan has the same digest,
hunted after its windows closed and settled (``TickPolicy.settle``) and without an indexer error,
keeps that hunt instead of searching again. So a scheduler that re-correlates the trailing week
every hour searches only around what is new or still changing.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Sequence

from loguru import logger

from app.blocking import run_blocking
from app.correlation.domain.engine import Correlation
from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.followup import CorpusRule
from app.correlation.domain.identity import IdentityGraph
from app.correlation.domain.linking import Incident
from app.correlation.domain.noise import NoiseModel
from app.correlation.domain.scoring import Band
from app.correlation.services.collect import collect_alert_facts
from app.correlation.services.followup import ALERT_INDEX_PATTERN
from app.correlation.services.followup import NO_SCOPE_ERROR
from app.correlation.services.followup import FollowupRun
from app.correlation.services.followup import HuntPlan
from app.correlation.services.followup import plan_hunt
from app.correlation.services.followup import run_followups
from app.correlation.services.handoff import build_handoff
from app.correlation.services.persistence import CorrelationStore
from app.correlation.services.persistence import new_run_id
from app.correlation.services.persistence import parse_stored_time

#: Most urgent first, for the order incidents are hunted in (and capped).
_BAND_RANK = {Band.CRITICAL: 0, Band.HIGH: 1, Band.MEDIUM: 2, Band.LOW: 3}


@dataclass(frozen=True)
class TickPolicy:
    #: Only incidents in these bands get a follow-up hunt — the background (Low) never fans out
    #: searches across the fleet.
    hunt_bands: FrozenSet[Band] = field(default_factory=lambda: frozenset({Band.CRITICAL, Band.HIGH, Band.MEDIUM}))
    followup_sample_size: int = 3
    #: At most this many hunts that search the indexer per tick, most urgent incidents first
    #: (None: no limit). The rest keep an earlier hunt of the same searches, if any, and are
    #: hunted on a later tick.
    max_hunts: Optional[int] = None
    #: How long after its last search window closes a hunt counts as final: events reach the
    #: indexer late (a Graylog journal backlog), and a hunt made before then may have missed some.
    settle: timedelta = timedelta(minutes=30)


@dataclass(frozen=True)
class TickResult:
    run_id: str
    incident_count: int
    #: Incidents a follow-up hunt ran for in this tick.
    hunted: int
    #: Of those hunted, how many had any follow-up hits.
    with_hits: int
    customers: List[str]
    #: The Talon hand-off payloads for the hunted incidents, when ``build_handoffs`` was set.
    handoffs: List[Dict[str, Any]] = field(default_factory=list)
    #: Incidents that kept an earlier run's hunt of the same searches.
    reused: int = 0
    #: Incidents in the hunt bands left without a fresh hunt by ``TickPolicy.max_hunts``.
    deferred: int = 0


def hunt_order(correlation: Correlation, policy: TickPolicy) -> List[Incident]:
    """The incidents worth a hunt, most urgent first: band, score, latest activity, then id."""
    worth = []
    for incident in correlation.incidents:
        score = correlation.scores.get(incident.id)
        if score is not None and score.band in policy.hunt_bands:
            worth.append((_BAND_RANK.get(score.band, 9), -score.score, -incident.last_seen.timestamp(), incident.id, incident))
    worth.sort(key=lambda row: row[:4])
    return [row[4] for row in worth]


def hunt_is_final(earlier: Mapping[str, Any], plan: HuntPlan, now: datetime, settle: timedelta) -> bool:
    """Whether an earlier hunt of the same searches (same ``inputs``) can stand in for a new one.

    It must have started after its last window closed and settled (else events may still have
    been on their way), and no search may have failed on the indexer (a timeout is no answer).
    ``now`` is naive UTC; so are the stored times.
    """
    if earlier.get("inputs") != plan.inputs:
        return False
    if any(r.get("error") and r.get("error") != NO_SCOPE_ERROR for r in earlier.get("results") or []):
        return False
    if plan.window_end is None:
        return True  # nothing to search: nothing can have been missed
    hunted_at = parse_stored_time(earlier.get("hunted_at"))
    return hunted_at is not None and hunted_at >= plan.window_end + settle and hunted_at <= now


def _naive_utc(moment: datetime) -> datetime:
    return moment.astimezone(timezone.utc).replace(tzinfo=None) if moment.tzinfo is not None else moment


async def run_tick(
    *,
    facts: Iterable[AlertFacts],
    identities: Mapping[str, IdentityGraph],
    corpus: Mapping[str, CorpusRule],
    es,
    store: CorrelationStore,
    customer_filters: Mapping[str, Mapping[str, Any]],
    previous: Optional[Mapping[str, Mapping[str, Any]]] = None,
    noise: Optional[NoiseModel] = None,
    policy: TickPolicy = TickPolicy(),
    indices: str = ALERT_INDEX_PATTERN,
    run_id: Optional[str] = None,
    now: Optional[datetime] = None,
    build_handoffs: bool = False,
    **correlate_kwargs: Any,
) -> TickResult:
    """Correlate ``facts``, hunt around the incidents worth it, and persist the run.

    ``customer_filters`` maps a customer code to the clause its hunts are filtered by; an incident
    of a customer missing from it is not hunted (a hunt never searches every customer's logs).
    ``previous`` maps a hunt's ``inputs`` digest to its stored record (``CorrelationStore.
    latest_followups``), for reuse. ``noise`` is a trailing baseline's noise model (without it the
    model is built from this batch, which is right for a replay or a week-long window).
    ``build_handoffs`` also returns the Talon hand-off payload for each incident hunted in this
    tick (the engine prepares it; it never calls Talon). ``**correlate_kwargs`` passes through the
    engine's policies (group/link/score). Returns a small summary; the run is in the store.
    """
    moment = now or datetime.now(timezone.utc)
    clock = _naive_utc(moment)
    batch = list(facts)
    # The correlation is pure CPU over the whole window: off the event loop, so the backend's
    # requests are served while it runs.
    correlation = await run_blocking(correlate, batch, identities, noise=noise, **correlate_kwargs)
    rid = run_id or new_run_id(moment)
    earlier_hunts = previous or {}

    followups: Dict[int, FollowupRun] = {}
    reused: Dict[int, Dict[str, Any]] = {}
    deferred = 0
    searching = 0
    for incident in hunt_order(correlation, policy):
        customer_filter = customer_filters.get(incident.customer_code)
        if not customer_filter:
            logger.warning(f"correlation tick {rid}: no customer filter for {incident.customer_code}; incident {incident.id} is not hunted")
            continue
        plan = plan_hunt(incident, corpus, customer_filter, sample_size=policy.followup_sample_size)
        earlier = earlier_hunts.get(plan.inputs)
        if earlier is not None and hunt_is_final(earlier, plan, clock, policy.settle):
            reused[incident.id] = dict(earlier)
            continue
        if plan.searches and policy.max_hunts is not None and searching >= policy.max_hunts:
            deferred += 1
            if earlier is not None:
                reused[incident.id] = dict(earlier)  # the same searches, from before its window settled
            continue
        if plan.searches:
            searching += 1
        try:
            followups[incident.id] = await run_followups(
                es,
                incident,
                corpus,
                customer_filter=customer_filter,
                indices=indices,
                sample_size=policy.followup_sample_size,
                now=clock,
            )
        except Exception as exc:  # fail open: one incident's hunt must not sink the tick
            logger.warning(f"correlation tick: follow-up hunt for incident {incident.id} failed: {type(exc).__name__}: {exc}")
            if earlier is not None:
                reused[incident.id] = dict(earlier)

    handoffs: List[Dict[str, Any]] = []
    if build_handoffs:
        for incident in correlation.incidents:
            if incident.id in followups:
                handoffs.append(build_handoff(incident, correlation.scores.get(incident.id), followup=followups[incident.id], run_id=rid))

    rid = await store.save_run(correlation, run_id=rid, followups=followups, reused=reused, now=moment)
    hunted = len(followups)
    with_hits = sum(1 for run in followups.values() if run.with_hits)
    customers = sorted({i.customer_code for i in correlation.incidents})
    logger.info(
        f"correlation tick {rid}: {len(correlation.incidents)} incidents, hunted {hunted} ({with_hits} with hits), "
        f"reused {len(reused)}, deferred {deferred}, customers {customers}",
    )
    return TickResult(
        run_id=rid,
        incident_count=len(correlation.incidents),
        hunted=hunted,
        with_hits=with_hits,
        customers=customers,
        handoffs=handoffs,
        reused=len(reused),
        deferred=deferred,
    )


async def collect_and_run_tick(
    es,
    store: CorrelationStore,
    indices: Sequence[str],
    *,
    corpus: Mapping[str, CorpusRule],
    identities: Mapping[str, IdentityGraph],
    customer_filters: Mapping[str, Mapping[str, Any]],
    gte: Optional[str] = None,
    customer_codes: Optional[Sequence[str]] = None,
    max_events: int = 20000,
    noise: Optional[NoiseModel] = None,
    policy: TickPolicy = TickPolicy(),
    **correlate_kwargs: Any,
) -> TickResult:
    """Read the window's alerts, then ``run_tick``: a replay's entry point (the scheduler's is ``runner.run_engine``).

    ``indices`` is read (newest-first, capped) via ``collect_alert_facts``; the follow-up hunt
    then reads the alert indices through the wildcard+exclusion pattern, each search filtered by
    ``customer_filters``. Read-only on the indexer.
    """
    facts = await collect_alert_facts(es, indices, gte=gte, customer_codes=customer_codes, max_events=max_events)
    return await run_tick(
        facts=facts,
        identities=identities,
        corpus=corpus,
        es=es,
        store=store,
        customer_filters=customer_filters,
        noise=noise,
        policy=policy,
        **correlate_kwargs,
    )
