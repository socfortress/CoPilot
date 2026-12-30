"""The saved-playbook library: built-in starter templates + CRUD for playbooks an analyst saves.

A saved playbook is a named canvas graph the analyst can reload and relaunch. Scope is
``customer_code`` (NULL = shared with every customer). Built-in templates are code-defined, read-only,
and served alongside saved rows with ``template:<slug>`` ids so the builder can offer a quick start.

R20, library integrity:

- Writes are the creator's or an admin's (``_can_modify``); reads follow ``_can_see``. A row the caller can't see is
  the same 404 as a missing one (``NOT_FOUND``), so ids can't be probed across customers.
- Scope: a shared playbook (``customer_code`` NULL) is visible to, and can be composed into the runs of, every
  customer. So creating a shared playbook, making a playbook shared, or writing to a shared playbook at all (its
  content runs in every customer's parents) is admin-only, by ``role_id`` (``_scope_refusal``); a blank code means
  shared. A non-admin creator of a legacy shared row may still delete it, or save a copy for one of their customers.
  Responders and unknown roles are not admins. A stored blank code is never read as shared: only an admin sees it.
- Delete is refused (409 ``PlaybookInUse``) while any saved playbook names the row in a sub-playbook block, resolved
  exactly as the launch loader resolves it (``_library_key``). The answer names only the parents the caller can see
  (with their creator and whether the caller may edit them) and counts the rest; a playbook naming itself doesn't
  count. Ownership is checked first, so a non-owner never learns the parents.
- Moving a playbook to a customer is refused the same way (409) while a parent outside that customer uses it: the
  parent's launchers could no longer load it. This applies to admins too, as delete does.
- A save or an update refuses a sub-playbook block naming a playbook that doesn't exist, that the caller can't see,
  or an unknown template (one fixed text for all three: ``SUBPLAYBOOK_UNAVAILABLE``). Launch would refuse it anyway,
  and without this check anyone could pin a guessed id and block its owner's delete.
- ``used_by`` is computed from the stored graphs on every read, never stored (no schema change). RB-27: the reference
  index reads only the rows that hold a sub-playbook block (``_names_subplaybook``: on MySQL/MariaDB and SQLite a
  block whose ``type`` is ``subplaybook``, read through the database's JSON functions, so the word in a name, a value
  or any other key never selects a row), and the listing reads the graphs of the rows the caller can see, plus those;
  never every customer's whole graph.
- RB-27: a saved graph past its size bounds (``domain.graph_limits``) is refused with a fixed 400 naming the bound and
  locating it on its block; the name, description, tags and the graph's weight are bounded by ``PlaybookSaveRequest``
  (a 422). Only the graph's canonical form is stored (``_canonical_graph``: the keys the builder writes and the engine
  or the canvas reads, nothing else), so no unknown key ever reaches a row, a later load or the listing.
- RB-35: a playbook kept for a customer composes only into that customer's parents and runs; a shared parent may use
  only shared sub-playbooks (``scope_covers``). Save and update refuse a sub-playbook their scope doesn't cover
  (``subplaybook_other_customer``, ``SUBPLAYBOOK_SCOPE_MISMATCH``), admins included; the launch loader and /validate
  refuse one the run's customer doesn't (``SUBPLAYBOOK_OTHER_CUSTOMER``), at every nesting level. Neither text names a
  customer. The move check above is the same rule seen from the child.
- RB-36: the reference index reads references only (``_reference_rows``: each sub-playbook block's ``playbook`` literal,
  projected by the database on SQLite and MySQL 8.0.4+, so no graph leaves it; RB-27's graph read of every row holding
  a sub-playbook block, any customer's, stays the fallback on MariaDB and older MySQL), and a save refuses a reference
  longer than ``REF_MAX_CHARS``. A listing returns at most ``MAX_LIBRARY_ROWS`` saved playbooks (the newest,
  ``truncated`` past it; for an alert, plus up to as many older ones that fit it) and reads for its summaries only their
  graphs and those of the sub-playbooks they reach through playbooks the caller can see (``MAX_LIBRARY_GRAPHS`` in all):
  never another customer's graph, but for the reference index's fallback above.
- Templates stay read-only: PUT and DELETE on a ``template:`` id are a 404 from ``_load_row``.
- No lock is taken: a parent saved between a delete's scan and its commit leaves a dangling reference, which fails
  closed (launch answers "not found", and its next save is refused until the block is fixed).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

from fastapi import HTTPException
from loguru import logger
from pydantic import ValidationError
from sqlalchemy import Text
from sqlalchemy import case
from sqlalchemy import cast
from sqlalchemy import exists
from sqlalchemy import func
from sqlalchemy import literal_column
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import text
from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.utils import role_scopes
from app.blocking import run_blocking
from app.middleware.customer_access import customer_access_handler
from app.playbooks.domain import shuffle as shuffle_domain
from app.playbooks.domain.detection_hints import GENERIC_DETECTION_SLUGS
from app.playbooks.domain.detection_hints import MAX_ALERT_NAME_CHARS
from app.playbooks.domain.detection_hints import detection_slugs
from app.playbooks.domain.detection_hints import templates_naming
from app.playbooks.domain.detection_hints import title_event_ids
from app.playbooks.domain.graph_limits import graph_bound_location
from app.playbooks.domain.scenarios import DETECTION_EVENT_ID_SCORE
from app.playbooks.domain.scenarios import needs_sentence
from app.playbooks.domain.scenarios import template_fit_score
from app.playbooks.domain.validate import FIXED_MESSAGES
from app.playbooks.domain.validate import MAX_NODES
from app.playbooks.domain.validate import GraphValidationError
from app.playbooks.domain.validate import Issue
from app.playbooks.domain.validate import issue_as_dict
from app.playbooks.domain.validate import validate_graph
from app.playbooks.models.saved import ResponsePlaybook
from app.playbooks.schema.playbooks import IssueOut
from app.playbooks.schema.playbooks import PlaybookDetail
from app.playbooks.schema.playbooks import PlaybookGraph
from app.playbooks.schema.playbooks import PlaybookParentOut
from app.playbooks.schema.playbooks import PlaybookSaveRequest
from app.playbooks.schema.playbooks import PlaybookSummary
from app.playbooks.services import template_repos
from app.playbooks.services.alert_context import build_alert_context
from app.playbooks.services.alert_context import resolve_launch_customer
from app.playbooks.services.apps import app_statuses
from app.playbooks.services.expand import MAX_DEPTH as EXPAND_MAX_DEPTH
from app.playbooks.services.expand import MAX_NODES as EXPAND_MAX_NODES
from app.playbooks.services.expand import _subplaybook_id
from app.playbooks.services.scenario_templates import SCENARIO_TEMPLATES
from app.time_utils import now_utc

#: R20: the fixed refusal when a non-admin would create a shared playbook or make one shared.
SHARE_ADMIN_ONLY = "Only an admin can share a playbook with every customer. Pick a customer for it."
#: R20: the fixed refusal when a non-admin would change a shared playbook (its content or its customer).
SHARED_EDIT_ADMIN_ONLY = "Only an admin can change a shared playbook. Save a copy for one of your customers instead."
#: The one answer for a saved playbook that doesn't exist or that the caller can't see.
NOT_FOUND = "Playbook not found"
#: R20: the fixed text for a sub-playbook block naming a playbook that doesn't exist, that the caller can't see, or an
#: unknown template. One text for all three, so a save never tells whether a row exists.
SUBPLAYBOOK_UNAVAILABLE = "This sub-playbook block names a playbook that doesn't exist or that you can't use. Pick one from the library."
#: RB-35: the fixed text when a playbook being saved names a sub-playbook its own scope doesn't cover (a customer's
#: playbook naming another customer's, or a shared playbook naming any customer's). Names no customer and no id.
SUBPLAYBOOK_SCOPE_MISMATCH = (
    "This sub-playbook belongs to a customer this playbook isn't for. A playbook for one customer can use shared playbooks "
    "and that customer's own; a shared playbook can use only shared ones."
)
#: RB-35: the fixed text when a run (a launch, a dry run, or /validate's view of one) would inline a sub-playbook kept
#: for a customer that isn't the run's. Names no customer and no id.
SUBPLAYBOOK_OTHER_CUSTOMER = (
    "A sub-playbook in this playbook is for a single customer that isn't this run's, so it can't run here. Use a shared "
    "playbook, or launch this one for that sub-playbook's customer."
)
#: The largest id a saved playbook can have (a signed 64-bit primary key): a bigger number names nothing, and is never
#: sent to the database (SQLite raises OverflowError on it).
MAX_PK = 2**63 - 1
TEMPLATE_PREFIX = "template:"
#: RB-36: the most saved playbooks one listing returns: the newest (by ``updated_at``) enabled ones the caller can see;
#: past it the answer says ``truncated``. Read at call time.
MAX_LIBRARY_ROWS = 200
#: RB-36: the most saved graphs one listing reads (the listed rows', then the visible sub-playbooks they reach); a
#: summary that would follow a sub-playbook left out reads ``unavailable_types`` null ("not computed"). Read at call time.
MAX_LIBRARY_GRAPHS = 2 * MAX_LIBRARY_ROWS
#: RB-36: the longest sub-playbook reference a save accepts, as written (a ``template:`` id or a saved row's id, with any
#: padding): the reference index reads only that much of each block's reference from the database.
REF_MAX_CHARS = 128
#: RB-36: how much of a reference the index reads: one more than a save accepts, so a longer (legacy) one is told apart
#: and names nothing in the index.
REF_READ_CHARS = REF_MAX_CHARS + 1

#: Built-in starter playbooks. Each graph is a canvas: nodes with positions + bindings, and edges.
STARTER_TEMPLATES: List[Dict[str, Any]] = [
    {
        "slug": "ioc-triage",
        "name": "IOC triage",
        "description": (
            "Reputation-check the alert's indicators across VirusTotal, OpenCTI and EPSS. Each lookup runs only when the "
            "alert carries that indicator."
        ),
        "tags": ["enrichment", "triage", "scenario:general"],
        "graph": {
            "nodes": [
                {
                    "id": "has_ip",
                    "type": "decision",
                    "position": {"x": 60, "y": 60},
                    "inputs": {"value": {"entity": "ip"}, "operator": "is_present", "compare": ""},
                },
                {"id": "vt", "type": "virustotal_ioc", "position": {"x": 300, "y": 60}, "inputs": {"ioc": {"entity": "ip"}}},
                {
                    "id": "has_domain",
                    "type": "decision",
                    "position": {"x": 60, "y": 210},
                    "inputs": {"value": {"entity": "domain"}, "operator": "is_present", "compare": ""},
                },
                {"id": "octi", "type": "opencti_ioc", "position": {"x": 300, "y": 210}, "inputs": {"ioc": {"entity": "domain"}}},
                {
                    "id": "has_cve",
                    "type": "decision",
                    "position": {"x": 60, "y": 360},
                    "inputs": {"value": {"entity": "cve"}, "operator": "is_present", "compare": ""},
                },
                {"id": "epss", "type": "epss_cve", "position": {"x": 300, "y": 360}, "inputs": {"cve": {"entity": "cve"}}},
            ],
            "edges": [
                {"source": "has_ip", "target": "vt", "branch": "true"},
                {"source": "has_domain", "target": "octi", "branch": "true"},
                {"source": "has_cve", "target": "epss", "branch": "true"},
            ],
        },
    },
    {
        "slug": "subplaybook-full-triage",
        "name": "Full triage (sub-playbook)",
        "description": "Run the IOC-triage playbook as one sub-playbook block, then note on the alert that enrichment is done — a reusable playbook composed into a larger flow.",
        "tags": ["composition", "triage", "enrichment", "scenario:other"],
        "graph": {
            "nodes": [
                {"id": "sub", "type": "subplaybook", "position": {"x": 80, "y": 120}, "inputs": {"playbook": "template:ioc-triage"}},
                {
                    "id": "cm",
                    "type": "alert_comment",
                    "position": {"x": 440, "y": 120},
                    "inputs": {"body": "IOC enrichment sub-playbook complete — see the run for the VirusTotal / OpenCTI / EPSS results."},
                },
            ],
            "edges": [{"source": "sub", "target": "cm"}],
        },
    },
    {
        "slug": "branch-and-rejoin",
        "name": "Branch & rejoin (Join)",
        "description": "Tag the alert differently depending on whether it carries an IP, then rejoin both paths with a Join so one shared comment runs exactly once — whichever branch was taken.",
        "tags": ["logic", "composition", "scenario:other"],
        "graph": {
            "nodes": [
                {
                    "id": "dec",
                    "type": "decision",
                    "position": {"x": 60, "y": 170},
                    "inputs": {"value": {"entity": "ip"}, "operator": "is_present", "compare": ""},
                },
                {"id": "ta", "type": "alert_tag", "position": {"x": 320, "y": 70}, "inputs": {"tag": "has-ip"}},
                {"id": "tb", "type": "alert_tag", "position": {"x": 320, "y": 280}, "inputs": {"tag": "no-ip"}},
                {"id": "jn", "type": "join", "position": {"x": 560, "y": 170}, "inputs": {}},
                {
                    "id": "cm",
                    "type": "alert_comment",
                    "position": {"x": 800, "y": 170},
                    "inputs": {"body": "Branches reconverged via a Join — triaged whether or not an IP was present."},
                },
            ],
            "edges": [
                {"source": "dec", "target": "ta", "branch": "true"},
                {"source": "dec", "target": "tb", "branch": "false"},
                {"source": "ta", "target": "jn"},
                {"source": "tb", "target": "jn"},
                {"source": "jn", "target": "cm"},
            ],
        },
    },
    {
        "slug": "merge-alert-entities",
        "name": "Merge alert entities",
        "description": "Pull the alert's IOCs and its assets, merge them into one de-duplicated list, and note how many distinct entities the alert carries.",
        "tags": ["logic", "composition", "scenario:other"],
        "graph": {
            "nodes": [
                {"id": "ad", "type": "alert_details", "position": {"x": 80, "y": 150}, "inputs": {}},
                {
                    "id": "mg",
                    "type": "merge",
                    "position": {"x": 360, "y": 150},
                    "inputs": {
                        "source1": {"node": "ad", "path": "ioc_list"},
                        "source2": {"node": "ad", "path": "asset_list"},
                        "dedup": "on",
                    },
                },
                {
                    "id": "cm",
                    "type": "alert_comment",
                    "position": {"x": 640, "y": 150},
                    "inputs": {"body": {"node": "mg", "path": "count"}},
                },
            ],
            "edges": [{"source": "ad", "target": "mg"}, {"source": "mg", "target": "cm"}],
        },
    },
    {
        "slug": "summarize-prior-notes",
        "name": "Summarize prior notes",
        "description": "Read the alert's existing analyst comments, format a one-line summary of how many there are, and post it back as a note.",
        "tags": ["enrichment", "triage", "scenario:general"],
        "graph": {
            "nodes": [
                {"id": "ac", "type": "alert_comments", "position": {"x": 80, "y": 150}, "inputs": {}},
                {
                    "id": "fmt",
                    "type": "format",
                    "position": {"x": 360, "y": 150},
                    "inputs": {"template": "This alert already has {{1}} analyst comment(s).", "value1": {"node": "ac", "path": "count"}},
                },
                {
                    "id": "cm",
                    "type": "alert_comment",
                    "position": {"x": 640, "y": 150},
                    "inputs": {"body": {"node": "fmt", "path": "text"}},
                },
            ],
            "edges": [{"source": "ac", "target": "fmt"}, {"source": "fmt", "target": "cm"}],
        },
    },
    {
        "slug": "triage-and-tag",
        "name": "Triage & tag",
        "description": "Mark the alert in progress, tag it triaged and note it.",
        "tags": ["triage", "action", "scenario:general"],
        "graph": {
            "nodes": [
                {"id": "st", "type": "alert_status", "position": {"x": 80, "y": 60}, "inputs": {"status": "IN_PROGRESS"}},
                {"id": "tg", "type": "alert_tag", "position": {"x": 80, "y": 200}, "inputs": {"tag": "triaged"}},
                {"id": "cm", "type": "alert_comment", "position": {"x": 80, "y": 340}, "inputs": {"body": "Triaged via a playbook."}},
            ],
            "edges": [],
        },
    },
    {
        "slug": "ip-reputation-triage",
        "name": "IP reputation triage",
        "description": "If the alert has an IP, check it in VirusTotal and note it on the alert — otherwise the branch is skipped.",
        "tags": ["triage", "logic", "enrichment", "scenario:general"],
        "graph": {
            "nodes": [
                {
                    "id": "dec",
                    "type": "decision",
                    "position": {"x": 60, "y": 110},
                    "inputs": {"value": {"entity": "ip"}, "operator": "is_present", "compare": ""},
                },
                {"id": "vt", "type": "virustotal_ioc", "position": {"x": 320, "y": 110}, "inputs": {"ioc": {"entity": "ip"}}},
                {
                    "id": "cm",
                    "type": "alert_comment",
                    "position": {"x": 580, "y": 110},
                    "inputs": {"body": "IP reputation checked in VirusTotal via a playbook."},
                },
            ],
            "edges": [{"source": "dec", "target": "vt"}, {"source": "vt", "target": "cm"}],
        },
    },
    {
        "slug": "collect-and-isolate",
        "name": "Collect & isolate host",
        "description": (
            "Collect a process list from a Windows host, then ask whether to quarantine it: the quarantine waits for an "
            "approval and runs as the approver. Nothing runs when the alert names no host."
        ),
        "tags": ["response", "containment", "scenario:windows"],
        "graph": {
            "nodes": [
                {
                    "id": "col",
                    "type": "velociraptor_collect",
                    "position": {"x": 340, "y": 60},
                    "inputs": {"hostname": {"entity": "host"}, "artifact_name": "Windows.System.Pslist", "parameters": ""},
                },
                {
                    "id": "q",
                    "type": "velociraptor_quarantine",
                    "position": {"x": 1180, "y": 60},
                    "inputs": {"hostname": {"entity": "host"}, "action": "quarantine"},
                },
                {
                    "id": "has_host",
                    "type": "decision",
                    "position": {"x": 60, "y": 60},
                    "inputs": {"value": {"entity": "host"}, "operator": "is_present", "compare": ""},
                },
                {
                    "id": "ask",
                    "type": "prompt",
                    "position": {"x": 620, "y": 60},
                    "inputs": {"question": "Quarantine this host? Review its process list first.", "options": "Quarantine, Skip"},
                },
                {
                    "id": "go",
                    "type": "decision",
                    "position": {"x": 900, "y": 60},
                    "inputs": {"value": {"node": "ask", "path": "answer"}, "operator": "equals", "compare": "Quarantine"},
                },
            ],
            "edges": [
                {"source": "has_host", "target": "col", "branch": "true"},
                {"source": "col", "target": "ask"},
                {"source": "ask", "target": "go"},
                {"source": "go", "target": "q", "branch": "true"},
            ],
        },
    },
    {
        "slug": "enrich-and-escalate",
        "name": "Enrich & escalate",
        "description": (
            "When the alert carries an IP, reputation-check it in VirusTotal and SOCFortress intel; if VirusTotal flags it "
            "malicious, open a case and note it on the alert."
        ),
        "tags": ["enrichment", "triage", "action", "scenario:general"],
        "graph": {
            "nodes": [
                {
                    "id": "has_ip",
                    "type": "decision",
                    "position": {"x": 60, "y": 135},
                    "inputs": {"value": {"entity": "ip"}, "operator": "is_present", "compare": ""},
                },
                {"id": "vt", "type": "virustotal_ioc", "position": {"x": 300, "y": 60}, "inputs": {"ioc": {"entity": "ip"}}},
                {"id": "intel", "type": "socfortress_intel", "position": {"x": 300, "y": 210}, "inputs": {"ioc": {"entity": "ip"}}},
                {
                    "id": "dec",
                    "type": "decision",
                    "position": {"x": 540, "y": 60},
                    "inputs": {
                        "value": {"node": "vt", "path": "last_analysis_stats.malicious"},
                        "operator": "greater_than",
                        "compare": "0",
                    },
                },
                {"id": "case", "type": "case_from_alert", "position": {"x": 780, "y": 60}, "inputs": {}},
                {
                    "id": "cm",
                    "type": "alert_comment",
                    "position": {"x": 1020, "y": 60},
                    "inputs": {"body": "Escalated to a case via a playbook after VirusTotal flagged the IP."},
                },
            ],
            "edges": [
                {"source": "has_ip", "target": "vt", "branch": "true"},
                {"source": "has_ip", "target": "intel", "branch": "true"},
                {"source": "vt", "target": "dec"},
                {"source": "dec", "target": "case", "branch": "true"},
                {"source": "case", "target": "cm"},
            ],
        },
    },
    {
        "slug": "host-triage",
        "name": "Host triage",
        "description": "Pull the host's details, its critical vulnerabilities, its SCA posture, and a live process list in one pass.",
        "tags": ["enrichment", "endpoint", "triage", "scenario:general"],
        "graph": {
            "nodes": [
                {"id": "info", "type": "agent_info", "position": {"x": 80, "y": 60}, "inputs": {"hostname": {"entity": "host"}}},
                {
                    "id": "vuln",
                    "type": "agent_vulnerabilities",
                    "position": {"x": 80, "y": 200},
                    "inputs": {"hostname": {"entity": "host"}, "severity": "Critical"},
                },
                {"id": "sca", "type": "agent_sca", "position": {"x": 80, "y": 340}, "inputs": {"hostname": {"entity": "host"}}},
                {
                    "id": "col",
                    "type": "velociraptor_collect",
                    "position": {"x": 80, "y": 480},
                    "inputs": {"hostname": {"entity": "host"}, "artifact_name": "Windows.System.Pslist", "parameters": ""},
                },
            ],
            "edges": [],
        },
    },
    {
        "slug": "contain-with-copilot-action",
        "name": "Contain with a CoPilot Action",
        "description": (
            "If the alert names a host, ask the analyst first, then run a chosen CoPilot Action on it (with approval) and " "record it."
        ),
        "tags": ["response", "containment", "logic", "scenario:other"],
        "graph": {
            "nodes": [
                {
                    "id": "dec",
                    "type": "decision",
                    "position": {"x": 60, "y": 120},
                    "inputs": {"value": {"entity": "host"}, "operator": "is_present", "compare": ""},
                },
                {
                    "id": "ask",
                    "type": "prompt",
                    "position": {"x": 300, "y": 120},
                    "inputs": {"question": "Run the chosen CoPilot Action on this host?", "options": "Run action, Skip"},
                },
                {
                    "id": "go",
                    "type": "decision",
                    "position": {"x": 540, "y": 120},
                    "inputs": {"value": {"node": "ask", "path": "answer"}, "operator": "equals", "compare": "Run action"},
                },
                {
                    "id": "act",
                    "type": "copilot_action",
                    "position": {"x": 780, "y": 120},
                    "inputs": {"hostname": {"entity": "host"}, "action_name": "", "parameters": ""},
                },
                {
                    "id": "cm",
                    "type": "alert_comment",
                    "position": {"x": 1020, "y": 120},
                    "inputs": {"body": "A containment step ran on the host after approval."},
                },
            ],
            "edges": [
                {"source": "dec", "target": "ask", "branch": "true"},
                {"source": "ask", "target": "go"},
                {"source": "go", "target": "act", "branch": "true"},
                {"source": "act", "target": "cm"},
            ],
        },
    },
    {
        "slug": "severity-gated-containment",
        "name": "Severity-gated containment",
        "description": (
            "Read the alert; only if it's Critical, ask the analyst, then run a chosen CoPilot Action on the host (with "
            "approval) and note it — otherwise the branch is skipped. Alerts whose source gives no severity (every source "
            "but Wazuh) read the deployment's DEFAULT_ALERT_SEVERITY (High unless set), so with the default they don't pass "
            "the Critical check; a deployment that sets it to Critical sends them all to the question. Alert details' "
            "severity_known output tells the two apart: branch on it to treat them separately."
        ),
        "tags": ["logic", "response", "containment", "scenario:other"],
        "graph": {
            "nodes": [
                {"id": "ad", "type": "alert_details", "position": {"x": 60, "y": 130}, "inputs": {}},
                {
                    "id": "dec",
                    "type": "decision",
                    "position": {"x": 300, "y": 130},
                    "inputs": {"value": {"node": "ad", "path": "severity"}, "operator": "equals", "compare": "Critical"},
                },
                {
                    "id": "ask",
                    "type": "prompt",
                    "position": {"x": 540, "y": 130},
                    "inputs": {"question": "Run the chosen CoPilot Action on this host?", "options": "Run action, Skip"},
                },
                {
                    "id": "go",
                    "type": "decision",
                    "position": {"x": 780, "y": 130},
                    "inputs": {"value": {"node": "ask", "path": "answer"}, "operator": "equals", "compare": "Run action"},
                },
                {
                    "id": "act",
                    "type": "copilot_action",
                    "position": {"x": 1020, "y": 130},
                    "inputs": {"hostname": {"entity": "host"}, "action_name": "", "parameters": ""},
                },
                {
                    "id": "cm",
                    "type": "alert_comment",
                    "position": {"x": 1260, "y": 130},
                    "inputs": {"body": "A containment step ran on the host after approval."},
                },
            ],
            "edges": [
                {"source": "ad", "target": "dec"},
                {"source": "dec", "target": "ask", "branch": "true"},
                {"source": "ask", "target": "go"},
                {"source": "go", "target": "act", "branch": "true"},
                {"source": "act", "target": "cm"},
            ],
        },
    },
    {
        "slug": "phishing-triage",
        "name": "Phishing triage",
        "description": "Reputation-check a phishing alert's domain (VirusTotal, SOCFortress intel) and URL (OpenCTI), then tag it reviewed.",
        "tags": ["enrichment", "triage", "phishing", "scenario:email-identity"],
        "graph": {
            "nodes": [
                {"id": "vt", "type": "virustotal_ioc", "position": {"x": 80, "y": 60}, "inputs": {"ioc": {"entity": "domain"}}},
                {"id": "intel", "type": "socfortress_intel", "position": {"x": 80, "y": 200}, "inputs": {"ioc": {"entity": "domain"}}},
                {"id": "octi", "type": "opencti_ioc", "position": {"x": 80, "y": 340}, "inputs": {"ioc": {"entity": "url"}}},
                {"id": "tag", "type": "alert_tag", "position": {"x": 80, "y": 480}, "inputs": {"tag": "phishing-reviewed"}},
            ],
            "edges": [],
        },
    },
    {
        "slug": "pivot-ip-from-events",
        "name": "Pivot an IP from events",
        "description": "Search a customer's events, extract the first IP from the results, then reputation-check it (VirusTotal + SOCFortress intel). Fill in the event source and query first.",
        "tags": ["enrichment", "logic", "pivot", "scenario:network"],
        "graph": {
            "nodes": [
                {
                    "id": "es",
                    "type": "event_search",
                    "position": {"x": 60, "y": 150},
                    "inputs": {"source_name": "", "query": "", "timerange": "24h"},
                },
                {"id": "ex", "type": "extract", "position": {"x": 320, "y": 150}, "inputs": {"value": {"node": "es"}, "kind": "ipv4"}},
                {"id": "vt", "type": "virustotal_ioc", "position": {"x": 580, "y": 80}, "inputs": {"ioc": {"node": "ex", "path": "match"}}},
                {
                    "id": "intel",
                    "type": "socfortress_intel",
                    "position": {"x": 580, "y": 230},
                    "inputs": {"ioc": {"node": "ex", "path": "match"}},
                },
            ],
            "edges": [{"source": "es", "target": "ex"}, {"source": "ex", "target": "vt"}, {"source": "ex", "target": "intel"}],
        },
    },
    {
        "slug": "malware-response",
        "name": "Malware response (host)",
        "description": "Triage the host (details, prior cases, live process list), open a case, and document it — a full enrich-to-case flow for a malware alert.",
        "tags": ["enrichment", "endpoint", "response", "triage", "scenario:windows"],
        "graph": {
            "nodes": [
                {"id": "info", "type": "agent_info", "position": {"x": 60, "y": 60}, "inputs": {"hostname": {"entity": "host"}}},
                {"id": "hist", "type": "host_cases", "position": {"x": 60, "y": 200}, "inputs": {"hostname": {"entity": "host"}}},
                {
                    "id": "col",
                    "type": "velociraptor_collect",
                    "position": {"x": 60, "y": 340},
                    "inputs": {"hostname": {"entity": "host"}, "artifact_name": "Windows.System.Pslist", "parameters": ""},
                },
                {"id": "case", "type": "case_from_alert", "position": {"x": 340, "y": 130}, "inputs": {}},
                {
                    "id": "doc",
                    "type": "case_comment",
                    "position": {"x": 600, "y": 130},
                    "inputs": {
                        "case_id": {"node": "case", "path": "case_id"},
                        "body": "Case opened and host triaged (details, prior cases, process list) via a playbook.",
                    },
                },
            ],
            "edges": [{"source": "case", "target": "doc"}],
        },
    },
    {
        "slug": "prompt-gated-containment",
        "name": "Prompt-gated containment",
        "description": "Ask the analyst whether to contain the host; if they choose Quarantine, isolate it (with approval). Note the decision either way.",
        "tags": ["prompt", "logic", "response", "containment", "scenario:other"],
        "graph": {
            "nodes": [
                {
                    "id": "ask",
                    "type": "prompt",
                    "position": {"x": 60, "y": 130},
                    "inputs": {"question": "Contain this host?", "options": "Quarantine, Skip"},
                },
                {
                    "id": "dec",
                    "type": "decision",
                    "position": {"x": 320, "y": 80},
                    "inputs": {"value": {"node": "ask", "path": "answer"}, "operator": "equals", "compare": "Quarantine"},
                },
                {
                    "id": "q",
                    "type": "velociraptor_quarantine",
                    "position": {"x": 580, "y": 60},
                    "inputs": {"hostname": {"entity": "host"}, "action": "quarantine"},
                },
                {
                    "id": "fmt",
                    "type": "format",
                    "position": {"x": 320, "y": 250},
                    "inputs": {
                        "mode": "text",
                        "template": "Containment decision via a playbook: {{1}}.",
                        "value1": {"node": "ask", "path": "answer"},
                        "blank": "no answer",
                    },
                },
                {
                    "id": "note",
                    "type": "alert_comment",
                    "position": {"x": 580, "y": 250},
                    "inputs": {"body": {"node": "fmt", "path": "text"}},
                },
            ],
            "edges": [
                {"source": "ask", "target": "dec"},
                {"source": "dec", "target": "q", "branch": "true"},
                {"source": "ask", "target": "fmt"},
                {"source": "fmt", "target": "note"},
            ],
        },
    },
    {
        "slug": "c2-beacon-triage",
        "name": "C2 / outbound beacon triage",
        "description": "Reputation-check a suspicious outbound IP (VirusTotal, OpenCTI, SOCFortress intel); if VirusTotal flags it malicious, note it on the alert — otherwise the branch is skipped.",
        "tags": ["enrichment", "logic", "triage", "scenario:general"],
        "graph": {
            "nodes": [
                {"id": "vt", "type": "virustotal_ioc", "position": {"x": 60, "y": 60}, "inputs": {"ioc": {"entity": "ip"}}},
                {"id": "octi", "type": "opencti_ioc", "position": {"x": 60, "y": 200}, "inputs": {"ioc": {"entity": "ip"}}},
                {"id": "intel", "type": "socfortress_intel", "position": {"x": 60, "y": 340}, "inputs": {"ioc": {"entity": "ip"}}},
                {
                    "id": "dec",
                    "type": "decision",
                    "position": {"x": 340, "y": 60},
                    "inputs": {
                        "value": {"node": "vt", "path": "last_analysis_stats.malicious"},
                        "operator": "greater_than",
                        "compare": "0",
                    },
                },
                {
                    "id": "cm",
                    "type": "alert_comment",
                    "position": {"x": 600, "y": 60},
                    "inputs": {"body": "Outbound IP flagged malicious by VirusTotal — reviewed via a playbook."},
                },
            ],
            "edges": [{"source": "vt", "target": "dec"}, {"source": "dec", "target": "cm"}],
        },
    },
    # --- SH5: Shuffle starter templates. Each names its app ``name:<exact Shuffle app name>``: the launch resolves it to
    # the run customer's own app id (the newest version), and fills in the app's saved credential when there is exactly
    # one. Every JSON body is built by a Format block in JSON mode: the alert's values go inside the template's string
    # values only (escaped as JSON), so a host name or IP holding quotes or braces can never add, close or override a
    # key. A field the analyst must fill (a mail recipient) is a Format value left empty: the launch
    # and /validate refuse it (``format_value_needed``) until it is set. A value that lands inside another language (the
    # OpenCTI GraphQL query) comes from an Extract block, so it can only be an IPv4 address.
    {
        "slug": "shuffle-teams-notify",
        "name": "Notify the SOC on Microsoft Teams",
        "description": (
            "Post a message about the alert's host and IP to a Microsoft Teams chat through this customer's Shuffle "
            "(Microsoft_Teams: Send message). Fill in the chat id (the app sends to a chat, not a channel) before running."
        ),
        "tags": ["shuffle", "notification", "scenario:general"],
        "requires_shuffle": True,
        "requires_shuffle_apps": ["Microsoft_Teams"],
        "graph": {
            "nodes": [
                {
                    "id": "fmt",
                    "type": "format",
                    "position": {"x": 80, "y": 150},
                    "inputs": {
                        "mode": "json",
                        "template": '{"body": {"content": "CoPilot alert on {{1}} (IP {{2}}) needs a look."}}',
                        "value1": {"entity": "host"},
                        "value2": {"entity": "ip"},
                    },
                },
                {
                    "id": "teams",
                    "type": "shuffle_action_write",
                    "position": {"x": 360, "y": 150},
                    "inputs": {
                        "app_id": "name:Microsoft_Teams",
                        "action": "post_send_message",
                        "credential_id": "",
                        "arguments": "{}",
                        "arg.chatid": "",
                        "arg.body": {"node": "fmt", "path": "text"},
                    },
                },
            ],
            "edges": [{"source": "fmt", "target": "teams"}],
        },
    },
    {
        "slug": "shuffle-outlook-summary",
        "name": "Email a summary through Outlook",
        "description": (
            "Email a short summary of the alert's host and IP through this customer's Shuffle (Outlook_Office365: Send "
            "mail). Before running, type the recipient's address in the Format block's {{3}}: the run is refused until it "
            "is set."
        ),
        "tags": ["shuffle", "notification", "scenario:general"],
        "requires_shuffle": True,
        "requires_shuffle_apps": ["Outlook_Office365"],
        "graph": {
            "nodes": [
                {
                    "id": "fmt",
                    "type": "format",
                    "position": {"x": 80, "y": 150},
                    "inputs": {
                        "mode": "json",
                        "template": (
                            '{"message": {"subject": "CoPilot alert on {{1}}", "body": {"contentType": "Text", '
                            '"content": "Host {{1}} (IP {{2}}) raised an alert in CoPilot."}, '
                            '"toRecipients": [{"emailAddress": {"address": "{{3}}"}}], '
                            '"ccRecipients": [], "bccRecipients": []}, "saveToSentItems": true}'
                        ),
                        "value1": {"entity": "host"},
                        "value2": {"entity": "ip"},
                        "value3": "",
                    },
                },
                {
                    "id": "mail",
                    "type": "shuffle_action_write",
                    "position": {"x": 360, "y": 150},
                    "inputs": {
                        "app_id": "name:Outlook_Office365",
                        "action": "post_send_mail",
                        "credential_id": "",
                        "arguments": "{}",
                        "arg.body": {"node": "fmt", "path": "text"},
                    },
                },
            ],
            "edges": [{"source": "fmt", "target": "mail"}],
        },
    },
    {
        "slug": "shuffle-opencti-lookup",
        "name": "Look up the alert's indicators in OpenCTI (via Shuffle)",
        "description": (
            "Search OpenCTI's observables for the alert's IP through this customer's Shuffle (OpenCTI: Search "
            "observations). The IP is taken through an Extract block, so only an IPv4 address reaches the query; with "
            "none, nothing is sent. Shuffle marks the action as writing, so it runs as a write block."
        ),
        "tags": ["shuffle", "enrichment", "scenario:general"],
        "requires_shuffle": True,
        "requires_shuffle_apps": ["OpenCTI"],
        "graph": {
            "nodes": [
                {"id": "ip4", "type": "extract", "position": {"x": 60, "y": 150}, "inputs": {"value": {"entity": "ip"}, "kind": "ipv4"}},
                {
                    "id": "dec",
                    "type": "decision",
                    "position": {"x": 300, "y": 150},
                    "inputs": {"value": {"node": "ip4", "path": "match"}, "operator": "is_present", "compare": ""},
                },
                {
                    "id": "fmt",
                    "type": "format",
                    "position": {"x": 540, "y": 150},
                    "inputs": {
                        "mode": "json",
                        "template": (
                            '{"query": "query { stixCyberObservables(search: \\"{{1}}\\", first: 10) '
                            '{ edges { node { id entity_type observable_value x_opencti_score } } } }"}'
                        ),
                        "value1": {"node": "ip4", "path": "match"},
                    },
                },
                {
                    "id": "octi",
                    "type": "shuffle_action_write",
                    "position": {"x": 800, "y": 150},
                    "inputs": {
                        "app_id": "name:OpenCTI",
                        "action": "post_search_observations",
                        "credential_id": "",
                        "arguments": "{}",
                        "arg.body": {"node": "fmt", "path": "text"},
                    },
                },
            ],
            "edges": [
                {"source": "ip4", "target": "dec"},
                {"source": "dec", "target": "fmt", "branch": "true"},
                {"source": "fmt", "target": "octi"},
            ],
        },
    },
    {
        "slug": "shuffle-run-workflow",
        "name": "Run a Shuffle workflow with the alert (choose the workflow)",
        "description": (
            "Run one of this customer's Shuffle workflows with the alert's host and IP as its execution argument. Choose "
            "the workflow in the block before running. It asks you first, then waits for approval, whatever the workflow does."
        ),
        "tags": ["shuffle", "response", "scenario:other"],
        "requires_shuffle": True,
        "requires_shuffle_apps": [],
        "graph": {
            "nodes": [
                {
                    "id": "wf",
                    "type": "shuffle_workflow_change",
                    "position": {"x": 560, "y": 150},
                    "inputs": {
                        "workflow_id": "",
                        "execution_argument": '{"source": "copilot"}',
                        "arg.host": {"entity": "host"},
                        "arg.ip": {"entity": "ip"},
                    },
                },
                {
                    "id": "ask",
                    "type": "prompt",
                    "position": {"x": 60, "y": 150},
                    "inputs": {"question": "Run this Shuffle workflow with the alert?", "options": "Run workflow, Skip"},
                },
                {
                    "id": "go",
                    "type": "decision",
                    "position": {"x": 300, "y": 150},
                    "inputs": {"value": {"node": "ask", "path": "answer"}, "operator": "equals", "compare": "Run workflow"},
                },
            ],
            "edges": [{"source": "ask", "target": "go"}, {"source": "go", "target": "wf", "branch": "true"}],
        },
    },
    # --- SH7b: "any tool" templates. Each Shuffle block names the customer's tool by its category and the action by
    # Shuffle's label (``category:EDR`` + ``label:Isolate host``): the launch resolves both to the app this customer's
    # Shuffle chose for that category and its one action carrying the label, then runs it as an ordinary Shuffle block
    # (its risk from that action's hints; a change waits for approval, which names the real app and action). The alert's
    # value goes in ``arg._value``, renamed to the one input of the resolved action that takes it; /validate names any
    # other input the tool needs, and names the category when this customer's Shuffle has no tool chosen for it.
    {
        "slug": "shuffle-any-edr-isolate-host",
        "name": "Isolate the alert's host on the customer's EDR",
        "description": (
            "Isolate the alert's host with the EDR tool this customer's Shuffle has chosen (category EDR, action Isolate "
            "host), whatever the vendor. It asks you first, then waits for approval, which names the real app and action. "
            "Validate names any input the tool needs that the block doesn't set."
        ),
        "tags": ["shuffle", "response", "any-tool", "scenario:edr"],
        "requires_shuffle": True,
        "requires_shuffle_apps": [],
        "graph": {
            "nodes": [
                {
                    "id": "edr",
                    "type": "shuffle_action_change",
                    "position": {"x": 560, "y": 150},
                    "inputs": {
                        "app_id": "category:EDR",
                        "action": "label:Isolate host",
                        "credential_id": "",
                        "arguments": "{}",
                        "arg._value": {"entity": "host"},
                    },
                },
                {
                    "id": "ask",
                    "type": "prompt",
                    "position": {"x": 60, "y": 150},
                    "inputs": {"question": "Isolate this host on the EDR?", "options": "Isolate host, Skip"},
                },
                {
                    "id": "go",
                    "type": "decision",
                    "position": {"x": 300, "y": 150},
                    "inputs": {"value": {"node": "ask", "path": "answer"}, "operator": "equals", "compare": "Isolate host"},
                },
            ],
            "edges": [{"source": "ask", "target": "go"}, {"source": "go", "target": "edr", "branch": "true"}],
        },
    },
    {
        "slug": "shuffle-any-network-block-ip",
        "name": "Block the alert's IP on the customer's network tool",
        "description": (
            "Block the alert's IP with the network tool (firewall) this customer's Shuffle has chosen (category Network, "
            "action Block IP). The IP is taken through an Extract block, so only an external IPv4 address is blocked (never "
            "a private, loopback, link-local or reserved one); with none, nothing is asked or queued. It asks you first, then "
            "waits for approval, which names the real app and action."
        ),
        "tags": ["shuffle", "response", "any-tool", "scenario:network"],
        "requires_shuffle": True,
        "requires_shuffle_apps": [],
        "graph": {
            "nodes": [
                {
                    "id": "ip4",
                    "type": "extract",
                    "position": {"x": 60, "y": 150},
                    "inputs": {"value": {"entity": "ip"}, "kind": "external_ipv4"},
                },
                {
                    "id": "dec",
                    "type": "decision",
                    "position": {"x": 300, "y": 150},
                    "inputs": {"value": {"node": "ip4", "path": "match"}, "operator": "is_present", "compare": ""},
                },
                {
                    "id": "net",
                    "type": "shuffle_action_change",
                    "position": {"x": 1020, "y": 150},
                    "inputs": {
                        "app_id": "category:Network",
                        "action": "label:Block IP",
                        "credential_id": "",
                        "arguments": "{}",
                        "arg._value": {"node": "ip4", "path": "match"},
                    },
                },
                {
                    "id": "ask",
                    "type": "prompt",
                    "position": {"x": 540, "y": 150},
                    "inputs": {"question": "Block this IP on the firewall?", "options": "Block IP, Skip"},
                },
                {
                    "id": "go",
                    "type": "decision",
                    "position": {"x": 780, "y": 150},
                    "inputs": {"value": {"node": "ask", "path": "answer"}, "operator": "equals", "compare": "Block IP"},
                },
            ],
            "edges": [
                {"source": "ip4", "target": "dec"},
                {"source": "dec", "target": "ask", "branch": "true"},
                {"source": "ask", "target": "go"},
                {"source": "go", "target": "net", "branch": "true"},
            ],
        },
    },
    {
        "slug": "shuffle-any-iam-disable-user",
        "name": "Disable the alert's user in the customer's IAM",
        "description": (
            "Disable the alert's user account with the identity (IAM) tool this customer's Shuffle has chosen (category "
            "IAM, action Disable user). It asks you first, then waits for approval, which names the real app and action. A "
            "tool's Reset Password action usually takes the new password as an input, which CoPilot never offers (a secret), "
            "so this template disables the account instead."
        ),
        "tags": ["shuffle", "response", "any-tool", "scenario:email-identity"],
        "requires_shuffle": True,
        "requires_shuffle_apps": [],
        "graph": {
            "nodes": [
                {
                    "id": "iam",
                    "type": "shuffle_action_change",
                    "position": {"x": 560, "y": 150},
                    "inputs": {
                        "app_id": "category:IAM",
                        "action": "label:Disable user",
                        "credential_id": "",
                        "arguments": "{}",
                        "arg._value": {"entity": "user"},
                    },
                },
                {
                    "id": "ask",
                    "type": "prompt",
                    "position": {"x": 60, "y": 150},
                    "inputs": {"question": "Disable this user account?", "options": "Disable user, Skip"},
                },
                {
                    "id": "go",
                    "type": "decision",
                    "position": {"x": 300, "y": 150},
                    "inputs": {"value": {"node": "ask", "path": "answer"}, "operator": "equals", "compare": "Disable user"},
                },
            ],
            "edges": [{"source": "ask", "target": "go"}, {"source": "go", "target": "iam", "branch": "true"}],
        },
    },
    {
        "slug": "shuffle-any-communication-notify",
        "name": "Notify on the customer's communication tool",
        "description": (
            "Send a message about the alert's host and IP with the communication tool this customer's Shuffle has chosen "
            "(category Communication, action Send Message). Most tools also need a channel or recipient: Validate names "
            "that input, to be set in the block before running."
        ),
        "tags": ["shuffle", "notification", "any-tool", "scenario:general"],
        "requires_shuffle": True,
        "requires_shuffle_apps": [],
        "graph": {
            "nodes": [
                {
                    "id": "fmt",
                    "type": "format",
                    "position": {"x": 80, "y": 150},
                    "inputs": {
                        "mode": "text",
                        "template": "CoPilot alert on {{1}} (IP {{2}}) needs a look.",
                        "value1": {"entity": "host"},
                        "value2": {"entity": "ip"},
                    },
                },
                {
                    "id": "msg",
                    "type": "shuffle_action_write",
                    "position": {"x": 360, "y": 150},
                    "inputs": {
                        "app_id": "category:Communication",
                        "action": "label:Send Message",
                        "credential_id": "",
                        "arguments": "{}",
                        "arg._value": {"node": "fmt", "path": "text"},
                    },
                },
            ],
            "edges": [{"source": "fmt", "target": "msg"}],
        },
    },
    {
        "slug": "shuffle-any-intel-ioc-lookup",
        "name": "Look up the alert's IOCs in the customer's threat intel tool",
        "description": (
            "Look up the alert's IP, file hash and domain with the threat intel tool this customer's Shuffle has chosen "
            "(category Intel, action Get IOC), one lookup each. The IP is taken through an Extract block, so only an IPv4 "
            "address is sent; a lookup whose value the alert doesn't carry is skipped."
        ),
        "tags": ["shuffle", "enrichment", "any-tool", "scenario:general"],
        "requires_shuffle": True,
        "requires_shuffle_apps": [],
        "graph": {
            "nodes": [
                {"id": "ip4", "type": "extract", "position": {"x": 60, "y": 150}, "inputs": {"value": {"entity": "ip"}, "kind": "ipv4"}},
                {
                    "id": "dec",
                    "type": "decision",
                    "position": {"x": 300, "y": 150},
                    "inputs": {"value": {"node": "ip4", "path": "match"}, "operator": "is_present", "compare": ""},
                },
                {
                    "id": "intel",
                    "type": "shuffle_action_read",
                    "position": {"x": 540, "y": 150},
                    "inputs": {
                        "app_id": "category:Intel",
                        "action": "label:Get IOC",
                        "credential_id": "",
                        "arguments": "{}",
                        "arg._value": {"node": "ip4", "path": "match"},
                    },
                },
                {
                    "id": "dech",
                    "type": "decision",
                    "position": {"x": 300, "y": 330},
                    "inputs": {"value": {"entity": "hash"}, "operator": "is_present", "compare": ""},
                },
                {
                    "id": "intelh",
                    "type": "shuffle_action_read",
                    "position": {"x": 540, "y": 330},
                    "inputs": {
                        "app_id": "category:Intel",
                        "action": "label:Get IOC",
                        "credential_id": "",
                        "arguments": "{}",
                        "arg._value": {"entity": "hash"},
                    },
                },
                {
                    "id": "decd",
                    "type": "decision",
                    "position": {"x": 300, "y": 510},
                    "inputs": {"value": {"entity": "domain"}, "operator": "is_present", "compare": ""},
                },
                {
                    "id": "inteld",
                    "type": "shuffle_action_read",
                    "position": {"x": 540, "y": 510},
                    "inputs": {
                        "app_id": "category:Intel",
                        "action": "label:Get IOC",
                        "credential_id": "",
                        "arguments": "{}",
                        "arg._value": {"entity": "domain"},
                    },
                },
            ],
            "edges": [
                {"source": "ip4", "target": "dec"},
                {"source": "dec", "target": "intel", "branch": "true"},
                {"source": "dech", "target": "intelh", "branch": "true"},
                {"source": "decd", "target": "inteld", "branch": "true"},
            ],
        },
    },
]
#: PB-1: the scenario pack (General, Windows, Linux, EDR vendors, Email & identity, Network), after the templates above.
STARTER_TEMPLATES.extend(SCENARIO_TEMPLATES)
#: PB-1 (owner 2026-12-04): every template's description ends with what it needs set up (VirusTotal, Velociraptor, an
#: EDR app in the customer's Shuffle organization...), worked out from its blocks so it can't drift from them.
#: PB-8: decided on the sentence itself, not on the word "Needs" (a hand-written "Needs the Network tool ..." used to leave
#: every network template that blocks an IP without the sentence; those now read "Uses the ... tool", so none says Needs twice).
for _template in STARTER_TEMPLATES:
    _needs = needs_sentence(_template["graph"])
    if not _template["description"].rstrip().endswith(_needs):
        _template["description"] = f"{_template['description'].rstrip()} {_needs}"


def _node_count(graph: Dict[str, Any]) -> int:
    nodes = (graph or {}).get("nodes")
    return len(nodes) if isinstance(nodes, list) else 0


def _iso(dt) -> Optional[str]:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z" if dt else None


def _template_categories(graph: Dict[str, Any]) -> List[str]:
    """SH7b: the tool categories a template's "any tool" blocks name (``category:<Category>``), by display name, in the
    order first named."""
    out: List[str] = []
    for node in (graph or {}).get("nodes") or []:
        inputs = node.get("inputs") if isinstance(node, dict) else None
        if not isinstance(inputs, dict) or node.get("type") not in shuffle_domain.SHUFFLE_ACTION_TYPES:
            continue
        key = shuffle_domain.category_key(shuffle_domain.category_ref(inputs.get("app_id")))
        if key is not None and shuffle_domain.category_name(key) not in out:
            out.append(shuffle_domain.category_name(key))
    return out


def deployment_templates() -> List[Dict[str, Any]]:
    """#1473: every customer's templates: the built-in ones, each replaced by SOCFortress's repo template of the same slug
    (a template fixed without a release), then the repo's other templates. Each carries its ``source``."""
    from_repo = {t["slug"]: t for t in template_repos.template_repo_cache.socfortress_templates()}
    out: List[Dict[str, Any]] = [from_repo.pop(t["slug"], None) or {**t, "source": "builtin"} for t in STARTER_TEMPLATES]
    out.extend(from_repo.values())
    return out


