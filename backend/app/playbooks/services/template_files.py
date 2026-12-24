"""Playbook template files: the JSON a template repo holds, and the export that writes one (#1473).

A template file is one JSON object, one file per template (``<slug>.json``), in any folder of a template repo
(``socfortress/CoPilot-Playbook-Templates`` or a customer's own, ``services.template_repos``)::

    {"schema_version": 1, "slug": "windows-suspicious-powershell", "name": "...", "description": "...",
     "tags": ["endpoint", "scenario:windows"], "graph": {"nodes": [...], "edges": [...]}}

``graph`` is exactly what a saved playbook stores (``models.saved.ResponsePlaybook.graph``). A file is data only: it can
name only the blocks the registry offers, and it passes the checks a save does (``library._validated_graph``) before
anyone is offered it, so a repo can never add a block type, code, or a graph a save would refuse.

The export (``export_template``) is how a playbook built in the editor becomes such a file. A template is meant for
every customer, so the export keeps the playbook's logic and removes what belongs to this deployment or a customer:
the canvas ``meta`` (it names this deployment's saved playbook), the people, Shuffle ids and saved playbooks it names,
a host typed in place of the alert's, secret-looking values, and any customer code or agent host name of this deployment
written into a value. It never carries a customer code: a saved playbook keeps its customer in its own column, never in
its graph. What it changed is listed (block, input, a fixed reason), never the value.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

from app.playbooks.domain import shuffle as shuffle_domain
from app.playbooks.domain.detection_hints import MAX_TITLE_RULES
from app.playbooks.domain.detection_hints import compile_title_rule
from app.playbooks.domain.sanitize import normalize_tag
from app.playbooks.domain.sanitize import redact_secrets

SCHEMA_VERSION = 1
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,99}$")
EVENT_ID_RE = re.compile(r"^[0-9]{1,5}\Z")
NAME_MAX = 255
DESCRIPTION_MAX = 4000
TAGS_MAX = 20
#: The largest template file a repo may hold. The biggest built-in template is about 20 KB.
FILE_MAX_BYTES = 512 * 1024

#: Inputs that name something of this deployment (a person, a Shuffle id): an export clears them.
TENANT_INPUTS: Dict[Tuple[str, str], str] = {
    ("alert_assign", "assigned_to"): "names a person of this deployment",
    **{(t, "credential_id"): "names a Shuffle credential of this deployment" for t in shuffle_domain.SHUFFLE_ACTION_TYPES},
    **{(t, "environment"): "names a Shuffle environment of this deployment" for t in shuffle_domain.SHUFFLE_ACTION_TYPES},
}
#: Inputs that take a host: typed in (a literal) rather than bound to the alert's, it is one customer's machine.
HOST_INPUTS = frozenset({"hostname"})

REASON_SECRET = "a secret-looking value was redacted"
REASON_CUSTOMER = "a customer code of this deployment was replaced with [CUSTOMER]"
REASON_HOST = "a host name of this deployment was replaced with [HOST]"
REASON_TYPED_HOST = "a host typed in was cleared: bind it to the alert's host"
REASON_SAVED_PLAYBOOK = "names a saved playbook of this deployment: pick it again"
REASON_SHUFFLE_APP = "names a Shuffle app of this deployment"
REASON_SHUFFLE_WORKFLOW = "names a Shuffle workflow of this deployment"


@dataclass(frozen=True)
class ExportChange:
    """One value the export changed: the block, the input (or ``notes`` / ``description``) and a fixed reason."""

    node_id: Optional[str]
    input: str
    reason: str


def slugify(name: str) -> str:
    """A template file's slug from its name: lower case, words joined by ``-``, at most 100 characters."""
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:100].strip("-")
    return s or "playbook"


def _words(values: Iterable[str], minimum: int) -> List[str]:
    """Distinct non-empty values, longest first (so ``acme-eu`` is replaced before ``acme``)."""
    out = {v.strip() for v in values if isinstance(v, str) and len(v.strip()) >= minimum}
    return sorted(out, key=lambda v: (-len(v), v))


