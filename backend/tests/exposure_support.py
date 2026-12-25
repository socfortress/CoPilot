"""A stand-in for the Wazuh indexer and manager, for the tests of the Exposure page (#1289), of the
vulnerability search and reports (#1424), and of what reads Wazuh's inventory: the automatic tags (#1434) and
the matching of scanned ports to agents (#1468), both with ``inventory_support``. Not collected by pytest.

``FakeIndexer`` evaluates exactly the query DSL ``exposure_vulnerabilities``, ``findings`` and
``inventory`` build — bool filters of term / terms / prefix / wildcard / regexp / exists and the agent
pair script; sorts by field and by the scripts of ``findings``; collapse; and terms, cardinality, max,
min, filter, composite, top_hits and bucket_sort aggregations — over documents shaped like Wazuh's. It gives
back the fields that were asked for, and records every body, so a test can check both what the page shows and what
Wazuh was told (never another customer's agents). ``FakeIndexerClient`` is the same behind the Elasticsearch client's
methods. ``FakeManager`` answers ``GET /sca/{agent}``. Four e2e scripts compare it with a real
OpenSearch.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import re
import zlib
from datetime import datetime
from datetime import timezone
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional

from fastapi import HTTPException

from app.agents.wazuh.schema.agents import WazuhAgentScaResponse
from app.agents.wazuh.schema.agents import WazuhAgentScaResults


def vuln(
    agent_id: str,
    agent_name: str,
    cve: str,
    severity: str = "High",
    score: Optional[float] = 7.5,
    package: str = "openssl",
    version: str = "1.0",
    detected: str = "2026-09-01T10:00:00Z",
    published: str = "2026-08-01T00:00:00Z",
    description: str = "A flaw",
    reference: str = "https://example.org/a, https://example.org/b",
) -> dict:
    """One vulnerability-state document, as Wazuh stores it."""
    return {
        "agent": {"id": agent_id, "name": agent_name},
        "package": {"name": package, "version": version},
        "vulnerability": {
            "id": cve,
            "severity": severity,
            "score": {"base": score},
            "detected_at": detected,
            "published_at": published,
            "description": description,
            "reference": reference,
        },
    }


#: Mapped as ``ip``, so a network matches its addresses.
IP_FIELDS = ("network.ip", "source.ip", "agent.host.ip")
IGNORE_ABOVE = 1024


def _get(doc: dict, dotted: str) -> Any:
    value: Any = doc
    for part in dotted.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _indexed(doc: dict, field: str) -> Any:
    """What a query finds in a field. Wazuh maps its keywords with ``ignore_above`` 1024: a longer text is given back,
    and to a query it isn't there."""
    value = _get(doc, field)
    return None if isinstance(value, str) and len(value) > IGNORE_ABOVE else value


def _shown(doc: dict, fields: Any) -> dict:
    """What a search gives back of a document: the fields asked for, and all that is in one with others in it."""
    if not isinstance(fields, list):
        return doc
    shown: dict = {}
    for field in fields:
        *parents, last = field.split(".")
        if _get(doc, field) is not None:
            into = shown
            for part in parents:
                into = into.setdefault(part, {})
            into[last] = _get(doc, field)
    return shown