async def visible_templates(user: User, session: AsyncSession) -> List[Dict[str, Any]]:
    """#1473: the templates ``user`` may use: every customer's (``deployment_templates``) and those of the customer repos
    of the customers ``user`` can see. Starts a background refresh of the repos when they are stale (never waits)."""
    cache = template_repos.template_repo_cache
    await cache.ensure_fresh_nonblocking()
    out = deployment_templates()
    for code in cache.customer_codes():
        if await _can_see(user, code, session):
            out.extend(cache.customer_templates(code))
    return out


def template_id(t: Dict[str, Any]) -> str:
    """A template's library id: ``template:<slug>``, or ``template:custom:<customer>:<slug>`` for a customer repo's."""
    if t.get("source") == "customer" and t.get("customer_code"):
        return template_repos.custom_template_id(t["customer_code"], t["slug"])
    return f"{TEMPLATE_PREFIX}{t['slug']}"


def _template_summary(t: Dict[str, Any]) -> PlaybookSummary:
    return PlaybookSummary(
        id=template_id(t),
        name=t["name"],
        description=t["description"],
        tags=list(t["tags"]),
        customer_code=t.get("customer_code") if t.get("source") == "customer" else None,
        source=t.get("source") or "builtin",
        source_repo=t.get("source_repo"),
        source_path=t.get("path"),
        enabled=True,
        is_template=True,
        node_count=_node_count(t["graph"]),
        requires_shuffle=bool(t.get("requires_shuffle")),
        requires_shuffle_apps=list(t.get("requires_shuffle_apps") or []),
        requires_shuffle_categories=_template_categories(t["graph"]),
    )


