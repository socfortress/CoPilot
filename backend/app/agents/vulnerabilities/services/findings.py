"""Vulnerability findings, filtered, ranked and counted by asset criticality and EPSS (#1424).

Wazuh keeps one document per agent, package and CVE in ``wazuh-states-vulnerabilities*``. It knows
neither an agent's criticality nor a CVE's EPSS score, so both go along with a search as script
parameters and the indexer does the ranking. The order therefore holds across pages, and the totals
count the same findings. The Vulnerabilities page, its cards and the CSV reports all read through here.

- **Scope first** (``resolve_scope``): the caller's customers, then their agents, then the tag and
  criticality filters. A finding is an agent's by the exact pair of Wazuh id and name
  (``document_access.agent_pair_filters``), and its customer and criticality are that agent's. Only an
  admin's search that names no customer, agent, tag or level goes without the filter: it also shows the
  findings of agents CoPilot doesn't know, which have no customer, tag or level.
- **By tag** (#1434): an agent with every tag asked for, added by a person or automatic, as the Agents
  page finds them (``asset_context.tag_clauses``). The indexer never sees a tag, only the agents.
- **Not set ranks last**, after Low. When the filter leaves Not set out, the answer says how many agents
  have no level, so a fleet nobody has assessed doesn't read as a clean one.
- **No score isn't 0**: a CVE EPSS doesn't know comes after every scored one and never passes
  ``epss_min``. Only the scores of the CVEs in scope are sent (``distinct_cves``), so ranking by EPSS
  costs one more request. While CoPilot has no scores at all, EPSS order is criticality, then CVSS, and
  ``epss_min`` is refused: an empty list would read as good news.
- **One row per CVE** (``by_cve``) is its finding on the most critical host, with its hosts per level.
- **An export is complete or it fails** (``read_all``).
"""

from contextlib import asynccontextmanager
from dataclasses import asdict
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Any
from typing import AsyncIterator
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from fastapi import HTTPException
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.asset_context import tag_clauses
from app.agents.asset_context.utils.criticality import CRITICALITY_LEVELS
from app.agents.asset_context.utils.criticality import NOT_SET
from app.agents.asset_context.utils.criticality import criticality_rank
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilityCounts
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilitySearchItem
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilitySearchResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilitySort
from app.agents.vulnerabilities.schema.vulnerabilities import (
    VulnerabilitySummaryResponse,
)
from app.agents.vulnerabilities.schema.vulnerabilities import VulnerabilityTopPackage
from app.auth.models.users import User
from app.connectors.wazuh_indexer.utils.universal import (
    create_wazuh_indexer_client_async,
)
from app.db.universal_models import Agents
from app.middleware.customer_access import customer_access_handler
from app.middleware.document_access import MATCH_NONE
from app.middleware.document_access import agent_pair_filters
from app.middleware.document_access import pair_key
from app.threat_intel.services import epss_scores
from app.threat_intel.services.epss_scores import EpssScores

FINDINGS_INDEX = "wazuh-states-vulnerabilities*"
#: The indexer pages no further than this; the CSV report has everything.
RESULT_WINDOW = 10_000
#: Under the frontend nginx's 60 s. The shared client's 15 s is short for millions of findings.
SEARCH_TIMEOUT_SECONDS = 50
#: Under the indexer's limits of 65,535 buckets an answer and 65,536 values a ``terms`` query.
MAX_BUCKETS = 60_000
#: How many parts the CVE ids are read in when one answer can't hold them.
CVE_PARTITIONS = 16
#: Distinct counts are exact up to this many (the indexer's maximum), for 256 KB of its memory each.
DISTINCT_PRECISION = 40_000
#: A CVE's hosts are counted six times (all, and per level), so more cheaply: 64 KB each.
HOSTS_PRECISION = 10_000
HOSTS_BATCH = 100
AGENTS_BATCH = 10_000
TOP_PACKAGES = 5
EXPORT_BATCH = 5_000
EXPORT_SCROLL = "5m"
EXPORT_TIMEOUT_SECONDS = 120

