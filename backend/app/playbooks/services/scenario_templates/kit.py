"""PB-1: small, pure builders for the scenario starter templates, and their layout.

Every builder returns a fresh dict, so no two templates share a mutable value. ``template`` assembles one starter
template in the shape ``services.library.STARTER_TEMPLATES`` holds (slug, name, description, tags, graph, and the
Shuffle flags when a Shuffle block is present) and lays its blocks out with ``lay_out``. Imports nothing from the
library or the executor (``lay_out`` keeps its own copy of the engine's dependency rule; a test checks they agree).
"""
from __future__ import annotations

import json
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

from app.playbooks.domain.scenarios import SCENARIO_PREFIX
from app.playbooks.domain.scenarios import SCENARIOS
from app.playbooks.domain.scenarios import TYPED_ONLY_ENTITIES
from app.playbooks.domain.scenarios import VENDOR_PREFIX
from app.playbooks.domain.scenarios import VENDORS

Node = Dict[str, Any]
Edge = Dict[str, Any]

#: The six Shuffle blocks that run an action or a workflow (a template holding one needs Shuffle).
SHUFFLE_RUN_TYPES = frozenset(
    {
        "shuffle_action_read",
        "shuffle_action_write",
        "shuffle_action_change",
        "shuffle_workflow_read",
        "shuffle_workflow_write",
        "shuffle_workflow_change",
    },
)

#: Layout: the first column and row, and the step between columns (ranks) and rows (lanes). Wider than a block card
#: (264-360 px) and taller than one (about 140 px), so no two blocks overlap.
X0, Y0, X_STEP, Y_STEP = 80, 60, 400, 170

#: What a summary writes for a lookup that found nothing or failed (the Format block's "Empty value text").
NA = "not available"
#: The sentence a template that reads a user says: an alert launch fills one only when the alert's stored event data
#: carries it (``TYPED_ONLY_ENTITIES``: "not always filled").
TYPE_USER = (
    "The user is taken from the alert's event data when it carries one; otherwise type the account in the run inputs before launching."
)
#: PB-9: Wazuh's file integrity (syscheck) events, for the Windows and Linux FIM templates. ``rule_groups`` is a keyword
#: holding the rule's group list ("ossec, syscheck, syscheck_entry_modified, syscheck_file"), so the wildcard matches it.
#: No double quote and no brace (the pack's rule for an event search query).
WAZUH_FIM_EVENTS = "rule_groups:*syscheck*"


# --- bindings --------------------------------------------------------------------------------------------------------


def ent(kind: str) -> Dict[str, str]:
    """A binding to the alert's entity of this type (``host``, ``ip``, ``user``, ``hash``, ``domain``, ``url``, ``cve``)."""
    return {"entity": kind}


def ref(node_id: str, path: Optional[str] = None) -> Dict[str, str]:
    """A binding to another block's output (the whole output, or one declared datapath)."""
    out = {"node": node_id}
    if path:
        out["path"] = path
    return out


# --- blocks ----------------------------------------------------------------------------------------------------------


def node(node_id: str, node_type: str, inputs: Optional[Dict[str, Any]] = None) -> Node:
    return {"id": node_id, "type": node_type, "inputs": dict(inputs or {})}


def edge(source: str, target: str, branch: Optional[str] = None) -> Edge:
    out = {"source": source, "target": target}
    if branch:
        out["branch"] = branch
    return out


def check(node_id: str, value: Any, operator: str, compare: str = "") -> Node:
    """A Decision block."""
    return node(node_id, "decision", {"value": value, "operator": operator, "compare": compare})


def present(node_id: str, entity: str) -> Node:
    """A Decision that lets its branch run only when the alert carries this entity."""
    return check(node_id, ent(entity), "is_present")


def gate(prefix: str, question: str, act: str, skip: str) -> Tuple[List[Node], List[Edge]]:
    """Ask the analyst (``<prefix>_ask``, the acting answer first), then a Decision (``<prefix>_go``) true only for
    ``act``. The caller wires ``<prefix>_go`` to the change block with branch ``true``."""
    ask = node(f"{prefix}_ask", "prompt", {"question": question, "options": f"{act}, {skip}"})
    go = check(f"{prefix}_go", ref(f"{prefix}_ask", "answer"), "equals", act)
    return [ask, go], [edge(ask["id"], go["id"])]