def _template_detail(t: Dict[str, Any]) -> PlaybookDetail:
    base = _template_summary(t)
    return PlaybookDetail(**base.model_dump(), graph=t["graph"])


#: RB-27: no graph given to ``_row_summary`` (it reads the row's own).
_UNSET: Any = object()


def _row_summary(r: Any, graph: Any = _UNSET) -> PlaybookSummary:
    """A saved row's summary. ``r`` is an ORM row or a column row; ``graph`` is its graph when the caller read it
    separately (the listing, RB-27), else ``r.graph``."""
    graph = r.graph if graph is _UNSET else graph
    return PlaybookSummary(
        id=str(r.id),
        name=r.name,
        description=r.description,
        tags=list(r.tags or []),
        customer_code=r.customer_code,
        enabled=r.enabled,
        is_template=False,
        node_count=_node_count(graph),
        created_by=r.created_by,
        updated_at=_iso(r.updated_at),
    )


def _row_detail(r: ResponsePlaybook) -> PlaybookDetail:
    return PlaybookDetail(**_row_summary(r).model_dump(), graph=r.graph or {})


async def _can_see(user: User, customer_code: Optional[str], session: AsyncSession) -> bool:
    if customer_code is None:
        return True  # global playbooks are visible to everyone who can reach the builder
    accessible = await customer_access_handler.get_user_accessible_customers(user, session)
    return "*" in accessible or customer_code in accessible