FINDING_FIELDS = [
    "agent.id",
    "agent.name",
    "package.name",
    "package.version",
    "package.architecture",
    "vulnerability.id",
    "vulnerability.severity",
    "vulnerability.score.base",
    "vulnerability.detected_at",
    "vulnerability.published_at",
    "vulnerability.reference",
]

NO_AGENTS = "No agents found matching the specified criteria or user access permissions"
NO_FINDINGS = "No vulnerabilities found matching the specified criteria"
NO_SCORES = "CoPilot has no EPSS scores, so vulnerabilities can't be filtered by them"
UNREADABLE = "The vulnerabilities couldn't be read from the Wazuh indexer"

# An agent in the scripts is ``document_access.pair_key``: its Wazuh id and its name.
_AGENT = "(doc['agent.id'].size() == 0 ? '' : doc['agent.id'].value) + '|' + (doc['agent.name'].size() == 0 ? '' : doc['agent.name'].value)"
AGENT_SCRIPT = f"return {_AGENT};"
#: 1 (Low) to 4 (Critical); 0 for Not set and for an agent CoPilot doesn't know.
CRITICALITY_SCRIPT = f"def level = params.levels.get({_AGENT}); return level == null ? 0 : level;"
#: -1 for a CVE without a score, which puts it after a score of 0.
EPSS_SCRIPT = (
    "def epss = doc['vulnerability.id'].size() == 0 ? null : params.epss.get(doc['vulnerability.id'].value);"
    " return epss == null ? -1 : epss;"
)


class IncompleteExport(Exception):
    """The indexer didn't give everything; the text says what is missing."""


@dataclass(frozen=True)
class FindingFilters:
    """What a search or a report narrows the findings to. ``criticality`` is ``requested_levels``'s,
    ``tags`` ``requested_tags``'."""

    customer_codes: Optional[List[str]] = None
    agent_name: Optional[str] = None
    severity: Optional[str] = None
    cve_id: Optional[str] = None
    package_name: Optional[str] = None
    criticality: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    epss_min: Optional[float] = None

    def applied(self) -> Dict[str, Any]:
        return {name: value for name, value in asdict(self).items() if value not in (None, "", [])}


@dataclass(frozen=True)
class ScopedAgent:
    row_id: int
    customer_code: Optional[str]
    criticality: Optional[str]


@dataclass(frozen=True)
class FindingsScope:
    #: By (Wazuh id, name): what a finding names.
    agents: Dict[Tuple[str, str], ScopedAgent]
    #: Only these agents' findings. False for an admin's unfiltered search.
    pinned: bool
    #: Agents without a level that the criticality filter left out (of those with the tags asked for).
    unassessed: int = 0

    def owner(self, source: dict) -> Optional[ScopedAgent]:
        return self.agents.get((_text(source, "agent.id") or "", _text(source, "agent.name") or ""))

    def levels(self) -> Dict[str, int]:
        ranks = ((pair_key(*pair), criticality_rank(agent.criticality)) for pair, agent in self.agents.items())
        return {key: rank for key, rank in ranks if rank}


async def resolve_scope(user: User, filters: FindingFilters, session: AsyncSession) -> FindingsScope:
    """The agents whose findings count."""
    accessible = await customer_access_handler.get_user_accessible_customers(user, session)
    query = select(Agents.id, Agents.agent_id, Agents.hostname, Agents.customer_code, Agents.criticality).order_by(Agents.id)
    if "*" not in accessible:
        query = query.where(Agents.customer_code.in_(accessible))
    if filters.customer_codes:
        query = query.where(Agents.customer_code.in_(filters.customer_codes))
    if filters.agent_name:
        query = query.where(Agents.hostname == filters.agent_name)
    if filters.tags:
        query = query.where(*tag_clauses(filters.tags))
    agents: Dict[Tuple[str, str], ScopedAgent] = {}
    unassessed = 0
    for row_id, agent_id, hostname, customer_code, criticality in (await session.execute(query)).all():
        level = normalize_criticality(criticality)
        if filters.criticality and (level or NOT_SET) not in filters.criticality:
            unassessed += level is None
        elif agent_id and hostname:
            agents.setdefault((str(agent_id), hostname), ScopedAgent(row_id, customer_code, level))
    pinned = bool("*" not in accessible or filters.customer_codes or filters.agent_name or filters.tags or filters.criticality)
    return FindingsScope(agents, pinned, unassessed)