def vt(node_id: str, value: Any) -> Node:
    return node(node_id, "virustotal_ioc", {"ioc": value})


def octi(node_id: str, value: Any) -> Node:
    return node(node_id, "opencti_ioc", {"ioc": value})


def intel(node_id: str, value: Any) -> Node:
    return node(node_id, "socfortress_intel", {"ioc": value})


def epss(node_id: str) -> Node:
    return node(node_id, "epss_cve", {"cve": ent("cve")})


def host_block(node_id: str, node_type: str, **extra: Any) -> Node:
    """A host read (``agent_info``, ``agent_sca``, ``host_cases``, ``agent_packages``, ``agent_vulnerabilities``)."""
    return node(node_id, node_type, {"hostname": ent("host"), **extra})


def collect(node_id: str, artifact: str, **params: str) -> Node:
    """A read-only Velociraptor collection on the alert's host; ``params`` as the artifact's own parameters."""
    parameters = json.dumps({"env": [{"key": k, "value": v} for k, v in params.items()]}) if params else ""
    return node(node_id, "velociraptor_collect", {"hostname": ent("host"), "artifact_name": artifact, "parameters": parameters})


def quarantine(node_id: str) -> Node:
    """Quarantine the alert's host (a change: it waits for approval and runs as the approver)."""
    return node(node_id, "velociraptor_quarantine", {"hostname": ent("host"), "action": "quarantine"})


def any_tool(node_id: str, block_type: str, category: str, label: str, value: Any) -> Node:
    """A Shuffle block naming the customer's tool by its category and the action by its label (SH7b)."""
    return node(
        node_id,
        block_type,
        {"app_id": f"category:{category}", "action": f"label:{label}", "credential_id": "", "arguments": "{}", "arg._value": value},
    )


def search(node_id: str, source: str, query: str, timerange: str, phrase: Any = None) -> Node:
    """An event search over this customer's event source ``source``. ``phrase`` (an entity, usually) is searched as one
    escaped phrase ANDed with ``query`` (the block's "Exact value"): an alert's value is never pasted into the query."""
    # An empty query means "every event" (with the phrase: just that value), but the builder reads an empty required
    # input as missing, so it is written as "*", which means the same.
    inputs: Dict[str, Any] = {"source_name": source, "query": query.strip() or "*", "timerange": timerange}
    if phrase is not None:
        inputs["phrase"] = phrase
    return node(node_id, "event_search", inputs)


def fmt(node_id: str, template_text: str, *values: Any, blank: Optional[str] = NA) -> Node:
    """A text-mode Format block; ``values`` fill ``{{1}}``, ``{{2}}``, ... and an empty one reads ``blank``."""
    inputs: Dict[str, Any] = {"mode": "text", "template": template_text}
    for i, value in enumerate(values, start=1):
        inputs[f"value{i}"] = value
    if blank:
        inputs["blank"] = blank
    return node(node_id, "format", inputs)


def comment(node_id: str, body: Any) -> Node:
    return node(node_id, "alert_comment", {"body": body})


def tag(node_id: str, tag_text: str) -> Node:
    return node(node_id, "alert_tag", {"tag": tag_text})


def case(node_id: str) -> Node:
    return node(node_id, "case_from_alert")


def case_note(node_id: str, case_node: str, body: Any) -> Node:
    return node(node_id, "case_comment", {"case_id": ref(case_node, "case_id"), "body": body})


def extract(node_id: str, value: Any, kind: str) -> Node:
    return node(node_id, "extract", {"value": value, "kind": kind})


# --- layout ----------------------------------------------------------------------------------------------------------