class _AnyScope:
    """RB-35: the type of ``ANY_SCOPE``."""

    def __repr__(self) -> str:
        return "ANY_SCOPE"


#: RB-35: a ``scope_covers`` target meaning "visibility only, no scope rule": the check is then the caller's alone
#: (``_can_see``), as before. Used where no parent scope or run customer is known.
ANY_SCOPE = _AnyScope()


def scope_covers(child_scope: Optional[str], target: Any) -> bool:
    """RB-35: whether a sub-playbook kept for ``child_scope`` may be composed into ``target`` (a parent's scope, or a
    run's customer). A shared sub-playbook (None) goes anywhere; one kept for a customer only into that customer's
    parents and runs (exact match, as stored: a blank code covers nothing, failing closed as ``_can_see`` does). A shared
    parent, or a run with no customer, may use only shared ones; a blank target covers only shared ones too, so a blank
    child never matches a blank run customer. ``ANY_SCOPE`` covers everything. Pure."""
    if target is ANY_SCOPE:
        return True
    return child_scope is None or (isinstance(target, str) and target != "" and child_scope == target)


def _is_admin(user: User) -> bool:
    try:
        return "admin" in role_scopes(RoleEnum(user.role_id).name)
    except Exception:
        return False


def _can_modify(user: User, row: ResponsePlaybook) -> bool:
    """Who may change or delete a saved playbook. ``_can_see`` is READ access (a shared playbook is visible
    to every analyst); writing is the creator's or an admin's. Without this a scoped analyst could overwrite
    or delete another analyst's shared playbook, or re-scope one they can merely see (``update_playbook``
    rewrites ``customer_code``), exposing its embedded content across tenants. Mirrors the run-ownership rule
    (``routes.run_status``: ``created_by == username or admin``)."""
    return _may_write(user, row.created_by)


