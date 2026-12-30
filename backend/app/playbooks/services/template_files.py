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
a host typed in place of the alert's, secret-looking values, and any customer code or agent host name written into a
value, a note, a tag, a block's name or the playbook's own name. Only the names of the customers its caller can see are
looked for (``export_for_deployment``): what it replaces says which words are names, so an analyst would learn of the
others. What it changed is listed (block, input, a fixed reason), never the value.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from typing import Any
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

from app.blocking import run_blocking
from app.db.universal_models import Agents
from app.db.universal_models import Customers
from app.middleware.customer_access import customer_access_handler
from app.playbooks.domain import shuffle as shuffle_domain
from app.playbooks.domain.block_names import unique_block_name
from app.playbooks.domain.detection_hints import MAX_TITLE_RULES
from app.playbooks.domain.detection_hints import compile_title_rule
from app.playbooks.domain.sanitize import normalize_tag
from app.playbooks.domain.sanitize import redact_secrets
from app.playbooks.domain.scenarios import SCENARIO_PREFIX
from app.playbooks.domain.scenarios import SCENARIOS
from app.playbooks.domain.scenarios import VENDOR_PREFIX
from app.playbooks.domain.scenarios import VENDORS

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
REASON_TAG = "a tag naming a customer or a host of this deployment was removed"
REASON_TYPED_HOST = "a host typed in was cleared: bind it to the alert's host"
REASON_SAVED_PLAYBOOK = "names a saved playbook of this deployment: pick it again"
REASON_SHUFFLE_APP = "names a Shuffle app of this deployment"
REASON_SHUFFLE_WORKFLOW = "names a Shuffle workflow of this deployment"

#: An export that can't read which names to take out writes no file: it would hold them and say nothing.
EXPORT_NAMES_UNREAD = "CoPilot couldn't read its customers and agents to take their names out of the file. Try again."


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


def _as_label(text: str) -> str:
    """Text as a tag or a block name spells it: ``ACME-DC01`` is ``acme_dc01``."""
    return re.sub(r"[^a-z0-9]", "_", text.lower())


class _Names:
    """Finds many names in a text, as whole words, in one pass: one set lookup per word start and name length, so 20,000
    host names take no longer than 20. (A regex per name was compiled again for every text past the 512 Python keeps: an
    export of a 103-block playbook held the event loop for 27 seconds with 550 agents.)

    ``before`` and ``after`` are the characters that make a name part of a longer word when one touches it, and ``key``
    how two spellings compare."""

    def __init__(self, names: Iterable[str], minimum: int, before: str, after: str, key: Callable[[str], str] = str.lower):
        self._key = key
        self._by_length: Dict[int, Set[str]] = {}
        for name in names:
            name = name.strip() if isinstance(name, str) else ""
            if len(name) >= minimum:
                self._by_length.setdefault(len(name), set()).add(key(name))
        self._lengths = sorted(self._by_length, reverse=True)  # the longest first: ``acme-eu`` before ``acme``
        self._firsts = {name[0] for known in self._by_length.values() for name in known}
        self._start = re.compile(rf"(?<![{before}])\S")
        self._after = re.compile(rf"[{after}]")

    def _at(self, text: str, at: int) -> int:
        """The length of the longest name that starts at ``at``, or 0."""
        if self._key(text[at])[0] in self._firsts:
            for n in self._lengths:
                if self._key(text[at : at + n]) in self._by_length[n] and not self._after.match(text, at + n):
                    return n
        return 0

    def replace(self, text: str, mark: str) -> Tuple[str, bool]:
        """``text`` with every name replaced by ``mark``, and whether it held one."""
        parts: List[str] = []
        done = 0
        for m in self._start.finditer(text) if self._lengths else ():
            length = self._at(text, m.start()) if m.start() >= done else 0
            if length:
                parts += [text[done : m.start()], mark]
                done = m.start() + length
        return "".join([*parts, text[done:]]), bool(parts)