def _matches(doc: dict, clause: dict) -> bool:
    ((kind, spec),) = clause.items()
    if kind == "match_all":
        return True
    if kind == "bool":
        should = spec.get("should", [])
        return (
            all(_matches(doc, inner) for inner in spec.get("filter", []))
            and not any(_matches(doc, inner) for inner in spec.get("must_not", []))
            and (not should or any(_matches(doc, inner) for inner in should))
        )
    if kind == "script":
        script = spec["script"]
        assert "params.pairs.containsKey" in script["source"], "FakeIndexer knows only the agent pair script"
        key = f"{_get(doc, 'agent.id') or ''}|{_get(doc, 'agent.name') or ''}"
        return key in script["params"]["pairs"]
    if kind == "exists":
        return _indexed(doc, spec["field"]) is not None
    ((field, value),) = spec.items()
    actual = _indexed(doc, field)
    if kind == "terms" and field in IP_FIELDS:
        return actual is not None and any(ipaddress.ip_address(actual) in ipaddress.ip_network(wanted) for wanted in value)
    if kind == "terms":
        return actual in value
    if kind == "regexp":
        assert value["case_insensitive"] and value["flags"] == "NONE", "FakeIndexer knows only these options"
        assert "-]" not in value["value"], "the indexer takes this for a range that ends in ']', and refuses the search"
        for letters in re.findall(r"\[[^\]]*[a-z]-[a-z][^\]]*\]", value["value"], re.IGNORECASE):
            assert "a-z" in letters and "A-Z" in letters, "a range of letters minds their case, whatever the search says"
        return isinstance(actual, str) and re.fullmatch(value["value"], actual, re.IGNORECASE | re.ASCII | re.DOTALL) is not None
    if kind == "term":
        return actual == value
    if kind == "prefix":
        return isinstance(actual, str) and actual.startswith(value)
    if kind == "wildcard":
        pattern = value["value"]
        if value.get("case_insensitive"):
            return isinstance(actual, str) and fnmatch.fnmatchcase(actual.lower(), pattern.lower())
        return isinstance(actual, str) and fnmatch.fnmatchcase(actual, pattern)
    raise AssertionError(f"FakeIndexer does not know the {kind} query")


def _script_value(script: dict, doc: dict) -> Any:
    """What one of the scripts of ``findings`` returns for a document."""
    from app.agents.vulnerabilities.services import findings

    agent = f"{_get(doc, 'agent.id') or ''}|{_get(doc, 'agent.name') or ''}"
    params = script["params"]
    if script["source"] == findings.AGENT_SCRIPT:
        return agent
    if script["source"] == findings.CRITICALITY_SCRIPT:
        return params["levels"].get(agent, 0)
    assert script["source"] == findings.EPSS_SCRIPT, "FakeIndexer knows only the scripts of findings"
    return params["epss"].get(_get(doc, "vulnerability.id"), -1)


def _value_of(spec: dict, doc: dict) -> Any:
    return _script_value(spec["script"], doc) if "script" in spec else _get(doc, spec["field"])


def _millis(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)