def _may_write(user: User, created_by: Optional[str]) -> bool:
    """The write rule on a creator's username alone (also used for the parents a 409 lists)."""
    return (created_by is not None and created_by == user.username) or _is_admin(user)


# --- R20: scope rule, sub-playbook references, used_by -------------------------------------------------


def _norm_scope(code: Any) -> Optional[str]:
    """A requested ``customer_code``, stripped; blank or only spaces means shared (None)."""
    return (code.strip() if isinstance(code, str) else "") or None


def _scope_refusal(user: User, old: Optional[str], new: Optional[str], *, creating: bool) -> Optional[str]:
    """The fixed 403 text when a non-admin's write would create, share or change a shared playbook, else None.

    A shared row is visible to every customer and its current graph is inlined into any customer's parents at launch,
    so creating one, making one shared, or writing to one at all (content or customer) is admin-only (by ``role_id``,
    ``_is_admin``). Otherwise the creator of a legacy shared row, a demoted admin or a reused username could rewrite
    what every customer's parents run. ``old`` is the stored scope normalised (a blank stored code reads as shared, so
    it fails closed). Moving a row between two customers is not a sharing change: the target customer and the parents
    are checked separately. Responders and unknown roles are not admins (fail closed)."""
    if _is_admin(user):
        return None
    if not creating and old is None:
        return SHARED_EDIT_ADMIN_ONLY
    if new is None:
        return SHARE_ADMIN_ONLY
    return None


def _library_key(ref: str) -> Optional[str]:
    """The library id a sub-playbook reference resolves to, exactly as ``get_library_item`` / ``_load_row`` resolve it
    for the launch loader: a ``template:`` id as written, else ``str(int(ref))`` (padding, ``+``, leading zeros, ``_``
    and non-ASCII digits included) within 1..MAX_PK. None when it can name no saved row."""
    if not ref:
        return None
    if ref.startswith(TEMPLATE_PREFIX):
        return ref
    try:
        pk = int(ref)
    except (TypeError, ValueError):
        return None
    return str(pk) if 0 < pk <= MAX_PK else None


def _subplaybook_refs(graph: Any) -> List[Tuple[str, str]]:
    """``(block id, raw reference)`` for every sub-playbook block of a stored graph, read with ``expand``'s own
    ``_subplaybook_id`` (the single definition of what such a block names; a non-string binding names nothing and
    reads ``""``). Defensive for legacy rows: a graph, a node or inputs of the wrong shape is skipped, never raised."""
    if not isinstance(graph, dict):
        return []
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        return []
    out: List[Tuple[str, str]] = []
    for node in nodes:
        if not isinstance(node, dict) or node.get("type") != "subplaybook":
            continue
        inputs = node.get("inputs")
        if inputs is not None and not isinstance(inputs, dict):
            continue
        out.append((str(node.get("id", "")), _subplaybook_id(node)))
    return out


@dataclass(frozen=True)
class _IndexRow:
    """One saved playbook in the reference index: what it is, and the library keys it names (itself excluded).
    ``customer_code`` is the stored value as is (a blank one stays blank, so only an admin sees it, as in ``_can_see``)."""

    id: int
    name: str
    customer_code: Optional[str]
    created_by: Optional[str]
    refs: FrozenSet[str]


def _index_from(rows: Iterable[Any]) -> List[_IndexRow]:
    """Build the reference index from ORM rows or column rows (both expose ``id``, ``name``, ``customer_code``,
    ``created_by`` and ``graph``). A self-reference is dropped and each key kept once, so a parent counts once however
    many blocks."""
    index: List[_IndexRow] = []
    for row in rows:
        keys = {_library_key(ref) for _, ref in _subplaybook_refs(row.graph)}
        keys.discard(None)
        keys.discard(str(row.id))
        index.append(
            _IndexRow(id=row.id, name=row.name or "", customer_code=row.customer_code, created_by=row.created_by, refs=frozenset(keys)),
        )
    return index


def _parents_of(key: str, index: List[_IndexRow]) -> List[_IndexRow]:
    """The saved playbooks that name ``key`` in a sub-playbook block."""
    return [r for r in index if key in r.refs]


#: RB-27: the fallback filter for a database without the JSON functions below: the literal ``subplaybook`` anywhere in
#: the graph's JSON text. Complete (a sub-playbook block's type is that literal, and neither MySQL's ``CAST(graph AS
#: CHAR)`` nor SQLite's stored text escapes ASCII), but the word in a name or a value selects a row too.
_TEXT_NAMES_SUBPLAYBOOK = cast(ResponsePlaybook.graph, Text).like("%subplaybook%")


def _dialect_name(session: AsyncSession) -> str:
    """The session's database dialect (``mysql``, ``mariadb``, ``sqlite``...), or ``""`` when it can't be told."""
    try:
        return session.sync_session.get_bind().dialect.name or ""
    except Exception:
        return ""


def _names_subplaybook(session: AsyncSession):
    """RB-27: the rows that hold a sub-playbook block, judged on the blocks' ``type`` alone, so another tenant's text
    (a literal, a name, a note, a key) never makes a row selected, and so read, on every listing. Complete: a row
    without such a block names nothing (``_subplaybook_refs`` reads only those blocks).

    - MySQL / MariaDB: ``JSON_CONTAINS(JSON_EXTRACT(graph, '$.nodes[*].type'), '"subplaybook"')`` (NULL, so false, for a
      graph without blocks).
    - SQLite: a block object of ``json_each(graph, '$.nodes')`` whose ``type`` is ``subplaybook``; a stored text that
      isn't valid JSON reads as ``{}``.
    - Anything else: ``_TEXT_NAMES_SUBPLAYBOOK``."""
    dialect = _dialect_name(session)
    graph = ResponsePlaybook.graph
    if dialect in ("mysql", "mariadb"):
        return func.json_contains(func.json_extract(graph, "$.nodes[*].type"), '"subplaybook"') == 1
    if dialect == "sqlite":
        doc = func.iif(func.json_valid(cast(graph, Text)), cast(graph, Text), "{}")
        each = func.json_each(doc, "$.nodes").table_valued("type", "value").alias("rb27_node")
        return exists(
            select(literal_column("1"))
            .select_from(each)
            .where(each.c.type == "object", func.json_extract(each.c.value, "$.type") == "subplaybook"),
        )
    return _TEXT_NAMES_SUBPLAYBOOK


def _json_table_ok(session: AsyncSession) -> bool:
    """RB-36: whether the session's database has MySQL's ``JSON_TABLE`` (MySQL 8.0.4 or later, never MariaDB, and only
    once the server's version is known). Anything else reads the reference index the RB-27 way."""
    try:
        dialect = session.sync_session.get_bind().dialect
    except Exception:
        return False
    if (getattr(dialect, "name", "") or "") != "mysql" or getattr(dialect, "is_mariadb", False):
        return False
    version = getattr(dialect, "server_version_info", None)
    try:
        return isinstance(version, tuple) and tuple(int(v) for v in version[:3]) >= (8, 0, 4)
    except (TypeError, ValueError):
        return False


#: RB-36: MySQL's projection of every sub-playbook block's reference: one row per block (the playbook's id, name, customer
#: and creator, and the block's ``playbook`` literal, cut to ``REF_READ_CHARS``; NULL when it isn't a string). The JSON
#: tree never leaves the database. The block type is compared byte for byte (``CAST … AS BINARY``), exactly as the Python walk
#: and SQLite compare it, never under the column's case-insensitive collation.
_MYSQL_REFERENCE_SQL = text(
    "SELECT p.id AS id, p.name AS name, p.customer_code AS customer_code, p.created_by AS created_by, "
    "CASE WHEN JSON_TYPE(jt.ref) = 'STRING' THEN SUBSTRING(JSON_UNQUOTE(jt.ref), 1, :n) END AS ref "
    "FROM response_playbook p, "
    "JSON_TABLE(p.graph, '$.nodes[*]' COLUMNS("
    "node_type VARCHAR(255) PATH '$.type' NULL ON ERROR, "
    "ref JSON PATH '$.inputs.playbook' NULL ON ERROR)) AS jt "
    "WHERE JSON_TYPE(JSON_EXTRACT(p.graph, '$.nodes')) = 'ARRAY' AND CAST(jt.node_type AS BINARY) = 'subplaybook'",
)


def _mysql_reference_stmt():
    """RB-36: ``_MYSQL_REFERENCE_SQL`` with its read length bound."""
    return _MYSQL_REFERENCE_SQL.bindparams(n=REF_READ_CHARS)


def _sqlite_reference_stmt():
    """RB-36: SQLite's projection of every sub-playbook block's reference, the same rows as MySQL's: a block object of
    ``json_each(graph, '$.nodes')`` (the nodes an array; a stored text that isn't JSON reads as ``{}``) whose ``type`` is
    ``subplaybook``, with its ``playbook`` literal cut to ``REF_READ_CHARS`` (NULL when it isn't a string)."""
    graph = ResponsePlaybook.graph
    doc = func.iif(func.json_valid(cast(graph, Text)), cast(graph, Text), "{}")
    each = func.json_each(doc, "$.nodes").table_valued("type", "value").alias("rb36_node")
    ref = case(
        (
            func.json_type(each.c.value, "$.inputs.playbook") == "text",
            func.substr(func.json_extract(each.c.value, "$.inputs.playbook"), 1, REF_READ_CHARS),
        ),
        else_=None,
    )
    return (
        select(
            ResponsePlaybook.id.label("id"),
            ResponsePlaybook.name.label("name"),
            ResponsePlaybook.customer_code.label("customer_code"),
            ResponsePlaybook.created_by.label("created_by"),
            ref.label("ref"),
        )
        .select_from(ResponsePlaybook)
        .join(each, true())
        .where(
            func.json_type(doc, "$.nodes") == "array",
            each.c.type == "object",
            func.json_extract(each.c.value, "$.type") == "subplaybook",
        )
    )


def _index_from_refs(rows: Iterable[Any]) -> List[_IndexRow]:
    """RB-36: the reference index from projected rows (``id``, ``name``, ``customer_code``, ``created_by`` and one
    block's raw ``ref``), grouped by playbook, by id. A reference resolves as ``_subplaybook_refs`` + ``_library_key``
    read it (stripped, then keyed); NULL, a non-string, or one read at its full ``REF_READ_CHARS`` (longer than a save
    accepts) names nothing here: ``_reference_rows`` re-reads those rows' graphs. A self-reference is dropped and each
    key kept once, as ``_index_from`` does."""
    meta: Dict[int, Any] = {}
    keys: Dict[int, set] = {}
    for row in rows:
        meta.setdefault(row.id, row)
        found = keys.setdefault(row.id, set())
        ref = row.ref
        if not isinstance(ref, str) or len(ref) >= REF_READ_CHARS:
            continue
        key = _library_key(ref.strip())
        if key is not None and key != str(row.id):
            found.add(key)
    return [
        _IndexRow(
            id=pk,
            name=meta[pk].name or "",
            customer_code=meta[pk].customer_code,
            created_by=meta[pk].created_by,
            refs=frozenset(keys[pk]),
        )
        for pk in sorted(keys)
    ]