class _Scrubber:
    """Cleans the texts of a file: secrets, then the customer codes and host names given. A customer code is found inside
    a domain name too (``dc01.acme.local``), and both inside a tag's or a block name's words (``customer-acme``,
    ``acme_dc01_processes``)."""

    def __init__(self, customer_codes: Iterable[str], hostnames: Iterable[str]):
        codes, hosts = list(customer_codes), list(hostnames)
        self._codes = _Names(codes, 2, before="A-Za-z0-9_-", after="A-Za-z0-9_-")
        self._hosts = _Names(hosts, 4, before="A-Za-z0-9_.-", after="A-Za-z0-9_-")
        self._label_codes = _Names(codes, 2, before="A-Za-z0-9", after="A-Za-z0-9", key=_as_label)
        self._label_hosts = _Names(hosts, 4, before="A-Za-z0-9", after="A-Za-z0-9", key=_as_label)

    def __call__(self, text: str) -> Tuple[str, List[str]]:
        """A value, a note, a description: the clean text, and why it changed."""
        reasons: List[str] = []
        out = redact_secrets(text)
        if out != text:
            reasons.append(REASON_SECRET)
        out, hit = self._hosts.replace(out, "[HOST]")
        if hit:
            reasons.append(REASON_HOST)
        out, hit = self._codes.replace(out, "[CUSTOMER]")
        if hit:
            reasons.append(REASON_CUSTOMER)
        return out, reasons

    def label(self, text: str) -> Tuple[str, List[str]]:
        """A tag or a block's name (letters, digits and underscores only, so the marks have no brackets)."""
        reasons: List[str] = []
        out, hit = self._label_hosts.replace(text, "host")
        if hit:
            reasons.append(REASON_HOST)
        out, hit = self._label_codes.replace(out, "customer")
        if hit:
            reasons.append(REASON_CUSTOMER)
        return out, reasons


def _scrub_block_names(nodes: List[Dict[str, Any]], scrub: _Scrubber, changes: List[ExportChange]) -> None:
    """The blocks' own names (``acme_dc01_processes`` becomes ``host_processes``), kept unique as a save wants them."""
    taken = {n["name"].lower() for n in nodes if isinstance(n.get("name"), str)}
    for node in nodes:
        name = node.get("name")
        if not isinstance(name, str) or not name:
            continue
        out, reasons = scrub.label(name)
        if reasons:
            taken.discard(name.lower())
            node["name"] = unique_block_name(out, taken)
            changes.extend(ExportChange(node.get("id"), "name", r) for r in reasons)


def _own_tag(tag: str) -> bool:
    """A tag of CoPilot's own vocabulary (``scenario:windows``, ``vendor:duo``), whatever a customer is called."""
    text = tag.lower()
    return any(
        text.startswith(prefix) and text[len(prefix) :].strip() in known
        for prefix, known in ((SCENARIO_PREFIX, SCENARIOS), (VENDOR_PREFIX, VENDORS))
    )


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
    nodes = [n for n in g.get("nodes") or [] if isinstance(n, dict)]
    _scrub_block_names(nodes, scrub, changes)
    for node in nodes:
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
    all_tags = clean_tags(tags)
    kept_tags = [t for t in all_tags if _own_tag(t) or not scrub.label(t)[1]]
    if len(kept_tags) < len(all_tags):
        changes.append(ExportChange(None, "tags", REASON_TAG))
    template = {
        "schema_version": SCHEMA_VERSION,
        "slug": slugify(clean_name),
        "name": clean_name,
        "description": clean_description,
        "tags": kept_tags,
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
PROBLEM_UNREADABLE = "could not be checked"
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
    except (ValueError, RecursionError):  # a UnicodeDecodeError is a ValueError; nested too deep to read is not JSON either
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
    user,
    name: str,
    description: str,
    tags: Any,
    graph: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[ExportChange]]:
    """``export_template`` with the customer codes and agent host names to look for: those of the customers ``user`` can
    see, every one for an admin. Another customer's name is left as typed, since replacing it would tell an analyst that
    it is one. Plain column reads: a database a migration behind still answers them. A 503 when they can't be read. The
    export itself runs in a thread: it is pure work on up to 2 MB of text."""
    codes_stmt, hosts_stmt = select(Customers.customer_code), select(Agents.hostname)
    try:
        accessible = await customer_access_handler.get_user_accessible_customers(user, session)
        if "*" not in accessible:
            codes_stmt = codes_stmt.where(Customers.customer_code.in_(accessible))
            hosts_stmt = hosts_stmt.where(Agents.customer_code.in_(accessible))
        codes = [c for c in (await session.execute(codes_stmt)).scalars() if c]
        hosts = [h for h in (await session.execute(hosts_stmt)).scalars() if h]
    except Exception as exc:
        logger.warning(f"Playbook export: the names to take out could not be read ({type(exc).__name__})")
        raise HTTPException(status_code=503, detail=EXPORT_NAMES_UNREAD) from None
    return await run_blocking(export_template, name, description, tags, graph, customer_codes=codes, hostnames=hosts)