def _metric(kind: str, spec: dict, docs: List[dict]) -> dict:
    values = [_value_of(spec, doc) for doc in docs]
    values = [value for value in values if value is not None]
    if kind == "cardinality":
        return {"value": len(set(values))}
    if not values:
        return {"value": None}
    if isinstance(values[0], str):
        chosen = (min if kind == "min" else max)(values, key=_millis)
        millis = _millis(chosen)
        return {
            "value": millis,
            "value_as_string": datetime.fromtimestamp(millis / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        }
    return {"value": float((min if kind == "min" else max)(values))}


def _sort_value(bucket: dict, name: str, gap_zero: bool):
    if name == "_key":
        return bucket["key"]
    if name == "_count":
        return bucket["doc_count"]
    value = bucket[name]["value"]
    return 0 if value is None and gap_zero else value


def _aggregate(aggs: dict, docs: List[dict]) -> dict:
    out = {}
    for name, spec in aggs.items():
        spec = dict(spec)
        sub = spec.pop("aggs", {})
        ((kind, body),) = spec.items()
        if kind in ("cardinality", "max", "min"):
            out[name] = _metric(kind, body, docs)
        elif kind == "filter":
            inner = [doc for doc in docs if _matches(doc, body)]
            out[name] = {"doc_count": len(inner), **_aggregate(sub, inner)}
        elif kind == "top_hits":
            hits = [{"_source": _shown(doc, body.get("_source"))} for doc in _sorted_hits(docs, body["sort"])[: body["size"]]]
            out[name] = {"hits": {"total": {"value": len(docs)}, "hits": hits}}
        elif kind == "composite":
            fields = {source: rule["terms"]["field"] for item in body["sources"] for source, rule in item.items()}
            keys = {tuple(_get(doc, field) for field in fields.values()) for doc in docs}
            keys = sorted(key for key in keys if None not in key and key > tuple(body.get("after", {}).values()))[: body["size"]]
            out[name] = {"buckets": [{"key": dict(zip(fields, key))} for key in keys]}
            if keys:
                out[name]["after_key"] = dict(zip(fields, keys[-1]))
        elif kind == "terms":
            groups: Dict[Any, List[dict]] = {}
            part = body.get("include")
            for doc in docs:
                key = _value_of(body, doc)
                if part and zlib.crc32(str(key).encode()) % part["num_partitions"] != part["partition"]:
                    continue
                if key is not None:
                    groups.setdefault(str(float(key)) if "script" in body else key, []).append(doc)
            pipelines = {key: value for key, value in sub.items() if "bucket_sort" in value}
            metrics = {key: value for key, value in sub.items() if key not in pipelines}
            buckets = [{"key": key, "doc_count": len(group), **_aggregate(metrics, group)} for key, group in groups.items()]
            order = body.get("order")
            buckets.sort(key=lambda b: (-b["doc_count"], b["key"]))
            for item in reversed(order if isinstance(order, list) else [order] if order else []):
                ((metric, direction),) = item.items()
                if isinstance(order, dict):
                    buckets.sort(key=lambda b: b["key"], reverse=direction == "desc")
                buckets.sort(key=lambda b: _sort_value(b, metric, True), reverse=direction == "desc")
            others = sum(bucket["doc_count"] for bucket in buckets[body.get("size", 10) :])
            buckets = buckets[: body.get("size", 10)]
            for pipeline in pipelines.values():
                rule = pipeline["bucket_sort"]
                gap_zero = rule.get("gap_policy") == "insert_zeros"
                for item in reversed(rule.get("sort", [])):
                    ((metric, how),) = item.items()
                    buckets.sort(key=lambda b: _sort_value(b, metric, gap_zero), reverse=how["order"] == "desc")
                start = rule.get("from", 0)
                buckets = buckets[start : start + rule.get("size", len(buckets))]
            out[name] = {"buckets": buckets, "sum_other_doc_count": others}
        else:
            raise AssertionError(f"FakeIndexer does not know the {kind} aggregation")
    return out


def _sorted_hits(docs: List[dict], sort: Iterable) -> List[dict]:
    result = list(docs)
    for item in reversed(list(sort or [])):
        if item == "_doc":
            continue
        ((field, how),) = item.items()
        if field == "_script":
            result.sort(key=lambda doc: _script_value(how["script"], doc), reverse=how["order"] == "desc")
            continue
        present = [doc for doc in result if _get(doc, field) is not None]
        missing = [doc for doc in result if _get(doc, field) is None]
        present.sort(key=lambda doc: _get(doc, field), reverse=how.get("order") == "desc")
        result = present + missing
    return result


def _collapsed(docs: List[dict], field: str) -> List[dict]:
    """The first document of each value, in order."""
    firsts: Dict[Any, dict] = {}
    for doc in docs:
        firsts.setdefault(_get(doc, field), doc)
    return list(firsts.values())


class FakeIndexer:
    """The vulnerability states of a deployment, answering the queries of the pages that read them."""

    def __init__(self, docs: List[dict], fail: bool = False):
        self.docs = [{"_id": f"{at:05d}", **doc} for at, doc in enumerate(docs)]
        self.fail = fail
        self.bodies: List[dict] = []

    def _select(self, body: dict) -> List[dict]:
        return [doc for doc in self.docs if _matches(doc, body.get("query", {"match_all": {}}))]

    async def search(self, body: dict) -> dict:
        self.bodies.append(body)
        if self.fail:
            raise ConnectionError("indexer at 10.0.0.9:9200 refused the connection")
        docs = self._select(body)
        ordered = _sorted_hits(docs, body.get("sort"))
        if "collapse" in body:
            ordered = _collapsed(ordered, body["collapse"]["field"])
        start = body.get("from", 0)
        assert start + body.get("size", 10) <= 10_000, "OpenSearch refuses a page past index.max_result_window"
        hits = ordered[start : start + body.get("size", 10)]
        return {
            "hits": {"total": {"value": len(docs)}, "hits": [{"_source": _shown(doc, body.get("_source"))} for doc in hits]},
            "aggregations": _aggregate(body.get("aggs", {}), docs),
        }

    async def scroll(self, body: dict):
        self.bodies.append(body)
        if self.fail:
            raise ConnectionError("indexer at 10.0.0.9:9200 refused the connection")
        docs = self._select(body)
        size = body.get("size", 10)
        for start in range(0, len(docs), size):
            yield [{"_source": _shown(doc, body.get("_source"))} for doc in docs[start : start + size]]

    def asked_agents(self) -> set:
        """Every agent id any query was filtered to."""
        asked = set()
        for body in self.bodies:
            for clause in body.get("query", {}).get("bool", {}).get("filter", []):
                asked.update(clause.get("terms", {}).get("agent.id", []))
        return asked


class FakeIndexerClient:
    """A ``FakeIndexer`` behind the Elasticsearch client's methods. ``scrolls`` batches after the first
    are given before the indexer loses the scroll."""

    def __init__(self, indexer: FakeIndexer, scrolls: int = 10**6):
        self.indexer = indexer
        self.scrolls = scrolls
        self.open: Dict[str, List[List[dict]]] = {}
        self.options: List[dict] = []
        self.closed = False

    async def search(self, index: str, body: dict, scroll: Optional[str] = None, **options: Any) -> dict:
        self.options.append({"index": index, **options})
        if not scroll:
            return await self.indexer.search(body)
        answer = await self.indexer.search({**body, "size": 10_000})
        hits, size = answer["hits"]["hits"], body["size"]
        batches = [hits[at : at + size] for at in range(0, len(hits), size)] or [[]]
        answer["hits"]["hits"], self.open["scroll-1"] = batches[0], batches[1:]
        return {"_scroll_id": "scroll-1", **answer}

    async def scroll(self, scroll_id: str, scroll: str, **options: Any) -> dict:
        if not self.scrolls:
            raise LookupError(f"No search context found for id [{scroll_id}]")
        self.scrolls -= 1
        batches = self.open[scroll_id]
        return {"_scroll_id": scroll_id, "hits": {"hits": batches.pop(0) if batches else []}}

    async def clear_scroll(self, scroll_id: str) -> None:
        self.open.pop(scroll_id)

    async def close(self) -> None:
        self.closed = True


def sca(
    policy_id: str,
    score: int,
    name: Optional[str] = None,
    passed: int = 10,
    failed: int = 5,
    invalid: int = 0,
) -> WazuhAgentScaResults:
    return WazuhAgentScaResults(
        policy_id=policy_id,
        name=name or f"Policy {policy_id}",
        description=f"About {policy_id}",
        score=score,
        total_checks=passed + failed + invalid,
        invalid=invalid,
        end_scan="2026-10-01T08:00:00Z",
        **{"pass": passed, "fail": failed},
    )


class FakeManager:
    """``GET /sca/{agent}`` of a Wazuh manager: policies per agent id, or a failure."""

    def __init__(self, policies: Dict[str, List[WazuhAgentScaResults]], failing: Iterable[str] = ()):
        self.policies = policies
        self.failing = set(failing)
        self.asked: List[str] = []

    async def collect_agent_sca(self, agent_id: str, policy_id: str = None) -> WazuhAgentScaResponse:
        self.asked.append(agent_id)
        if agent_id in self.failing:
            raise HTTPException(status_code=500, detail="Wazuh API at 10.0.0.8:55000: connection reset")
        return WazuhAgentScaResponse(sca=self.policies.get(agent_id, []), success=True, message="ok")


__all__ = ["FakeIndexer", "FakeIndexerClient", "FakeManager", "sca", "vuln"]