async def _reference_rows(session: AsyncSession) -> List[_IndexRow]:
    """RB-36: every saved playbook's sub-playbook references, read as references only: on SQLite and on MySQL 8.0.4+
    each block's ``playbook`` literal is projected in the database (``_sqlite_reference_stmt``,
    ``_mysql_reference_stmt``), so no graph is read but those of the rows holding a legacy reference longer than a save
    accepts (by id; normally none). Elsewhere (MariaDB, an older MySQL, an unknown dialect) the RB-27 read of every row
    holding a sub-playbook block, any customer's (``_reference_index_graphs``): the graphs are read in the backend to
    find references and never returned. Disabled rows are included: a disabled parent still names its child (fail
    closed)."""
    dialect = _dialect_name(session)
    if dialect == "sqlite":
        stmt = _sqlite_reference_stmt()
    elif _json_table_ok(session):
        stmt = _mysql_reference_stmt()
    else:
        return await _reference_index_graphs(session)
    rows = (await session.execute(stmt)).all()
    index = _index_from_refs(rows)
    # A reference read at its full REF_READ_CHARS is longer than a save accepts now, but one saved before RB-36 still
    # resolves at launch (padded with zeros, say): those rows (normally none) are read the RB-27 way, by id, so the
    # index still names their child and R20's delete guard stays closed.
    overlong = sorted({r.id for r in rows if isinstance(r.ref, str) and len(r.ref) >= REF_READ_CHARS})
    if overlong:
        stmt = select(
            ResponsePlaybook.id,
            ResponsePlaybook.name,
            ResponsePlaybook.customer_code,
            ResponsePlaybook.created_by,
            ResponsePlaybook.graph,
        ).where(ResponsePlaybook.id.in_(overlong))
        reread = {r.id: r for r in _index_from((await session.execute(stmt)).all())}
        index = [reread.get(r.id, r) for r in index]
    return index


async def _reference_index(session: AsyncSession) -> List[_IndexRow]:
    """Every saved playbook's sub-playbook references (R20), for detail, save, update and delete. RB-36: references only
    (``_reference_rows``), never another customer's graph where the database can project them."""
    return await _reference_rows(session)


async def _reference_index_graphs(session: AsyncSession) -> List[_IndexRow]:
    """Every saved playbook's sub-playbook references, in ONE query of five columns. Disabled rows are included: a
    disabled parent still names its child (fail closed). RB-27: only the rows holding a sub-playbook block are read
    (``_names_subplaybook``): the others add no reference. RB-36: the fallback where references can't be projected."""
    stmt = select(
        ResponsePlaybook.id,
        ResponsePlaybook.name,
        ResponsePlaybook.customer_code,
        ResponsePlaybook.created_by,
        ResponsePlaybook.graph,
    ).where(_names_subplaybook(session))
    result = await session.execute(stmt)
    return _index_from(result.all())


def _with_used_by(detail: PlaybookDetail, index: List[_IndexRow]) -> PlaybookDetail:
    detail.used_by = len(_parents_of(detail.id, index))
    return detail


async def _in_use(user: User, parents: List[_IndexRow], session: AsyncSession, *, action: str) -> "PlaybookInUse":
    """The 409 for ``parents``: the ones the caller can see named (sorted by name, with their creator and whether the
    caller may edit them), the rest only counted."""
    visible = [p for p in parents if await _can_see(user, p.customer_code, session)]
    visible.sort(key=lambda p: (p.name.casefold(), p.id))
    # PB-11: the full write rule. Any write to a shared row is admin-only (``_scope_refusal``), so its non-admin creator
    # is not offered an edit that would be refused.
    named = [
        PlaybookParentOut(
            id=str(p.id),
            name=p.name,
            created_by=p.created_by,
            can_edit=_may_write(user, p.created_by) and (_is_admin(user) or _norm_scope(p.customer_code) is not None),
        )
        for p in visible
    ]
    return PlaybookInUse(named, len(parents) - len(visible), action=action)


async def _reference_issues(
    graph: Any,
    user: User,
    session: AsyncSession,
    *,
    scope: Any = ANY_SCOPE,
    self_id: Optional[int] = None,
) -> List[Issue]:
    """The sub-playbook blocks of a graph being saved that name a playbook the caller can't use: a saved row that
    doesn't exist or that the caller can't see, an unknown template, or a reference no row can have (bad, zero,
    negative or past MAX_PK). One fixed text for all, located at the block, so the answer never tells whether a row
    exists. An empty reference is a draft and passes; a playbook naming itself passes too (launch refuses recursion).

    R20's 409 would otherwise let anyone save a reference to a guessed id and block its owner from deleting it; and
    a reference launch can't resolve is refused at save rather than at the next launch.

    RB-35: ``scope`` is the parent's own (``customer_code``, None for shared). A usable saved row it doesn't cover
    (``scope_covers``) is ``subplaybook_other_customer`` (``SUBPLAYBOOK_SCOPE_MISMATCH``, naming no customer), admins
    included: the run would inline another customer's playbook. Judged only once the row is usable, so a row the caller
    can't see is still ``subplaybook_unavailable`` and its existence never shows. ``self_id`` (the row being updated)
    is skipped: a self-reference is recursion, which launch refuses. Templates are shared.

    RB-36: a reference longer than ``REF_MAX_CHARS`` as written (padding included) is ``subplaybook_unavailable`` too,
    so every saved reference fits what the reference index reads of it."""
    refs = _subplaybook_refs(graph)
    if not refs:
        return []
    overlong = _overlong_ref_blocks(graph)
    keyed = [(block_id, ref, None if block_id in overlong else _library_key(ref)) for block_id, ref in refs if ref]
    pks = sorted({int(key) for _, _, key in keyed if key and not key.startswith(TEMPLATE_PREFIX)})
    scopes: Dict[int, Optional[str]] = {}
    if pks:
        stmt = select(ResponsePlaybook.id, ResponsePlaybook.customer_code).where(ResponsePlaybook.id.in_(pks))
        scopes = {row.id: row.customer_code for row in (await session.execute(stmt)).all()}
    # #1473: every customer's templates (built-in and SOCFortress's repo); a customer repo's can't be a sub-playbook
    slugs = {t["slug"] for t in deployment_templates()}
    issues: List[Issue] = []
    for block_id, _ref, key in keyed:
        if key is None:
            usable = False
        elif key.startswith(TEMPLATE_PREFIX):
            usable = key[len(TEMPLATE_PREFIX) :] in slugs
        elif int(key) not in scopes:
            usable = False
        else:
            usable = await _can_see(user, scopes[int(key)], session)  # the stored value as is, exactly as launch reads it
        if not usable:
            issues.append(Issue("subplaybook_unavailable", SUBPLAYBOOK_UNAVAILABLE, "error", block_id[:128], "playbook"))
        elif not key.startswith(TEMPLATE_PREFIX) and int(key) != self_id and not scope_covers(scopes[int(key)], scope):
            issues.append(Issue("subplaybook_other_customer", SUBPLAYBOOK_SCOPE_MISMATCH, "error", block_id[:128], "playbook"))
    return issues


def _overlong_ref_blocks(graph: Any) -> FrozenSet[str]:
    """RB-36: the ids of a graph's sub-playbook blocks whose ``playbook`` literal, as written, is longer than
    ``REF_MAX_CHARS``. Shapes ``_subplaybook_refs`` skips are skipped here too. Pure."""
    nodes = graph.get("nodes") if isinstance(graph, dict) else None
    if not isinstance(nodes, list):
        return frozenset()
    out = set()
    for node in nodes:
        if not isinstance(node, dict) or node.get("type") != "subplaybook":
            continue
        inputs = node.get("inputs")
        raw = inputs.get("playbook") if isinstance(inputs, dict) else None
        if isinstance(raw, str) and len(raw) > REF_MAX_CHARS:
            out.add(str(node.get("id", "")))
    return frozenset(out)


async def subplaybook_reference_issues(
    graph: Any,
    user: User,
    session: AsyncSession,
    *,
    scope: Any = ANY_SCOPE,
    self_id: Optional[int] = None,
) -> List[Issue]:
    """``POST /validate``'s view of the same check a save makes, so the issues panel and Save agree (R20). RB-35: with
    the scope the graph will be saved under (``scope``, already normalized: None for shared) and the row being updated
    (``self_id``), exactly Save's check, ``subplaybook_other_customer`` included; without them (``ANY_SCOPE``), the
    visibility check only. The run's customer is applied by the expansion (``launch.expand_for_checks``), as the launch
    applies it."""
    return await _reference_issues(graph, user, session, scope=scope, self_id=self_id)


def save_scope_context(customer_code: Any, playbook_id: Any) -> Tuple[Optional[str], Optional[int]]:
    """RB-35: /validate's view of a save: the scope the graph will be saved under, normalized as Save normalizes it
    (``_norm_scope``: blank = shared), and the loaded playbook's row id as Save's update skips it (``_library_key``; a
    template, or anything that names no saved row, is None). Pure."""
    key = _library_key(playbook_id) if isinstance(playbook_id, str) else None
    self_id = int(key) if key is not None and not key.startswith(TEMPLATE_PREFIX) else None
    return _norm_scope(customer_code), self_id


class PlaybookInUse(HTTPException):
    """A delete, or a move to another customer, refused while saved playbooks use the row as a sub-playbook (R20). The
    message is a fixed text with counts only; ``parents`` are the ones the caller can see, ``hidden_parents`` the rest,
    only counted. The delete and update routes answer it as ``PlaybookInUseOut``; anywhere else it degrades to the
    global ``{success, message}`` 409."""

    def __init__(self, parents: List[PlaybookParentOut], hidden: int, *, action: str = "delete") -> None:
        total = len(parents) + hidden
        plural = "s" if total != 1 else ""
        if action == "move":
            message = (
                f"Moving this playbook to that customer would break {total} saved playbook{plural} outside that customer "
                "that use it as a sub-playbook. Remove it from them, or ask their creator or an admin to, before moving it."
            )
        else:
            message = (
                f"This playbook is used as a sub-playbook by {total} saved playbook{plural}. "
                "Remove it from them, or ask their creator or an admin to, before deleting it."
            )
        if hidden == 1:
            message += " 1 of them belongs to a customer you can't see: ask an admin to remove it there."
        elif hidden:
            message += f" {hidden} of them belong to customers you can't see: ask an admin to remove it there."
        super().__init__(status_code=409, detail=message)
        self.code = "in_use"
        self.parents = parents
        self.hidden_parents = hidden


def _graph_entity_types(graph: Dict[str, Any]) -> set:
    """The entity types a graph's nodes bind to (``{"entity": "ip"}`` → ``ip``)."""
    types = set()
    for node in (graph or {}).get("nodes", []):
        for binding in (node.get("inputs") or {}).values():
            if isinstance(binding, dict) and "entity" in binding:
                types.add(binding["entity"])
    return types


def _unavailable_types(
    graph: Any,
    unavailable: Dict[str, str],
    graphs: Optional[Dict[str, Any]] = None,
    own_key: Optional[str] = None,
) -> List[str]:
    """RB-12: the block types on a playbook's graph, and on the sub-playbooks it names, that are unavailable on this
    deployment (``unavailable``: ``services.apps.AppStatusReport.unavailable``), sorted, each once.

    Sub-playbooks are followed as a launch expands them: a reference resolves with ``_library_key`` to a graph in
    ``graphs`` (the saved playbooks the caller may use, and the templates; anything else expands to nothing here, as the
    launch refuses it), at most ``expand.MAX_DEPTH`` levels deep and ``expand.MAX_NODES`` blocks in all, each playbook
    read once (``own_key`` and a cycle are never read again). Every graph is bounded by ``MAX_NODES``; a graph that isn't
    a dict of nodes adds nothing. Pure."""
    if not unavailable:
        return []
    graphs = graphs or {}
    seen = {own_key} if own_key else set()
    found = set()
    budget = EXPAND_MAX_NODES
    level = [graph]
    depth = 0
    while level and budget > 0:
        following: List[Any] = []
        for current in level:
            nodes = current.get("nodes") if isinstance(current, dict) else None
            if not isinstance(nodes, list) or budget <= 0:
                continue
            nodes = nodes[: min(MAX_NODES, budget)]
            budget -= len(nodes)
            for node in nodes:
                type_name = node.get("type") if isinstance(node, dict) else None
                if isinstance(type_name, str) and type_name in unavailable:
                    found.add(type_name)
            if depth >= EXPAND_MAX_DEPTH:
                continue
            for _block, ref in _subplaybook_refs({"nodes": nodes}):
                key = _library_key(ref)
                if key is None or key in seen or key not in graphs:
                    continue
                seen.add(key)
                following.append(graphs[key])
        level = following
        depth += 1
    return sorted(found)


@dataclass(frozen=True)
class LibraryListing:
    """RB-36: one listing: the saved playbooks shown, the templates, and whether more saved playbooks than
    ``MAX_LIBRARY_ROWS`` matched (only the newest were listed)."""

    saved: List[PlaybookSummary]
    templates: List[PlaybookSummary]
    truncated: bool


async def list_library(
    user: User,
    session: AsyncSession,
    alert_id: Optional[int] = None,
    customer_code: Optional[str] = None,
) -> Tuple[List[PlaybookSummary], List[PlaybookSummary]]:
    """``list_library_page`` as ``(saved, templates)``."""
    page = await list_library_page(user, session, alert_id=alert_id, customer_code=customer_code)
    return page.saved, page.templates


def _like_escape(value: str) -> str:
    """RB-36: ``value`` for a SQL ``LIKE`` whose escape character is ``!`` (``!``, ``%`` and ``_`` taken literally; never
    the backslash, which MySQL string literals read as an escape too). Pure."""
    return value.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def _template_refs(graph: Any) -> set:
    """RB-36: the library keys a template's sub-playbook blocks name."""
    found = {_library_key(ref) for _, ref in _subplaybook_refs(graph)}
    found.discard(None)
    return found