# ── the queries ───────────────────────────────────────────────────────────────


def finding_clauses(scope: FindingsScope, filters: FindingFilters) -> List[dict]:
    """Everything but ``epss_min``, which needs the CVEs these match (``with_scores``)."""
    clauses = agent_pair_filters(scope.agents) if scope.pinned else []
    if filters.severity:
        clauses.append({"term": {"vulnerability.severity": filters.severity}})
    if filters.cve_id:
        clauses.append({"term": {"vulnerability.id": filters.cve_id}})
    if filters.package_name:
        clauses.append({"wildcard": {"package.name": {"value": f"*{filters.package_name}*"}}})
    return clauses


def any_of(field: str, values: List[str]) -> dict:
    """A clause matching any of the values, however many."""
    if not values:
        return MATCH_NONE
    return {"bool": {"should": [{"terms": {field: values[at : at + MAX_BUCKETS]}} for at in range(0, len(values), MAX_BUCKETS)]}}


def painless(source: str, **params: dict) -> dict:
    """One of the scripts above, with what it looks up."""
    return {"lang": "painless", "source": source, "params": params}


def highest(source: str, **params: dict) -> dict:
    """Sorts by a script's number, highest first."""
    return {"_script": {"type": "number", "order": "desc", "script": painless(source, **params)}}


def ranking(sort_by: VulnerabilitySort, epss: Dict[str, float], levels: Dict[str, int]) -> List[dict]:
    """The order of findings. Without scores or levels those keys fall away. ``_id`` makes the order
    total, so pages neither repeat nor skip a finding."""
    if sort_by is VulnerabilitySort.DETECTED_AT:
        return [{"vulnerability.detected_at": {"order": "desc"}}, {"vulnerability.severity": {"order": "asc"}}, {"_id": {"order": "asc"}}]
    by_epss = [highest(EPSS_SCRIPT, epss=epss)] if epss else []
    by_criticality = [highest(CRITICALITY_SCRIPT, levels=levels)] if levels else []
    by_cvss = [{"vulnerability.score.base": {"order": "desc", "missing": "_last"}}]
    first = {
        VulnerabilitySort.EPSS: [*by_epss, *by_criticality, *by_cvss],
        VulnerabilitySort.CRITICALITY: [*by_criticality, *by_epss, *by_cvss],
        VulnerabilitySort.CVSS: [*by_cvss, *by_epss, *by_criticality],
    }[sort_by]
    return [*first, {"vulnerability.id": {"order": "asc"}}, {"agent.name": {"order": "asc"}}, {"_id": {"order": "asc"}}]


def _body(clauses: List[dict], aggs: Optional[dict] = None, size: int = 0, **rest: Any) -> dict:
    return {"size": size, "query": {"bool": {"filter": clauses}}, **({"aggs": aggs} if aggs else {}), **rest}


def _distinct(precision: int = DISTINCT_PRECISION, **of: Any) -> dict:
    return {"cardinality": {**of, "precision_threshold": precision}}


_CVES = _distinct(field="vulnerability.id")
_SEVERITIES = {"terms": {"field": "vulnerability.severity", "size": 20}}


def page_body(clauses: List[dict], order: List[dict], start: int, size: int, by_cve: bool) -> dict:
    """One page, and the counts of everything the clauses match: findings, or CVEs with ``by_cve``."""
    page = {"from": start, "size": size, "sort": order, "track_total_hits": True}
    if not by_cve:
        return _body(clauses, {"severities": _SEVERITIES}, _source=FINDING_FIELDS, **page)
    aggs = {"cves": _CVES, "severities": {**_SEVERITIES, "aggs": {"cves": _CVES}}}
    return _body(clauses, aggs, _source=["vulnerability.id"], collapse={"field": "vulnerability.id"}, **page)