def _replace_words(text: str, words: List[str], mark: str) -> Tuple[str, bool]:
    """``text`` with every whole-word occurrence of ``words`` (case-insensitive) replaced by ``mark``."""
    changed = False
    for w in words:
        pattern = re.compile(rf"(?<![A-Za-z0-9_.-]){re.escape(w)}(?![A-Za-z0-9_-])", re.IGNORECASE)
        text, n = pattern.subn(mark, text)
        changed = changed or n > 0
    return text, changed


class _Scrubber:
    """Cleans one text value: secrets, then this deployment's customer codes and host names."""

    def __init__(self, customer_codes: Iterable[str], hostnames: Iterable[str]):
        self.codes = _words(customer_codes, 2)
        self.hosts = _words(hostnames, 4)

    def __call__(self, text: str) -> Tuple[str, List[str]]:
        reasons: List[str] = []
        out = redact_secrets(text)
        if out != text:
            reasons.append(REASON_SECRET)
        out, hit = _replace_words(out, self.hosts, "[HOST]")
        if hit:
            reasons.append(REASON_HOST)
        out, hit = _replace_words(out, self.codes, "[CUSTOMER]")
        if hit:
            reasons.append(REASON_CUSTOMER)
        return out, reasons


def _scrub_inputs(node: Dict[str, Any], scrub: _Scrubber, changes: List[ExportChange]) -> None:
    node_id = node.get("id") if isinstance(node.get("id"), str) else None
    node_type = node.get("type")
    inputs = node.get("inputs")
    if not isinstance(inputs, dict):
        return
    for name in list(inputs):
        value = inputs[name]
        tenant = TENANT_INPUTS.get((node_type, name))
        if tenant is not None and value not in ("", None):
            inputs[name] = ""
            changes.append(ExportChange(node_id, name, tenant))
            continue
        if node_type == "subplaybook" and name == "playbook" and isinstance(value, str) and value and not value.startswith("template:"):
            inputs[name] = ""
            changes.append(ExportChange(node_id, name, REASON_SAVED_PLAYBOOK))
            continue
        if node_type in shuffle_domain.SHUFFLE_ACTION_TYPES and name == "app_id" and isinstance(value, str) and value:
            # "category:<Category>" (any tool of that kind) and "name:<App>" travel; an app's own id doesn't.
            if not (value.startswith("category:") or value.startswith("name:")):
                inputs[name] = ""
                changes.append(ExportChange(node_id, name, REASON_SHUFFLE_APP))
            continue
        if isinstance(node_type, str) and node_type.startswith("shuffle_workflow") and name == "workflow_id" and value:
            inputs[name] = ""
            changes.append(ExportChange(node_id, name, REASON_SHUFFLE_WORKFLOW))
            continue
        if name in HOST_INPUTS and isinstance(value, str) and value.strip():
            inputs[name] = ""
            changes.append(ExportChange(node_id, name, REASON_TYPED_HOST))
            continue
        if isinstance(value, str):
            out, reasons = scrub(value)
            if reasons:
                inputs[name] = out
                changes.extend(ExportChange(node_id, name, r) for r in reasons)
        elif isinstance(value, dict) and isinstance(value.get("default"), str):
            # An optional binding's default (CF-8) is a typed value too.
            out, reasons = scrub(value["default"])
            if reasons:
                inputs[name] = {**value, "default": out}
                changes.extend(ExportChange(node_id, name, r) for r in reasons)


def clean_tags(tags: Any) -> List[str]:
    """Tags as the library shows them: each normalized like an alert tag (a secret-looking one dropped), once, at most
    ``TAGS_MAX``."""
    out: List[str] = []
    for t in tags if isinstance(tags, list) else []:
        tag, problem = normalize_tag(t)
        if not problem and tag not in out:
            out.append(tag)
    return out[:TAGS_MAX]