def _reach(start: Iterable[str], refs_of: Dict[str, Any], depth: int = EXPAND_MAX_DEPTH) -> set:
    """RB-36: the library keys reached from ``start`` (keys already named) through ``refs_of``, at most ``depth`` levels
    deep (``start`` is the first), as ``_unavailable_types`` follows them. Pure."""
    reached: set = set()
    level = set(start)
    for _ in range(max(depth, 0)):
        level = {k for k in level if k not in reached}
        if not level:
            break
        reached |= level
        following: set = set()
        for key in level:
            following |= set(refs_of.get(key) or ())
        level = following
    return reached


async def _load_graphs(session: AsyncSession, ids: List[int]) -> Dict[int, Any]:
    """RB-36: ``{id: graph}`` for these saved playbooks only, in one query (none for no ids)."""
    if not ids:
        return {}
    rows = (await session.execute(select(ResponsePlaybook.id, ResponsePlaybook.graph).where(ResponsePlaybook.id.in_(ids)))).all()
    return {r.id: r.graph for r in rows}


def _template_order(p: PlaybookSummary) -> Tuple[bool, int, str]:
    """PB-1: the suggested templates first, the best fit first (``suggest_score``), then by name."""
    return (not p.suggested, -(p.suggest_score or 0) if p.suggested else 0, p.name.lower())


async def list_library_page(
    user: User,
    session: AsyncSession,
    alert_id: Optional[int] = None,
    customer_code: Optional[str] = None,
) -> LibraryListing:
    """The library: the saved playbooks the caller can see and the templates, each flagged for the alert and with its
    unavailable block types and ``used_by``.

    RB-36: at most ``MAX_LIBRARY_ROWS`` saved playbooks, the newest enabled ones the caller can see (narrowed in SQL to
    their customers and shared ones, ``_can_see`` the judge), ``truncated`` when more matched. ``used_by`` counts every
    parent from the references alone (``_reference_rows``), and graphs are read only for the listed rows and the
    sub-playbooks they (or a template) reach through playbooks the caller can see (at most ``MAX_LIBRARY_GRAPHS``; for an
    alert, also up to ``MAX_LIBRARY_ROWS`` older candidates that may fit it, the ones that do listed too): never another
    customer's graph."""
    # RB-12: which block types are unavailable on this deployment (the source /node-types uses). First, before any row is
    # loaded: a check that fails rolls the session back, which must never expire a loaded row. Never fails the listing.
    unavailable: Optional[Dict[str, str]]
    try:
        unavailable = (await app_statuses(session)).unavailable()
    except Exception:
        unavailable = None  # not computed: every row's ``unavailable_types`` stays null, never "nothing unavailable"
    # When listed for an alert, flag the playbooks whose entities the alert can actually fill, and
    # float them to the top.
    alert_types: set = set()
    # PB-1: the alert's source and its hosts' OS names, so a vendor or OS template is suggested only where it fits.
    alert_source: Optional[str] = None
    host_os: List[str] = []
    # PB-7: the starter templates the alert's own detection (its name) points to (``domain.detection_hints``).
    alert_detections: FrozenSet[str] = frozenset()
    alert_event_ids: FrozenSet[str] = frozenset()
    alert_title = ""
    if alert_id is not None:
        try:
            ctx = await build_alert_context(alert_id, user, session)
            alert_types = {e.type for e in ctx.entities}
            alert_source = getattr(ctx, "source", None)
            alert_detections = detection_slugs(getattr(ctx, "alert_name", None))
            alert_event_ids = title_event_ids(getattr(ctx, "alert_name", None))
            alert_title = str(getattr(ctx, "alert_name", None) or "")[:MAX_ALERT_NAME_CHARS]
            # PB-4: a collector asset (the Wazuh manager that received the event) says nothing about the endpoint's OS.
            host_os = [
                a.os
                for a in (getattr(ctx, "assets", None) or [])
                if getattr(a, "role", None) != "collector" and isinstance(getattr(a, "os", None), str)
            ]
        except Exception:
            alert_types = set()
            alert_source, host_os = None, []
            alert_detections = frozenset()
            alert_event_ids = frozenset()
            alert_title = ""

    # The graphs a sub-playbook block may name, as the launch loader resolves them (``get_library_item``): every saved
    # playbook the caller can see (disabled ones too: the loader doesn't skip them) and every template.
    graphs: Dict[str, Any] = {}

    # RB-36: summaries that would follow a sub-playbook whose graph was left out (``MAX_LIBRARY_GRAPHS``).
    incomplete: set = set()

    # PB-1: what each starter template needs the alert to carry (a user or a CVE the analyst would otherwise type).
    # #1473: the built-in templates, SOCFortress's repo's and the caller's customers' repos'
    all_templates = await visible_templates(user, session)
    # #1473: the templates whose file says which alert titles they are about, and the ones this alert's title names.
    own_detections = {template_id(t): t["detections"] for t in all_templates if t.get("detections")}
    title_rules = {key: d["title_patterns"] for key, d in own_detections.items()}
    named_by_title, unanswered = await run_blocking(templates_naming, alert_title, title_rules)
    if unanswered:
        logger.warning(f"Playbook templates: alert title rules stopped, they took too long: {', '.join(sorted(unanswered)[:10])}")
    template_needs = {template_id(t): tuple(t.get("needs_entities") or ()) for t in all_templates}

    def _suggest(summary: PlaybookSummary, graph: Dict[str, Any]) -> PlaybookSummary:
        # An alert with no values (an Office 365 event whose only asset is the collector) still has a source: its own
        # vendor's templates are suggested on that alone (``template_fit_score`` counts their ``needs`` as given).
        if alert_types or alert_source or alert_detections:
            if summary.is_template:
                # PB-1 / PB-7: a template is suggested when it fits the alert, and ranked: the alert's own detection
                # first, then a vendor match, then a host OS match, then the entity types shared (``template_fit_score``).
                slug = summary.id[len(TEMPLATE_PREFIX) :] if summary.id.startswith(TEMPLATE_PREFIX) else None
                own = own_detections.get(summary.id)
                hinted = summary.id in named_by_title or (slug is not None and slug in alert_detections)
                score = template_fit_score(
                    summary.tags,
                    template_needs.get(summary.id, ()),
                    _graph_entity_types(graph),
                    alert_types,
                    alert_source,
                    host_os,
                    detection_match=hinted,
                    detection_generic=hinted and own is None and slug in GENERIC_DETECTION_SLUGS,
                    detection_attack=summary.id in named_by_title,
                )
                # #1473: a template whose file names its alert titles is about those alerts only: suggested when the title
                # matches, never on the host's OS and entities alone, or an alert's list would be every attack playbook
                # there is. It stays listed, unranked, for an analyst who picks it.
                if own is not None and not hinted:
                    score = None
                elif score is not None and summary.id in named_by_title and own["event_ids"] & alert_event_ids:
                    score += DETECTION_EVENT_ID_SCORE
                summary.suggested = score is not None
                summary.suggest_score = score
                # 0 is PB-4's demoted endpoint template: no bonus was applied, so no tag.
                summary.detection_match = bool(hinted and score)
            else:
                summary.suggested = bool(_graph_entity_types(graph) & alert_types)
        if unavailable is not None:
            if summary.id in incomplete:
                summary.unavailable_types = None  # not computed: never an under-report
            else:
                summary.unavailable_types = _unavailable_types(graph, unavailable, graphs, own_key=summary.id)
        return summary

    # RB-27 / RB-36: first the summary columns, without any graph, of the newest enabled rows the caller may see: SQL
    # narrows to the caller's customers and the shared rows, ``_can_see`` stays the judge of every row.
    max_rows = MAX_LIBRARY_ROWS
    light_stmt = select(
        ResponsePlaybook.id,
        ResponsePlaybook.name,
        ResponsePlaybook.description,
        ResponsePlaybook.tags,
        ResponsePlaybook.customer_code,
        ResponsePlaybook.enabled,
        ResponsePlaybook.created_by,
        ResponsePlaybook.updated_at,
    ).where(ResponsePlaybook.enabled.is_(True))
    accessible = await customer_access_handler.get_user_accessible_customers(user, session)
    if "*" not in accessible:
        codes = sorted({c for c in accessible if isinstance(c, str)})
        shared = ResponsePlaybook.customer_code.is_(None)
        light_stmt = light_stmt.where(or_(shared, ResponsePlaybook.customer_code.in_(codes)) if codes else shared)
    light_stmt = light_stmt.order_by(ResponsePlaybook.updated_at.desc(), ResponsePlaybook.id.desc()).limit(max_rows + 1)
    light = (await session.execute(light_stmt)).all()
    truncated = len(light) > max_rows
    visible = [r for r in light[:max_rows] if await _can_see(user, r.customer_code, session)]
    # RB-36: for an alert, the cap must not hide an older playbook that fits it. Up to ``max_rows`` older visible rows
    # whose graph names one of the alert's entity types in quotes (a superset, prefiltered in SQL) are read, and those
    # whose blocks really bind one (``_graph_entity_types``) are listed too. Only the caller's rows are read.
    early_graphs: Dict[int, Any] = {}
    if truncated and alert_types:
        listed_ids = [r.id for r in light[:max_rows]]
        named = [
            cast(ResponsePlaybook.graph, Text).like(f'%"{_like_escape(t)}"%', escape="!")
            for t in sorted(alert_types)
            if isinstance(t, str) and t
        ]
        if named:
            older_stmt = (
                light_stmt.limit(None)
                .where(ResponsePlaybook.id.notin_(listed_ids), or_(*named))
                .order_by(None)
                .order_by(ResponsePlaybook.updated_at.desc(), ResponsePlaybook.id.desc())
                .limit(max_rows)
            )
            older = [r for r in (await session.execute(older_stmt)).all() if await _can_see(user, r.customer_code, session)]
            older_graphs = await _load_graphs(session, [r.id for r in older])
            for r in older:
                if _graph_entity_types(older_graphs.get(r.id) or {}) & alert_types:
                    visible.append(r)
                    early_graphs[r.id] = older_graphs.get(r.id)
    listed_keys = [str(r.id) for r in visible]
    # The R20 reference index from the references alone (disabled rows too: ``used_by`` counts every parent, seen or not).
    index = await _reference_rows(session)
    refs_of: Dict[str, Any] = {str(r.id): r.refs for r in index}
    template_graphs = {template_id(t): t["graph"] for t in all_templates}
    for key, tgraph in template_graphs.items():
        refs_of[key] = _template_refs(tgraph)
    # RB-36: a launch by this caller can only expand through playbooks the caller can use, so only those are followed:
    # the templates, the listed rows and the indexed rows the caller can see. Another customer's row is never followed
    # (its references spend no graph read and never decide a summary).
    seen_codes: Dict[Optional[str], bool] = {}
    follow: Dict[str, Any] = {}
    listed_set = set(listed_keys)
    customer_of = {str(r.id): r.customer_code for r in index}
    for key, refs in refs_of.items():
        if key.startswith(TEMPLATE_PREFIX) or key in listed_set:
            follow[key] = refs
            continue
        code = customer_of.get(key)
        if code not in seen_codes:
            seen_codes[code] = await _can_see(user, code, session)
        if seen_codes[code]:
            follow[key] = refs
    # The saved sub-playbooks the listed rows and the templates reach that way, as a launch would expand them, then only
    # those the caller can see, read by id and customer (no graph) and judged by ``_can_see``.
    start: set = set()
    for key in listed_keys + list(template_graphs):
        start |= set(follow.get(key) or ())
    reached = {k for k in _reach(start, follow) if not k.startswith(TEMPLATE_PREFIX) and k not in listed_set}
    usable_refs: List[str] = []
    if reached:
        ref_rows = (
            await session.execute(
                select(ResponsePlaybook.id, ResponsePlaybook.customer_code).where(ResponsePlaybook.id.in_(sorted(int(k) for k in reached))),
            )
        ).all()
        for row in sorted(ref_rows, key=lambda r: r.id):
            if await _can_see(user, row.customer_code, session):
                usable_refs.append(str(row.id))
    max_graphs = MAX_LIBRARY_GRAPHS
    to_load = (listed_keys + usable_refs)[: max(max_graphs, 0)]
    row_graphs = dict(early_graphs)
    row_graphs.update(await _load_graphs(session, [int(k) for k in to_load if int(k) not in early_graphs]))
    load_keys = set(to_load)
    row_graphs = {pk: g for pk, g in row_graphs.items() if str(pk) in load_keys}
    dropped = {k for k in usable_refs if int(k) not in row_graphs}
    graphs.update({str(pk): g or {} for pk, g in row_graphs.items()})
    graphs.update(template_graphs)
    if dropped:
        for key in listed_keys + list(template_graphs):
            if _reach(follow.get(key) or (), follow) & dropped:
                incomplete.add(key)
    saved = [_suggest(_row_summary(r, row_graphs.get(r.id)), row_graphs.get(r.id) or {}) for r in visible if r.enabled]
    saved.sort(key=lambda p: (not p.suggested, p.name.lower()))
    templates = [_suggest(_template_summary(t), t["graph"]) for t in all_templates]
    templates.sort(key=_template_order)
    for summary in saved + templates:
        summary.used_by = len(_parents_of(summary.id, index))
    await _mark_missing_shuffle_apps(templates, alert_id, customer_code, user, session)
    templates.sort(key=_template_order)  # a Shuffle template that can't run drops its flag
    return LibraryListing(saved=saved, templates=templates, truncated=truncated)