def hosts_body(clauses: List[dict], cves: List[str], levels: Dict[str, int]) -> dict:
    """For each CVE: its hosts, how many at each level, its newest detection, and its finding on the
    most critical host."""
    hosts = _distinct(HOSTS_PRECISION, script=painless(AGENT_SCRIPT))  # agents, not names: two customers can each have a DC01
    details = {
        "hosts": hosts,
        "newest": {"max": {"field": "vulnerability.detected_at"}},
        "top": {"top_hits": {"size": 1, "_source": FINDING_FIELDS, "sort": ranking(VulnerabilitySort.CRITICALITY, {}, levels)}},
    }
    if levels:
        by_level = {"script": painless(CRITICALITY_SCRIPT, levels=levels), "size": len(CRITICALITY_LEVELS) + 1}
        details["levels"] = {"terms": by_level, "aggs": {"hosts": hosts}}
    return _body(
        [*clauses, {"terms": {"vulnerability.id": cves}}],
        {"cves": {"terms": {"field": "vulnerability.id", "size": len(cves)}, "aggs": details}},
    )


def agents_agg(after: Optional[dict] = None) -> dict:
    """The agents with a finding, by id and name, a batch at a time."""
    sources = [{"id": {"terms": {"field": "agent.id"}}}, {"name": {"terms": {"field": "agent.name"}}}]
    return {"composite": {"size": AGENTS_BATCH, "sources": sources, **({"after": after} if after else {})}}


def summary_aggs(epss: Dict[str, float]) -> dict:
    """The cards' numbers, and the names of the packages with the highest EPSS scores."""
    aggs = {"severities": _SEVERITIES, "cves": _CVES, "packages": _distinct(field="package.name"), "agents": agents_agg()}
    if epss:
        by_score = {"field": "package.name", "size": TOP_PACKAGES, "shard_size": 1000, "order": [{"epss": "desc"}, {"_count": "desc"}]}
        aggs["top_packages"] = {"terms": by_score, "aggs": {"epss": {"max": {"script": painless(EPSS_SCRIPT, epss=epss)}}}}
    return aggs


# ── reading a document ────────────────────────────────────────────────────────


def _get(source: Any, dotted: str) -> Any:
    for part in dotted.split("."):
        source = source.get(part) if isinstance(source, dict) else None
    return source


def _text(source: dict, dotted: str) -> Optional[str]:
    value = _get(source, dotted)
    return None if value is None else str(value)


