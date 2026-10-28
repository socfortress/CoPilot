"""Choosing which CoPilot Searches to run around an incident.

When an incident forms, the engine does not just report it -- it hunts around it, by running
*other* CoPilot Searches scoped to the incident's host/user/IP within a time window
(``pivot`` builds the scope, ``services.followup`` runs them). This module decides *which*
searches, from the rule the incident's own alert fired:

- **Explicit** -- the firing rule's optional ``correlation`` block names related rules or
  stories to run. An author who knows "if you see this, look for that" says so here.
- **Same analytic story** -- the SOCFortress corpus groups detections into stories (a story
  is an attack technique told as a set of detections); the other members are the natural
  things to look for next.
- **Forward kill-chain tactics** -- detections for the ATT&CK tactics at or after where the
  incident already is, narrowed to the same product/data source so a Windows incident does
  not pull Linux rules. This catches escalation the story did not enumerate.

The firing rule itself and the slow ``full_log``-regex rules are dropped, and the result is
ranked (explicit > story > tactic) and capped, because an uncapped "same data source" would
be every Windows rule. Pure: the corpus and the selection policy are passed in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from dataclasses import field
from enum import IntEnum
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Sequence
from typing import Tuple

#: ATT&CK Enterprise tactics in kill-chain order. "Forward" means at or after the earliest
#: tactic the incident is known to be at: from there on is where the attacker may go next.
TACTIC_ORDER: Tuple[str, ...] = (
    "Reconnaissance",
    "Resource Development",
    "Initial Access",
    "Execution",
    "Persistence",
    "Privilege Escalation",
    "Defense Evasion",
    "Credential Access",
    "Discovery",
    "Lateral Movement",
    "Collection",
    "Command and Control",
    "Exfiltration",
    "Impact",
)
_TACTIC_INDEX: Dict[str, int] = {}


def _tactic_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


for _i, _name in enumerate(TACTIC_ORDER):
    _TACTIC_INDEX[_tactic_key(_name)] = _i


def canonical_tactic(name: str) -> Optional[str]:
    """A tactic display name (any spelling) to its canonical form, or None if unknown."""
    index = _TACTIC_INDEX.get(_tactic_key(name))
    return TACTIC_ORDER[index] if index is not None else None


def forward_tactics(seed_tactics: Iterable[str]) -> FrozenSet[str]:
    """The tactics at or after the earliest of ``seed_tactics`` in the kill chain.

    Earliest, not latest, so an incident already spanning two stages still looks forward from
    the first -- a wider net, which the result cap then trims. Unknown tactic names are
    ignored; with none recognized, nothing is forward.
    """
    indexes = [_TACTIC_INDEX[_tactic_key(t)] for t in seed_tactics if _tactic_key(t) in _TACTIC_INDEX]
    if not indexes:
        return frozenset()
    return frozenset(TACTIC_ORDER[i] for i in range(min(indexes), len(TACTIC_ORDER)))


class Priority(IntEnum):
    #: An ad-hoc search authored on the rule itself (``enrichment_searches``) -- the engine
    #: *creates* this query to run around the alert, rather than invoking an existing rule.
    ENRICHMENT = 4
    EXPLICIT = 3
    STORY = 2
    TACTIC = 1


@dataclass(frozen=True)
class CorpusRule:
    """The part of a CoPilot Searches rule the selector reads (built by ``services.followup``)."""

    id: str
    name: str
    graylog_query: str
    analytic_story: Tuple[str, ...] = ()
    tactics: FrozenSet[str] = frozenset()  # canonical display names
    data_source: Tuple[str, ...] = ()
    product: Tuple[str, ...] = ()
    #: The optional ``correlation`` block, verbatim.
    correlation: Optional[Mapping] = None
    #: A query that scans ``full_log`` with a regex -- measured at ~20s per 30-day pivot, so
    #: it is kept out of synchronous follow-up runs.
    expensive: bool = False


@dataclass(frozen=True)
class FollowupCandidate:
    rule_id: str
    name: str
    graylog_query: str
    reason: str
    priority: Priority
    expensive: bool
    #: ``corpus`` (an existing CoPilot Search) or ``enrichment`` (a query authored on the rule).
    source: str = "corpus"
    #: Entity types to scope an enrichment search by (e.g. ``("host",)``); empty = the default pivot.
    pivot_on: Tuple[str, ...] = ()
    #: An enrichment search's own window (e.g. ``"1h"``); None = the default pivot window.
    window: Optional[str] = None


@dataclass(frozen=True)
class SelectionPolicy:
    max_followups: int = 20
    include_forward_tactics: bool = True
    #: A forward-tactic rule is kept only when it shares a product or data source with the
    #: seed, so a Windows incident does not pull in Linux or cloud rules.
    tactic_requires_shared_product: bool = True
    include_expensive: bool = False


def _correlation_block(rule: CorpusRule) -> Mapping:
    block = rule.correlation if isinstance(rule.correlation, Mapping) else {}
    return block


def _as_list(value) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def _rule_ids(value) -> List[str]:
    """Rule ids from a ``related_rules`` value: bare ids, or ``{id, name, reason}`` dicts (the authored shape)."""
    ids = []
    for item in value or []:
        if isinstance(item, Mapping):
            rid = item.get("id")
            if rid:
                ids.append(str(rid))
        elif item:
            ids.append(str(item))
    return ids


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:48] or "search"


def enrichment_candidates(seeds: Sequence[CorpusRule]) -> List[FollowupCandidate]:
    """The ad-hoc searches a rule's ``correlation.enrichment_searches`` authors.

    Each ``{name, query, pivot_on?, window?}`` becomes a candidate carrying its OWN query, so
    the engine runs a search it created for this alert -- not an existing rule. These always
    run (they are explicit on the rule); the services layer scopes each to the incident's
    entities (narrowed by ``pivot_on``) within ``window``.
    """
    candidates: List[FollowupCandidate] = []
    seen = set()
    for seed in seeds:
        for entry in _correlation_block(seed).get("enrichment_searches") or []:
            if not isinstance(entry, Mapping):
                continue
            query = entry.get("query")
            if not query:
                continue
            name = str(entry.get("name") or "enrichment search")
            rule_id = f"enrichment:{seed.id}:{_slug(name)}"
            if rule_id in seen:
                continue
            seen.add(rule_id)
            candidates.append(
                FollowupCandidate(
                    rule_id=rule_id,
                    name=name,
                    graylog_query=str(query),
                    reason=str(entry.get("reason") or "authored enrichment search"),
                    priority=Priority.ENRICHMENT,
                    expensive="full_log" in str(query).lower(),
                    source="enrichment",
                    pivot_on=tuple(_as_list(entry.get("pivot_on"))),
                    window=str(entry["window"]) if entry.get("window") else None,
                ),
            )
    return candidates


def select_followups(
    seeds: Sequence[CorpusRule],
    corpus: Mapping[str, CorpusRule],
    policy: SelectionPolicy = SelectionPolicy(),
) -> List[FollowupCandidate]:
    """The searches to run around an incident whose alerts fired ``seeds``.

    ``corpus`` is every CoPilot Searches rule by id. The seeds themselves are never returned.
    """
    seed_ids = {s.id for s in seeds}
    # best (reason, priority) seen per rule id
    best: Dict[str, Tuple[Priority, str]] = {}

    def offer(rule_id: str, priority: Priority, reason: str) -> None:
        if rule_id in seed_ids or rule_id not in corpus:
            return
        current = best.get(rule_id)
        if current is None or priority > current[0]:
            best[rule_id] = (priority, reason)

    seed_products = {p.lower() for s in seeds for p in s.product} | {d.lower() for s in seeds for d in s.data_source}

    for seed in seeds:
        block = _correlation_block(seed)

        for rule_id in _rule_ids(block.get("related_rules")):
            offer(rule_id, Priority.EXPLICIT, "named by the rule's correlation block")

        stories = _as_list(block.get("related_stories")) or list(seed.analytic_story)
        for story in stories:
            for rule in corpus.values():
                if story in rule.analytic_story:
                    offer(rule.id, Priority.STORY, f"same analytic story: {story}")

        if policy.include_forward_tactics and block.get("forward_tactics", True):
            forward = forward_tactics(seed.tactics)
            for rule in corpus.values():
                if not rule.tactics & forward:
                    continue
                if policy.tactic_requires_shared_product:
                    rule_products = {p.lower() for p in rule.product} | {d.lower() for d in rule.data_source}
                    if seed_products and not (rule_products & seed_products):
                        continue
                nxt = sorted(rule.tactics & forward, key=lambda t: _TACTIC_INDEX[_tactic_key(t)])
                offer(rule.id, Priority.TACTIC, f"next kill-chain tactic: {nxt[0]}")

    candidates = []
    for rule_id, (priority, reason) in best.items():
        rule = corpus[rule_id]
        if rule.expensive and not policy.include_expensive:
            continue
        candidates.append(FollowupCandidate(rule_id, rule.name, rule.graylog_query, reason, priority, rule.expensive))

    candidates.sort(key=lambda c: (-c.priority, c.name, c.rule_id))
    return candidates[: policy.max_followups]