def dependencies(graph: Dict[str, Any]) -> Dict[str, set]:
    """For each block, the blocks it runs after: its edges' sources, the blocks its bindings read and its for-each list
    (the engine's ``executor._dependency_map``)."""
    nodes = graph.get("nodes") or []
    ids = {n["id"] for n in nodes}
    deps: Dict[str, set] = {n["id"]: set() for n in nodes}
    for n in nodes:
        for binding in (n.get("inputs") or {}).values():
            if isinstance(binding, dict) and binding.get("node") in ids and binding.get("node") != n["id"]:
                deps[n["id"]].add(binding["node"])
        foreach = n.get("foreach")
        if isinstance(foreach, dict) and foreach.get("node") in ids and foreach.get("node") != n["id"]:
            deps[n["id"]].add(foreach["node"])
    for e in graph.get("edges") or []:
        if e["target"] in deps and e["source"] in ids and e["source"] != e["target"]:
            deps[e["target"]].add(e["source"])
    return deps


def lay_out(graph: Dict[str, Any]) -> Dict[str, Any]:
    """A copy of ``graph`` with every block placed: its column is the longest chain of blocks it runs after, its row its
    order among the blocks of that column, as authored. Left to right, top to bottom, no two blocks overlapping."""
    deps = dependencies(graph)
    rank: Dict[str, int] = {}

    def rank_of(node_id: str, trail: Tuple[str, ...] = ()) -> int:
        if node_id in rank:
            return rank[node_id]
        if node_id in trail:
            raise ValueError(f"template graph has a cycle through {node_id}")
        before = [rank_of(d, trail + (node_id,)) for d in deps.get(node_id, ())]
        rank[node_id] = 1 + max(before) if before else 0
        return rank[node_id]

    lanes: Dict[int, int] = {}
    nodes: List[Node] = []
    for n in graph.get("nodes") or []:
        r = rank_of(n["id"])
        lane = lanes.get(r, 0)
        lanes[r] = lane + 1
        placed = {"id": n["id"], "type": n["type"], "position": {"x": X0 + r * X_STEP, "y": Y0 + lane * Y_STEP}}
        placed["inputs"] = dict(n.get("inputs") or {})
        # A block's for-each list, display name and notes travel with it (#1473: the layout used to drop them).
        for key in ("foreach", "name", "notes"):
            if n.get(key):
                placed[key] = n[key] if not isinstance(n[key], dict) else dict(n[key])
        nodes.append(placed)
    return {"nodes": nodes, "edges": [dict(e) for e in graph.get("edges") or []]}


# --- the template ----------------------------------------------------------------------------------------------------


def template(
    slug: str,
    name: str,
    description: str,
    *,
    scenario: str,
    kinds: Sequence[str],
    nodes: Iterable[Node],
    edges: Iterable[Edge],
    vendors: Sequence[str] = (),
    needs: Sequence[str] = (),
) -> Dict[str, Any]:
    """One starter template: tags are ``kinds``, then ``scenario:<scenario>``, then ``vendor:<v>`` per vendor (and
    ``shuffle``/``any-tool`` when a Shuffle block names the customer's tool by its category). ``needs``: the entity types
    an alert launch never fills (``TYPED_ONLY_ENTITIES``) without which the template does nothing useful
    (``needs_entities``): it is then suggested only for an alert that carries them, or one from its own vendor
    (``domain.scenarios.template_fit_score``), and its description says to type them in the run inputs."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario}")
    unknown = [v for v in vendors if v not in VENDORS]
    if unknown:
        raise ValueError(f"unknown vendors {unknown}")
    if any(n not in TYPED_ONLY_ENTITIES for n in needs):
        raise ValueError(f"needs names an entity an alert can fill: {list(needs)}")
    node_list = list(nodes)
    has_shuffle = any(n["type"] in SHUFFLE_RUN_TYPES for n in node_list)
    tags = list(kinds)
    if has_shuffle:
        tags += [t for t in ("shuffle", "any-tool") if t not in tags]
    tags.append(f"{SCENARIO_PREFIX}{scenario}")
    tags += [f"{VENDOR_PREFIX}{v}" for v in vendors]
    out: Dict[str, Any] = {"slug": slug, "name": name, "description": description, "tags": tags}
    if needs:
        out["needs_entities"] = list(needs)
    if has_shuffle:
        out["requires_shuffle"] = True
        out["requires_shuffle_apps"] = []
    out["graph"] = lay_out({"nodes": node_list, "edges": list(edges)})
    return out
