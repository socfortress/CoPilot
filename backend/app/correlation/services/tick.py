"""One correlation tick: collect → correlate → hunt → persist.

This is the orchestration a scheduler job (or a replay) runs: read the alerts of a window,
correlate them into incidents, run the follow-up hunt around the incidents worth it, and store
the whole run. It owns no algorithm — the domain does the correlation and scoring, the services
do the I/O — it only sequences them and decides *which* incidents get a hunt (by score band, so
the fleet's background never triggers a fan-out of searches).

The core, ``run_tick``, takes its dependencies as parameters (facts, identities, corpus, an ES
client, a store), so it is unit-tested with fakes — no indexer, no MinIO. ``collect_and_run_tick``
is the thin real entry point that reads the facts first. A tick is safe to call repeatedly: each
call is its own run (a fresh ``run_id``), and one incident's follow-up failure never sinks the
tick (the hunt fails open).
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Sequence

from loguru import logger

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.followup import CorpusRule
from app.correlation.domain.identity import IdentityGraph
from app.correlation.domain.noise import NoiseModel
from app.correlation.domain.scoring import Band
from app.correlation.services.collect import collect_alert_facts
from app.correlation.services.followup import ALERT_INDEX_PATTERN
from app.correlation.services.followup import FollowupRun
from app.correlation.services.followup import run_followups
from app.correlation.services.handoff import build_handoff
from app.correlation.services.persistence import CorrelationStore
from app.correlation.services.persistence import new_run_id


@dataclass(frozen=True)
class TickPolicy:
    #: Only incidents in these bands get a follow-up hunt — the background (Low) never fans out
    #: searches across the fleet.
    hunt_bands: FrozenSet[Band] = field(default_factory=lambda: frozenset({Band.CRITICAL, Band.HIGH, Band.MEDIUM}))
    followup_sample_size: int = 3


@dataclass(frozen=True)
class TickResult:
    run_id: str
    incident_count: int
    #: Incidents a follow-up hunt ran for.
    hunted: int
    #: Of those hunted, how many had any follow-up hits.
    with_hits: int
    customers: List[str]
    #: The Talon hand-off payloads for the hunted incidents, when ``build_handoffs`` was set.
    handoffs: List[Dict[str, Any]] = field(default_factory=list)


async def run_tick(
    *,
    facts: Iterable[AlertFacts],
    identities: Mapping[str, IdentityGraph],
    corpus: Mapping[str, CorpusRule],
    es,
    store: CorrelationStore,
    noise: Optional[NoiseModel] = None,
    policy: TickPolicy = TickPolicy(),
    indices: str = ALERT_INDEX_PATTERN,
    run_id: Optional[str] = None,
    now: Optional[datetime] = None,
    build_handoffs: bool = False,
    **correlate_kwargs: Any,
) -> TickResult:
    """Correlate ``facts``, hunt around the incidents worth it, and persist the run.

    ``noise`` is the trailing-baseline noise model for a one-minute tick (without it the model is
    built from this batch, which is right for a replay). ``build_handoffs`` also returns the Talon
    hand-off payload for each hunted incident (the engine prepares it; it never calls Talon).
    ``**correlate_kwargs`` passes through the engine's policies (group/link/score). Returns a small
    summary; the run is in the store.
    """
    correlation = correlate(facts, identities, noise=noise, **correlate_kwargs)
    rid = run_id or new_run_id(now)

    followups: Dict[int, FollowupRun] = {}
    for incident in correlation.incidents:
        score = correlation.scores.get(incident.id)
        if score is None or score.band not in policy.hunt_bands:
            continue
        try:
            followups[incident.id] = await run_followups(
                es,
                incident,
                corpus,
                indices=indices,
                sample_size=policy.followup_sample_size,
            )
        except Exception as exc:  # fail open: one incident's hunt must not sink the tick
            logger.warning(f"correlation tick: follow-up hunt for incident {incident.id} failed: {type(exc).__name__}: {exc}")

    handoffs: List[Dict[str, Any]] = []
    if build_handoffs:
        for incident in correlation.incidents:
            if incident.id in followups:
                handoffs.append(build_handoff(incident, correlation.scores.get(incident.id), followup=followups[incident.id], run_id=rid))

    rid = await store.save_run(correlation, run_id=rid, followups=followups, now=now)
    hunted = len(followups)
    with_hits = sum(1 for run in followups.values() if run.with_hits)
    customers = sorted({i.customer_code for i in correlation.incidents})
    logger.info(
        f"correlation tick {rid}: {len(correlation.incidents)} incidents, hunted {hunted}, {with_hits} with hits, customers {customers}",
    )
    return TickResult(rid, len(correlation.incidents), hunted, with_hits, customers, handoffs)


async def collect_and_run_tick(
    es,
    store: CorrelationStore,
    indices: Sequence[str],
    *,
    corpus: Mapping[str, CorpusRule],
    identities: Mapping[str, IdentityGraph],
    gte: Optional[str] = None,
    customer_codes: Optional[Sequence[str]] = None,
    max_events: int = 20000,
    noise: Optional[NoiseModel] = None,
    policy: TickPolicy = TickPolicy(),
    **correlate_kwargs: Any,
) -> TickResult:
    """Read the window's alerts, then ``run_tick``. The real scheduler/replay entry point.

    ``indices`` is read (newest-first, capped) via ``collect_alert_facts``; the follow-up hunt
    then reads the alert indices through the wildcard+exclusion pattern. Read-only on the indexer.
    """
    facts = await collect_alert_facts(es, indices, gte=gte, customer_codes=customer_codes, max_events=max_events)
    return await run_tick(
        facts=facts,
        identities=identities,
        corpus=corpus,
        es=es,
        store=store,
        noise=noise,
        policy=policy,
        **correlate_kwargs,
    )