def export_template(
    name: str,
    description: str,
    tags: Any,
    graph: Dict[str, Any],
    customer_codes: Iterable[str] = (),
    hostnames: Iterable[str] = (),
    needs_entities: Iterable[str] = (),
) -> Tuple[Dict[str, Any], List[ExportChange]]:
    """A template file for this playbook, and what the export changed. ``needs_entities``: the values an alert can't
    fill that the analyst types in (``user``, ``cve``; a built-in template's own list), kept in the file when given. Raises ``GraphValidationError`` (the save's own
    issues) when the graph is one a save would refuse, so a file is never written that a repo would then skip."""
    from app.playbooks.services.library import _validated_graph

    canonical, _warnings = _validated_graph(graph)
    g = copy.deepcopy(canonical)
    g.pop("meta", None)  # the canvas meta names this deployment's saved playbook (playbook_id) and its name
    scrub = _Scrubber(customer_codes, hostnames)
    changes: List[ExportChange] = []
    for node in g.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        _scrub_inputs(node, scrub, changes)
        if isinstance(node.get("notes"), str) and node["notes"]:
            out, reasons = scrub(node["notes"])
            if reasons:
                node["notes"] = out
                changes.extend(ExportChange(node.get("id"), "notes", r) for r in reasons)
    clean_name, name_reasons = scrub((name or "").strip()[:NAME_MAX] or "Playbook")
    changes.extend(ExportChange(None, "name", r) for r in name_reasons)
    clean_description, reasons = scrub((description or "").strip()[:DESCRIPTION_MAX])
    changes.extend(ExportChange(None, "description", r) for r in reasons)
    template = {
        "schema_version": SCHEMA_VERSION,
        "slug": slugify(clean_name),
        "name": clean_name,
        "description": clean_description,
        "tags": clean_tags(tags),
    }
    needs = _typed_only(needs_entities)
    if needs:
        template["needs_entities"] = needs
    template["graph"] = g
    return template, changes


def _typed_only(values: Any) -> List[str]:
    """The entities of ``values`` an alert can't fill (``scenarios.TYPED_ONLY_ENTITIES``), once each, in order."""
    from app.playbooks.domain.scenarios import TYPED_ONLY_ENTITIES

    out: List[str] = []
    for v in values if isinstance(values, (list, tuple)) else []:
        if v in TYPED_ONLY_ENTITIES and v not in out:
            out.append(v)
    return out


def graph_requirements(graph: Dict[str, Any]) -> Dict[str, Any]:
    """What a template's graph needs set up, worked out from its blocks as a built-in template states it by hand:
    ``requires_shuffle`` (it runs a Shuffle block) and ``requires_shuffle_apps`` (the apps it names, ``name:<App>``)."""
    from app.playbooks.services.scenario_templates.kit import SHUFFLE_RUN_TYPES

    nodes = [n for n in graph.get("nodes") or [] if isinstance(n, dict)]
    out: Dict[str, Any] = {}
    if any(n.get("type") in SHUFFLE_RUN_TYPES for n in nodes):
        out["requires_shuffle"] = True
        apps: List[str] = []
        for n in nodes:
            if n.get("type") in shuffle_domain.SHUFFLE_ACTION_TYPES:
                app = shuffle_domain.name_ref((n.get("inputs") or {}).get("app_id"))
                if app and app not in apps:
                    apps.append(app)
        out["requires_shuffle_apps"] = apps
    return out


# --- reading a file from a repo ----------------------------------------------------------------------------------

PROBLEM_TOO_LARGE = f"larger than {FILE_MAX_BYTES // 1024} KB"
PROBLEM_NOT_JSON = "not valid JSON"
PROBLEM_NOT_OBJECT = "not a JSON object"
PROBLEM_SCHEMA = f"schema_version is not {SCHEMA_VERSION}"
PROBLEM_SLUG = "slug must be lower-case letters, digits and dashes (at most 100)"
PROBLEM_NAME = "name is missing or too long"
PROBLEM_DESCRIPTION = "description is not text or is too long"
PROBLEM_GRAPH = "graph is not one a save would accept"
PROBLEM_DETECTIONS = "detections is not a list of simple alert title rules and event IDs"
PROBLEM_SAVED_PLAYBOOK = "a sub-playbook block names a saved playbook (only template: references travel)"


