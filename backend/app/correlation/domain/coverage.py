"""How much of the CoPilot Searches corpus the correlation layer actually covers — pure, no I/O.

Every rule may carry a ``correlation`` block with ``related_rules`` (existing searches to run
around an alert) and ``enrichment_searches`` (ad-hoc queries authored for the rule). This
summarises that coverage over a built corpus: how many rules carry each, the totals, the
distribution of enrichment pivots and windows, and which rules carry neither. It is the
morning-review / audit artifact a report or an API can surface to show where the correlation
authoring is thin — the analogue of a detection-coverage report in an enterprise SIEM.

Pure: it reads the ``CorpusRule.correlation`` blocks the services layer already built, and
returns plain numbers; no store, no network.
"""

from __future__ import annotations

from dataclasses import asdict
from dataclasses import dataclass
from typing import Any
from typing import Dict
from typing import List
from typing import Mapping

from app.correlation.domain.followup import CorpusRule


def _block(rule: CorpusRule) -> Mapping[str, Any]:
    return rule.correlation if isinstance(rule.correlation, Mapping) else {}


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


@dataclass(frozen=True)
class CoverageReport:
    total_rules: int
    with_related_rules: int
    with_enrichment_searches: int
    with_both: int
    with_neither: int
    total_related_rules: int
    total_enrichment_searches: int
    expensive_rules: int
    #: enrichment ``pivot_on`` name -> how many enrichment searches declare it ("(none)" when none).
    pivot_counts: Dict[str, int]
    #: enrichment ``window`` value -> count ("(default)" when the search declares no window).
    window_counts: Dict[str, int]


def corpus_coverage(corpus: Mapping[str, CorpusRule]) -> CoverageReport:
    rules = list(corpus.values())
    with_related = with_enrichment = with_both = with_neither = 0
    total_related = total_enrichment = expensive = 0
    pivots: Dict[str, int] = {}
    windows: Dict[str, int] = {}

    for rule in rules:
        block = _block(rule)
        related = _as_list(block.get("related_rules"))
        enrichment = _as_list(block.get("enrichment_searches"))
        has_related, has_enrichment = bool(related), bool(enrichment)
        with_related += has_related
        with_enrichment += has_enrichment
        with_both += has_related and has_enrichment
        with_neither += not has_related and not has_enrichment
        total_related += len(related)
        total_enrichment += len(enrichment)
        expensive += 1 if rule.expensive else 0

        for entry in enrichment:
            if not isinstance(entry, Mapping):
                continue
            pivot = entry.get("pivot_on")
            names = pivot if isinstance(pivot, list) else ([pivot] if pivot else [])
            if not names:
                pivots["(none)"] = pivots.get("(none)", 0) + 1
            for name in names:
                pivots[str(name)] = pivots.get(str(name), 0) + 1
            window = entry.get("window")
            key = str(window) if window else "(default)"
            windows[key] = windows.get(key, 0) + 1

    return CoverageReport(
        total_rules=len(rules),
        with_related_rules=with_related,
        with_enrichment_searches=with_enrichment,
        with_both=with_both,
        with_neither=with_neither,
        total_related_rules=total_related,
        total_enrichment_searches=total_enrichment,
        expensive_rules=expensive,
        pivot_counts=dict(sorted(pivots.items())),
        window_counts=dict(sorted(windows.items())),
    )


def coverage_dict(report: CoverageReport) -> Dict[str, Any]:
    """The report as a plain JSON-safe dict (for an API response or a stored artifact)."""
    return asdict(report)