def _date(value: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def _score(value: Any) -> Optional[float]:
    try:
        return round(float(value), 1)  # an aggregation's 32-bit 9.8 reads 9.800000190734863
    except (TypeError, ValueError):
        return None


def _references(raw: Any) -> Optional[str]:
    """The first five of Wazuh's comma-separated references, at most 2,048 characters."""
    text = ", ".join(reference.strip() for reference in str(raw or "").split(",")[:5])
    return (text if len(text) <= 2048 else f"{text[:2045]}...") or None


def finding(source: dict, owner: Optional[ScopedAgent], scores: Optional[EpssScores]) -> VulnerabilitySearchItem:
    """A document as a row, with its agent's customer and criticality and its CVE's score."""
    package, cve = _text(source, "package.name"), _text(source, "vulnerability.id")
    score = scores.get(cve) if scores is not None else None
    return VulnerabilitySearchItem(
        cve_id=cve or "UNKNOWN_CVE",
        severity=_text(source, "vulnerability.severity") or "UNKNOWN",
        title=package or "Unknown Package",
        agent_id=_text(source, "agent.id"),
        agent_name=_text(source, "agent.name") or "unknown",
        customer_code=owner.customer_code if owner else None,
        criticality=owner.criticality if owner else None,
        references=_references(_get(source, "vulnerability.reference")),
        detected_at=_date(_get(source, "vulnerability.detected_at")) or datetime.utcnow(),
        published_at=_date(_get(source, "vulnerability.published_at")),
        base_score=_score(_get(source, "vulnerability.score.base")),
        package_name=package,
        package_version=_text(source, "package.version"),
        package_architecture=_text(source, "package.architecture"),
        epss_score=score.epss_text if score else None,
        epss_percentile=score.percentile_text if score else None,
    )


# ── asking the indexer ────────────────────────────────────────────────────────


@asynccontextmanager
async def indexer():
    client = await create_wazuh_indexer_client_async("Wazuh-Indexer")
    try:
        yield client
    finally:
        await client.close()


async def _search(client: Any, body: dict, **options: Any) -> dict:
    """A search over the findings; no index yet is no match, not an error."""
    options = {"request_timeout": SEARCH_TIMEOUT_SECONDS, **options}
    return await client.search(index=FINDINGS_INDEX, body=body, ignore_unavailable=True, allow_no_indices=True, **options)


def _failure(what: str, error: Exception) -> str:
    """What the page or a report's card shows: the kind of error, or the connector's own problem. The log
    has the rest."""
    logger.error(f"Vulnerability {what} failed: {type(error).__name__}: {error}")
    return f"{UNREADABLE}: {error.detail if isinstance(error, HTTPException) else type(error).__name__}"


def _buckets(answer: dict, name: str) -> List[dict]:
    return _get(answer, f"{name}.buckets") or []


def _count(answer: dict, name: str) -> int:
    return int(_get(answer, f"{name}.value") or 0)


async def distinct_cves(search: Callable[[dict], Awaitable[dict]], clauses: List[dict]) -> List[str]:
    """Every CVE the clauses match: in one answer, or in parts when there are more than it holds.
    ``search`` asks the indexer."""

    async def read(**part: dict) -> dict:
        cves = {"terms": {"field": "vulnerability.id", "size": MAX_BUCKETS, **part}}
        return _get(await search(_body(clauses, {"cves": cves})), "aggregations.cves") or {}

    answers = [await read()]
    if answers[0].get("sum_other_doc_count"):
        answers = [await read(include={"partition": part, "num_partitions": CVE_PARTITIONS}) for part in range(CVE_PARTITIONS)]
    return [bucket["key"] for answer in answers for bucket in answer.get("buckets") or []]


def known_scores(cves: Iterable[str], scores: EpssScores) -> Dict[str, float]:
    """The scores of the CVEs EPSS knows, as ``EPSS_SCRIPT`` looks them up."""
    return {cve: score.epss for cve, score in ((cve, scores.get(cve)) for cve in cves) if score}


async def with_scores(
    client: Any,
    scope: FindingsScope,
    filters: FindingFilters,
    scores: Optional[EpssScores],
    rank: bool = True,
    **options: Any,
) -> Tuple[List[dict], Dict[str, float]]:
    """The search's clauses, ``epss_min`` included, and the scores of the CVEs they match. Without
    ``epss_min`` the scores are read only to ``rank`` by them."""
    clauses = finding_clauses(scope, filters)
    if scores is None or not (rank or filters.epss_min is not None):
        return clauses, {}
    cves = [filters.cve_id] if filters.cve_id else await distinct_cves(partial(_search, client, **options), clauses)
    epss = known_scores(cves, scores)
    if filters.epss_min is not None:
        epss = {cve: score for cve, score in epss.items() if score >= filters.epss_min}
        clauses.append(any_of("vulnerability.id", list(epss)))
    return clauses, epss


async def _prepare(
    answer: VulnerabilityCounts,
    user: User,
    session: AsyncSession,
    filters: FindingFilters,
) -> Optional[Tuple[FindingsScope, Optional[EpssScores]]]:
    """The scope and the scores to search with; None when there is nothing to search, and ``answer`` says why."""
    scores = await epss_scores.current()
    answer.epss_enabled, answer.epss_date = epss_scores.epss_enabled(), scores.day if scores else None
    answer.message = NO_FINDINGS
    accessible = await customer_access_handler.get_user_accessible_customers(user, session)
    denied = [code for code in filters.customer_codes or [] if "*" not in accessible and code not in accessible]
    if denied:  # told, rather than handed a quietly reduced result
        answer.message = f"Access denied to customer {', '.join(denied)}"
        return None
    scope = await resolve_scope(user, filters, session)
    answer.agents_without_criticality = scope.unassessed
    if scope.pinned and not scope.agents:
        answer.message = NO_AGENTS
        return None
    if filters.epss_min is not None and scores is None:
        answer.success, answer.message = False, NO_SCORES
        return None
    return scope, scores


def _set_counts(answer: VulnerabilityCounts, total: int, by_severity: Dict[str, int]) -> None:
    answer.total_count = total
    answer.critical_count = by_severity.get("Critical", 0)
    answer.high_count = by_severity.get("High", 0)
    answer.medium_count = by_severity.get("Medium", 0)
    answer.low_count = by_severity.get("Low", 0)


# ── the list ──────────────────────────────────────────────────────────────────

_ORDER = {
    VulnerabilitySort.EPSS: "sorted by EPSS score, highest to lowest",
    VulnerabilitySort.CRITICALITY: "sorted by asset criticality, highest to lowest",
    VulnerabilitySort.CVSS: "sorted by CVSS score, highest to lowest",
    VulnerabilitySort.DETECTED_AT: "sorted by detection date and severity",
}


async def search_findings(
    user: User,
    session: AsyncSession,
    filters: FindingFilters,
    sort_by: VulnerabilitySort,
    by_cve: bool = False,
    page: int = 1,
    page_size: int = 50,
    include_epss: bool = True,
) -> VulnerabilitySearchResponse:
    """One page of the findings the caller may see, or of their CVEs (``by_cve``)."""
    answer = VulnerabilitySearchResponse(page=page, page_size=page_size, filters_applied=filters.applied())
    prepared = await _prepare(answer, user, session, filters)
    if prepared is None:
        return answer
    scope, scores = prepared
    shown_scores = scores if include_epss else None
    start = (page - 1) * page_size
    size = max(0, min(page_size, RESULT_WINDOW - start))
    try:
        async with indexer() as client:
            clauses, epss = await with_scores(client, scope, filters, scores, rank=sort_by is not VulnerabilitySort.DETECTED_AT)
            order = ranking(sort_by, epss, scope.levels())
            found = await _search(client, page_body(clauses, order, start if size else 0, size, by_cve))
            sources = [hit.get("_source") or {} for hit in found["hits"]["hits"]]
            if by_cve:
                cves = [cve for cve in (_text(source, "vulnerability.id") for source in sources) if cve]
                rows = await _cve_rows(client, clauses, cves, scope, shown_scores)
            else:
                rows = [finding(source, scope.owner(source), shown_scores) for source in sources]
    except Exception as e:
        answer.success, answer.message = False, _failure("search", e)
        return answer

    counts = found.get("aggregations") or {}
    total = _count(counts, "cves") if by_cve else found["hits"]["total"]["value"]
    _set_counts(answer, total, {b["key"]: _count(b, "cves") if by_cve else b["doc_count"] for b in _buckets(counts, "severities")})
    if not total:
        return answer
    answer.vulnerabilities = rows
    answer.total_pages = (total + page_size - 1) // page_size
    answer.has_next, answer.has_previous = page < answer.total_pages, page > 1
    if not size:
        answer.success = False
        answer.message = (
            f"Deep pagination not supported beyond {RESULT_WINDOW:,} results (requested page {page}, position {start}). "
            "Please use more specific filters to narrow down results or use the CSV export feature "
            f"for accessing all vulnerabilities. Maximum supported page: {RESULT_WINDOW // page_size} (with page_size={page_size})."
        )
        return answer

    without_scores = sort_by is VulnerabilitySort.EPSS and scores is None
    answer.message = f"Found {len(rows)} {'CVEs' if by_cve else 'vulnerabilities'} on page {page} of {answer.total_pages}"
    if answer.filters_applied:
        answer.message += f" with filters: {answer.filters_applied}"
    answer.message += " (no EPSS scores yet: sorted by asset criticality, then CVSS score)" if without_scores else f" ({_ORDER[sort_by]})"
    if start + page_size > RESULT_WINDOW * 0.9:
        answer.message += (
            f". Note: Approaching pagination limit ({RESULT_WINDOW:,} results). "
            "Consider using filters or CSV export for complete data access."
        )
    return answer


async def _cve_rows(
    client: Any,
    clauses: List[dict],
    cves: List[str],
    scope: FindingsScope,
    scores: Optional[EpssScores],
) -> List[VulnerabilitySearchItem]:
    """A row per CVE, in order. One whose last finding went between the two searches is left out."""
    buckets: Dict[str, dict] = {}
    for at in range(0, len(cves), HOSTS_BATCH):
        found = await _search(client, hosts_body(clauses, cves[at : at + HOSTS_BATCH], scope.levels()))
        buckets.update({bucket["key"]: bucket for bucket in _buckets(found.get("aggregations"), "cves")})
    rows = []
    for bucket in (buckets[cve] for cve in cves if cve in buckets):
        source = bucket["top"]["hits"]["hits"][0]["_source"]
        row = finding(source, scope.owner(source), scores)
        row.hosts = _count(bucket, "hosts")
        row.hosts_by_criticality = hosts_by_level(bucket)
        row.detected_at = _date(_get(bucket, "newest.value_as_string")) or row.detected_at
        rows.append(row)
    return rows


def hosts_by_level(bucket: dict) -> Dict[str, int]:
    """A CVE's hosts at each level, most critical first; the ones without a level are ``not_set``."""
    by_rank = {int(float(level["key"])): _count(level, "hosts") for level in _buckets(bucket, "levels")}  # the key is "4.0"
    if "levels" not in bucket:  # no agent in scope has one
        by_rank[0] = _count(bucket, "hosts")
    ranks = [*range(len(CRITICALITY_LEVELS), 0, -1), 0]
    return {(CRITICALITY_LEVELS[rank - 1] if rank else NOT_SET): by_rank.get(rank, 0) for rank in ranks}


# ── the cards ─────────────────────────────────────────────────────────────────


async def summarize_findings(user: User, session: AsyncSession, filters: FindingFilters) -> VulnerabilitySummaryResponse:
    """The numbers over everything the filters match, and the packages with the highest EPSS scores."""
    answer = VulnerabilitySummaryResponse()
    prepared = await _prepare(answer, user, session, filters)
    if prepared is None:
        return answer
    scope, scores = prepared
    try:
        async with indexer() as client:
            clauses, epss = await with_scores(client, scope, filters, scores)
            found = await _search(client, _body(clauses, summary_aggs(epss), track_total_hits=True))
            counts = found.get("aggregations") or {}
            agents = await _agents(client, clauses, counts)
            top_packages = await _top_packages(client, clauses, counts)
    except Exception as e:
        answer.success, answer.message = False, _failure("summary", e)
        return answer

    _set_counts(answer, found["hits"]["total"]["value"], {b["key"]: b["doc_count"] for b in _buckets(counts, "severities")})
    owners = [scope.agents[agent] for agent in agents if agent in scope.agents]
    answer.cves, answer.packages = _count(counts, "cves"), _count(counts, "packages")
    answer.agents, answer.customers = len(agents), len({owner.customer_code for owner in owners if owner.customer_code})
    answer.top_packages = top_packages
    if answer.total_count:
        answer.message = f"Found {answer.total_count} vulnerabilities"
    return answer


async def _agents(client: Any, clauses: List[dict], counts: dict) -> Set[Tuple[str, str]]:
    """Every agent with a finding: the batch the summary brought, then the rest of a larger fleet."""
    agents, batch = set(), counts.get("agents") or {}
    while batch.get("buckets"):
        agents.update((bucket["key"]["id"], bucket["key"]["name"]) for bucket in batch["buckets"])
        if len(batch["buckets"]) < AGENTS_BATCH:
            break
        found = await _search(client, _body(clauses, {"agents": agents_agg(batch["after_key"])}))
        batch = _get(found, "aggregations.agents") or {}
    return agents


async def _top_packages(client: Any, clauses: List[dict], counts: dict) -> List[VulnerabilityTopPackage]:
    """The packages the summary ranked, counted over all their findings. One without a score isn't listed."""
    epss = {bucket["key"]: bucket["epss"]["value"] for bucket in _buckets(counts, "top_packages") if bucket["epss"]["value"] >= 0}
    if not epss:
        return []
    details = {
        "agents": _distinct(HOSTS_PRECISION, script=painless(AGENT_SCRIPT)),
        "cvss": {"max": {"field": "vulnerability.score.base"}},
        "severities": _SEVERITIES,
    }
    by_name = {"packages": {"terms": {"field": "package.name", "size": len(epss)}, "aggs": details}}
    found = await _search(client, _body([*clauses, {"terms": {"package.name": list(epss)}}], by_name))
    buckets = {bucket["key"]: bucket for bucket in _buckets(found.get("aggregations"), "packages")}
    packages = []
    for name in (name for name in epss if name in buckets):
        severities = {bucket["key"]: bucket["doc_count"] for bucket in _buckets(buckets[name], "severities")}
        packages.append(
            VulnerabilityTopPackage(
                package_name=name,
                epss_score=f"{epss[name]:.9f}",
                base_score=_score(_get(buckets[name], "cvss.value")),
                findings=buckets[name]["doc_count"],
                agents=_count(buckets[name], "agents"),
                critical_count=severities.get("Critical", 0),
                high_count=severities.get("High", 0),
            ),
        )
    return packages


# ── the export ────────────────────────────────────────────────────────────────


async def export_findings(
    scope: FindingsScope,
    filters: FindingFilters,
    sort_by: VulnerabilitySort,
    scores: Optional[EpssScores],
) -> AsyncIterator[List[dict]]:
    """Every finding of the scope under the filters, in the list's order, a batch of documents at a time.
    Raises ``IncompleteExport``."""
    strict = {"request_timeout": EXPORT_TIMEOUT_SECONDS, "allow_partial_search_results": False}
    try:
        async with indexer() as client:
            rank = sort_by is not VulnerabilitySort.DETECTED_AT
            clauses, epss = await with_scores(client, scope, filters, scores, rank=rank, **strict)
            order = ranking(sort_by, epss, scope.levels())
            body = _body(clauses, size=EXPORT_BATCH, sort=order, track_total_hits=True, _source=FINDING_FIELDS)
            async for batch in read_all(client, await _search(client, body, scroll=EXPORT_SCROLL, **strict)):
                yield batch
    except IncompleteExport:
        raise
    except Exception as e:
        raise IncompleteExport(_failure("export", e)) from None


async def read_all(client: Any, page: dict, what: str = "vulnerabilities") -> AsyncIterator[List[dict]]:
    """The documents of a scroll, from its first page. Raises ``IncompleteExport`` rather than end short:
    a lost scroll or a shard that didn't answer would otherwise look like the end of them."""
    expected, read, scroll_id = page["hits"]["total"]["value"], 0, page.get("_scroll_id")
    try:
        while True:
            hits = page["hits"]["hits"]
            read += len(hits)
            if hits:
                yield [hit.get("_source") or {} for hit in hits]
            if read >= expected:
                return
            if not hits:
                raise IncompleteExport(f"The Wazuh indexer gave only {read:,} of {expected:,} {what}")
            try:
                page = await client.scroll(scroll_id=scroll_id, scroll=EXPORT_SCROLL, request_timeout=EXPORT_TIMEOUT_SECONDS)
            except Exception as e:
                logger.error(f"Reading {what}: the indexer lost the scroll: {type(e).__name__}: {e}")
                raise IncompleteExport(f"The Wazuh indexer stopped after {read:,} of {expected:,} {what}") from None
            scroll_id = page.get("_scroll_id") or scroll_id
    finally:
        if scroll_id:
            try:
                await client.clear_scroll(scroll_id=scroll_id)
            except Exception as e:  # the context expires on its own
                logger.warning(f"Reading {what}: could not clear the scroll: {type(e).__name__}")