def _detections(value: Any) -> Optional[Dict[str, Any]]:
    """A file's ``detections``: ``title_patterns`` (compiled) and ``event_ids``; ``None`` when it isn't valid. At least
    one title rule: event IDs only settle a tie between templates whose rules match."""
    if not isinstance(value, dict):
        return None
    titles, event_ids = value.get("alert_titles"), value.get("event_ids", [])
    if not isinstance(titles, list) or not 1 <= len(titles) <= MAX_TITLE_RULES or not isinstance(event_ids, list) or len(event_ids) > 20:
        return None
    patterns = tuple(compile_title_rule(t) for t in titles)
    if None in patterns or not all(isinstance(i, str) and EVENT_ID_RE.match(i) for i in event_ids):
        return None
    return {"title_patterns": patterns, "event_ids": frozenset(str(int(i)) for i in event_ids)}


def parse_template_file(raw: bytes) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """``(template, None)`` for a valid file, else ``(None, problem)``: a fixed text that never echoes the file.

    The template has the built-in templates' shape (``slug``, ``name``, ``description``, ``tags``, ``graph``), its
    description ending with what it needs set up, as theirs does (``needs_sentence``)."""
    from app.playbooks.domain.scenarios import needs_sentence
    from app.playbooks.domain.validate import GraphValidationError
    from app.playbooks.services.library import _validated_graph

    if len(raw) > FILE_MAX_BYTES:
        return None, PROBLEM_TOO_LARGE
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, PROBLEM_NOT_JSON
    if not isinstance(data, dict):
        return None, PROBLEM_NOT_OBJECT
    if data.get("schema_version") != SCHEMA_VERSION:
        return None, PROBLEM_SCHEMA
    slug = data.get("slug")
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        return None, PROBLEM_SLUG
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > NAME_MAX:
        return None, PROBLEM_NAME
    description = data.get("description", "")
    if not isinstance(description, str) or len(description) > DESCRIPTION_MAX:
        return None, PROBLEM_DESCRIPTION
    graph = data.get("graph")
    if not isinstance(graph, dict):
        return None, PROBLEM_GRAPH
    try:
        canonical, _warnings = _validated_graph(graph)
    except GraphValidationError:
        return None, PROBLEM_GRAPH
    for node in canonical.get("nodes") or []:
        ref = (node.get("inputs") or {}).get("playbook") if node.get("type") == "subplaybook" else None
        if isinstance(ref, str) and ref and not ref.startswith("template:"):
            return None, PROBLEM_SAVED_PLAYBOOK
    canonical.pop("meta", None)
    description = description.strip()
    needs = needs_sentence(canonical)
    if needs and not description.endswith(needs):
        description = f"{description} {needs}".strip()
    out: Dict[str, Any] = {
        "slug": slug,
        "name": name.strip(),
        "description": description,
        "tags": clean_tags(data.get("tags")),
        "graph": canonical,
        **graph_requirements(canonical),
    }
    needs = _typed_only(data.get("needs_entities"))
    if needs:
        out["needs_entities"] = needs
    if data.get("detections") is not None:
        out["detections"] = _detections(data["detections"])
        if out["detections"] is None:
            return None, PROBLEM_DETECTIONS
    return out, None


async def export_for_deployment(
    session,
    name: str,
    description: str,
    tags: Any,
    graph: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[ExportChange]]:
    """``export_template`` with this deployment's customer codes and agent host names to look for. They are read only to
    be replaced, never returned. Plain column reads (``customers.customer_code``, ``agents.hostname``): a database a
    migration behind still answers them."""
    from sqlalchemy import text

    codes: List[str] = []
    hosts: List[str] = []
    try:
        codes = [r[0] for r in (await session.execute(text("SELECT customer_code FROM customers"))).all() if r[0]]
        hosts = [r[0] for r in (await session.execute(text("SELECT hostname FROM agents"))).all() if r[0]]
    except Exception:
        # Without the lists the export still clears people, Shuffle ids, typed hosts and secrets; it never fails for this.
        await session.rollback()
    return export_template(name, description, tags, graph, customer_codes=codes, hostnames=hosts)