async def _mark_missing_shuffle_apps(
    templates: List[PlaybookSummary],
    alert_id: Optional[int],
    customer_code: Optional[str],
    user: User,
    session: AsyncSession,
) -> None:
    """SH5: when the library is listed for a customer (named, or the alert's own, access re-checked as a launch does),
    set each Shuffle template's ``shuffle_available`` (the customer has a Shuffle set up at all), ``shuffle_missing_apps``
    (the apps it names that the org lacks: every one when no Shuffle is set up), ``shuffle_unready_apps`` (the apps the
    org has but can't run: a credential is needed and none is saved), SB-25 ``shuffle_unchecked_apps`` (the apps the org
    has whose actions CoPilot didn't read, so the template's blocks on them can't be checked) and (SH7b)
    ``shuffle_missing_categories`` (the tool categories its "any tool" blocks name that the customer's Shuffle has no
    usable tool for; ``None`` when its choices couldn't be read). A template that can't run for this customer is no
    longer ``suggested``. Unknown (no customer, a customer the caller can't use, or Shuffle not read within
    ``shuffle_catalogue.LIBRARY_SHUFFLE_SECONDS``) leaves them all ``None``. Never refuses the listing. PB-11: a template
    that can't run keeps ``detection_match`` (it still matches the alert's detection) but is not suggested."""
    shuffle_templates = [t for t in templates if t.requires_shuffle]
    if not shuffle_templates or (alert_id is None and not customer_code):
        return
    try:
        code, _alert = await resolve_launch_customer(alert_id, customer_code, user, session)
    except Exception:  # HTTPException included: an alert or customer the caller can't use says nothing
        return
    if not code:
        return
    from app.playbooks.services import shuffle_catalogue

    state = await shuffle_catalogue.library_shuffle_state(session, code)
    if state is None:
        return
    for summary in shuffle_templates:
        summary.shuffle_available = state.available
        summary.shuffle_missing_apps = [name for name in summary.requires_shuffle_apps if name not in state.apps]
        summary.shuffle_unready_apps = [name for name in summary.requires_shuffle_apps if state.apps.get(name) is False]
        # SB-25: an app the org has whose actions CoPilot didn't read: the template's blocks on it can't be checked.
        summary.shuffle_unchecked_apps = [name for name in summary.requires_shuffle_apps if name in state.unchecked]
        # SH7b: an "any tool" template needs a usable tool for each category it names (no Shuffle: every one missing).
        if not state.available:
            summary.shuffle_missing_categories = list(summary.requires_shuffle_categories)
        elif state.categories is not None:
            summary.shuffle_missing_categories = [
                c for c in summary.requires_shuffle_categories if shuffle_domain.category_key(c) not in state.categories
            ]
        if (
            not state.available
            or summary.shuffle_missing_apps
            or summary.shuffle_unready_apps
            or summary.shuffle_unchecked_apps
            or summary.shuffle_missing_categories
        ):
            # PB-11: launch refuses the whole graph when a Shuffle block can't resolve for this customer (services/launch.py,
            # shuffle_launch_graph), so a template that can't run here is not suggested, its detection's own included.
            # ``detection_match`` is kept: the card says the template matches this alert's detection and needs Shuffle
            # (the shuffle_missing_* fields say what is missing) before it can launch.
            summary.suggested = False
            summary.suggest_score = None


async def get_library_detail(item_id: str, user: User, session: AsyncSession) -> PlaybookDetail:
    """``GET /library/{id}``: the item with ``used_by`` (R20). Not found and not visible come first, so nothing is
    counted for a caller who can't see the item. The launch loader keeps ``get_library_item`` (no scan)."""
    detail = await get_library_item(item_id, user, session)
    return _with_used_by(detail, await _reference_index(session))


async def get_library_item(item_id: str, user: User, session: AsyncSession) -> PlaybookDetail:
    if item_id.startswith("template:"):
        template = await _find_template(item_id, user, session)
        if template is None:
            raise HTTPException(status_code=404, detail="Template not found")
        return _template_detail(template)
    return _row_detail(await _load_visible_row(item_id, user, session))


async def _find_template(item_id: str, user: User, session: AsyncSession) -> Optional[Dict[str, Any]]:
    """#1473: the template ``item_id`` names, if ``user`` may use it. A customer repo's is found only for someone who can
    see that customer (else the same None as a missing one). A template not found before the repos were ever read (just
    after a restart) waits for that first read, bounded, so a repo template's launch doesn't fail for a cold cache."""

    def find() -> Optional[Dict[str, Any]]:
        custom = template_repos.parse_custom_template_id(item_id)
        if custom is not None:
            code, slug = custom
            return next((t for t in template_repos.template_repo_cache.customer_templates(code) if t["slug"] == slug), None)
        slug = item_id.split(":", 1)[1]
        return next((t for t in deployment_templates() if t["slug"] == slug), None)

    custom = template_repos.parse_custom_template_id(item_id)
    if custom is not None and not await _can_see(user, custom[0], session):
        return None
    template = find()
    cache = template_repos.template_repo_cache
    if template is None and cache.is_stale:
        try:
            await asyncio.wait_for(cache.refresh(), timeout=COLD_TEMPLATE_WAIT_SECONDS)
        except Exception:
            return None
        template = find()
    return template


#: #1473: how long a template lookup waits for the repos' first read.
COLD_TEMPLATE_WAIT_SECONDS = 25


async def _load_row(item_id: str, session: AsyncSession) -> ResponsePlaybook:
    try:
        pk = int(item_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    row = await session.get(ResponsePlaybook, pk)
    if row is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return row


async def _load_visible_row(item_id: str, user: User, session: AsyncSession) -> ResponsePlaybook:
    """A saved row the caller can see. One that exists in a customer the caller can't see is the same 404 as one that
    doesn't exist, so ids can't be probed across customers (R20)."""
    row = await _load_row(item_id, session)
    if not await _can_see(user, row.customer_code, session):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return row


#: RB-27: the keys a stored graph keeps (``_canonical_graph``): those the builder's one serializer writes
#: (``playbookIdentity.ts:savedGraphOf``) and the engine, the expansion or the canvas reads.
_NODE_KEYS = frozenset(("id", "type", "position", "inputs", "foreach", "name", "notes"))
_EDGE_KEYS = frozenset(("source", "target", "branch"))
_BINDING_KEYS = frozenset(("node", "path", "optional", "default", "entity", "item"))
_POSITION_KEYS = frozenset(("x", "y"))


def _kept(value: Dict[str, Any], keys: FrozenSet[str]) -> Dict[str, Any]:
    """``value``'s entries whose key is in ``keys``, in its own order."""
    return {k: v for k, v in value.items() if k in keys}


def _canonical_binding(binding: Any) -> Any:
    """A literal as is; a reference with only the keys a binding model reads (``NodeRef``, ``EntityRef``, ``ItemRef``)."""
    return _kept(binding, _BINDING_KEYS) if isinstance(binding, dict) else binding


def _canonical_graph(graph: Dict[str, Any], parsed: PlaybookGraph) -> Dict[str, Any]:
    """RB-27: the graph a save stores: ``graph`` (already parsed as ``parsed``) with only the keys anything reads. Per
    block its id, type, position (``x``/``y``), inputs (each reference with its binding keys only), for-each, name and
    notes; per link its ends and branch; ``meta`` as the model allowlisted it. Every other key, top-level, per block,
    per link, per binding or in a position, is dropped, so a saved row (loaded by every expansion naming it, and by the
    library's reference index) never carries what nothing reads. Values are kept as written: a graph the builder saved
    is stored exactly as before, keys in their order. Pure."""
    out: Dict[str, Any] = {}
    if "nodes" in graph:
        nodes: List[Dict[str, Any]] = []
        for node in graph.get("nodes") or []:
            kept = _kept(node, _NODE_KEYS)
            if "position" in kept:
                if isinstance(kept["position"], dict):
                    kept["position"] = _kept(kept["position"], _POSITION_KEYS)
                else:
                    del kept["position"]
            if isinstance(kept.get("inputs"), dict):
                kept["inputs"] = {name: _canonical_binding(b) for name, b in kept["inputs"].items()}
            if isinstance(kept.get("foreach"), dict):
                kept["foreach"] = _canonical_binding(kept["foreach"])
            nodes.append(kept)
        out["nodes"] = nodes
    if "edges" in graph:
        out["edges"] = [_kept(edge, _EDGE_KEYS) for edge in graph.get("edges") or []]
    if "meta" in graph and parsed.meta is not None:
        out["meta"] = parsed.meta
    return out


def _validated_graph(graph: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Issue]]:
    """Parse and structurally validate a save/update graph. Raises ``GraphValidationError`` when the graph
    is not a valid shape or carries any error-severity issue; returns ``(graph, warnings)`` otherwise, so a
    graph with only warnings (e.g. a write block in a for-each) still saves and the warnings are surfaced.

    RB-27: a graph past a size bound is refused first, naming the bound and locating it on its block and input when it
    is inside one (the caller's own ids; a fixed 400, never the value). The graph returned, the one stored, is its
    canonical form (``_canonical_graph``)."""
    located = graph_bound_location(graph or {})
    if located is not None:
        node_id = located.node_id[:128] if located.node_id else None
        input_name = located.input[:64] if located.input else None
        raise GraphValidationError([Issue(located.code, FIXED_MESSAGES[located.code], "error", node_id, input_name)])
    try:
        parsed = PlaybookGraph.model_validate(graph or {})
    except ValidationError:
        # Fixed text, no value echoed (a graph's values may carry another tenant's text).
        raise GraphValidationError([Issue("invalid_graph", "The playbook graph is not valid.")]) from None
    issues = validate_graph(parsed)
    errors = [i for i in issues if i.severity == "error"]
    if errors:
        raise GraphValidationError(errors)
    return _canonical_graph(graph or {}, parsed), [i for i in issues if i.severity == "warning"]


def _with_warnings(detail: PlaybookDetail, warnings: List[Issue]) -> PlaybookDetail:
    detail.warnings = [IssueOut(**issue_as_dict(w)) for w in warnings]
    return detail


async def save_playbook(req: PlaybookSaveRequest, user: User, session: AsyncSession) -> PlaybookDetail:
    name = (req.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="A playbook needs a name")
    graph, warnings = _validated_graph(req.graph)
    customer_code = _norm_scope(req.customer_code)
    refusal = _scope_refusal(user, None, customer_code, creating=True)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)
    if customer_code and not await _can_see(user, customer_code, session):
        raise HTTPException(status_code=403, detail="You do not have access to that customer")
    issues = await _reference_issues(graph, user, session, scope=customer_code)
    if issues:
        raise GraphValidationError(issues)
    row = ResponsePlaybook(
        name=name,
        description=(req.description or "").strip(),
        graph=graph,
        tags=list(req.tags or []),
        customer_code=customer_code,
        created_by=user.username,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _with_warnings(_with_used_by(_row_detail(row), await _reference_index(session)), warnings)


async def update_playbook(item_id: str, req: PlaybookSaveRequest, user: User, session: AsyncSession) -> PlaybookDetail:
    """Order: load (404, also for a row the caller can't see), ownership (403), the name (400, as on save: PB-11, a name of
    only spaces is refused, never stored blank), graph (400/422), the sharing rule
    (403), the target customer (403), a move breaking parents outside the new customer (409, admins included), the
    sub-playbook references (400), then the write. The graphs are read once: the index serves the move check and
    ``used_by`` (the other rows' references to this one can't change in this request; its own are excluded)."""
    row = await _load_visible_row(item_id, user, session)
    if not _can_modify(user, row):
        raise HTTPException(status_code=403, detail="Only the analyst who created this playbook, or an admin, can change it")
    name = (req.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="A playbook needs a name")
    graph, warnings = _validated_graph(req.graph)
    old = _norm_scope(row.customer_code)
    new = _norm_scope(req.customer_code)
    refusal = _scope_refusal(user, old, new, creating=False)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)
    if new and not await _can_see(user, new, session):
        raise HTTPException(status_code=403, detail="You do not have access to that customer")
    index = await _reference_index(session)
    if new is not None and new != row.customer_code:
        # A parent outside the new customer is launched by people who may not see that customer: launch would answer
        # "not found" and the parent's next save would be refused. Same 409 as a delete, named by the caller's view.
        breaking = [p for p in _parents_of(str(row.id), index) if p.customer_code != new]
        if breaking:
            raise await _in_use(user, breaking, session, action="move")
    issues = await _reference_issues(graph, user, session, scope=new, self_id=row.id)
    if issues:
        raise GraphValidationError(issues)
    row.name = name
    row.description = (req.description or "").strip()
    row.graph = graph
    row.tags = list(req.tags or [])
    row.customer_code = new
    row.updated_at = now_utc()
    await session.commit()
    await session.refresh(row)
    return _with_warnings(_with_used_by(_row_detail(row), index), warnings)


async def delete_playbook(item_id: str, user: User, session: AsyncSession) -> None:
    row = await _load_visible_row(item_id, user, session)
    if not _can_modify(user, row):
        raise HTTPException(status_code=403, detail="Only the analyst who created this playbook, or an admin, can delete it")
    # R20: refused while a saved playbook uses it as a sub-playbook. Checked only after ownership, so a caller who may
    # not delete it never learns its parents; the names are only those the caller can see, the rest are counted.
    parents = _parents_of(str(row.id), await _reference_index(session))
    if parents:
        raise await _in_use(user, parents, session, action="delete")
    await session.delete(row)
    await session.commit()
