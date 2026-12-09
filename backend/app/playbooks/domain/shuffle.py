"""Shuffle in the Response Builder (SH1): the pure rules, no I/O.

Shuffle (a customer's Shuffle organization) supplies apps, saved credentials and runners; CoPilot's engine stays in
charge of everything that makes an action safe (approvals, taint, tenancy, caps, restart recovery). This module holds
what can be decided without a network call:

- **Risk from Shuffle's own safety hints** (``risk_from_hints``): ``destructiveHint`` is a change (approval, run as the
  approver), ``readOnlyHint`` a read, and a write (the run's write budget) only when Shuffle says it is not destructive
  (MCP's ``destructiveHint`` defaults to true for a tool that is not read-only). Anything else is a change: fail closed.
- **What is never offered** (``is_code_execution``): an action that runs code, a shell or an arbitrary command
  (Shuffle Tools' ``execute_python``, ``execute_bash``, ``run_ssh_command``, http's ``curl``) would be the arbitrary-code
  block the Response Builder refuses to have. A heuristic over the action's name and its input names, so a missed one
  is a review finding.
- **An action's inputs** (``project_input_schema``): its JSON Schema, cleaned and bounded; a property named like a
  secret is dropped (credentials come only from Shuffle's saved credentials), and an action that *needs* one is not
  offered.
- **The helper workflow**: a one-step workflow CoPilot creates in the customer's org per app + action + credential,
  found again by its name (``helper_name``), whose exposed parameters read ``$exec.<name>`` from the execution argument
  (``build_helper_action``). One that someone edited in Shuffle is refused, never overwritten (``helper_matches``).
- **The execution argument** (``build_execution_argument``) and **the run's answer** (``parse_result``).

Every text here is fixed: Shuffle's own wording never reaches a block's error.
"""
from __future__ import annotations

import codecs
import copy
import hashlib
import json
import math
import os
import re
import unicodedata
import uuid
from datetime import datetime
from datetime import timezone
from typing import Any
from typing import Callable
from typing import Dict
from typing import FrozenSet
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Set
from typing import Tuple
from urllib.parse import parse_qs
from urllib.parse import quote_plus
from urllib.parse import urlencode
from urllib.parse import urlsplit
from urllib.parse import urlunsplit

from app.playbooks.domain.errors import is_safe_text
from app.playbooks.domain.sanitize import redact_secrets
from app.playbooks.domain.sanitize import strip_unsafe_chars

RISKS: Tuple[str, ...] = ("read", "write", "change")
RISK_RANK: Dict[str, int] = {"read": 0, "write": 1, "change": 2}

#: (kind, risk) -> block type. One static type per risk, so the engine's approval, budget and recovery rules apply
#: to each as they do to every other block of that risk.
BLOCK_TYPE: Dict[Tuple[str, str], str] = {(kind, r): f"shuffle_{kind}_{r}" for kind in ("action", "workflow") for r in RISKS}
SHUFFLE_ACTION_TYPES: FrozenSet[str] = frozenset(BLOCK_TYPE[("action", r)] for r in RISKS)
SHUFFLE_WORKFLOW_TYPES: FrozenSet[str] = frozenset(BLOCK_TYPE[("workflow", r)] for r in RISKS)
SHUFFLE_TYPES: FrozenSet[str] = SHUFFLE_ACTION_TYPES | SHUFFLE_WORKFLOW_TYPES
#: SH3: the Shuffle blocks that wait for approval (their approval reads Shuffle again: ``services.shuffle_approval``).
SHUFFLE_CHANGE_TYPES: FrozenSet[str] = frozenset({BLOCK_TYPE[("action", "change")], BLOCK_TYPE[("workflow", "change")]})
#: SB-5: the datastore blocks (the org's key-value store, Shuffle's cache API: no app run, no helper workflow). Not Shuffle
#: *run* blocks: ``SHUFFLE_TYPES`` (app-run caps, SB-7's for-each rules, SB-3's run records) leaves them out on purpose.
#: SB-7: only a Shuffle read block runs inside a for-each (``SHUFFLE_FOREACH_TYPES``); a write or change one never does.
#: SB-9: a datastore read or write in a for-each has its own item cap (``MAX_DATASTORE_FOREACH_ITEMS``) and stop set
#: (``DATASTORE_FOREACH_STOP_ERRORS``), and still makes no app run; a read in list mode never runs in one.
DATASTORE_TYPE: Dict[str, str] = {
    "read": "shuffle_datastore_read",
    "write": "shuffle_datastore_write",
    "delete": "shuffle_datastore_delete",
}
#: A datastore block type -> its risk (a delete is a change: approval, run as the approver).
DATASTORE_RISK: Dict[str, str] = {
    DATASTORE_TYPE["read"]: "read",
    DATASTORE_TYPE["write"]: "write",
    DATASTORE_TYPE["delete"]: "change",
}
SHUFFLE_DATASTORE_TYPES: FrozenSet[str] = frozenset(DATASTORE_TYPE.values())
#: The Shuffle blocks whose approval is judged against a snapshot read from Shuffle (``services.shuffle_approval``).
SHUFFLE_SNAPSHOT_TYPES: FrozenSet[str] = SHUFFLE_CHANGE_TYPES | frozenset({DATASTORE_TYPE["delete"]})
#: SB-6: "Recent runs of a Shuffle workflow", a read of Shuffle's executions listing (a GET: no app run, no execution
#: started). Not a Shuffle *run* block either: ``SHUFFLE_TYPES`` (app-run caps, SB-3's start records, SB-4's warning,
#: SB-7's for-each rules, the ``arg.*`` inputs) leaves it out on purpose.
SHUFFLE_RUNS_TYPE = "shuffle_workflow_runs"
SHUFFLE_RUNS_TYPES: FrozenSet[str] = frozenset({SHUFFLE_RUNS_TYPE})
#: The blocks that name one of the customer's workflows by ``workflow_id`` (SH5's ``name:`` references resolve on each).
SHUFFLE_WORKFLOW_REF_TYPES: FrozenSet[str] = SHUFFLE_WORKFLOW_TYPES | SHUFFLE_RUNS_TYPES
#: SB-26: "Read a Shuffle file", a read of one of the org's files (Shuffle's files API: GETs only, no app run, no
#: execution started). Not a Shuffle *run* block either: ``SHUFFLE_TYPES`` leaves it out, as it does SB-6's block.
SHUFFLE_FILE_TYPE = "shuffle_file_read"
SHUFFLE_FILE_TYPES: FrozenSet[str] = frozenset({SHUFFLE_FILE_TYPE})
#: Every block that talks to the customer's Shuffle organization.
SHUFFLE_ANY_TYPES: FrozenSet[str] = SHUFFLE_TYPES | SHUFFLE_DATASTORE_TYPES | SHUFFLE_RUNS_TYPES | SHUFFLE_FILE_TYPES

#: The name every helper workflow starts with; ``/shuffle/workflows`` never lists one and a run never executes one as
#: a customer workflow.
HELPER_PREFIX = "CoPilot helper:"
HELPER_DESCRIPTION = "Managed by CoPilot Playbooks; do not edit"
#: The label of the helper's one step (what the run's results name).
HELPER_STEP_LABEL = "copilot_step"

#: A Shuffle id (app, credential, workflow, execution): what may go into a path or a body.
SHUFFLE_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
#: A property (parameter) name CoPilot passes on.
PARAM_NAME = re.compile(r"[A-Za-z0-9_]{1,64}")
#: A per-value binding input on a Shuffle block: ``arg.<property>``.
ARG_INPUT = re.compile(r"arg\.([A-Za-z0-9_]{1,64})")
ARG_PREFIX = "arg."
#: SH5: a portable reference to an app (``app_id``) or a workflow (``workflow_id``) by its exact Shuffle name, resolved to
#: the run customer's own id once, at launch (``services.shuffle_catalogue.shuffle_launch_graph``). A real Shuffle id
#: matches ``SHUFFLE_ID`` and never holds ``:``, so the two can't be confused.
NAME_REF_PREFIX = "name:"
#: SH5: an app name that may appear in a ``shuffle_app_missing`` message (anything else gets the fixed text).
APP_NAME_SHOWN = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.()-]{0,63}")
#: The most ``arg.*`` inputs a block may carry, and the most arguments an execution argument may hold.
MAX_ARG_INPUTS = 64
MAX_ARGUMENTS = 64
MAX_ARGUMENT_BYTES = 64 * 1024
MAX_EXECUTION_ARGUMENT_BYTES = 256 * 1024
#: An action's input schema, as CoPilot passes it on.
MAX_SCHEMA_BYTES = 32 * 1024
MAX_SCHEMA_PROPERTIES = 64
MAX_ENUM = 100
#: The run's answer kept in a block's output.
MAX_RESULT_BYTES = 64 * 1024
MAX_STEPS = 50
#: Display caps for Shuffle's strings (always untrusted).
NAME_MAX = 128
TITLE_MAX = 200
DESCRIPTION_MAX = 2000
PROP_DESCRIPTION_MAX = 500

#: The most Shuffle blocks one run may hold (each is a Shuffle app run, up to ``SHUFFLE_RUN_TIMEOUT``).
MAX_SHUFFLE_BLOCKS_PER_RUN = 10
#: Seconds between two reads of a run's results.
POLL_SECONDS = 2.0


def _env_seconds(name: str, default: int, low: int, high: int) -> int:
    raw = os.environ.get(name)
    try:
        value = int(str(raw).strip()) if raw is not None and str(raw).strip() else default
    except ValueError:
        value = default
    return max(low, min(high, value))


#: How long CoPilot waits for a Shuffle run to finish (``PLAYBOOKS_SHUFFLE_RUN_TIMEOUT_SECONDS``, 10-600, default
#: 120). Read when the module is imported: a block's time limit is static, so a change needs a restart.
SHUFFLE_RUN_TIMEOUT = _env_seconds("PLAYBOOKS_SHUFFLE_RUN_TIMEOUT_SECONDS", 120, 10, 600)
#: How long a block may take before its run is sent: the catalogue (when not cached), the fresh risk check, its helper
#: workflow and a wait for one of the org's run slots. Past it nothing is sent (``NOT_SENT_TIMEOUT`` / ``BUSY``), so a
#: run that was never sent never reads "may have run".
SHUFFLE_SETUP_SECONDS = 180
#: After the poll's deadline: the execute call and one last results read (each at most the client's 25 s deadline).
SHUFFLE_END_MARGIN_SECONDS = 60
#: The engine's time limit for a Shuffle block (R17): never shorter than the block's own path, so the block always
#: settles itself (its own fixed texts, its execution id) before the engine stops waiting.
SHUFFLE_BLOCK_TIMEOUT = SHUFFLE_SETUP_SECONDS + SHUFFLE_RUN_TIMEOUT + SHUFFLE_END_MARGIN_SECONDS

#: SH3: a Shuffle environment (runner) name CoPilot accepts in a block (no control character).
ENVIRONMENT_NAME = re.compile(r"[^\x00-\x1f\x7f]{1,128}")
#: SH3: an on-premises runner whose last checkin is at most this old (seconds) reads as online.
ONLINE_WINDOW_SECONDS = 300
#: SH3: how long CoPilot remembers that Shuffle refused a run for an org's app-run limit (seconds).
RUNS_BLOCKED_SECONDS = 900

# --- fixed texts (never Shuffle's own wording) -------------------------------------------------------------------
NOT_CONFIGURED = "Shuffle is not configured in CoPilot"
NOT_MAPPED = "No Shuffle organization is mapped to this customer"
MULTI_MAPPED = "More than one Shuffle organization is mapped to this customer"
UNREACHABLE = "Shuffle could not be reached"
KEY_REJECTED = "Shuffle rejected CoPilot's credentials"
BAD_ANSWER = "Shuffle answered, but CoPilot could not read the answer"
TIMEOUT = "Shuffle did not answer in time"
NOT_FOUND = "Shuffle does not know this item"
REFUSED = "Shuffle refused the request"
HARD_LIMIT = "Shuffle refused the run: the organization's app-run limit is reached"
RUN_TIMEOUT = "The Shuffle run did not finish in time"
RUN_TIMEOUT_MAY_HAVE_RUN = "The Shuffle run did not finish in time; it may have run, so check Shuffle before running it again"
#: SB-15: a write or change workflow parked at a User Input step (Shuffle's execution status ``WAITING``): the steps
#: before it ran, the rest runs once someone answers it in Shuffle. CoPilot stops waiting at once (no deadline wait).
RUN_WAITING_INPUT = (
    "The Shuffle workflow is waiting for someone to answer a User Input step in Shuffle; CoPilot didn't answer it and stopped waiting"
)
#: SB-15: a read workflow that reached a User Input step (it changed in Shuffle since its risk was read, or a subflow
#: asks): a read never waits for a person to release more steps, so Shuffle is asked to stop the run.
RUN_WAITING_INPUT_READ = (
    "This Shuffle read workflow stopped at a User Input step, which a read never should; CoPilot didn't answer it and "
    "asked Shuffle to stop the run"
)
SEND_UNCONFIRMED = "Shuffle did not confirm the run started; it may have run, so check Shuffle before running it again"
RUN_FAILED = "The Shuffle run failed"
STEP_FAILED = "A step of the Shuffle run did not succeed"
UNEXPECTED_STEPS = "The Shuffle run did not run exactly the expected step"
TAMPERED = (
    "CoPilot's helper workflow for this action was changed in Shuffle, so it was not run; delete it in Shuffle to have "
    "CoPilot create it again"
)
RISK_NEEDS_WRITE = (
    "Shuffle now marks this action or workflow as writing, so a read-only block can't run it; use the write block of " "the same kind"
)
RISK_NEEDS_CHANGE = (
    "Shuffle now marks this action or workflow as destructive, so it needs the destructive block of the same kind, "
    "which waits for approval"
)
NEEDS_CUSTOMER = "Launch from an alert (or with a customer) to use Shuffle"
UNKNOWN_ACTION = "This Shuffle action is not offered to this customer"
UNKNOWN_WORKFLOW = "This Shuffle workflow is not one of this customer's"
NO_APP_OR_ACTION = "Choose a Shuffle app and action"
NO_WORKFLOW = "Choose a Shuffle workflow"
CREDENTIAL_INVALID = "This credential is not one of this customer's for this app"
CREDENTIAL_REQUIRED = "Choose which saved Shuffle credential this action uses"
CREDENTIAL_NONE = "This Shuffle app needs a saved credential, and none is set up in this customer's Shuffle organization"
ARGS_NOT_OBJECT = "The arguments must be a JSON object"
ARG_UNKNOWN = "An argument is not one of this action's inputs"
ARG_MISSING = "A required argument of this action is not set"
ARG_TOO_LARGE = "The arguments are too large"
ARG_TEMPLATE = "An argument holds Shuffle template syntax, which CoPilot does not pass on"
NO_ACCESS = "You do not have access to this customer"
BUSY = "Shuffle is busy with this organization's other runs, so this run was not sent; run it again later"
NOT_SENT_TIMEOUT = "Shuffle did not answer in time while CoPilot prepared the run, so it was not sent"
CATALOGUE_UNREAD = "Shuffle could not list this app's actions just now, so nothing was run; try again later"
#: SB-25: the app is listed but CoPilot didn't read its actions (the org has more apps than CoPilot reads actions for at
#: once): nothing is guessed, nothing run.
CATALOGUE_ACTIONS_UNREAD = (
    "CoPilot didn't read this app's actions (this customer's Shuffle organization has more apps, or larger ones, than "
    "CoPilot reads actions for at once, or answered too slowly), so nothing was run"
)
# --- SH3 ---
ENVIRONMENT_UNKNOWN = "This Shuffle runner (environment) is not one of this customer's, or it is archived"
CHECK_FAILED_ACTION = "Couldn't check the Shuffle action; try again"
CHECK_FAILED_WORKFLOW = "Couldn't check the Shuffle workflow; try again"
RUNS_BLOCKED = "Shuffle is refusing runs: the organization's app-run limit is reached"
#: SB-4: an approval refused while the org's app runs are known used up (``RUNS_BLOCKED_CODE``, 409; nothing spent).
RUNS_BLOCKED_NOT_APPROVED = (
    RUNS_BLOCKED + ", so this was not approved and nothing ran; approve it again once Shuffle accepts runs, or deny it"
)
#: SB-4: Shuffle answered an execute with a 429 (not its app-run limit): the run was refused before it started.
RATE_LIMITED = "Shuffle is rate-limiting this organization; the run was not sent"
#: SB-8: Shuffle answered the credential re-check (``GET /apps/authentication``) with a 429: nothing was re-read or changed.
CREDENTIALS_RATE_LIMITED = "Shuffle is rate-limiting this organization, so the credentials were not re-checked; try again shortly"
#: SB-8: the credential re-check's answers (a fresh read, or the one made moments ago served again).
CREDENTIALS_RECHECKED = "Credentials re-checked in Shuffle"
CREDENTIALS_RECHECK_CACHED = (
    "Shuffle was asked less than 30 seconds ago, so this is that answer; a credential saved since then shows at the next " "re-check"
)
CHANGED_SINCE_APPROVAL = (
    "The Shuffle action or workflow changed after it was approved, so nothing was sent; re-launch the playbook to approve it "
    "as it is now"
)
TARGET_GONE_ACTION = (
    "The Shuffle action changed since this was queued (gone, no longer offered, its credential or runner gone, or another "
    "organization). Nothing ran."
)
TARGET_GONE_WORKFLOW = (
    "The Shuffle workflow changed since this was queued (gone, no longer one of this customer's, or another organization). " "Nothing ran."
)
# --- SH7b: a block resolved from a tool category (``category:`` + ``label:``) ---
TARGET_GONE_CATEGORY = (
    "The Shuffle action changed since this was queued: this customer's tool chosen for the block's category, or its one "
    "action for the block's label, is no longer the one queued (another tool chosen, the label moved or now on several "
    "actions), or the action is gone, no longer offered, or its credential or runner gone. Nothing ran."
)
CHANGED_SINCE_APPROVAL_CATEGORY = (
    "This customer's tool chosen for the block's category, or its action for the block's label, changed after it was "
    "approved (or the action itself changed), so nothing was sent; re-launch the playbook to approve it as it is now"
)
# --- CF-B1: an app refused the request inside a step Shuffle calls a success (``vendor_refused_text``) ---
VENDOR_REFUSED_ACTION = "Shuffle ran the action but the app refused it"
VENDOR_REFUSED_WORKFLOW = "Shuffle ran the workflow but an app refused one of its steps"
#: CF-B1: the status a step Shuffle called a success reads in a block's steps when its result says the app refused it.
APP_ERROR_STATUS = "APP ERROR"
#: SB-2: a read or write workflow whose steps send an argument fetched (untrusted) data fills to a destination (an http
#: ``url``, a mail's ``to``...), or put such a value with a quote inside a JSON parameter (where it could add a key).
WORKFLOW_DEST_UNTRUSTED = (
    "An untrusted value would choose where this Shuffle workflow sends data; bind a literal or a trusted value to that argument"
)
#: SB-2: a read or write workflow that sends its whole argument, or another step's output or a variable while it reads
#: the argument, to a destination: any argument fetched data fills may then choose it, so none may be.
WORKFLOW_ALL_ARGS_TO_DEST = (
    "This Shuffle workflow sends its whole argument, or another step's output, to a destination, so no fetched value may be "
    "bound to any of its arguments"
)
#: SB-2: a fetched value holding a quote or backslash that a step of a read or write workflow puts inside a JSON
#: parameter, where it could close the string and add a field (a recipient, a URL).
WORKFLOW_JSON_UNSAFE_VALUE = (
    "A fetched value holds a quote or backslash and this Shuffle workflow puts it inside JSON, where it could add a field; "
    "bind a trusted value or clean it first"
)
#: SB-2: why a workflow is a change beyond its steps' actions (``workflow_risk_reasons``).
RISK_REASON_TEMPLATE_CODE = "A step, condition, trigger or variable runs Shuffle template code"
RISK_REASON_UNREADABLE = "The workflow is too large for CoPilot to read every step"
#: SB-15: a workflow with a User Input trigger is a change (it is not in ``PLAIN_TRIGGERS``); this says why.
RISK_REASON_USER_INPUT = "A User Input trigger pauses the workflow until someone answers it in Shuffle, which CoPilot can't see or answer"
#: SB-2: the last line of a workflow's routes when more were found than are kept (``MAX_FLOW_ROUTES``).
DEST_MORE_ROUTES = "more routes not shown"

# --- SB-1: one customer per Shuffle organization ---
#: SB-1: the customer's Shuffle org is shared with another customer (another customer's mapping names it, or it is the
#: Shuffle connector's own parent org), so CoPilot uses nothing of it for this customer.
SHARED_ORG = "This customer's Shuffle organization is shared with other customers, so CoPilot won't use it for this customer"
#: SB-1: with ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` a shared org's workflows are still never listed or run.
SHARED_ORG_WORKFLOWS = (
    "This customer's Shuffle organization is shared with other customers, so CoPilot won't list or run its workflows for " "this customer"
)
#: SB-1: with ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``, an action with no runner named runs on Shuffle Cloud only. The
#: builder's runner list shows a shared org's cloud runners only, so the remedy is an admin's, not the analyst's.
SHARED_ORG_NO_CLOUD = (
    "This customer's Shuffle organization is shared with other customers and has no Shuffle Cloud runner, so CoPilot won't "
    "run its actions; an admin can add a Shuffle Cloud runner to it or give this customer a Shuffle organization of its own"
)
#: SB-1: with ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``, an action whose app needs a credential runs only with one the block
#: names: the org's credentials may be another customer's, so CoPilot never picks "the app's only one" for it.
SHARED_ORG_CREDENTIAL = (
    "This customer's Shuffle organization is shared with other customers, so CoPilot won't choose a credential for this "
    "action; pick one in the block"
)
#: SB-22: with ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``, an action block naming ``category:`` is refused: the org's chosen
#: tool per category is the whole org's, so on a shared org it may name another customer's EDR or ticketing app. The
#: org's per-category choices are never read for it, at launch, in the catalogue or when the block runs.
SHARED_ORG_CATEGORY = (
    "This customer's Shuffle organization is shared with other customers, so CoPilot won't use its tool choice per "
    "category for this customer; pick the app and action in the block"
)
#: SB-1: what ``/shuffle/status`` says of a shared org CoPilot uses under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``.
SHARED_ORG_ALLOWED = (
    "This customer's Shuffle organization is shared with other customers: CoPilot runs its apps on Shuffle Cloud, or on a "
    "runner a block names, and never its workflows"
)
#: SB-14: Shuffle couldn't be asked (or gave no usable answer) whether the customer's org has sub-organizations, and
#: CoPilot has no recent verdict to go on, so it uses nothing of the org for now (fail closed; retryable).
ORG_FAMILY_UNKNOWN = (
    "CoPilot couldn't confirm that this customer's Shuffle organization has no sub-organizations, so it won't use it right "
    "now; try again shortly"
)
#: SB-14: Shuffle says the customer's org has sub-organizations (an MSSP parent), so CoPilot treats it as shared. Its own
#: text, since no other customer's mapping names the org: the remedy is to map the customer to one of its sub-orgs.
SHARED_ORG_SUBORGS = (
    "This customer's Shuffle organization has sub-organizations, whose runners, credentials and workflows may serve other "
    "customers, so CoPilot won't use it for this customer; map this customer to one of its sub-organizations"
)
#: SB-14: what ``/shuffle/status`` says of an org with sub-organizations CoPilot uses under
#: ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``.
SHARED_ORG_SUBORGS_ALLOWED = (
    "This customer's Shuffle organization has sub-organizations, which may serve other customers: CoPilot runs its apps on "
    "Shuffle Cloud, or on a runner a block names, and never its workflows"
)
#: SB-14: under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``, Shuffle couldn't say whether the org has sub-organizations, so
#: the builder's reads treat it as shared for now (a run-time block, an approval or an app change waits instead).
SHARED_ORG_UNCONFIRMED_ALLOWED = (
    "CoPilot couldn't confirm that this customer's Shuffle organization has no sub-organizations, so for now it treats it "
    "as shared: it runs its apps on Shuffle Cloud, or on a runner a block names, and never its workflows"
)
#: SB-1: the issue and refusal code of a shared org.
SHARED_ORG_CODE = "shuffle_org_shared"
#: SB-4: the issue and refusal code of an org whose app runs are known used up (``RUNS_BLOCKED``).
RUNS_BLOCKED_CODE = "shuffle_runs_blocked"

# --- SB-3: the Shuffle run recorded as it starts, and a "may have run" block settled from Shuffle's own record ---
#: The key of a Shuffle block's node-row data holding its run's start record (``start_record``): written the moment
#: Shuffle confirms the run started, so a restart, a timeout or a cancel still leaves the execution to look up.
SHUFFLE_RUN_KEY = "shuffle_run"
#: The key of a block's data saying it was settled from Shuffle's record: who checked, when, what Shuffle said.
SHUFFLE_OUTCOME_KEY = "shuffle_outcome"
#: The key of a block's data noting a check found Shuffle's record final but only partly done (``RECORD_FINAL_PARTIAL``):
#: who checked, when, what Shuffle said. The block's status is unchanged; it is only no longer offered for a check.
SHUFFLE_CHECKED_KEY = "shuffle_checked"
NOT_A_SHUFFLE_BLOCK = "This is not a Shuffle block, so there is no Shuffle run to check"
NO_EXECUTION_RECORDED = "CoPilot has no record of this block's Shuffle run starting, so it can't check it in Shuffle"
OUTCOME_ALREADY_SETTLED = "This block's outcome is already settled, so there is nothing to check in Shuffle"
OUTCOME_BUSY = "This block is already being checked in Shuffle"
OUTCOME_ORG_CHANGED = "This customer's Shuffle organization changed since the run, so CoPilot won't read it"
OUTCOME_STILL_FINISHING = "This block is still finishing in the background; check it once it has stopped"
OUTCOME_RUN_FAILED = "This run is 'failed', so its blocks can't be checked"
OUTCOME_RUN_CANCELLED = "This run was cancelled, so its blocks can't be settled"
CANT_TELL_YET = "Shuffle can't tell yet"
RECORDED_FAILED = "Shuffle's record shows the run ended without any step succeeding"
OUTCOME_SETTLED_OK = "Shuffle's record shows the run finished; the blocks after it were judged again"
OUTCOME_SETTLED_FAILED = "Shuffle's record shows the run failed before any step succeeded; its failure path runs"
#: A settled failure of a block with no failure edge: what reads it is judged again as after a failure.
OUTCOME_SETTLED_FAILED_NO_PATH = (
    "Shuffle's record shows the run failed before any step succeeded; it has no failure path, so the blocks after it were "
    "judged again as after a failure"
)
#: A settled failure of a block CoPilot can't place in the run's saved graph (a sub-playbook's block).
OUTCOME_SETTLED_FAILED_JUDGED = "Shuffle's record shows the run failed before any step succeeded; the blocks after it were judged again"
#: Shuffle's record (or the block's own data) shows a final run that was only partly done (a failed or refused step, other
#: steps than the helper's one, a failed run with a step done): Shuffle's record can never settle it, so CoPilot stops
#: offering the check.
RECORD_FINAL_PARTIAL = (
    "Shuffle's record shows this run ended with only some of it done, so CoPilot can't settle the block from it; check in "
    "Shuffle what it did"
)
#: No execution of this org and workflow with the recorded id in the pages CoPilot reads.
RECORD_NOT_FOUND = "CoPilot couldn't find this run in Shuffle's recent executions, so Shuffle can't tell yet"
#: The same block was checked in Shuffle less than ``CHECK_COOLDOWN_SECONDS`` ago.
CHECKED_MOMENTS_AGO = "This block was checked in Shuffle moments ago; check it again in a minute"
#: Another check is reading Shuffle's records right now (one at a time per process).
OUTCOME_READS_BUSY = "Another block is being checked in Shuffle right now; try again in a moment"
OUTCOME_OK_SUFFIX = " (from Shuffle's record)"
#: SB-15: a check whose record still reads ``WAITING`` (a User Input step nobody answered yet): nothing changes.
OUTCOME_STILL_WAITING = (
    "Shuffle's record shows the run is still waiting for someone to answer a User Input step in Shuffle; check it again "
    "once it is answered"
)
#: SB-15: the key of a write or change block's data saying its run is parked at a User Input step in Shuffle nobody had
#: answered (``True``). The row is ``interrupted`` (its downstream waits): SB-3's check in Shuffle settles it once someone
#: answers there, and R18's Skip is the manual way out (never Re-run: ``waiting_for_input``).
SHUFFLE_WAITING_KEY = "shuffle_waiting"
#: SB-15: the key of a read block's data saying its run reached a User Input step and CoPilot asked Shuffle to stop it
#: (``True``). A read never waits for a person, so this one is not waiting: it is an ``error`` (``RUN_WAITING_INPUT_READ``).
SHUFFLE_STOPPED_AT_INPUT_KEY = "shuffle_stopped_at_input"
#: SB-15: the summary of a write or change block parked at a User Input step.
WAITING_INPUT_SUMMARY = "The Shuffle run is waiting for someone to answer a User Input step in Shuffle"
#: SB-15: why a block behind a write or change parked at a User Input step hasn't run (yet): it is judged again once SB-3's
#: check in Shuffle settles the upstream block.
WAITING_INPUT_SKIP = "Skipped for now: an upstream Shuffle workflow is waiting for someone to answer a User Input step in Shuffle"
#: SB-15: the 409 of a Re-run asked for a block whose Shuffle run still waits at a User Input step (a second run would
#: start while the first one still waits for its answer).
RERUN_WHILE_WAITING = (
    "This block's Shuffle run is still waiting for someone to answer a User Input step in Shuffle, so it can't be run "
    "again; answer it in Shuffle and check the block in Shuffle, or skip it"
)

#: Every text a Shuffle block's error may be (tests check each one is safe to show).
FIXED_TEXTS: Tuple[str, ...] = (
    NOT_CONFIGURED,
    NOT_MAPPED,
    MULTI_MAPPED,
    UNREACHABLE,
    KEY_REJECTED,
    BAD_ANSWER,
    TIMEOUT,
    NOT_FOUND,
    REFUSED,
    HARD_LIMIT,
    RUN_TIMEOUT,
    RUN_TIMEOUT_MAY_HAVE_RUN,
    SEND_UNCONFIRMED,
    RUN_FAILED,
    STEP_FAILED,
    UNEXPECTED_STEPS,
    TAMPERED,
    RISK_NEEDS_WRITE,
    RISK_NEEDS_CHANGE,
    NEEDS_CUSTOMER,
    UNKNOWN_ACTION,
    UNKNOWN_WORKFLOW,
    NO_APP_OR_ACTION,
    NO_WORKFLOW,
    CREDENTIAL_INVALID,
    CREDENTIAL_REQUIRED,
    CREDENTIAL_NONE,
    ARGS_NOT_OBJECT,
    ARG_UNKNOWN,
    ARG_MISSING,
    ARG_TOO_LARGE,
    ARG_TEMPLATE,
    NO_ACCESS,
    BUSY,
    NOT_SENT_TIMEOUT,
    CATALOGUE_UNREAD,
    CATALOGUE_ACTIONS_UNREAD,
    ENVIRONMENT_UNKNOWN,
    CHECK_FAILED_ACTION,
    CHECK_FAILED_WORKFLOW,
    RUNS_BLOCKED,
    CHANGED_SINCE_APPROVAL,
    TARGET_GONE_ACTION,
    TARGET_GONE_WORKFLOW,
    VENDOR_REFUSED_ACTION,
    VENDOR_REFUSED_WORKFLOW,
    TARGET_GONE_CATEGORY,
    CHANGED_SINCE_APPROVAL_CATEGORY,
    WORKFLOW_DEST_UNTRUSTED,
    WORKFLOW_ALL_ARGS_TO_DEST,
    WORKFLOW_JSON_UNSAFE_VALUE,
    SHARED_ORG,
    SHARED_ORG_WORKFLOWS,
    SHARED_ORG_NO_CLOUD,
    SHARED_ORG_CREDENTIAL,
    SHARED_ORG_ALLOWED,
    ORG_FAMILY_UNKNOWN,
    SHARED_ORG_SUBORGS,
    SHARED_ORG_SUBORGS_ALLOWED,
    SHARED_ORG_UNCONFIRMED_ALLOWED,
    RUNS_BLOCKED_NOT_APPROVED,
    RATE_LIMITED,
    NOT_A_SHUFFLE_BLOCK,
    NO_EXECUTION_RECORDED,
    OUTCOME_ALREADY_SETTLED,
    OUTCOME_BUSY,
    OUTCOME_ORG_CHANGED,
    OUTCOME_STILL_FINISHING,
    OUTCOME_RUN_FAILED,
    OUTCOME_RUN_CANCELLED,
    CANT_TELL_YET,
    RECORDED_FAILED,
    OUTCOME_SETTLED_OK,
    OUTCOME_SETTLED_FAILED,
    OUTCOME_SETTLED_FAILED_NO_PATH,
    OUTCOME_SETTLED_FAILED_JUDGED,
    RECORD_FINAL_PARTIAL,
    RECORD_NOT_FOUND,
    CHECKED_MOMENTS_AGO,
    OUTCOME_READS_BUSY,
    CREDENTIALS_RATE_LIMITED,
    CREDENTIALS_RECHECKED,
    CREDENTIALS_RECHECK_CACHED,
)


def name_ref(value: Any) -> Optional[str]:
    """SH5: the name a ``name:<exact name>`` reference names (``""`` for ``name:`` alone), or ``None`` when ``value`` is
    not such a reference (a real id, a binding, anything else). Pure."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text.startswith(NAME_REF_PREFIX):
        return None
    return text[len(NAME_REF_PREFIX) :]


def version_key(version: Any) -> Tuple[int, ...]:
    """SH5: an app version as numbers, for "the newest version" (``1.10.0`` after ``1.9.0``; no number at all sorts
    first). Pure."""
    return tuple(int(p[:12]) for p in re.findall(r"\d+", str(version or "")[:64])[:8])


# --- SH7b: "any tool" references (Shuffle's category and action label, resolved like ``name:``) ---------------------
#: An action block names "this customer's <Category> tool" with ``app_id = "category:<Category>"`` and the action it
#: runs with ``action = "label:<Label>"``. Both are resolved once, at ``/validate`` and the launch gate, to the app the
#: customer's Shuffle chose for that category (``GET /apps/frameworkConfiguration``) and its one action whose
#: ``category_label`` is that label (``services.shuffle_catalogue.resolve_category_ref``). The launch stores the real app
#: id and action, plus ``category_ref`` (``"edr/isolate host"``), a launch-only literal the approval re-resolves with.
CATEGORY_REF_PREFIX = "category:"
LABEL_REF_PREFIX = "label:"
#: The launch-only input naming what a resolved block was resolved from (never accepted in an authored graph).
CATEGORY_REF_INPUT = "category_ref"
#: The one argument a category block may bind without knowing the vendor's input name (``arg._value``): renamed at
#: resolution to the resolved action's one input that takes it (``pick_value_param``).
VALUE_ARG = "_value"
#: A label as a reference may write it (Shuffle's labels: letters, digits, spaces, ``_`` and ``-``).
CATEGORY_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,63}")
_LABEL_SEPARATORS = re.compile(r"[\s_-]+")
#: The categories CoPilot accepts, keyed as ``frameworkConfiguration`` keys them, in its order: (display name, the labels
#: Shuffle's ``GET /apps/categories`` lists for it). Shuffle's ``ai`` category is deliberately absent (no AI features), and
#: so are ``Run script`` (code) and ``app_validation``. ``email`` has no labels in Shuffle's vocabulary.
CATEGORIES: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "siem": ("SIEM", ("Search", "List Alerts", "Close Alert", "Create detection", "Add to lookup list")),
    "communication": ("Communication", ("List Messages", "Send Message", "Get Message", "Search messages")),
    "assets": ("Assets", ("List Assets", "Get Asset", "Search Assets", "Search Users", "Search endpoints", "Search vulnerabilities")),
    "cases": ("Cases", ("Create ticket", "List tickets", "Get ticket", "Close ticket", "Add comment", "Update ticket")),
    "network": ("Network", ("Get Rules", "Allow IP", "Block IP")),
    "intel": ("Intel", ("Get IOC", "Search IOC", "Create IOC", "Update IOC", "Delete IOC")),
    "edr": ("EDR", ("List Alerts", "Close Alert", "Create detection", "Block hash", "Search Hosts", "Isolate host", "Unisolate host")),
    "iam": ("IAM", ("Reset Password", "Enable user", "Disable user", "Get Identity", "Get Asset", "Search Identity")),
    "email": ("Email", ()),
    "other": (
        "Other",
        (
            "Update Info",
            "Get Info",
            "Get Status",
            "Get Version",
            "Get Health",
            "Get Config",
            "Get Configs",
            "Get Configs by type",
            "Get Configs by name",
        ),
    ),
}
#: Other names a category goes by (Shuffle's ``/apps/categories`` calls the EDR category "Eradication").
CATEGORY_ALIASES: Dict[str, str] = {"eradication": "edr"}
#: The most labels an action keeps, and labels that never name what an action does.
MAX_ACTION_LABELS = 20
_IGNORED_LABELS: FrozenSet[str] = frozenset({"app validation", "run script"})
#: The most value-input candidates a ``shuffle_category_value_input`` message names.
MAX_VALUE_CANDIDATES_SHOWN = 8
#: The marker ``project_framework`` keeps (and ``ShuffleClient.framework_configuration`` answers) for a Shuffle that has no
#: per-category tool choice at all (its ``frameworkConfiguration`` is a 404), told apart from one with nothing chosen.
FRAMEWORK_UNSUPPORTED = "_unsupported"


def norm_label(text: Any) -> str:
    """A category label as compared: case folded, runs of spaces, ``_`` and ``-`` one space (Shuffle writes
    ``create_ticket`` and ``Create ticket`` for one label). Pure."""
    if not isinstance(text, str):
        return ""
    return _LABEL_SEPARATORS.sub(" ", text[:256]).strip().casefold()


def category_ref(value: Any) -> Optional[str]:
    """The category a ``category:<Category>`` reference names (stripped; ``""`` for the prefix alone), or ``None`` when
    ``value`` is not such a reference. Pure."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text.startswith(CATEGORY_REF_PREFIX):
        return None
    return text[len(CATEGORY_REF_PREFIX) :].strip()


def category_key(text: Any) -> Optional[str]:
    """The ``CATEGORIES`` key ``text`` names (its key or display name, any case, or an alias), or ``None``. Pure."""
    if not isinstance(text, str) or len(text) > 64:
        return None
    folded = text.strip().casefold()
    if folded in CATEGORIES:
        return folded
    if folded in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[folded]
    for key, (display, _labels) in CATEGORIES.items():
        if display.casefold() == folded:
            return key
    return None


def label_ref(value: Any) -> Optional[str]:
    """The normalised label a ``label:<Label>`` reference names (``norm_label``), or ``None`` when ``value`` is not one
    or the label is not plain (``CATEGORY_LABEL``). Pure."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text.startswith(LABEL_REF_PREFIX):
        return None
    label = text[len(LABEL_REF_PREFIX) :].strip()
    if not CATEGORY_LABEL.fullmatch(label):
        return None
    return norm_label(label) or None


def is_category_ref(app_value: Any) -> bool:
    """Whether an action block's ``app_id`` is a ``category:`` reference. Pure."""
    return category_ref(app_value) is not None


def category_ref_value(key: str, label: str) -> str:
    """The launch-only ``category_ref`` literal: ``<key>/<normalised label>`` (``edr/isolate host``). Pure."""
    return f"{key}/{norm_label(label)}"


def split_category_ref(value: Any) -> Optional[Tuple[str, str]]:
    """``(key, normalised label)`` from a ``category_ref`` literal, or ``None`` when it isn't one. Pure."""
    if not isinstance(value, str) or value.count("/") != 1:
        return None
    key, label = value.split("/")
    if key not in CATEGORIES or not CATEGORY_LABEL.fullmatch(label) or norm_label(label) != label:
        return None
    return key, label


def category_name(key: str) -> str:
    """A category's display name (``EDR``)."""
    return CATEGORIES[key][0] if key in CATEGORIES else "chosen"


def label_display(key: str, label: str) -> str:
    """How a normalised label reads: Shuffle's own wording when the category lists it (``Isolate host``), else the label
    with its first letter capitalised. Pure."""
    for known in CATEGORIES.get(key, ("", ()))[1]:
        if norm_label(known) == label:
            return known
    return label[:1].upper() + label[1:]


def category_display(key: str, label: str) -> str:
    """``EDR · Isolate host``: what a category block is, as the approval card names it. Pure."""
    return f"{category_name(key)} · {label_display(key, label)}"


def project_framework(raw: Any) -> Dict[str, Tuple[str, str]]:
    """Shuffle's ``frameworkConfiguration`` as ``{category key: (app id, app name)}``: only ``CATEGORIES`` keys, an id
    that is a Shuffle id, the name cleaned; a category with no app chosen (empty id) left out. A Shuffle without the
    feature (``{FRAMEWORK_UNSUPPORTED: True}``) is ``{FRAMEWORK_UNSUPPORTED: ("", "")}``: nothing chosen, said so. Pure."""
    out: Dict[str, Tuple[str, str]] = {}
    if not isinstance(raw, dict):
        return out
    if raw.get(FRAMEWORK_UNSUPPORTED) is True:
        return {FRAMEWORK_UNSUPPORTED: ("", "")}
    for key in CATEGORIES:
        entry = raw.get(key)
        if not isinstance(entry, dict):
            continue
        app_id = entry.get("id")
        if not isinstance(app_id, str) or not SHUFFLE_ID.fullmatch(app_id):
            continue
        out[key] = (app_id, clean(entry.get("name"), NAME_MAX))
    return out


def action_labels(raw_actions: Any) -> Dict[str, FrozenSet[str]]:
    """Each action name -> its normalised ``category_label``s, the union over every action of that name (an app may list a
    name twice with different labels). At most ``MAX_ACTION_LABELS`` each; labels that aren't plain, or name no
    capability (``app_validation``), are left out. Pure."""
    out: Dict[str, set] = {}
    for action in raw_actions if isinstance(raw_actions, list) else []:
        if not isinstance(action, dict) or not isinstance(action.get("name"), str):
            continue
        held = out.setdefault(action["name"], set())
        labels = action.get("category_label")
        for label in labels if isinstance(labels, list) else []:
            if len(held) >= MAX_ACTION_LABELS:
                break
            normal = norm_label(clean(label, 64) if isinstance(label, str) else "")
            if normal and normal not in _IGNORED_LABELS and CATEGORY_LABEL.fullmatch(normal):
                held.add(normal)
    return {name: frozenset(labels) for name, labels in out.items()}


def pick_category_app(chosen: Optional[Tuple[str, str]], apps: List[Tuple[str, str, str]]) -> Optional[str]:
    """Which of the org's ``apps`` (``(id, name, version)``) a category's chosen app ``(id, name)`` is: the id itself when
    the org has it, else the newest version (``version_key``) of an app with exactly that name. Two at the newest version,
    none, or nothing chosen: ``None``. Pure."""
    if not chosen:
        return None
    chosen_id, chosen_name = chosen
    if any(app_id == chosen_id for app_id, _name, _version in apps):
        return chosen_id
    matches = [(version_key(version), app_id) for app_id, name, version in apps if chosen_name and name == chosen_name]
    if not matches:
        return None
    matches.sort(key=lambda m: m[0], reverse=True)
    if len(matches) > 1 and matches[0][0] == matches[1][0]:
        return None
    return matches[0][1]


def pick_value_param(params: List[str], required: List[str], defaults: Dict[str, Any], given: Any) -> Tuple[Optional[str], List[str]]:
    """Which input of the resolved action ``arg._value`` fills: its required inputs not otherwise named (``given``) and
    without a default, else (none) its inputs not otherwise named. ``(name, [name])`` when exactly one, else ``(None,
    candidates)``. Pure."""
    taken = set(given or ())
    candidates = [r for r in required if r in params and r not in taken and not defaults.get(r)]
    if not candidates:
        candidates = [p for p in params if p not in taken]
    if len(candidates) == 1:
        return candidates[0], candidates
    return None, candidates


def risk_refusal(required: Optional[str]) -> str:
    """The fixed text for a block weaker than Shuffle's ``required`` risk: it names the kind of block that is needed."""
    return RISK_NEEDS_WRITE if required == "write" else RISK_NEEDS_CHANGE


def risk_issue_code(required: Optional[str]) -> str:
    """The validation code for a block weaker than Shuffle's ``required`` risk: ``shuffle_risk_needs_write`` or
    ``shuffle_risk_needs_change`` (the kind of block the analyst must switch to)."""
    return "shuffle_risk_needs_write" if required == "write" else "shuffle_risk_needs_change"


# --- block types ---------------------------------------------------------------------------------------------------


def risk_of_block_type(type_name: str) -> Optional[str]:
    """The risk a Shuffle block type declares (``read``/``write``/``change``), or ``None`` for any other type. SB-5: a
    datastore block's too (``DATASTORE_RISK``)."""
    for (_kind, risk), name in BLOCK_TYPE.items():
        if name == type_name:
            return risk
    return DATASTORE_RISK.get(type_name)


def block_type_for(kind: str, risk: str) -> str:
    """The block type for an action (``kind="action"``) or workflow of ``risk``; an unknown risk is a change."""
    return BLOCK_TYPE[(kind, risk if risk in RISK_RANK else "change")]


def weaker(declared: Optional[str], required: Optional[str]) -> bool:
    """Whether a block declaring ``declared`` is weaker than Shuffle's ``required`` risk (an unknown one is a change)."""
    return RISK_RANK.get(declared or "", -1) < RISK_RANK.get(required or "change", RISK_RANK["change"])


def worst(risks: List[str]) -> str:
    """The riskiest of ``risks`` (an unknown value counts as a change; none at all is a change)."""
    if not risks:
        return "change"
    return max((r if r in RISK_RANK else "change" for r in risks), key=lambda r: RISK_RANK[r])


def risk_from_hints(annotations: Any) -> str:
    """Shuffle's safety hints as a CoPilot risk. ``destructiveHint: true`` wins (even beside ``readOnlyHint``); then
    ``readOnlyHint: true`` is a read; a write needs ``destructiveHint: false`` (for a tool that is not read-only MCP's
    default is destructive, so ``readOnlyHint: false`` alone is a change); nothing usable is a change."""
    if not isinstance(annotations, dict):
        return "change"
    read_only = annotations.get("readOnlyHint")
    destructive = annotations.get("destructiveHint")
    if destructive is True:
        return "change"
    if read_only is True:
        return "read"
    if destructive is False:
        return "write"
    return "change"


def hints_of(annotations: Any) -> Dict[str, Optional[bool]]:
    """The four hints as booleans (``None`` when Shuffle gave none, or not a boolean)."""
    ann = annotations if isinstance(annotations, dict) else {}

    def flag(key: str) -> Optional[bool]:
        value = ann.get(key)
        return value if isinstance(value, bool) else None

    return {
        "read_only": flag("readOnlyHint"),
        "destructive": flag("destructiveHint"),
        "idempotent": flag("idempotentHint"),
        "open_world": flag("openWorldHint"),
    }


# --- what is never offered -------------------------------------------------------------------------------------------
#: Words that make an action (by its name) or an input (by its name) a code, shell or command runner. The joined forms
#: (``runscript``, ``executecommand``...) are how an all-lowercase OpenAPI name reads; two adjacent camelCase tokens
#: joined are read too (``Invoke-Expression`` -> ``invokeexpression``). ``code`` is not here: see ``_CODE_NOUNS``.
_CODE_WORDS: FrozenSet[str] = frozenset(
    {
        "python",
        "bash",
        "shell",
        "powershell",
        "pwsh",
        "ssh",
        "curl",
        "exec",
        "eval",
        "script",
        "scripts",
        "command",
        "commands",
        "cmd",
        "javascript",
        "vbscript",
        "jscript",
        "runscript",
        "runscripts",
        "executescript",
        "execscript",
        "runcommand",
        "runcommands",
        "executecommand",
        "execcommand",
        "shellcommand",
        "runcode",
        "executecode",
        "execcode",
        "evalcode",
        "vba",
        "vbs",
        "macro",
        "macros",
        "runmacro",
        "iex",
        "invokeexpression",
        "spawn",
        "spawnprocess",
    },
)
#: Runner names caught inside any word (``executepython``, ``runpowershell``, ``invokebash``, ``executevba``).
#: ``script`` and ``code`` stay whole words only: inside a word they would catch ``description`` and ``encode``.
_CODE_SUBSTRINGS: Tuple[str, ...] = ("python", "powershell", "pwsh", "bash", "javascript", "vbscript", "vba")
#: ``code`` names code only when it is the whole name or sits beside a runner, language or source word (``code``,
#: ``sourceCode``, ``jsCode``, ``raw_code``, ``codeSnippet``): beside a noun it is an identifier (``countryCode``,
#: ``statusCode``, ``postal_code``, ``errorCode``), and an action reading one is a lookup, not a code runner.
_CODE_NOUNS: FrozenSet[str] = frozenset({"code", "codes"})
_CODE_QUALIFIERS: FrozenSet[str] = frozenset(
    {
        "python",
        "py",
        "js",
        "javascript",
        "ts",
        "typescript",
        "powershell",
        "pwsh",
        "ps",
        "ps1",
        "bash",
        "sh",
        "shell",
        "cmd",
        "bat",
        "batch",
        "vba",
        "vbs",
        "vbscript",
        "jscript",
        "lua",
        "ruby",
        "perl",
        "php",
        "golang",
        "java",
        "csharp",
        "sql",
        "source",
        "src",
        "raw",
        "inline",
        "snippet",
        "snippets",
        "script",
        "scripts",
        "run",
        "exec",
        "execute",
        "eval",
        "evaluate",
        "invoke",
        "custom",
        "program",
        "macro",
        "macros",
    },
)
#: The old split (lower case first, then on anything but a letter or a digit): ``to_recipients`` -> ``to``, ``recipients``.
_WORD_SPLIT = re.compile(r"[^a-z0-9]+")
#: The separators, before the case is lost, and the camelCase/PascalCase/digit tokens inside each part: ``toRecipients``
#: -> ``to``, ``Recipients``; ``HTTPRequest`` -> ``HTTP``, ``Request``; ``targetURLs`` -> ``target``, ``URLs``;
#: ``ip4Address`` -> ``ip``, ``4``, ``Address``.
_SEPARATORS = re.compile(r"[^A-Za-z0-9]+")
_TOKEN = re.compile(r"[A-Z]{2,}s(?![a-z])|[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
#: The most of a name the tokenizer reads (Shuffle names CoPilot passes on are at most 64 characters: ``PARAM_NAME``).
_TOKEN_SCAN_MAX = 256
#: An input name that would carry a secret: never an argument (credentials come from Shuffle's saved credentials).
SECRET_NAME = re.compile(r"(?i)(password|passwd|passphrase|secret|token|api[_-]?key|apikey|private[_-]?key|credential)")


def _tokens(name: Any) -> List[str]:
    """A name's tokens in order, lower case: split on separators first, then on camelCase/PascalCase and digit
    boundaries inside each part (``RunPowerShell`` -> ``run``, ``power``, ``shell``)."""
    out: List[str] = []
    for part in _SEPARATORS.split(str(name or "")[:_TOKEN_SCAN_MAX]):
        out.extend(t.lower() for t in _TOKEN.findall(part))
    return out


def _words(name: Any) -> List[str]:
    """A name's words: the old split (``_WORD_SPLIT``, case lost first) **and** the camelCase tokens (``_tokens``), in
    order, each once. Always a superset of the old words, so a check built on them only ever gets stricter:
    ``toRecipients`` -> ``torecipients``, ``to``, ``recipients``; ``RunPowerShell`` -> ``runpowershell``, ``run``,
    ``power``, ``shell``; ``cURL`` keeps ``curl`` (plus ``c``, ``url``); ``URLs`` -> ``urls``; ``HTTPRequest`` ->
    ``httprequest``, ``http``, ``request``."""
    text = str(name or "")
    out: List[str] = []
    seen = set()
    for word in [*_WORD_SPLIT.split(text.lower()), *_tokens(text)]:
        if word and word not in seen:
            seen.add(word)
            out.append(word)
    return out


def _is_code_name(name: Any) -> bool:
    words = _words(name)
    toks = _tokens(name)
    joined = [a + b for a, b in zip(toks, toks[1:])]
    if any(w in _CODE_WORDS or any(s in w for s in _CODE_SUBSTRINGS) for w in [*words, *joined]):
        return True
    if any(w in _CODE_NOUNS for w in words):
        others = [t for t in toks if t not in _CODE_NOUNS]
        return not others or any(t in _CODE_QUALIFIERS for t in others)
    return False


def is_code_execution(action_name: Any, property_names: Any = ()) -> bool:
    """Whether an action runs code, a shell or an arbitrary command, judged by its name and its inputs' names (a
    heuristic: ``execute_python``, ``executePython``, ``runScript``, ``RunPowerShell``, ``ExecuteVBA``,
    ``Invoke-Expression``, ``run_ssh_command``, ``curl``, an input named ``code``, ``sourceCode`` or ``pythonCode``...).
    camelCase names are split like snake_case ones; an identifier ending in ``code`` (``countryCode``, ``status_code``)
    is not code (``_CODE_NOUNS``)."""
    if _is_code_name(action_name):
        return True
    return any(_is_code_name(prop) for prop in property_names or ())


#: Where a request goes or who receives it. A read or write Shuffle block runs inline with no approval, so fetched
#: (untrusted) data may not fill such an input (``domain.taint``), or an attacker who controls an event field would pick
#: the destination of the customer's runner. ``is_destination_input`` reads an input name, by its words (``_words``:
#: snake_case, kebab-case, spaced and camelCase alike), as a destination when:
#:
#: - a word is one of ``DESTINATION_WORDS`` (http's ``url`` and ``headers``, a mail's ``to``/``cc``/``bcc``, a chat's
#:   ``channel``, a ``webhook``/``callback``/``proxy``...), except a word of ``_CONTEXT_DEST`` beside its "not a
#:   destination" neighbour: ``to`` beside a time word (``toDate``, ``date_to``: a search window), ``host``/``server``
#:   before anything but ``url``/``uri``/``address``/``port``/``ip`` (``hostName``, ``server_id``: a lookup key). Last in
#:   the name (``targetHost``, ``X-Forwarded-Host``) or alone they stay destinations;
#: - a word is one of ``DESTINATION_COMPOUNDS``, or two adjacent tokens joined are one of either set (``chatId``,
#:   ``chat_id``, ``chat id`` and ``chatid`` all read ``chatid``; ``mail_to`` reads ``mailto``): how an all-lowercase
#:   OpenAPI name reads;
#: - a word ends with one of ``_DEST_SUFFIXES`` (``webhookurl``, ``torecipients``, ``baseurl``) or starts with one of
#:   ``_DEST_PREFIXES`` (``webhookid``, ``callbackdata``). Never an affix rule on ``to`` or ``host``: it would catch
#:   ``token``, ``total``, ``topic`` and ``hostname``;
#: - in a *sending* context only (an action whose name has a ``SEND_VERBS`` word, or one CoPilot can't see:
#:   ``OPAQUE_ACTION``, a workflow), a name whose last word is a contact (``email``, ``emailAddress``, ``mail``,
#:   ``phoneNumber``; trailing container words dropped first: ``email_list``, ``emails_csv``, ``phoneNumbersCsv``), not
#:   qualified as a network or sender address (``ip_address``, ``IPv4Address``, ``macAddress``, ``from_email``).
#:
#: Left out on purpose, as alone they name what, not where: ``chat`` and ``room`` (``chat_message``), ``dest``,
#: ``destination`` and ``target`` (``dest_ip``, ``target_user``), and a bare ``email``, ``address`` or ``mail`` outside a
#: sending context (``user_email_lookup``, ``get_breaches_for_email``, ``ip_address``).
DESTINATION_WORDS: FrozenSet[str] = frozenset(
    {
        "url",
        "urls",
        "uri",
        "uris",
        "endpoint",
        "endpoints",
        "webhook",
        "webhooks",
        "server",
        "servers",
        "host",
        "hosts",
        "header",
        "headers",
        "to",
        "cc",
        "bcc",
        "recipient",
        "recipients",
        "callback",
        "callbacks",
        "channel",
        "channels",
        "proxy",
        "proxies",
    },
)
DESTINATION_COMPOUNDS: FrozenSet[str] = frozenset(
    {
        "chatid",
        "chatids",
        "channelid",
        "channelids",
        "roomid",
        "roomids",
        "mailto",
        "sendto",
        "emailto",
        "replyto",
        "toaddress",
        "toaddresses",
        "toemail",
        "toemails",
    },
)
#: Destination words judged with their neighbours (see above): the time words beside which ``to`` is a window, and the
#: words after which ``host``/``server`` still say where a request goes.
_CONTEXT_DEST: FrozenSet[str] = frozenset({"to", "host", "hosts", "server", "servers"})
_TIME_WORDS: FrozenSet[str] = frozenset(
    {
        "date",
        "dates",
        "time",
        "times",
        "timestamp",
        "timestamps",
        "datetime",
        "ts",
        "day",
        "days",
        "epoch",
        "utc",
        "iso",
        "hour",
        "hours",
        "minute",
        "minutes",
        "second",
        "seconds",
        "ms",
        "millis",
        "week",
        "month",
        "year",
        "period",
        "range",
    },
)
_HOST_DEST_NEXT: FrozenSet[str] = frozenset({"url", "urls", "uri", "uris", "address", "addresses", "addr", "port", "ports", "ip", "ips"})
_DEST_SUFFIXES: Tuple[str, ...] = ("url", "urls", "uri", "uris", "webhook", "webhooks", "recipient", "recipients")
_DEST_PREFIXES: Tuple[str, ...] = ("webhook", "recipient", "callback", "mailto")
#: A contact a message is sent to, as a name's last word (longest first, so ``email`` is found before ``mail``).
CONTACT_WORDS: Tuple[str, ...] = (
    "phonenumbers",
    "phonenumber",
    "mobilenumber",
    "addresses",
    "address",
    "emails",
    "email",
    "mails",
    "mail",
    "phones",
    "phone",
    "mobile",
    "msisdn",
)
#: Container words a list of contacts ends with (``email_list``, ``emailsCsv``): dropped before the last word is read.
_CONTAINER_WORDS: FrozenSet[str] = frozenset({"list", "lists", "csv", "array", "arr", "ids", "set"})
#: Qualifiers that make a contact-looking name a network or sender address, never a recipient. Read on the tokens,
#: their old-split words and contiguous tokens joined, so ``IPv4Address`` (``i``, ``pv``, ``4``) reads ``ipv4``.
_NOT_A_RECIPIENT: FrozenSet[str] = frozenset(
    {"ip", "ipv4", "ipv6", "ip4", "ip6", "mac", "src", "source", "local", "bind", "listen", "gateway", "memory", "from", "sender"},
)
#: Action-name words that make an action send something (``post``, ``message`` and ``email`` are not: every OpenAPI
#: action starts with ``post_``, and ``get_breaches_for_email`` is a lookup).
SEND_VERBS: FrozenSet[str] = frozenset(
    {
        "send",
        "notify",
        "forward",
        "reply",
        "invite",
        "share",
        "publish",
        "broadcast",
        "sendmail",
        "sendemail",
        "sendmessage",
        "sendsms",
        "sendnotification",
    },
)
#: The context of a block whose action CoPilot can't see (a workflow block, or an action that is not a plain name): a
#: contact input counts as a destination there (fail closed).
OPAQUE_ACTION = object()


def _is_contact(name: Any) -> bool:
    """Whether a name's last word (after any container word: ``email_list``) is a contact a message goes to (``email``,
    ``emailAddress``, ``phone_number``), not a network or sender address (``ipAddress``, ``IPv4Address``, ``mac_address``,
    ``from_email``)."""
    toks = _tokens(name)
    while toks and toks[-1] in _CONTAINER_WORDS:
        toks = toks[:-1]
    if not toks:
        return False
    if len(toks) >= 2 and toks[-1] in ("number", "numbers") and toks[-2] in ("phone", "mobile"):
        toks = toks[:-2] + [toks[-2] + toks[-1]]
    head = toks[-1]
    for base in CONTACT_WORDS:
        if head.endswith(base):
            before = toks[:-1]
            qualifiers = {*before, head[: -len(base)], *_WORD_SPLIT.split(str(name or "")[:_TOKEN_SCAN_MAX].lower())}
            for size in (2, 3, 4):
                qualifiers.update("".join(before[i : i + size]) for i in range(len(before) - size + 1))
            return not any(q in _NOT_A_RECIPIENT for q in qualifiers if q)
    return False


def _sends(action: Any) -> bool:
    if action is OPAQUE_ACTION:
        return True
    return isinstance(action, str) and any(w in SEND_VERBS for w in _words(action))


def _context_dest(word: str, previous: Optional[str], following: Optional[str]) -> bool:
    """Whether a ``_CONTEXT_DEST`` word, between ``previous`` and ``following`` (``None`` at an end), names a destination."""
    if word == "to":
        return previous not in _TIME_WORDS and following not in _TIME_WORDS
    return following is None or following in _HOST_DEST_NEXT


def _listed_dest(seq: List[str]) -> bool:
    for i, word in enumerate(seq):
        if word in _CONTEXT_DEST:
            if _context_dest(word, seq[i - 1] if i else None, seq[i + 1] if i + 1 < len(seq) else None):
                return True
        elif word in DESTINATION_WORDS or word in DESTINATION_COMPOUNDS:
            return True
    return False


def is_destination_input(name: Any, action: Any = None) -> bool:
    """Whether an input (by its name) chooses where a request goes or who receives it (see ``DESTINATION_WORDS``).
    ``action`` is the block's action name (``OPAQUE_ACTION`` when CoPilot can't see it); without one the name alone is
    judged, and a contact word (``email``) is not enough."""
    text = str(name or "")[:_TOKEN_SCAN_MAX]
    old = [w for w in _WORD_SPLIT.split(text.lower()) if w]
    toks = _tokens(text)
    if _listed_dest(old) or _listed_dest(toks):
        return True
    for word in _words(text):
        if any(word.endswith(s) and len(word) > len(s) for s in _DEST_SUFFIXES):
            return True
        if any(word.startswith(p) for p in _DEST_PREFIXES):
            return True
    for first, second in zip(toks, toks[1:]):
        joined = first + second
        if joined in DESTINATION_COMPOUNDS or (joined in DESTINATION_WORDS and joined not in _CONTEXT_DEST):
            return True
    return _sends(action) and _is_contact(text)


def action_context(action: Any) -> Any:
    """The context a Shuffle action block's inputs are judged in (``is_destination_input``): the plain action name,
    stripped, when there is one, else ``OPAQUE_ACTION`` (a contact always counts: fail closed). The engine's taint gate
    (``domain.taint._shuffle_context``) and the catalogue's ``destination_inputs`` share it."""
    if isinstance(action, str) and action.strip():
        return action.strip()
    return OPAQUE_ACTION


def destination_input_names(action: Any, names: Any) -> List[str]:
    """RB-17: which of an action's inputs say where a request goes or who receives it, judged exactly as the run judges
    an ``arg.<name>`` of a read or write block naming that action (``is_destination_input`` in ``action_context``).
    ``names`` is a list of input names or a dict keyed by them; order kept, each once; anything else gives ``[]``.
    Names only, never a value. Pure."""
    if isinstance(names, dict):
        names = list(names)
    if not isinstance(names, (list, tuple)):
        return []
    context = action_context(action)
    out: List[str] = []
    for name in names:
        if isinstance(name, str) and name not in out and is_destination_input(name, context):
            out.append(name)
    return out


def credential_valid(row: Any) -> Optional[bool]:
    """SB-8: what Shuffle says of a saved credential's validity: ``True`` when its ``validation.valid`` is true,
    ``False`` only when ``validation.valid`` is false *and* ``validation.validation_ran`` is true (Go's zero value would
    otherwise read every never-checked credential as invalid), else a top-level boolean ``valid``, else ``None`` (not
    checked, or Shuffle doesn't say). Never anything but a bool or ``None``."""
    if not isinstance(row, dict):
        return None
    validation = row.get("validation")
    if isinstance(validation, dict):
        if validation.get("valid") is True:
            return True
        if validation.get("valid") is False and validation.get("validation_ran") is True:
            return False
    top = row.get("valid")
    return top if isinstance(top, bool) else None


def clean(text: Any, limit: int) -> str:
    """Shuffle text for display: hidden and reordering characters dropped, line breaks to spaces, capped."""
    if text is None:
        return ""
    return strip_unsafe_chars(text if isinstance(text, str) else str(text), strict=True).strip()[:limit]


_SCHEMA_TYPES = ("string", "number", "integer", "boolean", "array", "object")


def _clean_scalar(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return clean(value, PROP_DESCRIPTION_MAX)
    return None


def project_input_schema(schema: Any) -> Optional[Tuple[Dict[str, Any], List[str], List[str], Dict[str, str]]]:
    """An action's JSON Schema as CoPilot passes it on: ``(schema, parameter names, required names, defaults)``, or
    ``None`` when the action can't be offered (its schema isn't an object schema, it is too large, or it requires an
    input CoPilot won't pass: a secret-named or malformed one). Each property keeps only its type, description, enum,
    default and item type."""
    if not isinstance(schema, dict):
        return None
    props = schema.get("properties", {})
    if props is None:
        props = {}
    if not isinstance(props, dict) or len(props) > MAX_SCHEMA_PROPERTIES:
        return None
    raw_required = schema.get("required") or []
    required_in = [r for r in raw_required if isinstance(r, str)] if isinstance(raw_required, list) else []
    out_props: Dict[str, Any] = {}
    defaults: Dict[str, str] = {}
    for name, spec in props.items():
        usable = isinstance(name, str) and PARAM_NAME.fullmatch(name) is not None and not SECRET_NAME.search(name)
        if not usable:
            if name in required_in:
                return None
            continue
        spec = spec if isinstance(spec, dict) else {}
        kept: Dict[str, Any] = {"type": spec.get("type") if spec.get("type") in _SCHEMA_TYPES else "string"}
        description = clean(spec.get("description"), PROP_DESCRIPTION_MAX)
        if description:
            kept["description"] = description
        enum = spec.get("enum")
        if isinstance(enum, list) and enum:
            values = [v for v in (_clean_scalar(e) for e in enum[:MAX_ENUM]) if v is not None]
            if values:
                kept["enum"] = values
        default = _clean_scalar(spec.get("default"))
        if default is not None:
            kept["default"] = default
            defaults[name] = argument_text(default)
        items = spec.get("items")
        if isinstance(items, dict) and items.get("type") in _SCHEMA_TYPES:
            kept["items"] = {"type": items["type"]}
        out_props[name] = kept
    required = [r for r in required_in if r in out_props]
    out = {"type": "object", "properties": out_props}
    if required:
        out["required"] = required
    if len(json.dumps(out, separators=(",", ":"))) > MAX_SCHEMA_BYTES:
        return None
    return out, list(out_props), required, defaults


# --- workflows --------------------------------------------------------------------------------------------------------
#: Trigger types a workflow may carry and still be judged by its actions alone (a subflow or user-input trigger runs
#: something CoPilot can't see).
PLAIN_TRIGGERS: FrozenSet[str] = frozenset({"WEBHOOK", "SCHEDULE"})
#: SB-15: Shuffle's trigger type for a User Input step (``trigger_type``, compared upper-cased).
USER_INPUT_TRIGGER = "USERINPUT"
#: SB-15: how many of a workflow's triggers ``has_user_input`` looks at.
MAX_TRIGGERS_READ = 200


def has_user_input(workflow: Any) -> bool:
    """SB-15: whether a workflow carries a User Input trigger (among its first ``MAX_TRIGGERS_READ``). Pure; never
    raises on odd input."""
    triggers = workflow.get("triggers") if isinstance(workflow, dict) else None
    if not isinstance(triggers, list):
        return False
    return any(isinstance(t, dict) and str(t.get("trigger_type") or "").upper() == USER_INPUT_TRIGGER for t in triggers[:MAX_TRIGGERS_READ])


# --- SB-2: what a workflow does with CoPilot's argument ---------------------------------------------------------------
#: CF-B1: an input that carries a whole JSON request body (an OpenAPI-generated app's ``body``): its keys say where the
#: request goes and who receives it (Outlook's ``toRecipients``, an http body's ``url``). Compared on the name
#: lower-cased with anything but letters and digits removed (``body``, ``request_body``, ``jsonBody``...).
BODY_INPUT_NAMES = frozenset({"body", "requestbody", "jsonbody", "bodyjson", "payload", "json"})
_NOT_ALNUM = re.compile(r"[^a-z0-9]+")


def is_body_input(name: Any) -> bool:
    """Whether an input's name says it carries a whole JSON request body (``BODY_INPUT_NAMES``)."""
    return isinstance(name, str) and _NOT_ALNUM.sub("", name.lower()) in BODY_INPUT_NAMES


#: How much of a workflow ``workflow_dataflow`` reads; past any of these it reads the workflow as running template code
#: (a change) it could not check (fail closed). Each cap is its own: the steps (``MAX_FLOW_STEPS`` steps of at most
#: ``MAX_FLOW_PARAMS`` parameters, ``MAX_FLOW_VALUE`` characters a value, ``MAX_FLOW_TOTAL`` in all), the elements of
#: branch conditions, trigger parameters and variables (``MAX_FLOW_LEAVES``, ``MAX_FLOW_DEPTH`` deep), and the keys and
#: strings walked inside JSON-shaped parameter values (``MAX_FLOW_JSON_NODES``).
MAX_FLOW_STEPS = 200
MAX_FLOW_PARAMS = 200
MAX_FLOW_VALUE = 128 * 1024
MAX_FLOW_TOTAL = 4 * 1024 * 1024
MAX_FLOW_DEPTH = 8
MAX_FLOW_LEAVES = 20000
MAX_FLOW_JSON_NODES = 10000
#: The most route lines a workflow's dataflow keeps (``DEST_MORE_ROUTES`` follows when there were more).
MAX_FLOW_ROUTES = 50
#: Liquid filters that run code (beside any filter whose name reads as a code runner: ``_is_code_name``).
_CODE_FILTERS: FrozenSet[str] = frozenset({"python", "exec", "execute", "eval", "shell", "bash", "powershell", "cmd", "system", "popen"})
_FILTER = re.compile(r"\|\s*([A-Za-z_]\w*)")
#: A reference to the execution argument: ``$exec`` (the whole argument), ``$exec.<key>[.<sub>...]`` (one key), or a
#: brace form (``${exec}``: read as the whole argument). The first segment, lower-cased, is the key when it is plain.
_EXEC_REF = re.compile(r"\$\{?\s*exec(?![A-Za-z0-9_])\}?((?:\.[\w#-]+)*)", re.I)
#: Any Shuffle variable reference (``$exec.ip``, ``$get_ip.body``, ``${name}``).
_ANY_REF = re.compile(r"\$\{?([A-Za-z_]\w*)\}?((?:\.[\w#-]+)*)")
_PLAIN_KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")
_NOT_WORD = re.compile(r"\W+")
#: Names Shuffle resolves as a ``$name`` reference beside the workflow's own steps, triggers and variables.
_BUILTIN_REFS: FrozenSet[str] = frozenset({"shuffle_cache"})

#: ``validate`` codes of a destination refusal (``destination_refusal``) and of the JSON warning (``json_value_at_risk``).
ISSUE_DEST_UNTRUSTED = "shuffle_workflow_untrusted_destination"
ISSUE_ALL_ARGS_TO_DEST = "shuffle_workflow_sends_whole_argument"
ISSUE_JSON_UNTRUSTED = "shuffle_workflow_json_untrusted_value"


class WorkflowDataflow(NamedTuple):
    """What a workflow does with CoPilot's execution argument, read from every step's parameter values (SB-2). Holds key
    names and fixed route lines only, never a value.

    - ``code``: a step parameter, branch condition, trigger parameter or workflow variable holds Liquid (a tag, a code
      filter, an output over the argument, or over another reference while the workflow reads the argument, an
      unterminated output) or references that could join into a tag.
    - ``over_cap``: the workflow was too large to read in full (``code`` is then true too).
    - ``dest_keys``: the argument keys (lower case) a step writes into a destination (``is_destination_input``), or into
      a JSON value's destination key, or into a body that isn't JSON.
    - ``whole_exec_to_dest``: the whole argument (``$exec``) reaches a destination: every argument value may choose it.
    - ``routes``: ``argument ip → url (step Get case)`` lines, sorted, at most ``MAX_FLOW_ROUTES`` (+ ``DEST_MORE_ROUTES``).
    - ``json_keys`` / ``json_whole``: argument keys (or the whole argument, whose JSON always holds quotes) placed inside a
      JSON-shaped parameter's non-destination value, where a value holding a quote could add a key (checked against the
      values at run time).
    - ``laundered``: another step's output or a workflow variable reaches a destination while the workflow reads the
      argument (it may carry any argument value there).
    - ``json_laundered``: the same inside a JSON-shaped parameter's non-destination value (any argument value holding a
      quote may then add a key)."""

    code: bool
    over_cap: bool
    dest_keys: FrozenSet[str]
    whole_exec_to_dest: bool
    routes: Tuple[str, ...]
    json_keys: FrozenSet[str] = frozenset()
    json_whole: bool = False
    laundered: bool = False
    json_laundered: bool = False

    @property
    def any_to_dest(self) -> bool:
        """Whether every argument value may reach a destination (the whole argument, or laundering)."""
        return self.whole_exec_to_dest or self.laundered


EMPTY_DATAFLOW = WorkflowDataflow(False, False, frozenset(), False, ())
_OVER_CAP_DATAFLOW = WorkflowDataflow(True, True, frozenset(), False, ())


class DestRefusal(NamedTuple):
    """SB-2: why fetched data may not fill a workflow's arguments: the input to point at (``arg.<key>``,
    ``execution_argument``, or ``None`` for the block itself), the run's fixed text, and the ``/validate`` code."""

    input: Optional[str]
    text: str
    issue: str


class _OverCap(Exception):
    """A workflow larger than ``workflow_dataflow`` reads."""


class _Budget:
    """How much of a workflow has been read: values' characters, generic elements (conditions, triggers, variables)
    and JSON nodes (keys and strings inside parameter values), each against its own cap."""

    __slots__ = ("total", "elements", "json_nodes")

    def __init__(self) -> None:
        self.total = 0
        self.elements = 0
        self.json_nodes = 0

    def take(self, text: str) -> None:
        if len(text) > MAX_FLOW_VALUE:
            raise _OverCap
        self.total += len(text)
        if self.total > MAX_FLOW_TOTAL:
            raise _OverCap

    def count(self) -> None:
        self.elements += 1
        if self.elements > MAX_FLOW_LEAVES:
            raise _OverCap

    def node(self) -> None:
        self.json_nodes += 1
        if self.json_nodes > MAX_FLOW_JSON_NODES:
            raise _OverCap


def _leaves(value: Any, budget: _Budget, depth: int = 0) -> List[str]:
    """Every string (keys included) in ``value``, bounded (``MAX_FLOW_DEPTH``, ``MAX_FLOW_LEAVES``, the text caps)."""
    if depth > MAX_FLOW_DEPTH:
        raise _OverCap
    budget.count()
    if isinstance(value, str):
        budget.take(value)
        return [value]
    out: List[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            out += _leaves(str(key), budget, depth)
            out += _leaves(item, budget, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            out += _leaves(item, budget, depth + 1)
    return out


def _outputs(text: str) -> Tuple[List[str], bool]:
    """The inner text of every Liquid output (``{{ ... }}``) in ``text``, and whether one is left open. Linear."""
    out: List[str] = []
    pos = 0
    while True:
        start = text.find("{{", pos)
        if start < 0:
            return out, False
        end = text.find("}}", start + 2)
        if end < 0:
            return out, True
        out.append(text[start + 2 : end])
        pos = end + 2


def _text_holds_code(text: str) -> bool:
    """Whether a value Shuffle evaluates holds Liquid that runs code, or could once CoPilot's argument is put into it: a
    tag (``{%``/``%}``), an output (``{{ }}``) with a code filter or over the argument (a value spliced there could add a
    filter), an output left open, or a reference beside a brace, ``%`` or another reference (values that join into a
    tag). Linear in the text. (An output over another reference is code only while the workflow reads the argument:
    ``_dataflow``.)"""
    if "{%" in text or "%}" in text:
        return True
    inners, left_open = _outputs(text)
    if left_open:
        return True
    for inner in inners:
        if _EXEC_REF.search(inner):
            return True
        if any(f.lower() in _CODE_FILTERS or _is_code_name(f) for f in _FILTER.findall(inner)):
            return True
    for m in _ANY_REF.finditer(text):
        before = text[m.start() - 1] if m.start() else ""
        after = text[m.end()] if m.end() < len(text) else ""
        if (before and before in "{%") or (after and after in "{%$"):
            return True
    return False


def _output_over_reference(text: str) -> bool:
    """Whether a Liquid output in ``text`` reads any reference (another step's output, a variable): a value of the
    argument echoed there could add a filter. Linear."""
    inners, left_open = _outputs(text)
    return left_open or any(_ANY_REF.search(inner) for inner in inners)


def _step_holds_code(action: Any) -> bool:
    """Whether one step's parameter values hold code (``_text_holds_code``); a step past the per-step caps does."""
    if not isinstance(action, dict):
        return False
    params = action.get("parameters")
    if not params:
        return False
    if not isinstance(params, list) or len(params) > MAX_FLOW_PARAMS:
        return True
    total = 0
    for p in params:
        if not isinstance(p, dict):
            continue
        try:
            text = argument_text(p.get("value"))
        except (RecursionError, TypeError, ValueError):
            return True
        total += len(text)
        if len(text) > MAX_FLOW_VALUE or total > MAX_FLOW_TOTAL or _text_holds_code(text):
            return True
    return False


def _exec_key(m: "re.Match[str]") -> Optional[str]:
    """The argument key an ``_EXEC_REF`` match reads (lower case), or ``None`` for the whole argument."""
    if "{" in m.group(0):
        return None
    path = m.group(1)
    first = path[1:].split(".", 1)[0] if path else ""
    return first.lower() if _PLAIN_KEY.fullmatch(first) else None


def _ref_names(value: Any) -> List[str]:
    """The ``$name`` forms a step's, trigger's or variable's name or label may be referenced by (lower case)."""
    if not isinstance(value, str) or not value.strip():
        return []
    low = value.strip().lower()
    return [n for n in {low, low.replace(" ", "_"), _NOT_WORD.sub("_", low)} if n]


class _Routes:
    """What ``workflow_dataflow`` collects while it reads the steps."""

    def __init__(self, consumes_exec: bool, names: FrozenSet[str]) -> None:
        self.consumes_exec = consumes_exec
        #: What a ``$name`` may reference: the workflow's steps, triggers and variables, and Shuffle's own names.
        self.names = names
        self.keys: set = set()
        self.whole = False
        self.laundered = False
        self.lines: set = set()
        self.json_keys: set = set()
        self.json_whole = False
        self.json_laundered = False

    def line(self, what: str, param: Any, label: str) -> None:
        self.lines.add(f"{what} → {clean(param, 64) or 'an unnamed input'} (step {label})")

    def launders(self, text: str) -> bool:
        """Whether ``text`` reads another step's output or a variable while the workflow reads the argument (that
        value may carry any argument value). A ``$name`` that names none of the workflow's steps, triggers or
        variables (an OData ``$filter``, ``$top``), or is followed by ``=`` (a query parameter), is literal text."""
        if not self.consumes_exec:
            return False
        for m in _ANY_REF.finditer(text):
            name = m.group(1).lower()
            if name == "exec" or name not in self.names:
                continue
            if m.end() < len(text) and text[m.end()] == "=":
                continue
            return True
        return False

    def destination(self, text: str, param: Any, label: str) -> None:
        """Every reference in ``text`` reaches a destination input ``param`` of the step ``label``."""
        for m in _EXEC_REF.finditer(text):
            key = _exec_key(m)
            if key is None:
                self.whole = True
                self.line("the whole argument", param, label)
            else:
                self.keys.add(key)
                self.line(f"argument {key}", param, label)
        if self.launders(text):
            self.laundered = True
            self.line("another step's output or a variable", param, label)

    def inside_json(self, text: str) -> None:
        """References in a non-destination string of a JSON value: a quote in the value could add a key there. Another
        step's output while the workflow reads the argument may carry any argument value (as ``launders``)."""
        for m in _EXEC_REF.finditer(text):
            key = _exec_key(m)
            if key is None:
                self.json_whole = True
            else:
                self.json_keys.add(key)
        if self.launders(text):
            self.json_laundered = True


class _TooDeep(Exception):
    pass


_UNPARSED = object()


def _quote_bare_refs(text: str) -> Optional[str]:
    """``text`` with every reference that sits outside a JSON string quoted (``{"n": $exec.n}`` -> ``{"n": "$exec.n"}``),
    ``None`` when there is none. Linear."""
    out: List[str] = []
    i, n, in_str, changed = 0, len(text), False, False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
        elif c == "$":
            m = _ANY_REF.match(text, i)
            if m is not None:
                out.append(json.dumps(m.group(0)))
                i = m.end()
                changed = True
                continue
        out.append(c)
        i += 1
    return "".join(out) if changed else None


def _parse_json_value(text: str) -> Any:
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        pass
    quoted = _quote_bare_refs(text)
    if quoted is None:
        return _UNPARSED
    try:
        return json.loads(quoted)
    except (ValueError, RecursionError):
        return _UNPARSED


def _json_routes(text: str, param: Any, context: Any, label: str, routes: _Routes, budget: _Budget) -> None:
    """A JSON-shaped parameter value: a reference under a destination key (or in a key) reaches a destination; one
    elsewhere is recorded for the quote check. A value that doesn't parse, or nests too deep, sends every reference to a
    destination (fail closed). Every key and string walked counts against ``MAX_FLOW_JSON_NODES`` (past it: over the
    cap, ``_OverCap``)."""
    parsed = _parse_json_value(text)
    if parsed is _UNPARSED:
        routes.destination(text, param, label)
        return

    def walk(value: Any, dest: bool, depth: int) -> None:
        if depth > MAX_RESULT_DEPTH:
            raise _TooDeep
        if isinstance(value, str):
            budget.node()
            if dest:
                routes.destination(value, param, label)
            else:
                routes.inside_json(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                budget.node()
                key = str(key)
                if _ANY_REF.search(key):
                    routes.destination(key, param, label)
                walk(item, dest or is_destination_input(key, context), depth + 1)
        elif isinstance(value, list):
            for item in value:
                budget.node()
                walk(item, dest, depth + 1)

    try:
        walk(parsed, False, 0)
    except (_TooDeep, RecursionError):
        routes.destination(text, param, label)


def _named_entries(value: Any, budget: _Budget) -> List[Any]:
    """The entries of a workflow list (triggers, variables), each counted against ``MAX_FLOW_LEAVES``."""
    if not value:
        return []
    if not isinstance(value, list):
        raise _OverCap
    for _ in value:
        budget.count()
    return value


def _dataflow(workflow: Dict[str, Any]) -> WorkflowDataflow:
    budget = _Budget()
    actions = workflow.get("actions")
    if actions is None:
        actions = []
    if not isinstance(actions, list) or len(actions) > MAX_FLOW_STEPS:
        raise _OverCap
    values: List[Tuple[str, Any, Any, str]] = []
    names = set(_BUILTIN_REFS)
    code = False
    for action in actions:
        if not isinstance(action, dict):
            continue
        params = action.get("parameters")
        if params is None:
            params = []
        if not isinstance(params, list) or len(params) > MAX_FLOW_PARAMS:
            raise _OverCap
        name = action.get("name")
        names.update(_ref_names(action.get("label")))
        names.update(_ref_names(name))
        context = name.strip() if isinstance(name, str) and name.strip() else OPAQUE_ACTION
        label = clean(action.get("label") or name, 64) or "unnamed"
        for p in params:
            if not isinstance(p, dict):
                continue
            text = argument_text(p.get("value"))
            budget.take(text)
            code = code or _text_holds_code(text)
            values.append((label, context, p.get("name"), text))
    branches = _named_entries(workflow.get("branches"), budget)
    other: List[str] = []
    for branch in branches:
        if isinstance(branch, dict):
            other += _leaves(branch.get("conditions"), budget)
    for trigger in _named_entries(workflow.get("triggers"), budget):
        if isinstance(trigger, dict):
            names.update(_ref_names(trigger.get("label")))
            names.update(_ref_names(trigger.get("name")))
            other += _leaves(trigger.get("parameters"), budget)
    for key in ("workflow_variables", "execution_variables"):
        variables = workflow.get(key)
        if isinstance(variables, list):
            for var in _named_entries(variables, budget):
                if isinstance(var, dict):
                    names.update(_ref_names(var.get("name")))
        other += _leaves(variables, budget)
    code = code or any(_text_holds_code(text) for text in other)
    consumes_exec = any(_EXEC_REF.search(text) for *_, text in values) or any(_EXEC_REF.search(text) for text in other)
    # Laundering, for code: an output over another step's output or a variable, while the workflow reads the argument,
    # is evaluated over whatever that step echoed (a ``|`` from the argument would add a filter there).
    if consumes_exec and not code:
        code = any(_output_over_reference(text) for *_, text in values) or any(_output_over_reference(text) for text in other)
    routes = _Routes(consumes_exec, frozenset(names))
    for label, context, param, text in values:
        if not isinstance(param, str) or is_destination_input(param, context):
            routes.destination(text, param, label)
        elif text.lstrip()[:1] in ("{", "["):
            _json_routes(text, param, context, label, routes, budget)
        elif is_body_input(param):
            routes.destination(text, param, label)
    lines = sorted(routes.lines)
    if len(lines) > MAX_FLOW_ROUTES:
        lines = lines[:MAX_FLOW_ROUTES] + [DEST_MORE_ROUTES]
    return WorkflowDataflow(
        code=code,
        over_cap=False,
        dest_keys=frozenset(routes.keys),
        whole_exec_to_dest=routes.whole,
        routes=tuple(lines),
        json_keys=frozenset(routes.json_keys),
        json_whole=routes.json_whole,
        laundered=routes.laundered,
        json_laundered=routes.json_laundered,
    )


def workflow_dataflow(workflow: Any) -> WorkflowDataflow:
    """SB-2: what a workflow does with CoPilot's execution argument (``WorkflowDataflow``), from its steps' parameter
    values, its branch conditions, its triggers' parameters and its variables. Pure; never raises; bounded (a workflow
    past a cap is ``code`` and ``over_cap``: fail closed). A value is never kept, logged or returned."""
    if not isinstance(workflow, dict):
        return EMPTY_DATAFLOW
    try:
        return _dataflow(workflow)
    except (_OverCap, RecursionError, TypeError, ValueError):
        return _OVER_CAP_DATAFLOW


def workflow_risk_reasons(workflow: Any, flow: Optional[WorkflowDataflow] = None) -> List[str]:
    """SB-2: why a workflow is a change beyond its steps' actions (fixed texts): it was too large to read, or it runs
    Shuffle template code. SB-15: a User Input trigger comes first (``RISK_REASON_USER_INPUT``: the run pauses until
    someone answers it in Shuffle). ``[]`` otherwise."""
    user = [RISK_REASON_USER_INPUT] if has_user_input(workflow) else []
    flow = flow if isinstance(flow, WorkflowDataflow) else workflow_dataflow(workflow)
    if flow.over_cap:
        return user + [RISK_REASON_UNREADABLE]
    if flow.code:
        return user + [RISK_REASON_TEMPLATE_CODE]
    return user


def untrusted_arg_keys(names: Any) -> List[str]:
    """The ``arg.<key>`` input names among ``names``, as their keys (sorted, each once)."""
    out = set()
    for name in names or ():
        m = ARG_INPUT.fullmatch(name) if isinstance(name, str) else None
        if m is not None:
            out.add(m.group(1))
    return sorted(out)


def destination_refusal(flow: WorkflowDataflow, untrusted_keys: Optional[Any], argument_untrusted: bool) -> Optional[DestRefusal]:
    """SB-2: why untrusted data would choose where a workflow sends data (``DestRefusal``), else ``None``.
    ``untrusted_keys``: the argument keys fetched data fills (``None``: unknown, read as every one); ``argument_untrusted``:
    the whole execution argument object is fetched data.

    - an untrusted key the workflow sends to a destination: that ``arg.<key>`` (``WORKFLOW_DEST_UNTRUSTED``);
    - the whole argument, or another step's output (laundering), in a destination: any untrusted argument refuses, and
      the refusal is the block's (no one argument is to blame: ``WORKFLOW_ALL_ARGS_TO_DEST``);
    - the untrusted argument object with keys that reach a destination: ``execution_argument``."""
    if not (flow.dest_keys or flow.any_to_dest):
        return None
    if untrusted_keys is None:
        if flow.any_to_dest:
            return DestRefusal(None, WORKFLOW_ALL_ARGS_TO_DEST, ISSUE_ALL_ARGS_TO_DEST)
        return DestRefusal("execution_argument", WORKFLOW_DEST_UNTRUSTED, ISSUE_DEST_UNTRUSTED)
    keys = sorted({k for k in untrusted_keys if isinstance(k, str)})
    hit = [k for k in keys if k.lower() in flow.dest_keys]
    if hit:
        return DestRefusal(ARG_PREFIX + hit[0], WORKFLOW_DEST_UNTRUSTED, ISSUE_DEST_UNTRUSTED)
    if flow.any_to_dest and (keys or argument_untrusted):
        return DestRefusal(None if keys else "execution_argument", WORKFLOW_ALL_ARGS_TO_DEST, ISSUE_ALL_ARGS_TO_DEST)
    if argument_untrusted and flow.dest_keys:
        return DestRefusal("execution_argument", WORKFLOW_DEST_UNTRUSTED, ISSUE_DEST_UNTRUSTED)
    return None


def json_breakout_refusal(flow: WorkflowDataflow, untrusted_values: Dict[str, Any]) -> Optional[str]:
    """SB-2, at run time: the ``arg.<key>`` whose fetched value would sit inside a JSON-shaped parameter holding a quote
    or a backslash (Shuffle puts the value in as text, so it could close the string and add a key: a recipient, a URL),
    or that another step's output may echo there (laundering); any fetched value when the whole argument sits there (its
    JSON always holds quotes). ``None`` otherwise."""
    if not (flow.json_keys or flow.json_whole or flow.json_laundered):
        return None
    for key in sorted(k for k in untrusted_values if isinstance(k, str)):
        if flow.json_whole:
            return ARG_PREFIX + key  # the whole argument's JSON always holds quotes
        if flow.json_laundered or key.lower() in flow.json_keys:
            text = argument_text(untrusted_values[key])
            if '"' in text or "\\" in text:
                return ARG_PREFIX + key
    return None


def json_value_at_risk(flow: WorkflowDataflow, untrusted_keys: Any) -> Optional[str]:
    """SB-2, for ``/validate`` (a warning: whether the run is refused depends on the fetched value): the ``arg.<key>``
    bound to fetched data that a step puts inside a JSON parameter (``""``: the block, when the whole argument or another
    step's output sits there and any argument is fetched data), else ``None``."""
    keys = sorted({k for k in untrusted_keys or () if isinstance(k, str)})
    hit = [k for k in keys if k.lower() in flow.json_keys]
    if hit:
        return ARG_PREFIX + hit[0]
    if (flow.json_whole or flow.json_laundered) and keys:
        return ""
    return None


def workflow_risk(workflow: Any, lookup: Callable[[str, str], Optional[str]], flow: Optional[WorkflowDataflow] = None) -> str:
    """A workflow's risk: the riskiest of its actions' (``lookup(app_id, action_name)``). A change when any action is
    unknown or runs code, when a trigger is not a plain webhook or schedule, or when it has no action. SB-2: a change too
    when a step, a condition, a trigger or a variable holds Shuffle template code, or the workflow is too large to read
    (``workflow_dataflow``; ``flow`` when already computed): Liquid there can run Python, as ``execute_python`` does."""
    if not isinstance(workflow, dict):
        return "change"
    actions = workflow.get("actions")
    if not isinstance(actions, list) or not actions:
        return "change"
    for trigger in workflow.get("triggers") or []:
        if not isinstance(trigger, dict) or str(trigger.get("trigger_type") or "").upper() not in PLAIN_TRIGGERS:
            return "change"
    flow = flow if isinstance(flow, WorkflowDataflow) else workflow_dataflow(workflow)
    if flow.code:
        return "change"
    risks: List[str] = []
    for action in actions:
        if not isinstance(action, dict):
            return "change"
        name = action.get("name")
        params = [p.get("name") for p in action.get("parameters") or [] if isinstance(p, dict)]
        if is_code_execution(name, params):
            return "change"
        risk = lookup(str(action.get("app_id") or ""), str(name or ""))
        if risk is None:
            return "change"
        risks.append(risk)
    return worst(risks)


# --- the helper workflow -------------------------------------------------------------------------------------------


def helper_digest(
    org_id: str,
    app_id: str,
    app_version: str,
    action: str,
    credential_id: str,
    params: List[str],
    environment: str = "",
) -> str:
    """16 hex characters naming one helper: the org, app (and version), action, credential, its exposed inputs and the
    environment (runner) CoPilot chose for it. The environment is part of the name, so the helper's step is checked
    against CoPilot's own choice, never against something stored in Shuffle."""
    material = "|".join([org_id, app_id, app_version, action, credential_id or "", ",".join(sorted(params)), environment or ""])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def helper_name(app_name: str, action: str, digest: str) -> str:
    """The helper's name in Shuffle (what CoPilot finds it by again)."""
    head = f"{HELPER_PREFIX} {clean(app_name, 60)} / {clean(action, 60)}"
    return f"{head} [{digest}]"


def build_helper_action(
    template: Dict[str, Any],
    *,
    app_id: str,
    app_name: str,
    app_version: str,
    action: str,
    credential_id: str,
    exposed: List[str],
    environment: str,
) -> Dict[str, Any]:
    """The helper's one step, from Shuffle's own action definition (``GET /apps``): every exposed input reads
    ``$exec.<name>``; an input filled by the credential or the app's configuration keeps the definition's value."""
    exposed_set = set(exposed)
    params: List[Dict[str, Any]] = []
    for p in template.get("parameters") or []:
        if not isinstance(p, dict):
            continue
        param = copy.deepcopy(p)
        if param.get("name") in exposed_set and not param.get("configuration"):
            param["value"] = f"$exec.{param['name']}"
        params.append(param)
    return {
        "app_name": app_name,
        "app_version": app_version,
        "app_id": app_id,
        "name": action,
        "label": HELPER_STEP_LABEL,
        "id": str(uuid.uuid4()),
        "environment": environment,
        "isStartNode": True,
        "authentication_id": credential_id or "",
        "position": {"x": 0, "y": 0},
        "parameters": params,
        "is_valid": True,
        "errors": [],
        "large_image": "",
        "public": False,
        "sharing": False,
        "execution_delay": 0,
        "category": "",
        "description": clean(template.get("description"), DESCRIPTION_MAX),
    }


def helper_unfinished(workflow: Any) -> bool:
    """Whether a helper is still the empty workflow ``create`` made (no step, trigger, branch or start): a save that
    failed after the create left it, so CoPilot saves it again rather than calling it changed."""
    if not isinstance(workflow, dict):
        return False
    return not any(workflow.get(k) for k in ("actions", "triggers", "branches", "start"))


def _value_text(value: Any) -> str:
    return "" if value is None else str(value)


def helper_matches(
    workflow: Any,
    *,
    app_id: str,
    action: str,
    credential_id: str,
    exposed: List[str],
    template: Dict[str, Any],
    environment: str,
) -> bool:
    """Whether a helper still is exactly what CoPilot made: one step, this app, action and credential, in the
    environment CoPilot chose (part of the helper's digest), with exactly the definition's inputs (none added or
    removed), every exposed input reading ``$exec.<name>``, every other input at the definition's value (a
    configuration input too when no credential fills it), no trigger or branch, and that step as the start."""
    if not isinstance(workflow, dict) or not isinstance(template, dict):
        return False
    actions = workflow.get("actions")
    if not isinstance(actions, list) or len(actions) != 1 or not isinstance(actions[0], dict):
        return False
    step = actions[0]
    if step.get("app_id") != app_id or step.get("name") != action:
        return False
    if str(step.get("authentication_id") or "") != str(credential_id or ""):
        return False
    if _value_text(step.get("environment")) != _value_text(environment):
        return False
    if workflow.get("triggers") or workflow.get("branches"):
        return False
    if not step.get("id") or workflow.get("start") != step.get("id"):
        return False
    stored = step.get("parameters")
    if not isinstance(stored, list) or not all(isinstance(p, dict) for p in stored):
        return False
    values = {p.get("name"): p for p in stored}
    wanted = [p for p in template.get("parameters") or [] if isinstance(p, dict)]
    if len(values) != len(stored) or set(values) != {p.get("name") for p in wanted}:
        return False
    exposed_set = set(exposed)
    for p in wanted:
        name = p.get("name")
        value = values[name].get("value")
        if name in exposed_set and not p.get("configuration"):
            if value != f"$exec.{name}":
                return False
        elif p.get("configuration") and credential_id:
            continue  # the saved credential fills it when the step runs
        elif _value_text(value) != _value_text(p.get("value")):
            return False
    return True


# --- the execution argument --------------------------------------------------------------------------------------
#: Shuffle template syntax (Liquid tags and outputs, ``$name`` variables): Shuffle would evaluate it in a parameter, and
#: Liquid there can run Python, so CoPilot never passes it on.
_TEMPLATE_SYNTAX = re.compile(r"\{\{|\}\}|\{%|%\}|\$[A-Za-z_{]")


def argument_text(value: Any) -> str:
    """An argument's value as Shuffle reads a parameter: text as-is, a boolean ``true``/``false``, ``null`` empty,
    anything else compact JSON."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    return json.dumps(value, separators=(",", ":"), default=str)


def build_execution_argument(
    json_args: Optional[Dict[str, Any]],
    arg_inputs: Dict[str, Any],
    params: List[str],
    required: List[str],
    defaults: Dict[str, str],
) -> Tuple[Optional[str], Optional[str]]:
    """``(execution argument JSON, None)`` or ``(None, fixed error)``. The ``arg.*`` inputs override the JSON object's
    keys; every key must be one of ``params``; every exposed input is filled (given, else its default, else empty); a
    required one may not end empty; values are bounded and may not hold Shuffle template syntax."""
    merged: Dict[str, Any] = dict(json_args or {})
    merged.update(arg_inputs or {})
    if len(merged) > MAX_ARGUMENTS:
        return None, ARG_TOO_LARGE
    allowed = set(params)
    out: Dict[str, str] = {}
    for key, value in merged.items():
        if key not in allowed:
            return None, ARG_UNKNOWN
        text = argument_text(value)
        if len(text.encode("utf-8")) > MAX_ARGUMENT_BYTES:
            return None, ARG_TOO_LARGE
        if _holds_template(value):
            return None, ARG_TEMPLATE
        out[key] = text
    for name in params:
        if name not in out or out[name] == "":
            out[name] = out.get(name) or defaults.get(name, "")
        if name in required and out[name] == "":
            return None, ARG_MISSING
    body = json.dumps(out, separators=(",", ":"))
    if len(body.encode("utf-8")) > MAX_EXECUTION_ARGUMENT_BYTES:
        return None, ARG_TOO_LARGE
    return body, None


def _holds_template(value: Any, depth: int = 0) -> bool:
    """Whether any key or text value in ``value`` (walked to ``MAX_RESULT_DEPTH``; deeper counts as holding one) carries
    Shuffle template syntax. Each string is checked on its own: JSON's own braces are never mistaken for it."""
    if depth > MAX_RESULT_DEPTH:
        return True
    if isinstance(value, str):
        return _TEMPLATE_SYNTAX.search(value) is not None
    if isinstance(value, dict):
        return any(_holds_template(str(k), depth) or _holds_template(v, depth + 1) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_holds_template(v, depth + 1) for v in value)
    return value is not None and not isinstance(value, (bool, int, float)) and _TEMPLATE_SYNTAX.search(str(value)) is not None


def build_workflow_argument(obj: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """A customer workflow's execution argument: ``(body, None)`` (``""`` for an empty object) or ``(None, fixed
    error)``. The body is CoPilot's own compact JSON of the object it checked, never the text the block was given (a
    repeated key would otherwise send a value CoPilot never saw). Bounded; no Shuffle template syntax in a key or value."""
    if not obj:
        return "", None
    if len(obj) > MAX_ARGUMENTS:
        return None, ARG_TOO_LARGE
    for key, value in obj.items():
        if not isinstance(key, str) or not key or len(key) > 64:
            return None, ARG_UNKNOWN
        if len(argument_text(value).encode("utf-8")) > MAX_ARGUMENT_BYTES:
            return None, ARG_TOO_LARGE
    try:
        if _holds_template(obj):
            return None, ARG_TEMPLATE
        body = json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=str)
    except (TypeError, ValueError, RecursionError):
        return None, ARGS_NOT_OBJECT
    if len(body.encode("utf-8")) > MAX_EXECUTION_ARGUMENT_BYTES:
        return None, ARG_TOO_LARGE
    return body, None


def parse_json_object(text: Any) -> Tuple[Optional[Dict[str, Any]], bool]:
    """``(object, True)`` for empty text (``{}``) or a JSON object; ``(None, False)`` for anything else."""
    if text is None or (isinstance(text, str) and not text.strip()):
        return {}, True
    if isinstance(text, dict):
        return dict(text), True
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        return None, False
    return (parsed, True) if isinstance(parsed, dict) else (None, False)


# --- the run's answer --------------------------------------------------------------------------------------------
FINAL_STATUSES: FrozenSet[str] = frozenset({"FINISHED", "FAILED", "ABORTED"})
#: SB-15: the execution status Shuffle sets only at a User Input step (shuffle-shared ``shared.go``: the step's result
#: ``WAITING FOR USER INPUT`` then ``workflowExecution.Status = "WAITING"``, ~20800/20809/33715); answering it, yes or
#: no, marks the step ``SUCCESS`` and the run goes on (~28293, ~28613). Only the execution's own status counts: a step
#: reading ``WAITING`` under an ``EXECUTING`` run (an agent decision, an AI node, ~24664, ~20723) keeps polling.
WAITING_STATUS = "WAITING"
#: SB-15: the execution statuses that end CoPilot's polling: the final ones, and ``WAITING`` (a person must answer).
POLL_STOP_STATUSES: FrozenSet[str] = FINAL_STATUSES | frozenset({WAITING_STATUS})


#: How deep ``scrub_result`` walks a result; anything deeper is replaced by ``TOO_DEEP``.
MAX_RESULT_DEPTH = 32
TOO_DEEP = "[nested too deep]"
REDACTED = "[REDACTED]"
_WHOLE_URL = re.compile(r"(?i)^\s*https?://\S+\s*$")


def _scrub_url(text: str) -> str:
    """A string that is one whole http(s) URL, without its user info, query and fragment (an app authenticating with
    ``?apikey=`` echoes its request URL in its result); anything else unchanged."""
    if not _WHOLE_URL.match(text):
        return text
    try:
        parts = urlsplit(text.strip())
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return REDACTED
    netloc = f"[{host}]" if ":" in host else host
    return urlunsplit((parts.scheme, netloc + port, parts.path, "", ""))


def _scrub_text(text: str, secrets: Tuple[str, ...]) -> str:
    for secret in secrets:
        if secret and len(secret) >= 4:
            text = text.replace(secret, REDACTED)
    return redact_secrets(_scrub_url(text))


#: The tokens (``_tokens``) of a result field that carries an authorization, beyond ``SECRET_NAME``: Shuffle's subflow
#: step answers ``{success, execution_id, authorization, result, result_set}``, and that ``authorization`` with the
#: execution id reads the child run's results and argument (``/api/v1/streams/results``). ``author`` is not one.
_AUTH_TOKENS = frozenset({"auth", "authorization", "authorisation", "bearer"})
#: How many authorization values ``_auth_values`` collects from one result, and the shortest and longest it keeps (a
#: short value such as ``none`` is still replaced in its own field, never everywhere it appears in the result's text).
_AUTH_VALUES_MAX = 64
_AUTH_VALUE_LEN_MIN = 12
_AUTH_VALUE_LEN_MAX = 4096


def result_secret_name(name: Any) -> bool:
    """Whether a result field's name marks its value as a credential: ``SECRET_NAME`` (``token``, ``api_key``, ...) or
    an authorization (``authorization``, ``Authorization``, ``x-authorization``, ``auth``, ``authHeader``, ``bearer``;
    ``_AUTH_TOKENS``). Pure."""
    text = str(name or "")
    return SECRET_NAME.search(text) is not None or any(token in _AUTH_TOKENS for token in _tokens(text))


def _auth_values(value: Any, out: List[str], depth: int = 0) -> None:
    """The strings found under an authorization-named field (``result_secret_name``) anywhere in ``value``, appended to
    ``out`` (at most ``_AUTH_VALUES_MAX``, each ``_AUTH_VALUE_LEN_MIN`` to ``_AUTH_VALUE_LEN_MAX`` characters), so ``scrub_result`` also removes them where the
    same result repeats them in text (a child run's URL or log line). Bounded like ``scrub_result``."""
    if depth > MAX_RESULT_DEPTH or len(out) >= _AUTH_VALUES_MAX:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str) and result_secret_name(key):
                text = item.strip()
                for part in (text, text.split(None, 1)[-1] if " " in text else ""):
                    if _AUTH_VALUE_LEN_MIN <= len(part) <= _AUTH_VALUE_LEN_MAX and part not in out and len(out) < _AUTH_VALUES_MAX:
                        out.append(part)
            else:
                _auth_values(item, out, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _auth_values(item, out, depth + 1)


def scrub_result(value: Any, secrets: Tuple[str, ...] = (), depth: int = 0) -> Any:
    """A run's result as CoPilot keeps it: every string through ``redact_secrets`` (and any of ``secrets``, the
    deployment's Shuffle key, replaced), a whole URL without its query, a value under a secret-named key replaced
    (``result_secret_name``: an ``authorization`` too, such as a subflow step's child-run authorization, whose value is
    also removed wherever the same result repeats it), nesting bounded. Inputs are redacted when stored; a result is
    too, since an app may echo its credential."""
    if depth > MAX_RESULT_DEPTH:
        return TOO_DEEP
    if depth == 0 and isinstance(value, (dict, list)):
        found: List[str] = []
        _auth_values(value, found)
        if found:
            secrets = tuple(secrets) + tuple(found)
    if isinstance(value, str):
        return _scrub_text(value, secrets)
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for key, item in value.items():
            name = _scrub_text(str(key), secrets)
            if name in out:
                # Two keys scrubbed to one name (a key holding a secret): both kept, never one overwriting the other.
                number = 2
                while f"{name} ({number})" in out:
                    number += 1
                name = f"{name} ({number})"
            out[name] = REDACTED if result_secret_name(name) and item not in (None, "") else scrub_result(item, secrets, depth + 1)
        return out
    if isinstance(value, list):
        return [scrub_result(item, secrets, depth + 1) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _scrub_text(str(value), secrets)


def _result_object(raw: Any, secrets: Tuple[str, ...] = (), *, cap: int = MAX_RESULT_BYTES) -> Tuple[Dict[str, Any], bool]:
    """A step's result as an object (scrubbed, ``scrub_result``): a JSON object kept, any other JSON value as
    ``{"value": ...}``, other text as ``{"text": ...}``; capped at ``cap`` bytes (``MAX_RESULT_BYTES``; SB-16: a step's
    own result ``STEP_RESULT_BYTES``), then ``{"text": <the first part>}``, truncated."""
    value: Any = raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except (TypeError, ValueError, RecursionError):
            text = _scrub_text(raw, secrets)
            if len(text.encode("utf-8")) > cap:
                return {"text": text.encode("utf-8")[:cap].decode("utf-8", "ignore")}, True
            return {"text": text}, False
    try:
        obj = scrub_result(value if isinstance(value, dict) else {"value": value}, secrets)
        dumped = json.dumps(obj, separators=(",", ":"), default=str)
    except (TypeError, ValueError, RecursionError):
        return {"text": ""}, True
    if len(dumped.encode("utf-8")) > cap:
        return {"text": dumped.encode("utf-8")[:cap].decode("utf-8", "ignore")}, True
    return obj, False


def _step_text(value: Any, secrets: Tuple[str, ...]) -> str:
    """A step's label or app name as a block keeps it: with ``secrets``, scrubbed as a "Recent runs" row scrubs it
    (``_scrub_text``), then cleaned to ``NAME_MAX``; without, only cleaned."""
    if secrets and value is not None:
        value = _scrub_text(str(value)[: NAME_MAX * 8], secrets)
    return clean(value, NAME_MAX)


def parse_result(stream: Any, secrets: Tuple[str, ...] = ()) -> Tuple[str, List[Dict[str, str]], Dict[str, Any], bool]:
    """``(status, steps, result, truncated)`` from ``/streams/results``: the run's status (upper case), each step's label
    and status (at most ``MAX_STEPS``), and the run's result (Shuffle's own, else the last step's), scrubbed of
    ``secrets`` and anything secret-looking."""
    data = stream if isinstance(stream, dict) else {}
    status = clean(data.get("status"), 32).upper()
    steps: List[Dict[str, str]] = []
    rows = data.get("results") if isinstance(data.get("results"), list) else []
    last_result: Any = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        action = row.get("action") if isinstance(row.get("action"), dict) else {}
        if len(steps) < MAX_STEPS:
            label = _step_text(action.get("label") or action.get("name"), secrets)
            steps.append({"label": label, "status": clean(row.get("status"), 32).upper()})
        if row.get("result") not in (None, ""):
            last_result = row.get("result")
    raw = data.get("result") if data.get("result") not in (None, "") else last_result
    result, truncated = _result_object(raw, secrets) if raw is not None else ({}, False)
    return status, steps, result, truncated


def step_rows(stream: Any) -> List[Dict[str, str]]:
    """Every step of a run as ``{app, name, label, status}`` (for the helper's one-step check), not capped for display."""
    data = stream if isinstance(stream, dict) else {}
    out: List[Dict[str, str]] = []
    for row in data.get("results") if isinstance(data.get("results"), list) else []:
        if not isinstance(row, dict):
            continue
        action = row.get("action") if isinstance(row.get("action"), dict) else {}
        out.append(
            {
                "app": str(action.get("app_name") or ""),
                "name": str(action.get("name") or ""),
                "label": str(action.get("label") or ""),
                "status": str(row.get("status") or "").upper(),
            }
        )
    return out


def result_object(raw: Any, secrets: Tuple[str, ...] = (), *, cap: int = MAX_RESULT_BYTES) -> Tuple[Dict[str, Any], bool]:
    """A step's raw result as a block keeps it (``(object, truncated)``: scrubbed, capped at ``cap``; see
    ``_result_object``)."""
    return _result_object(raw, secrets, cap=cap)


# --- SB-16: each step's own result, as datapaths a later block can bind -----------------------------------------------
# A workflow block's ``result`` is the run's (Shuffle's own, else its last step's). ``step_results`` adds each step's own
# result, read as ``step_results.<key>.result.<field>`` (and ``.status``, ``.label``, ``.app``, ``.action``, ``.index``).
# The key is made from the step's label in the workflow's definition (``step_key_base``: ASCII letters, digits and ``_``,
# starting with a letter; repeated labels numbered ``_2``, ``_3`` in the workflow's order, ``assign_step_keys``), so the
# builder's picker (``workflow_step_keys``, on the workflow listing) and the run (``step_key_map``, on the definition
# read before the run, the approved one for a change) name a step the same way, whatever order parallel branches finish
# in. A result row is matched to its step by ``action.id``; a row without a known id falls back to its own label by the
# same rule (``unmatched``), never taking a key a matched row holds. Each entry: ``{index, label, app, action, status, result}`` (``index`` is the run-order position,
# aligned with ``steps``), plus ``result_truncated``, ``result_omitted``, ``duplicate_label``, ``unmatched``, ``repeated``
# when they apply. Each result is parsed and scrubbed exactly as ``result`` is (SB-13's secrets: the key, the org id, the
# run's authorization, the argument), cut at ``STEP_RESULT_BYTES``; once the results together pass the block's budget
# (``STEP_RESULTS_BYTES`` inline and once approved, ``STEP_RESULTS_ITEM_BYTES`` per for-each item) a step is listed
# without its result. A step's parameters and the run's authorization are never read. Always untrusted (the workflow
# blocks' taint). Only an ok workflow run carries it: never a simulated, waiting, failed or refused one, an action block,
# a block settled from Shuffle's record (SB-3) or a "Recent runs" row.

#: How much of one step's result ``step_results`` keeps (then ``{"text": <the first part>}`` and ``result_truncated``).
STEP_RESULT_BYTES = 16 * 1024
#: How much of the steps' results together an inline (or approved) workflow block keeps.
STEP_RESULTS_BYTES = 256 * 1024
#: The same for one item of a for-each (each item's output is kept, so each gets less).
STEP_RESULTS_ITEM_BYTES = 64 * 1024
#: A step result text longer than this is never parsed (``result_omitted``).
STEP_RESULT_PARSE_MAX = 1024 * 1024
#: The longest key base a label makes (numbering adds ``_<n>``).
STEP_KEY_BASE_MAX = 56
#: Every key ``step_results`` uses: a path segment the engine and a NodeRef can name, never an index.
STEP_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
#: Names a key base never is as such (prefixed ``step_``): they mean something to a browser's object model.
_RESERVED_STEP_KEYS: FrozenSet[str] = frozenset({"proto", "constructor", "prototype", "hasownproperty"})
#: The longest step id ``step_key_map`` accepts (Shuffle's action ids are not ``SHUFFLE_ID``-shaped: ``act-get_case``).
ACTION_ID_MAX = 128
_NOT_KEY_CHARS = re.compile(r"[^A-Za-z0-9]+")


def step_key_base(label_text: Any) -> str:
    """The key a step's label makes (``label_text`` already through ``_step_text``): folded to ASCII, every run of other
    characters one ``_``, ``step_`` in front when it would not start with a letter or is a reserved name (``step`` when
    nothing is left), at most ``STEP_KEY_BASE_MAX`` characters. Pure."""
    text = label_text if isinstance(label_text, str) else ("" if label_text is None else str(label_text))
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    base = _NOT_KEY_CHARS.sub("_", folded).strip("_")
    if not base:
        return "step"
    if not base[0].isalpha() or base.lower() in _RESERVED_STEP_KEYS:
        base = f"step_{base}"
    return base[:STEP_KEY_BASE_MAX].rstrip("_")


def assign_step_keys(bases: List[str], taken: Any = ()) -> List[Tuple[str, bool]]:
    """``(key, duplicate_label)`` for each base, in order: the first occurrence of a base keeps it as it is (unless
    ``taken`` holds it), the others are numbered ``<base>_2``, ``<base>_3``, and so on, skipping every key already given
    or taken, so a literal label ``Step_2`` keeps its own key. ``duplicate_label`` is True for every base that occurs
    more than once. Pure."""
    counts: Dict[str, int] = {}
    for base in bases:
        counts[base] = counts.get(base, 0) + 1
    given: Set[str] = set(taken or ())
    keys: List[Optional[str]] = [None] * len(bases)
    firsts: Set[str] = set()
    for i, base in enumerate(bases):
        if base in firsts:
            continue
        firsts.add(base)
        if base not in given:
            keys[i] = base
            given.add(base)
    for i, base in enumerate(bases):
        if keys[i] is not None:
            continue
        number = 2
        while f"{base}_{number}" in given:
            number += 1
        keys[i] = f"{base}_{number}"
        given.add(f"{base}_{number}")
    return [(str(keys[i]), counts[base] > 1) for i, base in enumerate(bases)]


def _action_id(action: Any) -> Optional[str]:
    aid = action.get("id") if isinstance(action, dict) else None
    return aid if isinstance(aid, str) and aid and len(aid) <= ACTION_ID_MAX else None


def _definition_keys(workflow: Any, key_secrets: Tuple[str, ...]) -> List[Tuple[Optional[str], str, str, bool]]:
    """``(action id or None, label as shown, key, duplicate_label)`` for the first ``MAX_FLOW_STEPS`` steps of a
    definition (the steps ``workflow_steps`` lists, in its order)."""
    actions = workflow.get("actions") if isinstance(workflow, dict) else None
    steps: List[Tuple[Optional[str], str, str]] = []
    for action in actions if isinstance(actions, list) else []:
        if len(steps) >= MAX_FLOW_STEPS:
            break
        if not isinstance(action, dict):
            continue
        label = _step_text(action.get("label") or action.get("name"), key_secrets)
        steps.append((_action_id(action), label, step_key_base(label)))
    keys = assign_step_keys([base for _aid, _label, base in steps])
    return [(aid, label, key, dup) for (aid, label, _base), (key, dup) in zip(steps, keys)]


def step_key_map(workflow: Any, key_secrets: Tuple[str, ...] = ()) -> Dict[str, Tuple[str, bool]]:
    """``{action id: (key, duplicate_label)}`` for a workflow's definition (its first ``MAX_FLOW_STEPS`` steps; an id
    seen twice keeps its first key). Pure."""
    out: Dict[str, Tuple[str, bool]] = {}
    for aid, _label, key, dup in _definition_keys(workflow, key_secrets):
        if aid is not None and aid not in out:
            out[aid] = (key, dup)
    return out


def workflow_step_keys(workflow: Any, key_secrets: Tuple[str, ...] = ()) -> List[Dict[str, Any]]:
    """The key each step of ``workflow_steps`` reads under (same steps, same order, at most ``MAX_STEPS``):
    ``{key, label, duplicate_label}``, numbered over the same steps as ``step_key_map``, so the listing and the run
    agree. Pure."""
    rows = _definition_keys(workflow, key_secrets)[:MAX_STEPS]
    return [{"key": key, "label": label, "duplicate_label": dup} for _aid, label, key, dup in rows]


def _json_size(value: Any) -> int:
    try:
        return len(json.dumps(value, separators=(",", ":"), default=str).encode("utf-8"))
    except (TypeError, ValueError, RecursionError):
        return 0


def _mapped_key(mapping: Dict[Any, Any], aid: Optional[str]) -> Optional[Tuple[str, bool]]:
    value = mapping.get(aid) if aid is not None else None
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[0], str) and STEP_KEY.fullmatch(value[0]):
        return value[0], bool(value[1])
    return None


def step_results(
    stream: Any,
    secrets: Tuple[str, ...],
    key_map: Any,
    total_bytes: int,
    key_secrets: Tuple[str, ...] = (),
) -> Tuple[Dict[str, Dict[str, Any]], bool]:
    """``(step_results, truncated)`` of a finished run: each step's own result under its key (see the section above),
    in run order, at most ``MAX_STEPS`` steps. ``secrets`` scrub what is kept (the run's, ``scrub_secrets``);
    ``key_secrets`` scrub a label before it makes a key (the key and the org id, ``target_secrets``). Untrusted, scrubbed
    like ``result``: a step's parameters and the run's authorization are never read. ``truncated`` when a result was cut
    or left out, or the run had more steps than are listed. Pure."""
    data = stream if isinstance(stream, dict) else {}
    rows = data.get("results") if isinstance(data.get("results"), list) else []
    mapping = key_map if isinstance(key_map, dict) else {}
    truncated = False
    listed: List[Tuple[int, Dict[str, Any], Dict[str, Any], Optional[Tuple[str, bool]]]] = []
    index = -1
    for row in rows:
        if not isinstance(row, dict):
            continue
        index += 1
        if index >= MAX_STEPS:
            truncated = True
            break
        action = row.get("action") if isinstance(row.get("action"), dict) else {}
        listed.append((index, row, action, _mapped_key(mapping, _action_id(action))))
    # A row whose id names no step of the definition never takes the key of a step that did run.
    reserved = {item[3][0] for item in listed if item[3] is not None}
    unmatched = [n for n, item in enumerate(listed) if item[3] is None]
    bases = [step_key_base(_step_text(listed[n][2].get("label") or listed[n][2].get("name"), key_secrets)) for n in unmatched]
    fallback = dict(zip(unmatched, assign_step_keys(bases, reserved)))
    keyed: List[Tuple[str, bool, bool, int, Dict[str, Any], Dict[str, Any]]] = []
    for n, (idx, row, action, mapped) in enumerate(listed):
        if mapped is not None:
            keyed.append((mapped[0], mapped[1], False, idx, row, action))
        else:
            key, dup = fallback[n]
            keyed.append((key, dup, True, idx, row, action))
    last: Dict[str, int] = {}
    counts: Dict[str, int] = {}
    for n, entry in enumerate(keyed):
        last[entry[0]] = n
        counts[entry[0]] = counts.get(entry[0], 0) + 1
    out: Dict[str, Dict[str, Any]] = {}
    used = 0
    for n, (key, dup, unmatched_row, idx, row, action) in enumerate(keyed):
        if last[key] != n:
            continue  # the same step's id again: its last run is kept
        entry: Dict[str, Any] = {
            "index": idx,
            "label": _step_text(action.get("label") or action.get("name"), secrets),
            "app": _step_text(action.get("app_name"), secrets),
            "action": _step_text(action.get("name"), secrets),
            "status": clean(row.get("status"), 32).upper(),
            "result": None,
        }
        raw = row.get("result")
        omitted = False
        result: Optional[Dict[str, Any]]
        if raw is None or raw == "":
            result = {}
        elif isinstance(raw, str) and len(raw) > STEP_RESULT_PARSE_MAX:
            result, omitted = None, True  # never parsed
        else:
            result, cut = _result_object(raw, secrets, cap=STEP_RESULT_BYTES)
            if cut:
                entry["result_truncated"] = True
                truncated = True
        if result is not None:
            size = _json_size(result)
            if used + size > total_bytes:
                result, omitted = None, True
            else:
                used += size
        entry["result"] = result
        if omitted:
            entry["result_omitted"] = True
            truncated = True
        if dup:
            entry["duplicate_label"] = True
        if unmatched_row:
            entry["unmatched"] = True
        if counts[key] > 1:
            entry["repeated"] = True
        out[key] = entry
    return out, truncated


# --- CF-B1: an app's refusal inside a step Shuffle calls a success ------------------------------------------------
# Shuffle's OpenAPI-generated apps (IRIS, TheHive, Microsoft Teams, Outlook, OpenCTI...) return a vendor's 4xx/5xx as a
# SUCCESS step whose result is ``{"success": false, "status": 404, ...}``: the run and the step read fine, the action did
# not happen. ``vendor_refusal`` reads such a result (only its top level, never the vendor's text) and the block errors
# with a fixed text naming the app and, when it is a plain integer, the HTTP code.

#: Keys a result carries its HTTP status under.
_STATUS_KEYS: Tuple[str, ...] = ("status", "status_code", "statusCode", "http_status", "httpStatus")
#: The most of a text result ``vendor_refusal`` parses (a capped result is never judged on a cut-off text).
_VENDOR_SCAN_MAX = MAX_RESULT_BYTES * 64


class VendorRefusal(NamedTuple):
    """A step's result that says the app refused the request. ``http_status`` is the code when the result gave one as
    a plain integer (400-599), else ``None`` (refused, no code)."""

    http_status: Optional[int]


def _vendor_json(raw: Any) -> Any:
    """A result as JSON: the object or list itself, or parsed from its text (``None`` when it is neither)."""
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, str) and len(raw) <= _VENDOR_SCAN_MAX:
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError, RecursionError):
            return None
        return parsed if isinstance(parsed, (dict, list)) else None
    return None


def _vendor_dict(raw: Any) -> Optional[Dict[str, Any]]:
    parsed = _vendor_json(raw)
    return parsed if isinstance(parsed, dict) else None


#: The most items of a looped step's result ``vendor_refusal`` reads (more: judged as not refused).
_VENDOR_LIST_MAX = 1000


def _plain_int(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _truthy_error(value: Any) -> bool:
    if value is True:
        return True
    if isinstance(value, str):
        return bool(value.strip())
    return isinstance(value, (dict, list)) and bool(value)


def vendor_refusal(raw: Any) -> Optional[VendorRefusal]:
    """Whether a step's result (its JSON object, or the object's text) says the app refused the request: a plain
    integer 400-599 under a status key (``status``, ``status_code``, ``statusCode``...), ``success`` exactly ``false``,
    a non-empty ``error`` (unless ``success`` is ``true`` or a 200-399 status is there), a non-empty ``errors`` list
    (GraphQL), or a 2xx/3xx wrapper whose ``body`` holds a non-empty ``errors`` list. ``None`` otherwise: a string,
    float or boolean status (``"Open"``, ``"404"``, ``404.0``), ``ok: false``, plain or non-JSON text. Pure.

    A list (a step Shuffle looped over items, one app result each) is refused only when it is non-empty, holds only
    objects and **every** one is refused; its code is the first plain one. A loop where some items went through is
    not called refused: the block can't say which items failed, and calling the whole step refused would hide the
    ones that ran."""
    parsed = _vendor_json(raw)
    if isinstance(parsed, list):
        if not parsed or len(parsed) > _VENDOR_LIST_MAX or not all(isinstance(item, dict) for item in parsed):
            return None
        refusals = [_object_refusal(item) for item in parsed]
        if any(r is None for r in refusals):
            return None
        return VendorRefusal(next((r.http_status for r in refusals if r is not None and r.http_status is not None), None))
    return _object_refusal(parsed) if isinstance(parsed, dict) else None


def _object_refusal(obj: Dict[str, Any]) -> Optional[VendorRefusal]:
    """``vendor_refusal`` for one result object."""
    code: Optional[int] = None
    fine_status = False
    for key in _STATUS_KEYS:
        value = _plain_int(obj.get(key))
        if value is None:
            continue
        if 400 <= value <= 599:
            code = code if code is not None else value
        elif 200 <= value <= 399:
            fine_status = True
    if code is not None:
        return VendorRefusal(code)
    if obj.get("success") is False:
        return VendorRefusal(None)
    if _truthy_error(obj.get("error")) and obj.get("success") is not True and not fine_status:
        return VendorRefusal(None)
    errors = obj.get("errors")
    if isinstance(errors, list) and errors:
        return VendorRefusal(None)
    status = _plain_int(obj.get("status"))
    if status is not None and status < 400:
        body = _vendor_dict(obj.get("body"))
        inner = body.get("errors") if body is not None else None
        if isinstance(inner, list) and inner:
            return VendorRefusal(None)
    return None


def refused_steps(stream: Any, secrets: Tuple[str, ...] = ()) -> List[Dict[str, Any]]:
    """The steps of a run that Shuffle calls a success but whose result says the app refused (``vendor_refusal``):
    ``{index, label, app, http_status, raw}`` each, ``index`` counted over the run's step rows as ``parse_result`` counts
    its ``steps`` (so it names the same step). A skipped step is never judged. With no step carrying a result, the
    run's own ``result`` is judged as step 0. At most ``MAX_STEPS``; ``raw`` is the result as Shuffle gave it, for the
    block to scrub and keep (never shown as is). With ``secrets``, ``label`` and ``app`` are scrubbed of them
    (``_step_text``), as ``parse_result``'s steps are."""
    data = stream if isinstance(stream, dict) else {}
    rows = [r for r in (data.get("results") if isinstance(data.get("results"), list) else []) if isinstance(r, dict)]
    out: List[Dict[str, Any]] = []
    any_result = False
    for index, row in enumerate(rows):
        raw = row.get("result")
        if raw in (None, ""):
            continue
        any_result = True
        if str(row.get("status") or "").upper() != "SUCCESS":
            continue
        refusal = vendor_refusal(raw)
        if refusal is None:
            continue
        action = row.get("action") if isinstance(row.get("action"), dict) else {}
        out.append(
            {
                "index": index,
                "label": _step_text(action.get("label") or action.get("name"), secrets),
                "app": _step_text(action.get("app_name"), secrets),
                "http_status": refusal.http_status,
                "raw": raw,
            }
        )
        if len(out) >= MAX_STEPS:
            break
    if not any_result and data.get("result") not in (None, ""):
        refusal = vendor_refusal(data.get("result"))
        if refusal is not None:
            out.append({"index": 0, "label": "", "app": "", "http_status": refusal.http_status, "raw": data.get("result")})
    return out


def vendor_refused_text(app: Any, code: Optional[int], workflow: bool = False) -> str:
    """The block's error for an app's refusal: ``Shuffle ran the action but <App> refused it (HTTP 403)`` (a workflow:
    ``... refused one of its steps``). The code only when it is a plain integer; the generic fixed text when the app's
    name is empty or the text would not be safe to show."""
    name = clean(app, 60)
    fallback = VENDOR_REFUSED_WORKFLOW if workflow else VENDOR_REFUSED_ACTION
    if not name:
        text = fallback
    elif workflow:
        text = f"Shuffle ran the workflow but {name} refused one of its steps"
    else:
        text = f"Shuffle ran the action but {name} refused it"
    number = _plain_int(code)
    if number is not None:
        text += f" (HTTP {number})"
    if text != fallback and not is_safe_text(text):
        return fallback + (f" (HTTP {number})" if number is not None else "")
    return text


# --- SB-3: the run's start record, and Shuffle's own record of how it ended ------------------------------------------
#: The kinds of Shuffle block a start record names.
RUN_KINDS: FrozenSet[str] = frozenset({"action", "workflow"})
_ORG_REF = re.compile(r"[0-9a-f]{12}")
#: The longest ISO time a start record keeps.
_STARTED_AT_MAX = 40


def start_record(
    execution_id: str,
    workflow_id: str,
    org_id: str,
    kind: str,
    risk: str,
    base: Dict[str, Any],
    now_iso: str,
) -> Dict[str, Any]:
    """What a Shuffle block records the moment Shuffle confirms its run started (``SHUFFLE_RUN_KEY``): the execution and
    the workflow it ran (the helper for an action), the org as ``org_ref`` (never Shuffle's own org id), the block's
    kind and risk, when it started, and the action or workflow it names. An explicit allowlist: there is no place for
    the run's authorization, which is never stored. Pure."""
    record: Dict[str, Any] = {
        "execution_id": str(execution_id),
        "workflow_id": str(workflow_id),
        "org_ref": org_ref(org_id),
        "kind": kind if kind in RUN_KINDS else "action",
        "risk": risk if risk in RISKS else "change",
        "started_at": clean(now_iso, _STARTED_AT_MAX),
    }
    if record["kind"] == "action":
        record.update(
            {
                "app_id": clean(base.get("app_id"), NAME_MAX),
                "app": clean(base.get("app"), NAME_MAX),
                "action": clean(base.get("action"), NAME_MAX),
            }
        )
    else:
        record["workflow_name"] = clean(base.get("workflow_name"), NAME_MAX)
    return record


def parse_start_record(data: Any) -> Optional[Dict[str, Any]]:
    """A node row's start record (``data[SHUFFLE_RUN_KEY]``) when it is one CoPilot wrote: both ids in Shuffle's form,
    a 12-hex ``org_ref``, a known kind and risk, an action named for an action; else ``None``. Pure."""
    record = data.get(SHUFFLE_RUN_KEY) if isinstance(data, dict) else None
    if not isinstance(record, dict):
        return None
    for key in ("execution_id", "workflow_id"):
        value = record.get(key)
        if not isinstance(value, str) or not SHUFFLE_ID.fullmatch(value):
            return None
    ref = record.get("org_ref")
    if not isinstance(ref, str) or not _ORG_REF.fullmatch(ref):
        return None
    if record.get("kind") not in RUN_KINDS or record.get("risk") not in RISKS:
        return None
    if record["kind"] == "action" and not (isinstance(record.get("action"), str) and record["action"]):
        return None
    return dict(record)


def outcome_open(status: Any, data: Any) -> bool:
    """Whether a Shuffle block's outcome is still open, i.e. it may have run and nobody settled it from Shuffle's
    record: ``interrupted`` and possibly run (``may_have_run``, or not a restart's cut of a block that can't have run),
    or an ``error`` that may have run (CF-7's unknown). Never once ``SHUFFLE_OUTCOME_KEY`` is set. Pure."""
    if not isinstance(data, dict):
        data = {}
    if data.get(SHUFFLE_OUTCOME_KEY) is not None:
        return False
    if status == "interrupted":
        return bool(data.get("may_have_run")) or not data.get("restarted")
    return status == "error" and bool(data.get("may_have_run"))


class ExecutionRecord(NamedTuple):
    """Shuffle's record of one execution as CoPilot reads it (``execution_record_of``): the run's status, its steps
    (label and status, ``MAX_STEPS`` at most), its scrubbed result (``parse_result``'s rules), every step row for the
    outcome rules (internal, never returned) and whether a step Shuffle calls a success is an app's refusal (CF-B1).
    Nothing else of the execution (its authorization, its argument, its workflow) is kept."""

    status: str
    steps: List[Dict[str, str]]
    result: Dict[str, Any]
    truncated: bool
    rows: List[Dict[str, str]]
    vendor_refused: bool
    #: Whether the entry carried its steps (``results`` a list): a listing that leaves them out says nothing of them.
    results_seen: bool = False


def execution_record_of(raw: Any, secrets: Tuple[str, ...] = ()) -> ExecutionRecord:
    """An execution entry from Shuffle's executions list, as ``ExecutionRecord``. Pure."""
    status, steps, result, truncated = parse_result(raw, secrets)
    seen = isinstance(raw, dict) and isinstance(raw.get("results"), list)
    return ExecutionRecord(status, steps, result, truncated, step_rows(raw), bool(refused_steps(raw)), seen)


def _entry_id(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        value = value.get("id")
    return value if isinstance(value, str) and value else None


def execution_belongs(entry: Any, workflow_id: str, org_id: str) -> bool:
    """Whether an executions-listing entry may be read as one of ``workflow_id``'s in ``org_id``: it names no other org
    (``execution_org`` / ``org_id``) and no other workflow (``workflow.id`` / ``workflow_id``). An entry naming neither
    is read as the listing's own (the listing is per workflow). Pure."""
    if not isinstance(entry, dict):
        return False
    orgs = [_entry_id(entry.get(key)) for key in ("execution_org", "org_id")]
    if any(org is not None and org != org_id for org in orgs):
        return False
    workflows = [_entry_id(entry.get("workflow")), _entry_id(entry.get("workflow_id"))]
    return not any(wid is not None and wid != workflow_id for wid in workflows)


def find_execution(entries: Any, execution_id: str, workflow_id: str, org_id: str) -> Optional[Dict[str, Any]]:
    """The entry of ``entries`` whose ``execution_id`` is exactly ``execution_id``, unless it names another org
    (``execution_org`` / ``org_id``) or another workflow (``workflow.id`` / ``workflow_id``): such an entry is never
    read (``execution_belongs``), and nothing after it is looked at. Pure."""
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or entry.get("execution_id") != execution_id:
            continue
        return entry if execution_belongs(entry, workflow_id, org_id) else None
    return None


def recorded_outcome(rec: ExecutionRecord, expected_action: Optional[str]) -> str:
    """How Shuffle's record settles a block that may have run. Pure.

    ``ok``: ``FINISHED`` with at least one step, every step a success or skipped, and no app refusal inside a success
    (CF-B1); a helper (``expected_action``) ran exactly its one step, as ``copilot_step``, successfully.
    ``failed``: ``ABORTED`` or ``FAILED`` with its steps listed (``results_seen``) and none a success, so nothing of it
    happened. An entry that leaves its steps out never reads as "nothing happened".
    ``partial``: any other final run (``FINAL_STATUSES``) whose steps were listed: a failed or refused step, other steps
    than the helper's one, a failed run with a step done. Final, so no later check can settle it.
    ``unknown``: anything else (still executing, an unknown status, steps not listed): nothing changes, and a later
    check may tell. SB-15: ``WAITING`` (a User Input step nobody answered) is ``unknown``; the check names it."""
    rows = rec.rows
    if not rec.results_seen:
        return "unknown"
    if rec.status == "FINISHED" and rows and not rec.vendor_refused:
        if all(r["status"] in ("SUCCESS", "SKIPPED") for r in rows):
            if expected_action is None:
                return "ok"
            only = rows[0]
            if len(rows) == 1 and only["name"] == expected_action and only["label"] == HELPER_STEP_LABEL and only["status"] == "SUCCESS":
                return "ok"
        return "partial"
    if rec.status in ("ABORTED", "FAILED") and not any(r["status"] == "SUCCESS" for r in rows):
        return "failed"
    if rec.status in FINAL_STATUSES:
        return "partial"
    return "unknown"


def final_partial(error: Any, data: Any) -> bool:
    """Whether a block's own row already shows its Shuffle run ended final and only partly done, so Shuffle's record can
    never settle it (``recorded_outcome``'s ``partial``): a check noted it (``SHUFFLE_CHECKED_KEY``), a step failed
    (``STEP_FAILED``), other steps ran than the helper's one (``UNEXPECTED_STEPS``), an app refused inside a success
    (CF-B1's ``vendor_refused``), or the run failed with a step done (``RUN_FAILED`` beside a ``SUCCESS`` step). Pure."""
    data = data if isinstance(data, dict) else {}
    checked = data.get(SHUFFLE_CHECKED_KEY)
    if isinstance(checked, dict) and checked.get("final") is True:
        return True
    if error in (STEP_FAILED, UNEXPECTED_STEPS) or data.get("vendor_refused") is True:
        return True
    steps = data.get("steps") if isinstance(data.get("steps"), list) else []
    return error == RUN_FAILED and any(isinstance(st, dict) and str(st.get("status") or "").upper() == "SUCCESS" for st in steps)


def waiting_for_input(status: Any, data: Any) -> bool:
    """SB-15: whether a block is a Shuffle write or change still parked at a User Input step nobody answered: an
    ``interrupted`` row flagged ``SHUFFLE_WAITING_KEY`` that no check settled (``SHUFFLE_OUTCOME_KEY``) or found final
    (``SHUFFLE_CHECKED_KEY``). Such a block is never run again or re-queued (R18 offers only Skip; a resume leaves it for
    a person): its first run would still go on once someone answers it in Shuffle. Pure."""
    if status != "interrupted" or not isinstance(data, dict) or data.get(SHUFFLE_WAITING_KEY) is not True:
        return False
    if data.get(SHUFFLE_OUTCOME_KEY) is not None:
        return False
    checked = data.get(SHUFFLE_CHECKED_KEY)
    return not (isinstance(checked, dict) and checked.get("final") is True)


# --- SH3: runners (environments) ----------------------------------------------------------------------------------


def _checkin(env: Dict[str, Any]) -> Optional[float]:
    for key in ("Checkin", "checkin"):
        value = env.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return float(value)
    return None


def project_environments(raw: Any, now_epoch: float) -> List[Dict[str, Any]]:
    """An org's runners (``GET /getenvironments``) as CoPilot shows them: ``{name, type, online, default}``, archived
    ones left out, each name once (at most 100). ``type`` is ``cloud`` or ``onprem``; ``online`` is ``None`` for a cloud
    runner or one with no checkin, else whether it checked in within ``ONLINE_WINDOW_SECONDS``; ``default`` is Shuffle's
    own org-default flag. A name cleaning would change is left out. Nothing else of Shuffle's (auth, address, queue) is
    copied."""
    out: List[Dict[str, Any]] = []
    seen = set()
    for env in raw if isinstance(raw, list) else []:
        if not isinstance(env, dict):
            continue
        name = env.get("Name") if env.get("Name") is not None else env.get("name")
        if not isinstance(name, str) or clean(name, NAME_MAX) != name or not ENVIRONMENT_NAME.fullmatch(name) or name in seen:
            continue
        if env.get("Archived") is True or env.get("archived") is True:
            continue
        kind = env.get("Type") if env.get("Type") is not None else env.get("type")
        is_cloud = str(kind or "").strip().lower() == "cloud"
        checkin = _checkin(env)
        online: Optional[bool] = None
        if not is_cloud and checkin is not None:
            online = (now_epoch - checkin) <= ONLINE_WINDOW_SECONDS
        seen.add(name)
        out.append({"name": name, "type": "cloud" if is_cloud else "onprem", "online": online, "default": env.get("default") is True})
        if len(out) >= 100:
            break
    return out


def cloud_runner(envs: Any) -> Optional[str]:
    """SB-1: the Shuffle Cloud runner of ``project_environments``' list: the cloud one named ``Cloud``, else the only
    cloud one, else ``None`` (none, or several with none named ``Cloud``). Never an on-premises runner. Pure."""
    clouds = [e.get("name") for e in envs if isinstance(e, dict) and e.get("type") == "cloud"] if isinstance(envs, list) else []
    clouds = [n for n in clouds if isinstance(n, str) and n]
    if "Cloud" in clouds:
        return "Cloud"
    return clouds[0] if len(clouds) == 1 else None


# --- SB-1: one customer per Shuffle organization ------------------------------------------------------------------------


def org_norm(value: Any) -> str:
    """SB-1: a Shuffle org id as compared for sharing (trimmed, lower case); ``""`` for anything but a string. Pure."""
    return value.strip().lower() if isinstance(value, str) else ""


def org_shared(customer_code: Any, org_id: Any, rows: Any, parent_org: Any) -> bool:
    """SB-1: whether ``customer_code``'s org ``org_id`` is shared, the strictest reading: it is the Shuffle connector's
    own parent org (``parent_org``, ignored when blank or not shaped like a Shuffle id), or another customer's mapping
    names it (``rows``: ``(customer_code, org id, enabled)``; another customer is any other code, exact case, and a
    disabled mapping counts: disabling it removes none of that customer's runners or credentials from the org). Ids are
    compared trimmed and case-insensitively. A blank ``org_id`` is never shared (there is no org to share). Pure.

    SB-14: this is the database half of the verdict. An org with sub-organizations (an MSSP parent) is shared too, but
    only Shuffle knows that: ``org_family_from_info`` reads it from ``GET /getinfo`` and ``shuffle_client
    .check_org_family`` applies it once the caller's DB session is closed."""
    org = org_norm(org_id)
    if not org:
        return False
    parent = org_norm(parent_org)
    if parent and SHUFFLE_ID.fullmatch(parent) and parent == org:
        return True
    for row in rows if isinstance(rows, (list, tuple)) else []:
        try:
            code, other, _enabled = row
        except (TypeError, ValueError):
            continue
        if code != customer_code and org_norm(other) == org:
            return True
    return False


# --- SH3: a workflow's steps and definition ---------------------------------------------------------------------------


def workflow_steps(workflow: Any, lookup: Callable[[str, str], Optional[str]]) -> List[Dict[str, str]]:
    """A workflow's steps in Shuffle's order (at most ``MAX_STEPS``): ``{label, app, action, risk}``, each risk from
    ``lookup(app_id, action)``; a step that runs code, or that ``lookup`` doesn't know, is a ``change``. SB-2: so is a
    step whose parameter values hold Shuffle template code (``_step_holds_code``)."""
    actions = workflow.get("actions") if isinstance(workflow, dict) else None
    out: List[Dict[str, str]] = []
    for action in actions if isinstance(actions, list) else []:
        if len(out) >= MAX_STEPS:
            break
        if not isinstance(action, dict):
            continue  # not a step Shuffle would run (the workflow's own risk is already a change)
        name = action.get("name")
        params = [p.get("name") for p in action.get("parameters") or [] if isinstance(p, dict)]
        if is_code_execution(name, params) or _step_holds_code(action):
            risk = None
        else:
            risk = lookup(str(action.get("app_id") or ""), str(name or ""))
        out.append(
            {
                "label": clean(action.get("label") or name, NAME_MAX),
                "app": clean(action.get("app_name"), NAME_MAX),
                "action": clean(name, NAME_MAX),
                "risk": risk if risk in RISK_RANK else "change",
            }
        )
    return out


def _digest(material: Any, length: int = 16) -> str:
    text = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def workflow_definition_digest(workflow: Any) -> str:
    """16 hex characters over what a workflow runs: its steps (sorted by id: app, version, action, label, runner,
    credential and every parameter's name and value), its triggers, its branches and its start. Only the digest leaves:
    a parameter may carry a customer's secret. SB-2: a trigger's parameters and the workflow's variables
    (``workflow_variables``, ``execution_variables``) are Liquid Shuffle evaluates too, so they count, each only when
    present (a workflow without them keeps the digest it had)."""
    wf = workflow if isinstance(workflow, dict) else {}
    steps = []
    for a in wf.get("actions") or []:
        if not isinstance(a, dict):
            steps.append(["", "", "", "", "", "", "", []])
            continue
        params = sorted([str(p.get("name") or ""), argument_text(p.get("value"))] for p in a.get("parameters") or [] if isinstance(p, dict))
        steps.append(
            [
                str(a.get("id") or ""),
                str(a.get("app_id") or ""),
                str(a.get("app_version") or ""),
                str(a.get("name") or ""),
                str(a.get("label") or ""),
                str(a.get("environment") or ""),
                str(a.get("authentication_id") or ""),
                params,
            ]
        )
    steps.sort(key=lambda s: s[0])
    triggers = sorted(
        (
            [str(t.get("id") or ""), str(t.get("trigger_type") or "")]
            + ([json.dumps(t.get("parameters"), sort_keys=True, default=str)] if t.get("parameters") else [])
        )
        for t in wf.get("triggers") or []
        if isinstance(t, dict)
    )
    branches = [
        [str(b.get("source_id") or ""), str(b.get("destination_id") or ""), b.get("conditions")]
        for b in wf.get("branches") or []
        if isinstance(b, dict)
    ]
    branches.sort(key=lambda b: (b[0], b[1]))
    material: Dict[str, Any] = {"actions": steps, "triggers": triggers, "branches": branches, "start": wf.get("start")}
    for key in ("workflow_variables", "execution_variables"):
        if wf.get(key):
            material[key] = wf.get(key)
    return _digest(material)


def schema_digest(input_schema: Any, required: Any = ()) -> str:
    """16 hex characters over an action's inputs as CoPilot offers them: each input's type, enum, default and item type,
    and which are required (descriptions left out: rewording one isn't a change)."""
    props = input_schema.get("properties") if isinstance(input_schema, dict) else None
    material: Dict[str, Any] = {}
    for name, spec in (props if isinstance(props, dict) else {}).items():
        spec = spec if isinstance(spec, dict) else {}
        material[str(name)] = {k: spec.get(k) for k in ("type", "enum", "default", "items")}
    req = sorted(str(r) for r in (required or []) if isinstance(r, str))
    return _digest({"properties": material, "required": req})


# --- SH3: what an approval of a Shuffle change block is judged against -------------------------------------------

SNAPSHOT_KIND_ACTION = "shuffle_action"
SNAPSHOT_KIND_WORKFLOW = "shuffle_workflow"
#: SB-5: a datastore entry a delete would remove (``datastore_snapshot``).
SNAPSHOT_KIND_DATASTORE = "shuffle_datastore"
SNAPSHOT_KINDS: FrozenSet[str] = frozenset({SNAPSHOT_KIND_ACTION, SNAPSHOT_KIND_WORKFLOW, SNAPSHOT_KIND_DATASTORE})
#: The fields of a snapshot whose change the approver must acknowledge (``drift``).
SNAPSHOT_DRIFT_FIELDS: Dict[str, Tuple[str, ...]] = {
    SNAPSHOT_KIND_ACTION: (
        "app_name",
        "app_version",
        "action_title",
        "risk",
        "hint_read_only",
        "hint_destructive",
        "hint_idempotent",
        "hint_open_world",
        "input_schema",
        "credential",
        "environment",
    ),
    SNAPSHOT_KIND_WORKFLOW: ("workflow_name", "risk", "workflow_definition", "workflow_steps", "dest_keys"),
    SNAPSHOT_KIND_DATASTORE: ("value_digest",),
}
#: The fields that say which action or workflow (and whose): a change is ``target_changed``, never acknowledgeable.
SNAPSHOT_IDENTITY: Dict[str, Tuple[str, ...]] = {
    SNAPSHOT_KIND_ACTION: ("org_ref", "app_id", "action"),
    SNAPSHOT_KIND_WORKFLOW: ("org_ref", "workflow_id"),
    SNAPSHOT_KIND_DATASTORE: ("org_ref", "key", "category"),
}
#: The diff key for an identity change (the raw ids never go into a diff).
ORGANIZATION_FIELD = "organization"
#: How the approval card and a refusal name each diff key.
SNAPSHOT_FIELD_LABELS: Dict[str, str] = {
    ORGANIZATION_FIELD: "Shuffle organization",
    "app_name": "app name",
    "app_version": "app version",
    "action_title": "action title",
    "risk": "Shuffle risk",
    "hint_read_only": "read-only hint",
    "hint_destructive": "destructive hint",
    "hint_idempotent": "idempotent hint",
    "hint_open_world": "open-world hint",
    "input_schema": "action inputs",
    "credential": "credential",
    "environment": "runner (environment)",
    "workflow_name": "workflow name",
    "workflow_definition": "workflow definition (a step's parameters, runner or credential, a trigger or a branch)",
    "workflow_steps": "workflow steps",
    "dest_keys": "where the workflow sends CoPilot's arguments (an address, recipient, URL or header)",
    "value_digest": "stored value",
}
#: How a Shuffle block's missing queue-time baseline is named (the diff key stays ``baseline``).
SNAPSHOT_BASELINE_LABEL = "no record of the Shuffle action or workflow from when it was queued"
#: SB-5: the same for a datastore delete.
SNAPSHOT_BASELINE_LABEL_DATASTORE = "no record of the Shuffle datastore entry from when it was queued"


def org_ref(org_id: Any) -> str:
    """12 hex characters naming an org in a snapshot (Shuffle's own org id is never stored there)."""
    return hashlib.sha256(str(org_id or "").encode("utf-8")).hexdigest()[:12]


def inputs_summary(input_schema: Any, required: Any = ()) -> str:
    """An action's inputs as the approver reads them, sorted by name: ``name (type, required); ...`` (no description,
    default or value). ``""``: no inputs."""
    props = input_schema.get("properties") if isinstance(input_schema, dict) else None
    req = {r for r in (required or []) if isinstance(r, str)}
    parts = []
    for name in sorted(str(n) for n in (props if isinstance(props, dict) else {})):
        spec = props.get(name) if isinstance(props.get(name), dict) else {}
        kind = spec.get("type") if isinstance(spec.get("type"), str) else "any"
        parts.append(f"{clean(name, 64)} ({clean(kind, 16)}{', required' if name in req else ''})")
    return clean("; ".join(parts), 2000)


def _short_ref(value: Any) -> str:
    """8 hex characters naming a value in a drift diff without showing it (a credential id) or to bind a digest."""
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()[:8]


def action_snapshot(
    *,
    org_id: str,
    app_id: str,
    app_name: str,
    app_version: str,
    action: str,
    action_title: str,
    risk: str,
    hints: Any,
    input_schema: Any,
    required: Any,
    credential_id: Optional[str],
    credential_label: Optional[str],
    environment: str,
    environment_chosen: bool,
    now_iso: str,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    """A Shuffle action as an approval judges it (the approval card shows it): flat, its keys are the drift diff's.
    SH7b: ``category`` (``EDR · Isolate host``) is what a category block was resolved from, shown only, never compared
    (the real app and action are the identity)."""
    h = hints if isinstance(hints, dict) else {}

    def flag(key: str) -> Optional[bool]:
        value = h.get(key)
        return value if isinstance(value, bool) else None

    snap = {
        "kind": SNAPSHOT_KIND_ACTION,
        "org_ref": org_ref(org_id),
        "app_id": app_id,
        "app_name": clean(app_name, NAME_MAX),
        "app_version": clean(app_version, 32),
        "action": action,
        "action_title": clean(action_title, TITLE_MAX),
        "risk": risk if risk in RISK_RANK else "change",
        "hint_read_only": flag("read_only"),
        "hint_destructive": flag("destructive"),
        "hint_idempotent": flag("idempotent"),
        "hint_open_world": flag("open_world"),
        "input_schema": schema_digest(input_schema, required),
        "inputs_summary": inputs_summary(input_schema, required),
        "credential_id": credential_id or None,
        "credential": (clean(credential_label, NAME_MAX) or None) if credential_id else None,
        "environment": environment,
        "environment_chosen": bool(environment_chosen),
        "captured_at": now_iso,
    }
    if category:
        snap["category"] = clean(category, NAME_MAX)
    return snap


def workflow_snapshot(
    *,
    org_id: str,
    workflow_id: str,
    workflow: Any,
    risk: str,
    steps: List[Dict[str, str]],
    definition: str,
    now_iso: str,
    dataflow: Optional[WorkflowDataflow] = None,
) -> Dict[str, Any]:
    """A customer's Shuffle workflow as an approval judges it: flat, its keys are the drift diff's. ``workflow_edited`` is
    Shuffle's own stamp, shown, never compared (the definition digest is). SB-2: ``dest_keys`` is where its steps send
    CoPilot's arguments (``WorkflowDataflow.routes``: key and input names, never a value)."""
    wf = workflow if isinstance(workflow, dict) else {}
    flow = dataflow if isinstance(dataflow, WorkflowDataflow) else workflow_dataflow(wf)
    edited = wf.get("edited")
    actions = wf.get("actions")
    return {
        "kind": SNAPSHOT_KIND_WORKFLOW,
        "org_ref": org_ref(org_id),
        "workflow_id": workflow_id,
        "workflow_name": clean(wf.get("name"), NAME_MAX),
        "workflow_edited": edited if isinstance(edited, int) and not isinstance(edited, bool) else (clean(edited, 64) or None),
        "risk": risk if risk in RISK_RANK else "change",
        "workflow_definition": definition,
        "workflow_steps": [dict(s) for s in steps],
        "step_count": len(actions) if isinstance(actions, list) else 0,
        "dest_keys": list(flow.routes),
        "captured_at": now_iso,
    }


def steps_text(steps: Any) -> str:
    """A workflow's steps as one line (how a drift diff shows them): ``label: app · action (risk); ...``."""
    parts = []
    for s in steps if isinstance(steps, list) else []:
        if isinstance(s, dict):
            parts.append(f"{s.get('label') or ''}: {s.get('app') or ''} · {s.get('action') or ''} ({s.get('risk') or 'change'})")
    return "; ".join(parts)


def _credential_text(snap: Dict[str, Any], with_ref: bool) -> str:
    credential_id = snap.get("credential_id")
    if not credential_id:
        return "none"
    label = snap.get("credential") or "no label"
    return f"{label} (ref {_short_ref(credential_id)})" if with_ref else str(label)


def _inputs_text(snap: Dict[str, Any]) -> str:
    summary = snap.get("inputs_summary")
    text = (summary or "no inputs") if isinstance(summary, str) else "not recorded"
    return f"{text} (ref {str(snap.get('input_schema') or '')[:8]})"


def _drift_value(kind: str, field: str, snap: Dict[str, Any], with_ref: bool = False, changed: bool = False) -> Any:
    """How a drift field reads in a diff. Readable where the raw value isn't: the credential by its label (with a short
    reference to its id when the id itself changed), the inputs by name, type and required flag (with a short reference
    to their digest, so a choice or default that changed still shows), the workflow definition as a short reference to
    its digest (a parameter may be a secret), the steps as one line. Never a raw id or value."""
    if field == "workflow_steps":
        return steps_text(snap.get(field))
    if field == "credential":
        return _credential_text(snap, with_ref)
    if field == "input_schema":
        return _inputs_text(snap)
    if field == "workflow_definition":
        ref = str(snap.get(field) or "")[:8]
        return f"changed (ref {ref})" if changed else f"ref {ref}"
    if field == "dest_keys":
        return _routes_text(snap.get(field))
    if field == "value_digest":
        return _datastore_value_text(snap)
    return snap.get(field)


def _routes_text(routes: Any) -> str:
    """SB-2: a workflow's routes as one line (``none`` when it has none; ``not recorded`` for a snapshot taken before
    SB-2)."""
    if not isinstance(routes, list):
        return "not recorded"
    return "; ".join(str(r) for r in routes) or "none"


def snapshot_diff(queued: Any, now: Any) -> Tuple[Optional[str], Dict[str, Dict[str, Any]]]:
    """Compare a Shuffle change block's queue-time snapshot with Shuffle now: ``("target_changed", diff)`` when it names
    another action, workflow or organization (the diff then says only ``organization``: no raw id), else ``(None,
    diff)`` with ``{field: {queued, now}}`` for each drift field that changed, read as ``_drift_value`` shows it (the
    credential compared by id and label, the inputs and the definition by their digests). Never compared:
    ``captured_at``, ``environment_chosen``, ``workflow_edited``, ``step_count``, ``inputs_summary`` (the digest
    covers it)."""
    q = queued if isinstance(queued, dict) else {}
    n = now if isinstance(now, dict) else {}
    kind = n.get("kind")
    if q.get("kind") != kind or kind not in SNAPSHOT_KINDS or any(q.get(f) != n.get(f) for f in SNAPSHOT_IDENTITY[kind]):
        return "target_changed", {ORGANIZATION_FIELD: {"queued": "as queued", "now": "changed"}}
    diff: Dict[str, Dict[str, Any]] = {}
    for f in SNAPSHOT_DRIFT_FIELDS[kind]:
        if f == "credential":
            id_changed = (q.get("credential_id") or None) != (n.get("credential_id") or None)
            if id_changed or q.get("credential") != n.get("credential"):
                diff[f] = {"queued": _credential_text(q, id_changed), "now": _credential_text(n, id_changed)}
            continue
        if f == "workflow_steps":
            a, b = steps_text(q.get(f)), steps_text(n.get(f))
            if a != b:
                diff[f] = {"queued": a, "now": b}
            continue
        if f == "dest_keys":
            # SB-2: a snapshot queued before SB-2 has no routes: drift only when the workflow routes an argument now.
            before, after = q.get(f), n.get(f)
            if (not isinstance(before, list) and isinstance(after, list) and after) or (isinstance(before, list) and before != after):
                diff[f] = {"queued": _routes_text(before), "now": _routes_text(after)}
            continue
        if q.get(f) != n.get(f):
            diff[f] = {"queued": _drift_value(kind, f, q), "now": _drift_value(kind, f, n, changed=True)}
    return None, diff


def snapshot_baseline_values(now: Any) -> Dict[str, Dict[str, Any]]:
    """SH3: for a block queued without a snapshot, what the approval will run: every drift field of the snapshot read
    now, as ``{field: {queued: None, now: value}}`` (read as in ``snapshot_diff``). The approver sees it, and the
    drift fingerprint binds to it."""
    n = now if isinstance(now, dict) else {}
    kind = n.get("kind")
    if kind not in SNAPSHOT_KINDS:
        return {}
    return {f: {"queued": None, "now": _drift_value(kind, f, n, with_ref=True)} for f in SNAPSHOT_DRIFT_FIELDS[kind]}


# --- SH3: Shuffle's app-run limit, from ``GET /getinfo`` -----------------------------------------------------------


def _int(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def runs_blocked_from_info(data: Any, org_id: str) -> Optional[bool]:
    """Whether ``GET /getinfo`` says ``org_id`` has used its app runs: ``True`` (usage at or past the limit), ``False``
    (under it), ``None`` (it says nothing usable for that org).

    The shape is the one Shuffle answered live (2026-11-24, Shuffle Cloud, read with the org's ``Org-Id``): the
    figures sit at the top level as integers, ``app_execution_limit`` and ``app_execution_usage`` (beside
    ``app_executions_suborgs``, not used), and belong to ``active_org`` (whose ``id`` must be ``org_id``; ``orgs[]``
    entries carry no figures). Integers only; a limit of 0 or less is no limit. On that Shuffle the usage read 0 while
    execute refused runs for the org's app-run limit, so a ``False`` here never clears what a refused run taught
    (``shuffle_client.runs_blocked_noted``)."""
    if not isinstance(data, dict) or not org_id:
        return None
    active = data.get("active_org")
    if not isinstance(active, dict) or active.get("id") != org_id:
        return None
    limit, usage = _int(data.get("app_execution_limit")), _int(data.get("app_execution_usage"))
    if limit is None or usage is None or limit <= 0:
        return None
    return usage >= limit


# --- SB-14: an organization with sub-organizations is shared ----------------------------------------------------------

#: SB-14: the most entries of ``child_orgs`` and of ``orgs`` read from one getinfo answer.
MAX_FAMILY_ENTRIES = 5000


def _family_entries(value: Any) -> List[Any]:
    return value[:MAX_FAMILY_ENTRIES] if isinstance(value, list) else []


def org_family_from_info(data: Any, org_id: Any) -> Optional[bool]:
    """SB-14: whether ``GET /getinfo``, asked with ``Org-Id: org_id``, says that org has sub-organizations: ``True``
    (it does, so it is shared: its runners, credentials and workflows may serve other customers), ``False`` (no sign of
    any), ``None`` (the answer says nothing usable for that org; the caller fails closed).

    From Shuffle's open-source backend (never the live API): ``structs.go`` ``OrgMini`` carries ``child_orgs``
    (``[]OrgMini``, no ``omitempty``, so an org without children answers ``null``) and ``creator_org`` (the parent of a
    sub-org); ``HandleInfo`` carries ``active_org`` (``OrgMini``), ``orgs`` (``[]OrgMini``) and the counter
    ``app_executions_suborgs``. ``main.go``'s ``handleInfo`` builds ``active_org`` from the stored org with its
    ``CreatorOrg`` and ``ChildOrgs``, and each other ``orgs[]`` entry with its ``CreatorOrg``; when it moves the user
    to a parent org it answers ``{"success": true, "reason": ..., "switch_parent": true}`` instead (no verdict).

    ``True`` when any of these holds (each can only tighten the verdict): ``active_org.child_orgs`` lists an org other
    than this one; an ``orgs[]`` entry other than this one names it as its ``creator_org``; or
    ``app_executions_suborgs`` is a positive integer and ``active_org.creator_org`` is empty (open-source ``main.go``
    never sets that counter: it is a Shuffle Cloud figure, and on a sub-org it may be its parent's total, so it is
    trusted on a top-level org only). A sub-org (``creator_org`` set) is not shared by that alone: it is the MSSP's
    normal per-customer unit. ``None`` for anything but a dict, ``success: false``, ``switch_parent``, an
    ``active_org`` that isn't this org's (ids compared as ``org_norm`` does), a ``child_orgs`` that is neither null
    nor a list, or (when nothing says True) a ``child_orgs`` entry whose id can't be read. Only the top level is read,
    at most ``MAX_FAMILY_ENTRIES`` entries per list. Pure.

    Residual: when ``handleInfo``'s own ``GetOrg`` fails it only logs, and answers the user's ``ActiveOrg`` (id and
    name set by the Org-Id authentication a moment earlier, from the same, cached, org record) without ``child_orgs``;
    nothing in that answer tells it apart from an org without children, so it reads ``False``. The authentication had
    just loaded that record, so the window is a datastore error between two reads of it (``SHUFFLE_INTEGRATION.md``)."""
    org = org_norm(org_id)
    if not org or not isinstance(data, dict):
        return None
    if data.get("success") is False or "switch_parent" in data:
        return None
    active = data.get("active_org")
    if not isinstance(active, dict) or org_norm(active.get("id")) != org:
        return None
    children = active.get("child_orgs")
    if children is not None and not isinstance(children, list):
        return None
    # Every child_orgs entry is evidence: one naming another org is a child (True); one whose id can't be read (not an
    # object, a missing, blank or non-string id) leaves the answer unknown (None), never "no children". Only an entry
    # naming this org itself says nothing.
    unreadable_child = False
    for entry in _family_entries(children):
        raw = entry.get("id") if isinstance(entry, dict) else None
        child = org_norm(raw) if isinstance(raw, str) else ""
        if not child:
            unreadable_child = True
        elif child != org:
            return True
    for entry in _family_entries(data.get("orgs")):
        if not isinstance(entry, dict):
            continue
        other = org_norm(entry.get("id"))
        if other and other != org and org_norm(entry.get("creator_org")) == org:
            return True
    suborg_runs = _int(data.get("app_executions_suborgs"))
    if suborg_runs is not None and suborg_runs > 0 and not org_norm(active.get("creator_org")):
        return True
    if unreadable_child:
        return None
    return False


# --- SB-5: the org's datastore (Shuffle's cache API: no app run, no helper workflow) ---------------------------------
# Confirmed in Shuffle's open-source backend (``shuffle-shared/datastore.go``, routes in ``Shuffle/backend/go-app``):
# ``POST /api/v1/orgs/{org}/get_cache|set_cache|delete_cache`` take ``{org_id, key, category[, value]}`` (the body's
# ``org_id`` must equal the path's, else 401), ``GET /api/v1/orgs/{org}/list_cache?category=&top=`` lists the active
# org's keys (``{success, keys, cursor, ...}``). A category is stored lower-cased with spaces as ``_`` and ``default``
# as no category (``normalizeOrgCacheCategory``); an entry's id is ``url.QueryEscape("<org>_<key>[_<category>]")`` cut
# at 127 characters, so two keys can share an id; a get also falls back to a case-insensitive key match. A missing
# key is a 400 ``{"success": false, "reason": "Failed authentication or key doesn't exist"}`` (a delete: "Failed to get
# key. Does it exist? ..."). The get's 400 is also its answer to a datastore error other than "no such entity", so a
# write can't trust it to rule out another entry under its id: a key CoPilot writes or deletes holds no ``_``
# (``DATASTORE_WRITE_KEY``), so only a key containing ``_copilot`` could share its id. Its 401 (the key's user not in
# the org, or the ``protected`` category) is a refusal, never a missing key. ``protected`` and Shuffle's own categories
# are never read (``DATASTORE_RESTRICTED_CATEGORIES``). ``DELETE /cache/{key}`` takes no category and is never used.

#: A key CoPilot reads, writes or deletes: plain letters, digits and ``_ . : @ -`` (no space: Shuffle trims them).
DATASTORE_KEY = re.compile(r"[A-Za-z0-9_.:@-]{1,128}")
#: A key CoPilot writes or deletes: the same without ``_`` (Shuffle builds an entry's id as ``<org>_<key>_<category>``,
#: so an ``_`` in the key lets another key and category share it).
DATASTORE_WRITE_KEY = re.compile(r"[A-Za-z0-9.:@-]{1,128}")
#: A category CoPilot reads (any of the customer's own org).
DATASTORE_READ_CATEGORY = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
#: A category CoPilot writes or deletes in: ``copilot`` or ``copilot_<name>``, never a Shuffle workflow's own.
DATASTORE_WRITE_CATEGORY = re.compile(r"copilot(?:_[a-z0-9_.-]{1,64})?")
DATASTORE_DEFAULT_CATEGORY = "copilot"
#: Categories CoPilot never reads, compared as Shuffle stores them (``datastore_norm_category``): ``protected`` (Shuffle
#: limits it to org admins, and CoPilot's key is one) and Shuffle's own (its vulnerability store, ``shuffle-*``).
DATASTORE_RESTRICTED_CATEGORIES: FrozenSet[str] = frozenset({"protected", "vulns", "vulnerabilities"})
DATASTORE_RESTRICTED_PREFIXES: Tuple[str, ...] = ("shuffle-", "shuffle_")
#: The read block's two modes (a select): one key, or a category's keys. Anything but the list mode reads one key.
DATASTORE_MODE_KEY = "key"
DATASTORE_MODE_LIST = "list"
DATASTORE_MODES: Tuple[str, ...] = (DATASTORE_MODE_KEY, DATASTORE_MODE_LIST)
#: The largest value a write stores (UTF-8 bytes).
MAX_DATASTORE_VALUE_BYTES = 64 * 1024
#: The most keys a category read asks Shuffle for (one page, never followed).
DATASTORE_LIST_TOP = 50
#: How much of each value a category read keeps (UTF-8 bytes).
DATASTORE_ITEM_VALUE_MAX = 2000
#: Shuffle cuts an entry's escaped id here: an id longer than this could be another key's.
DATASTORE_ID_MAX = 127
#: The most datastore blocks one run may hold (their own cap: they use no app run).
MAX_DATASTORE_BLOCKS_PER_RUN = 20
#: The engine's limit for a datastore block (a write reads, then writes: two calls of at most ``CALL_DEADLINE`` each).
DATASTORE_BLOCK_TIMEOUT = 90
#: How much of a value a delete's approval card shows (characters, scrubbed).
DATASTORE_PREVIEW_MAX = 500
#: The most a read's output may take as JSON (every character escaped): ``MAX_RESULT_BYTES`` less room for its flags.
DATASTORE_READ_BUDGET = MAX_RESULT_BYTES - 256

DATASTORE_NEEDS_KEY = "Name the datastore key to read, or choose to list the category's keys"
DATASTORE_KEY_EMPTY = "The datastore key to read is empty (the alert entity or value it is bound to holds nothing), so nothing was read"
DATASTORE_WRITE_KEY_INVALID = (
    "A datastore key CoPilot writes or deletes can't hold _ (Shuffle could file it under another key's name); use " ". : @ or - instead"
)
DATASTORE_KEY_INVALID = (
    "A datastore key is 1 to 128 letters, digits or . _ : @ -, holds nothing secret-looking and doesn't end with "
    "_ followed by its category"
)
DATASTORE_CATEGORY_INVALID = "A datastore category is 1 to 128 letters, digits or . _ : -"
DATASTORE_CATEGORY_REFUSED = (
    "CoPilot writes and deletes only in the copilot category or one starting with copilot_, never in a Shuffle " "workflow's own"
)
DATASTORE_CATEGORY_SHAPE = "A copilot_ category is copilot_ followed by 1 to 64 letters, digits or . _ -"
DATASTORE_CATEGORY_RESTRICTED = "CoPilot doesn't read Shuffle's protected category or its own internal categories"
DATASTORE_VALUE_INVALID = (
    "A datastore value must be plain text or JSON of at most 64 KB, without control characters (tabs and line breaks "
    "are fine), Shuffle template syntax or anything secret-looking"
)
DATASTORE_VALUE_EMPTY = "The value to store in the Shuffle datastore is empty"
DATASTORE_VALUE_TOO_LARGE = "The value to store in the Shuffle datastore is larger than 64 KB"
DATASTORE_VALUE_CONTROL = "The value to store in the Shuffle datastore holds control or hidden characters"
DATASTORE_VALUE_TEMPLATE = "The value to store holds Shuffle template syntax, which CoPilot does not pass on"
DATASTORE_VALUE_SECRET = "The value to store looks like it holds a secret, so CoPilot won't store it in Shuffle"
DATASTORE_ID_TOO_LONG = "This datastore key and category are too long for Shuffle to keep apart from other keys"
DATASTORE_KEY_CONFLICT = (
    "Shuffle keeps another key or category under the same name as this one, so CoPilot won't overwrite it; choose " "another key"
)
DATASTORE_RATE_LIMITED = "Shuffle is rate-limiting this organization; nothing was sent to its datastore"
DATASTORE_WRITE_UNCONFIRMED = "Shuffle did not confirm the datastore write; it may have been stored, so check Shuffle before writing again"
DATASTORE_DELETE_UNCONFIRMED = (
    "Shuffle did not confirm the datastore delete; it may have been removed, so check Shuffle before deleting again"
)
DATASTORE_GONE = "The Shuffle datastore has no such key in this category (nothing was deleted)"
DATASTORE_DELETE_NEEDS_APPROVAL = "A datastore delete runs only once it is approved"
TARGET_GONE_DATASTORE = "The Shuffle datastore entry is gone, or another key now holds its name, so it can't be deleted as approved"
CHANGED_SINCE_APPROVAL_DATASTORE = (
    "The Shuffle datastore entry changed after it was approved, so nothing was deleted; launch the playbook again"
)
CHECK_FAILED_DATASTORE = "Couldn't check the Shuffle datastore entry; try again"

DATASTORE_UNTRUSTED_ID = (
    "A datastore key or category must be typed or an alert entity: fetched data can't choose which entry is read, written " "or deleted"
)
#: The executor's refusal when fetched data reaches a datastore block's key or category (same prefix as its others).
DATASTORE_UNTRUSTED_REFUSED = "Refused for safety: a datastore key or category must be typed or an alert entity; fetched data can't choose which entry is read, written or deleted"

#: SB-5's validation codes (fixed texts: ``domain.validate.FIXED_MESSAGES``).
DATASTORE_ISSUE_NEEDS_KEY = "shuffle_datastore_needs_key"
DATASTORE_ISSUE_KEY = "shuffle_datastore_key_invalid"
DATASTORE_ISSUE_WRITE_KEY = "shuffle_datastore_key_underscore"
DATASTORE_ISSUE_CATEGORY_SHAPE = "shuffle_datastore_category_shape"
DATASTORE_ISSUE_CATEGORY_RESTRICTED = "shuffle_datastore_category_restricted"
DATASTORE_ISSUE_CATEGORY = "shuffle_datastore_category_invalid"
DATASTORE_ISSUE_CATEGORY_REFUSED = "shuffle_datastore_category_refused"
DATASTORE_ISSUE_VALUE = "shuffle_datastore_value_invalid"
DATASTORE_ISSUE_TOO_MANY = "shuffle_datastore_too_many_blocks"

FIXED_TEXTS = FIXED_TEXTS + (
    DATASTORE_NEEDS_KEY,
    DATASTORE_KEY_EMPTY,
    DATASTORE_WRITE_KEY_INVALID,
    DATASTORE_CATEGORY_SHAPE,
    DATASTORE_CATEGORY_RESTRICTED,
    DATASTORE_UNTRUSTED_ID,
    DATASTORE_UNTRUSTED_REFUSED,
    DATASTORE_KEY_INVALID,
    DATASTORE_CATEGORY_INVALID,
    DATASTORE_CATEGORY_REFUSED,
    DATASTORE_VALUE_INVALID,
    DATASTORE_VALUE_EMPTY,
    DATASTORE_VALUE_TOO_LARGE,
    DATASTORE_VALUE_CONTROL,
    DATASTORE_VALUE_TEMPLATE,
    DATASTORE_VALUE_SECRET,
    DATASTORE_ID_TOO_LONG,
    DATASTORE_KEY_CONFLICT,
    DATASTORE_RATE_LIMITED,
    DATASTORE_WRITE_UNCONFIRMED,
    DATASTORE_DELETE_UNCONFIRMED,
    DATASTORE_GONE,
    DATASTORE_DELETE_NEEDS_APPROVAL,
    TARGET_GONE_DATASTORE,
    CHANGED_SINCE_APPROVAL_DATASTORE,
    CHECK_FAILED_DATASTORE,
)

# --- SB-10: values stored under a secret-named key or category -------------------------------------------------------
# ``scrub_result`` replaces a JSON field named like a secret, but a datastore entry's own key or category was never
# judged: a raw string under ``graph_access_token`` or in ``copilot_tokens`` was kept and shown in full. Such a value is
# now hidden wherever it leaves CoPilot (a read of one key, a category's items, a for-each's rows, a delete's approval
# snapshot), keeping only its size and a fixed reason; a delete's drift is still judged by its digest. CoPilot never
# writes under such a key or category (``store=True`` in ``datastore_key`` / ``datastore_category``).

DATASTORE_VALUE_HIDDEN = (
    "Value hidden: the key or category it is stored under is named like a secret (a password, token or API key), so "
    "CoPilot doesn't show it"
)
DATASTORE_SECRET_NAME = (
    "CoPilot doesn't store a value under a datastore key or category named like a secret (a password, token or API key); "
    "keep credentials in Shuffle's saved credentials"
)
DATASTORE_ISSUE_SECRET_NAME = "shuffle_datastore_secret_name"

FIXED_TEXTS = FIXED_TEXTS + (DATASTORE_VALUE_HIDDEN, DATASTORE_SECRET_NAME)


#: What separates the words of a datastore name. ``SECRET_NAME`` was written for JSON field names (``api_key``,
#: ``api-key``), but a write key can't hold ``_`` and uses ``.`` ``:`` ``@`` instead (``jira.api.key``), so every run
#: of other characters reads as ``_`` before the rule is applied.
_NAME_SEPARATORS = re.compile(r"[^A-Za-z0-9]+")


def _secret_named(text: str) -> bool:
    return SECRET_NAME.search(_NAME_SEPARATORS.sub("_", text[:_TOKEN_SCAN_MAX])) is not None


def datastore_secret_named(key: Any, category: Any = None) -> bool:
    """Whether a datastore entry's key, or its category as Shuffle stores it, is named like a secret (``SECRET_NAME``, the
    rule ``scrub_result`` applies to a JSON field's name, with any run of characters other than letters and digits read
    as ``_``): its value is then never shown, and CoPilot never writes under it. The one definition both the read hiding
    and the write refusal use. Pure."""
    if isinstance(key, str) and _secret_named(key):
        return True
    return _secret_named(datastore_norm_category(category))


_DATASTORE_MISSING = re.compile(r"(?i)does it exist|doesn'?t exist|does not exist|not found")
#: The statuses a "no such key" answer comes with: Shuffle's 400 (404 tolerated). Its 401 is a refusal (the key's user
#: not in the org, or ``protected``) and its 500 a failure, never a missing key.
_DATASTORE_MISSING_STATUSES = frozenset({400, 404})


def datastore_norm_category(value: Any) -> str:
    """A category as Shuffle stores it: trimmed, lower-cased, spaces as ``_``; ``default`` is no category (``""``)."""
    text = str(value or "").strip().lower().replace(" ", "_")
    return "" if text == "default" else text


def datastore_blank(value: Any) -> bool:
    """Whether an input is unset: missing, or text that is only spaces."""
    return value is None or (isinstance(value, str) and not value.strip())


def datastore_restricted(category: Any) -> bool:
    """Whether a category is one CoPilot never reads: ``protected`` or one of Shuffle's own. Pure."""
    norm = datastore_norm_category(category)
    return norm in DATASTORE_RESTRICTED_CATEGORIES or norm.startswith(DATASTORE_RESTRICTED_PREFIXES)


def datastore_category(value: Any, *, write: bool, store: bool = False) -> Tuple[Optional[str], Optional[str]]:
    """``(category, None)`` or ``(None, fixed problem)``, the category lower-cased as Shuffle stores it. Empty is
    ``copilot``; a read takes any well-formed category of the customer's org but ``protected`` and Shuffle's own
    (``DATASTORE_CATEGORY_RESTRICTED``); a write or delete only ``copilot`` / ``copilot_<name>``
    (``DATASTORE_CATEGORY_SHAPE`` for a ``copilot_`` name of the wrong shape). ``store`` (a write, never a read or a
    delete): a category named like a secret is ``DATASTORE_SECRET_NAME`` (SB-10). Pure."""
    if datastore_blank(value):
        return DATASTORE_DEFAULT_CATEGORY, None
    if not isinstance(value, str):
        return None, DATASTORE_CATEGORY_INVALID
    text = value.strip().lower()
    if not DATASTORE_READ_CATEGORY.fullmatch(text):
        return None, DATASTORE_CATEGORY_INVALID
    if datastore_restricted(text):
        return None, DATASTORE_CATEGORY_RESTRICTED
    if write and not DATASTORE_WRITE_CATEGORY.fullmatch(text):
        return None, DATASTORE_CATEGORY_SHAPE if text.startswith("copilot_") else DATASTORE_CATEGORY_REFUSED
    if store and datastore_secret_named(None, text):
        return None, DATASTORE_SECRET_NAME
    return text, None


def datastore_key(
    value: Any,
    category: Optional[str] = None,
    *,
    write: bool = False,
    store: bool = False,
) -> Tuple[Optional[str], Optional[str]]:
    """``(key, None)`` or ``(None, fixed problem)``. A whole number is read as its text. A key that doesn't match
    ``DATASTORE_KEY``, that ``redact_secrets`` would change, that ends with ``_<category>`` or equals its category
    (Shuffle's lookup then skips the category and reads another key's entry) is ``DATASTORE_KEY_INVALID``; for a write
    (``store``, SB-10) a key named like a secret is ``DATASTORE_SECRET_NAME``; for a write or delete, a key holding ``_``
    is ``DATASTORE_WRITE_KEY_INVALID``. Pure."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return None, DATASTORE_KEY_INVALID
    text = value.strip()
    if not DATASTORE_KEY.fullmatch(text) or redact_secrets(text) != text:
        return None, DATASTORE_KEY_INVALID
    norm = datastore_norm_category(category)
    if norm and f"_{text.lower()}".endswith(f"_{norm}"):
        return None, DATASTORE_KEY_INVALID
    if store and datastore_secret_named(text):
        return None, DATASTORE_SECRET_NAME
    if write and not DATASTORE_WRITE_KEY.fullmatch(text):
        return None, DATASTORE_WRITE_KEY_INVALID
    return text, None


def _unsafe_value_char(ch: str) -> bool:
    if ch in ("\t", "\n"):
        return False
    return unicodedata.category(ch) in ("Cc", "Cf", "Cs")


def datastore_value(value: Any, secrets: Tuple[str, ...] = ()) -> Tuple[Optional[str], Optional[str]]:
    """``(text, None)`` or ``(None, fixed problem)``: the value a write stores. Text is kept as given; a number, a boolean,
    an object or a list is stored as compact JSON. Refused: empty, over ``MAX_DATASTORE_VALUE_BYTES`` of UTF-8, a
    control character but tab and newline, a format or surrogate character, Shuffle template syntax (its workflows
    render a value with Liquid), anything ``redact_secrets`` would change, or one of ``secrets`` (the deployment's key).
    Pure."""
    if value is None:
        return None, DATASTORE_VALUE_EMPTY
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
        except (TypeError, ValueError, RecursionError):
            return None, DATASTORE_VALUE_INVALID
    if not text.strip():
        return None, DATASTORE_VALUE_EMPTY
    if len(text) > MAX_DATASTORE_VALUE_BYTES or len(text.encode("utf-8", "surrogatepass")) > MAX_DATASTORE_VALUE_BYTES:
        return None, DATASTORE_VALUE_TOO_LARGE
    if any(_unsafe_value_char(ch) for ch in text):
        return None, DATASTORE_VALUE_CONTROL
    try:
        templated = _holds_template(value) or _holds_template(text)
    except RecursionError:
        templated = True
    if templated:
        return None, DATASTORE_VALUE_TEMPLATE
    if redact_secrets(text) != text or any(s and len(s) >= 4 and s in text for s in secrets):
        return None, DATASTORE_VALUE_SECRET
    return text, None


def datastore_id(org_id: str, key: str, category: str) -> str:
    """The id Shuffle keeps an entry under, before its 127-character cut: ``url.QueryEscape`` of
    ``<org>_<key>[_<category>]`` (``quote_plus`` escapes exactly the same characters)."""
    raw = f"{org_id}_{key}"
    norm = datastore_norm_category(category)
    if norm:
        raw = f"{raw}_{norm}"
    return quote_plus(raw, safe="")


def datastore_id_fits(org_id: str, key: str, category: str) -> bool:
    """Whether the entry's escaped id fits Shuffle's 127 characters (past them two keys can share one)."""
    return len(datastore_id(org_id, key, category)) <= DATASTORE_ID_MAX


def datastore_missing(status: int, data: Any, *, read: bool = True) -> bool:
    """Whether Shuffle's answer to a get (``read``) or delete says the key doesn't exist: ``success: false`` with a reason
    saying so on a 400 (404 tolerated; a 401 or 500 with that text is a refusal or a failure), or a get's success with
    no text value. Pure."""
    if isinstance(data, dict) and data.get("success") is False:
        reason = data.get("reason")
        if status not in _DATASTORE_MISSING_STATUSES or not isinstance(reason, str):
            return False
        return _DATASTORE_MISSING.search(reason[:500]) is not None
    if read and 200 <= status < 300 and isinstance(data, dict) and data.get("success") is True:
        return not isinstance(data.get("value"), str)
    return False


def _other_org(raw: Dict[str, Any], org_id: str) -> bool:
    org = raw.get("org_id")
    return isinstance(org, str) and bool(org.strip()) and org_norm(org) != org_norm(org_id)


def datastore_existing(raw: Any, org_id: str, key: str, category: str) -> str:
    """What a get answered for ``key`` in ``category``: ``same`` (that very entry), ``conflict`` (another key or category
    under the same Shuffle id, or another org's entry: never overwritten or deleted) or ``other`` (Shuffle's fallback
    matched a key under another id, so this key has no entry). Pure."""
    if not isinstance(raw, dict) or _other_org(raw, org_id):
        return "conflict"
    raw_key = raw.get("key")
    raw_category = datastore_norm_category(raw.get("category"))
    if raw_key == key and raw_category == datastore_norm_category(category):
        return "same"
    if not isinstance(raw_key, str):
        return "conflict"
    mine = datastore_id(org_id, key, category)[:DATASTORE_ID_MAX]
    theirs = datastore_id(org_id, raw_key, raw_category)[:DATASTORE_ID_MAX]
    return "conflict" if mine == theirs else "other"


def _cut_text(text: str, limit_bytes: int) -> Tuple[str, bool]:
    raw = text.encode("utf-8", "replace")
    if len(raw) <= limit_bytes:
        return text, False
    return raw[:limit_bytes].decode("utf-8", "ignore"), True


def _edited(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _json_size(value: Any) -> int:
    """What ``value`` takes as JSON with every non-ASCII character escaped: the most a stored result can serialize to."""
    return len(json.dumps(value))


def _fit_value(out: Dict[str, Any], budget: int) -> None:
    """Cut ``out['value']`` (marking ``value_truncated``) until ``out`` takes at most ``budget`` bytes as JSON."""
    for _ in range(64):
        over = _json_size(out) - budget
        if over <= 0 or not out["value"]:
            return
        text = out["value"]
        out["value"] = text[: max(0, len(text) - max(over, 16))]
        out["value_truncated"] = True


def project_datastore_entry(
    raw: Any,
    org_id: str,
    secrets: Tuple[str, ...] = (),
    *,
    value_max: int = MAX_RESULT_BYTES,
    with_json: bool = True,
    budget: int = DATASTORE_READ_BUDGET,
) -> Optional[Dict[str, Any]]:
    """A datastore entry as CoPilot keeps it: ``{key, category, value, edited}`` (plus ``value_truncated`` when the value
    was cut, at ``value_max`` bytes or to fit), every string scrubbed like a run's result, taking at most ``budget``
    bytes as JSON; ``value_json`` (the value as an object, when it is a JSON object) only when it fits that budget too.
    ``None`` for anything that isn't an entry, or another org's (a key shared down from a parent). Never kept: its
    authorization, public authorization, sub-org distribution, RBAC, workflow or execution. SB-10: an entry whose key or
    category is named like a secret (``datastore_secret_named``) keeps no value at all: ``value`` is ``REDACTED``, with
    ``value_bytes`` (its size), ``value_redacted`` and ``value_redacted_reason`` (``DATASTORE_VALUE_HIDDEN``); never a
    prefix, ``value_json`` or ``value_truncated``. Pure."""
    if not isinstance(raw, dict) or _other_org(raw, org_id):
        return None
    key = raw.get("key")
    if not isinstance(key, str) or not key:
        return None
    value = raw.get("value")
    text = value if isinstance(value, str) else argument_text(value)
    category = raw.get("category")
    shown_key = clean(scrub_result(key, secrets), 256)
    shown_category = clean(scrub_result(category, secrets), 256) if isinstance(category, str) else ""
    if datastore_secret_named(key, category):
        return {
            "key": shown_key,
            "category": shown_category,
            "value": REDACTED,
            "edited": _edited(raw.get("edited")),
            "value_bytes": len(text.encode("utf-8", "replace")),
            "value_redacted": True,
            "value_redacted_reason": DATASTORE_VALUE_HIDDEN,
        }
    scrubbed = scrub_result(text, secrets)
    kept, cut = _cut_text(scrubbed if isinstance(scrubbed, str) else "", value_max)
    out: Dict[str, Any] = {
        "key": shown_key,
        "category": shown_category,
        "value": kept,
        "edited": _edited(raw.get("edited")),
    }
    if cut:
        out["value_truncated"] = True
    _fit_value(out, budget)
    if with_json and len(text.encode("utf-8", "replace")) <= MAX_DATASTORE_VALUE_BYTES and text.lstrip().startswith("{"):
        try:
            parsed = json.loads(text)
        except (ValueError, RecursionError):
            parsed = None
        if isinstance(parsed, dict):
            candidate = {**out, "value_json": scrub_result(parsed, secrets)}
            if _json_size(candidate) <= budget:
                out = candidate
    return out


def project_datastore_list(raw_keys: Any, category: str, org_id: str, secrets: Tuple[str, ...] = ()) -> Tuple[List[Dict[str, Any]], int]:
    """``(items, total)``: a category listing's entries of that category and this org (``project_datastore_entry``, each
    value cut at ``DATASTORE_ITEM_VALUE_MAX``, no ``value_json``), at most ``DATASTORE_LIST_TOP`` and
    ``DATASTORE_READ_BUDGET`` bytes of JSON together; ``total`` counts every entry that qualified (so a cut list says how
    many there were). Pure."""
    want = datastore_norm_category(category)
    items: List[Dict[str, Any]] = []
    total = 0
    size = 2
    full = False
    for raw in raw_keys if isinstance(raw_keys, list) else []:
        if not isinstance(raw, dict) or datastore_norm_category(raw.get("category")) != want:
            continue
        entry = project_datastore_entry(raw, org_id, secrets, value_max=DATASTORE_ITEM_VALUE_MAX, with_json=False)
        if entry is None:
            continue
        total += 1
        if full or len(items) >= DATASTORE_LIST_TOP:
            full = True
            continue
        cost = _json_size(entry) + 2
        if size + cost > DATASTORE_READ_BUDGET:
            full = True
            continue
        size += cost
        items.append(entry)
    return items, total


def _preview_text(text: str) -> Tuple[str, bool]:
    """A value as an approval card shows it: line breaks kept, every other hidden or reordering character dropped (each
    line ``strip_unsafe_chars``' strict pass), the first ``DATASTORE_PREVIEW_MAX`` characters, and whether it was cut."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    flat = "\n".join(strip_unsafe_chars(line, strict=True) for line in lines)
    return flat[:DATASTORE_PREVIEW_MAX], len(flat) > DATASTORE_PREVIEW_MAX


def datastore_snapshot(
    *,
    org_id: str,
    key: str,
    category: str,
    value_text: Any,
    edited: Any,
    now_iso: str,
    secrets: Tuple[str, ...] = (),
) -> Dict[str, Any]:
    """A datastore entry as a delete's approval judges it (the approval card shows it): flat, its keys are the drift
    diff's. The value is kept only as a digest, its size and a scrubbed preview of its first ``DATASTORE_PREVIEW_MAX``
    characters (line breaks kept; ``value_preview_truncated`` when there is more); the org only as ``org_ref``. SB-10: under
    a key or category named like a secret the preview is ``REDACTED`` (``value_redacted``, ``value_redacted_reason``);
    the digest and size are kept, so drift is still judged."""
    text = value_text if isinstance(value_text, str) else argument_text(value_text)
    raw = text.encode("utf-8", "replace")
    hidden = datastore_secret_named(key, category)
    if hidden:
        preview, preview_cut = REDACTED, False
    else:
        scrubbed = scrub_result(text, secrets)
        preview, preview_cut = _preview_text(scrubbed if isinstance(scrubbed, str) else "")
    snap: Dict[str, Any] = {
        "kind": SNAPSHOT_KIND_DATASTORE,
        "org_ref": org_ref(org_id),
        "key": key,
        "category": category,
        "risk": "change",
        "value_digest": hashlib.sha256(raw).hexdigest()[:16],
        "value_bytes": len(raw),
        "value_preview": preview,
        "value_preview_truncated": preview_cut,
        "edited": _edited(edited),
        "captured_at": now_iso,
    }
    if hidden:
        snap["value_redacted"] = True
        snap["value_redacted_reason"] = DATASTORE_VALUE_HIDDEN
    return snap


def _datastore_value_text(snap: Dict[str, Any]) -> str:
    """How a datastore entry's value reads in a drift diff: its scrubbed preview on one line, a short reference to its
    digest and its size (never the whole value). SB-10: a value under a key or category named like a secret reads
    ``value hidden`` with its reference and size, never a preview, including a snapshot taken before SB-10 hid it."""
    ref = str(snap.get("value_digest") or "")[:8]
    size = snap.get("value_bytes")
    size_text = f"{size} bytes" if isinstance(size, int) and not isinstance(size, bool) else "size not recorded"
    if snap.get("value_redacted") is True or datastore_secret_named(snap.get("key"), snap.get("category")):
        return f"value hidden (ref {ref}, {size_text})"
    preview = clean(snap.get("value_preview") if isinstance(snap.get("value_preview"), str) else "", DATASTORE_PREVIEW_MAX)
    return f"{preview} (ref {ref}, {size_text})" if preview else f"ref {ref}, {size_text}"


def datastore_pin_matches(pin: Any, now: Any) -> bool:
    """Whether a datastore entry as read now is exactly what a delete was approved against (same org, key, category and
    value digest). Pure."""
    if not isinstance(pin, dict) or not isinstance(now, dict) or pin.get("kind") != SNAPSHOT_KIND_DATASTORE:
        return False
    fields = SNAPSHOT_IDENTITY[SNAPSHOT_KIND_DATASTORE] + SNAPSHOT_DRIFT_FIELDS[SNAPSHOT_KIND_DATASTORE]
    return all(pin.get(f) == now.get(f) for f in fields)


# --- SB-7: Shuffle read blocks inside a bounded for-each -------------------------------------------------------------
# A Shuffle *read* block (an app action or a workflow Shuffle marks read-only) may run once per item of a list: at most
# ``MAX_SHUFFLE_FOREACH_ITEMS`` items, one after another (never at once), each one of the run's
# ``MAX_SHUFFLE_BLOCKS_PER_RUN`` Shuffle app runs. A write or change block never runs in a for-each. Each item goes
# through every check a single block does (SB-1's shared org, SB-2's destinations, SB-4's 429), and an answer that would
# be the same for every remaining item (``FOREACH_STOP_ERRORS``: a 429, the app-run limit, a shared org...) stops the
# loop: the items left are "not sent". Each item's run is recorded on the block's row as it starts, by item index
# (``SHUFFLE_ITEM_RUNS_KEY``), so an analyst can find it in Shuffle; a for-each Shuffle block is never settled from
# Shuffle's record (a read has nothing to settle: ``FOREACH_NOT_CHECKABLE``).

#: The most items a Shuffle block's for-each runs over (a longer list is cut, and the block says so).
MAX_SHUFFLE_FOREACH_ITEMS = 10
#: The Shuffle run blocks that may run once per item: the reads only.
SHUFFLE_FOREACH_TYPES: FrozenSet[str] = frozenset({BLOCK_TYPE[("action", "read")], BLOCK_TYPE[("workflow", "read")]})
#: The key of a for-each Shuffle block's node-row data holding each item's start record (``start_record`` plus ``item``,
#: its index in the list), in item order.
SHUFFLE_ITEM_RUNS_KEY = "shuffle_item_runs"
#: How much of one item's result a ``runs`` row keeps (``items`` keeps each item's whole output).
FOREACH_ROW_RESULT_BYTES = 16 * 1024
#: How much of an item a ``runs`` row shows (scrubbed text; a longer one is cut and the row says so: ``item_truncated``).
FOREACH_ITEM_TEXT_MAX = 500
#: The key of a for-each Shuffle block's node-row data keeping the item start records of its earlier attempts (a restart
#: cut it and a person ran it again): each one ``{..start record.., "item": <index>, "attempt": <the attempt it was>}``,
#: oldest first, at most ``MAX_PREVIOUS_ITEM_RUNS`` (the newest kept), so an analyst can still find those runs in Shuffle.
SHUFFLE_PREVIOUS_ITEM_RUNS_KEY = "previous_shuffle_item_runs"
MAX_PREVIOUS_ITEM_RUNS = 50
#: The highest attempt number a previous item record may carry (anything else is not one CoPilot wrote).
_MAX_ATTEMPT = 10_000
#: The statuses a ``runs`` row may carry (an item never reached is ``not_sent``).
#: SB-15: ``stopped_at_input`` is an item whose read run reached a User Input step and was asked to stop in Shuffle.
FOREACH_ROW_STATUSES: FrozenSet[str] = frozenset(
    {"ok", "empty", "error", "interrupted", "cancelled", "not_sent", "stopped_at_input"},
)

NOT_SENT_PREFIX = "Not sent: "
FOREACH_NOT_READ = "Only a Shuffle read block can run once per item; nothing was sent"
FOREACH_ITEMS_CUT = f"a Shuffle block runs over at most {MAX_SHUFFLE_FOREACH_ITEMS} items"
RUN_CAP_REACHED = f"{NOT_SENT_PREFIX}a run may make at most {MAX_SHUFFLE_BLOCKS_PER_RUN} Shuffle app runs"
FOREACH_STOPPED = f"{NOT_SENT_PREFIX}the block stopped before this item"
FOREACH_NOT_CHECKABLE = "A for-each Shuffle block only reads, so there is nothing to settle in Shuffle; run it again instead"

#: SB-7's validation codes (fixed texts: ``domain.validate.FIXED_MESSAGES``).
FOREACH_ISSUE_NOT_READ = "shuffle_in_foreach"
FOREACH_ISSUE_TOO_MANY = "shuffle_foreach_too_many_items"
FOREACH_ISSUE_CAPPED = "shuffle_foreach_items_capped"
FOREACH_ISSUE_RUN_BUDGET = "shuffle_foreach_run_budget"

#: An item's error that would be the same for every item after it (the org, the customer, the action itself, Shuffle's
#: limits): the loop stops there and sends nothing more.
FOREACH_STOP_ERRORS: FrozenSet[str] = frozenset(
    {
        RATE_LIMITED,
        HARD_LIMIT,
        BUSY,
        NOT_SENT_TIMEOUT,
        SHARED_ORG,
        SHARED_ORG_WORKFLOWS,
        SHARED_ORG_NO_CLOUD,
        NEEDS_CUSTOMER,
        NO_ACCESS,
        NOT_CONFIGURED,
        NOT_MAPPED,
        MULTI_MAPPED,
        KEY_REJECTED,
        TAMPERED,
        UNKNOWN_ACTION,
        UNKNOWN_WORKFLOW,
        # SB-2: judged on the workflow and on which inputs fetched data fills, the same for every item.
        WORKFLOW_DEST_UNTRUSTED,
        WORKFLOW_ALL_ARGS_TO_DEST,
        # SB-15: a read that reached a User Input step means the workflow's judged risk is wrong or stale (edited in
        # Shuffle, or a pause CoPilot can't see): every later item would start the same unapproved pause and notify the
        # people Shuffle asks, so the loop stops there.
        RUN_WAITING_INPUT_READ,
    }
    | {risk_refusal(r) for r in RISKS},
)

FIXED_TEXTS = FIXED_TEXTS + (
    FOREACH_NOT_READ,
    FOREACH_ITEMS_CUT,
    RUN_CAP_REACHED,
    FOREACH_STOPPED,
    FOREACH_NOT_CHECKABLE,
)


#: SB-9: what stops a for-each *datastore* block (``SHUFFLE_DATASTORE_TYPES``): SB-7's set, plus the datastore API's own
#: 429 (``DATASTORE_RATE_LIMITED``), a timeout or an unreachable Shuffle (a hung Shuffle is asked once, not once per item;
#: a read has nothing to settle, a write's lost answer is ``interrupted`` and stops the loop anyway). The list-mode and
#: same-entry refusals are not in it: the executor refuses those before any item runs. A key's own problem (empty,
#: conflicting, invalid) fails only its item.
DATASTORE_FOREACH_STOP_ERRORS: FrozenSet[str] = FOREACH_STOP_ERRORS | frozenset(
    {DATASTORE_RATE_LIMITED, TIMEOUT, UNREACHABLE},
)


def foreach_stop_reason(error: Any, type_name: Optional[str] = None) -> Optional[str]:
    """The fixed text that stops a for-each Shuffle block after the item that returned it (``FOREACH_STOP_ERRORS``; for a
    datastore block, SB-9's ``DATASTORE_FOREACH_STOP_ERRORS``), else ``None``. Pure."""
    stops = DATASTORE_FOREACH_STOP_ERRORS if type_name in SHUFFLE_DATASTORE_TYPES else FOREACH_STOP_ERRORS
    return error if isinstance(error, str) and error in stops else None


def not_sent_text(reason: Optional[str]) -> str:
    """The error of an item a stop left unsent: the stop's own fixed text after ``NOT_SENT_PREFIX`` (a cap's text
    already starts with it), else ``FOREACH_STOPPED``. Pure."""
    if not isinstance(reason, str) or not reason:
        return FOREACH_STOPPED
    return reason if reason.startswith(NOT_SENT_PREFIX) else NOT_SENT_PREFIX + reason


# --- SB-9: Shuffle datastore blocks inside a bounded for-each -------------------------------------------------------
# A datastore read or write (never a delete: a change) may run once per item, but each item is a call to the customer's
# org's cache API, so the loop is bounded as SB-7's is: at most ``MAX_DATASTORE_FOREACH_ITEMS`` items, one after another,
# a longer list cut (``item_cap``, ``DATASTORE_FOREACH_ITEMS_CUT``), and an answer every later item would get too
# (``DATASTORE_FOREACH_STOP_ERRORS``: a 429, a shared org, a rejected key, no access, a timeout...) stops the rest as not
# sent. The items use no Shuffle app run (``MAX_SHUFFLE_BLOCKS_PER_RUN`` never counts them); a write still takes one of
# the run's writes per item. A read in list mode reads the same category for every item, so it never runs in a for-each.

#: The most items a datastore block's for-each runs over: the run's write budget (``executor.MAX_WRITE_ACTIONS_PER_RUN``),
#: so one write loop may spend it all and no more. Worst case per run: ``MAX_DATASTORE_BLOCKS_PER_RUN`` blocks x 25 = 500
#: cache reads (a write loop: at most 25 writes in the whole run).
MAX_DATASTORE_FOREACH_ITEMS = 25
DATASTORE_FOREACH_ITEMS_CUT = f"a Shuffle datastore block runs over at most {MAX_DATASTORE_FOREACH_ITEMS} items"
DATASTORE_LIST_NOT_IN_FOREACH = (
    "Listing a Shuffle datastore category reads the same keys for every item, so it can't run once per item; nothing was sent"
)
#: A datastore block in a for-each none of whose entry inputs (``DATASTORE_ITEM_INPUTS``) reads the item: every item
#: would make the same call (the same read, or the same write spending the run's write budget), so it never runs.
DATASTORE_SAME_EVERY_ITEM = (
    "This Shuffle datastore block would read or write the same entry for every item, so it can't run once per item; " "nothing was sent"
)
#: The inputs that choose a datastore block's entry (and, for a write, what it stores): at least one must read the item.
DATASTORE_ITEM_INPUTS: Dict[str, Tuple[str, ...]] = {
    DATASTORE_TYPE["read"]: ("key", "category"),
    DATASTORE_TYPE["write"]: ("key", "category", "value"),
}

#: SB-9's validation codes (fixed texts: ``domain.validate.FIXED_MESSAGES``).
DATASTORE_ISSUE_LIST_IN_FOREACH = "shuffle_datastore_list_in_foreach"
DATASTORE_ISSUE_FOREACH_TOO_MANY = "shuffle_datastore_foreach_too_many_items"
DATASTORE_ISSUE_FOREACH_CAPPED = "shuffle_datastore_foreach_items_capped"
DATASTORE_ISSUE_FOREACH_ITEM_UNUSED = "shuffle_datastore_foreach_item_unused"

FIXED_TEXTS = FIXED_TEXTS + (
    DATASTORE_FOREACH_ITEMS_CUT,
    DATASTORE_LIST_NOT_IN_FOREACH,
    DATASTORE_SAME_EVERY_ITEM,
)


def datastore_list_mode(mode: Any) -> bool:
    """Whether a datastore read's ``mode`` is its list mode (anything else reads one key). Pure."""
    return isinstance(mode, str) and mode.strip() == DATASTORE_MODE_LIST


def foreach_item_limit(type_name: Any) -> Optional[int]:
    """The most items a for-each of this block type runs over when it has a cap of its own: SB-7's for a Shuffle run block,
    SB-9's for a datastore block, else ``None`` (the engine's general cap). Pure."""
    if type_name in SHUFFLE_TYPES:
        return MAX_SHUFFLE_FOREACH_ITEMS
    if type_name in SHUFFLE_DATASTORE_TYPES:
        return MAX_DATASTORE_FOREACH_ITEMS
    return None


def foreach_cut_note(type_name: Any) -> str:
    """Why a bounded for-each's list was cut (``item_cap.note``): SB-9's text for a datastore block, else SB-7's. Pure."""
    return DATASTORE_FOREACH_ITEMS_CUT if type_name in SHUFFLE_DATASTORE_TYPES else FOREACH_ITEMS_CUT


def item_index(value: Any) -> Optional[int]:
    """``value`` when it is a for-each Shuffle item's index (a whole number in ``0..MAX_SHUFFLE_FOREACH_ITEMS-1``),
    else ``None``. Pure."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < MAX_SHUFFLE_FOREACH_ITEMS:
        return value
    return None


def parse_item_start_records(data: Any) -> List[Dict[str, Any]]:
    """A for-each Shuffle block's item start records (``data[SHUFFLE_ITEM_RUNS_KEY]``): each one a start record CoPilot
    wrote (``parse_start_record``) with an ``item`` index (``item_index``), one per index (a later entry wins), in item
    order; anything else dropped. Pure."""
    raw = data.get(SHUFFLE_ITEM_RUNS_KEY) if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return []
    by_item: Dict[int, Dict[str, Any]] = {}
    for entry in raw[: MAX_SHUFFLE_FOREACH_ITEMS * 4]:
        if not isinstance(entry, dict):
            continue
        index = item_index(entry.get("item"))
        record = parse_start_record({SHUFFLE_RUN_KEY: entry})
        if index is None or record is None:
            continue
        by_item[index] = {**record, "item": index}
    return [by_item[i] for i in sorted(by_item)]


def merge_item_start_records(stored: Any, incoming: Any) -> List[Dict[str, Any]]:
    """Two lists of item start records as one (each validated as ``parse_item_start_records`` does): one per item index,
    ``incoming`` winning, in item order. Pure."""
    merged = {r["item"]: r for r in parse_item_start_records({SHUFFLE_ITEM_RUNS_KEY: stored})}
    merged.update({r["item"]: r for r in parse_item_start_records({SHUFFLE_ITEM_RUNS_KEY: incoming})})
    return [merged[i] for i in sorted(merged)]


def parse_previous_item_runs(data: Any) -> List[Dict[str, Any]]:
    """The item start records of a for-each Shuffle block's earlier attempts (``data[SHUFFLE_PREVIOUS_ITEM_RUNS_KEY]``):
    each a start record CoPilot wrote with an ``item`` index and an ``attempt`` (a whole number ``0..``), oldest first,
    at most ``MAX_PREVIOUS_ITEM_RUNS`` (the newest kept); anything else dropped. Pure."""
    raw = data.get(SHUFFLE_PREVIOUS_ITEM_RUNS_KEY) if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for entry in raw[-MAX_PREVIOUS_ITEM_RUNS * 2 :]:
        if not isinstance(entry, dict):
            continue
        index = item_index(entry.get("item"))
        attempt = entry.get("attempt")
        if isinstance(attempt, bool) or not isinstance(attempt, int) or not 0 <= attempt <= _MAX_ATTEMPT:
            continue
        record = parse_start_record({SHUFFLE_RUN_KEY: entry})
        if index is None or record is None:
            continue
        out.append({**record, "item": index, "attempt": attempt})
    return out[-MAX_PREVIOUS_ITEM_RUNS:]


def carry_previous_item_runs(data: Any, attempt: Any) -> List[Dict[str, Any]]:
    """What a for-each Shuffle block run again keeps of its earlier attempts: the records it already kept
    (``parse_previous_item_runs``) and this attempt's item records (``parse_item_start_records``), each tagged with
    ``attempt`` (the attempt that is ending), oldest first, at most ``MAX_PREVIOUS_ITEM_RUNS`` (the newest kept). Pure."""
    number = attempt if isinstance(attempt, int) and not isinstance(attempt, bool) and 0 <= attempt <= _MAX_ATTEMPT else 0
    kept = parse_previous_item_runs(data)
    kept.extend({**r, "attempt": number} for r in parse_item_start_records(data))
    return kept[-MAX_PREVIOUS_ITEM_RUNS:]


def foreach_item_text_cut(item: Any) -> Tuple[str, bool]:
    """One for-each item as a ``runs`` row shows it, and whether it had to be cut: text as it is, anything else as JSON,
    secrets redacted, hidden and reordering characters dropped, at most ``FOREACH_ITEM_TEXT_MAX`` characters. Pure."""
    if isinstance(item, str):
        text = item
    else:
        try:
            text = json.dumps(item, ensure_ascii=False, default=str)
        except (TypeError, ValueError, RecursionError):
            text = ""
    window = FOREACH_ITEM_TEXT_MAX * 8
    whole = clean(redact_secrets(text[:window]), window)
    cut = len(text) > window or len(whole) > FOREACH_ITEM_TEXT_MAX
    return whole[:FOREACH_ITEM_TEXT_MAX], cut


def foreach_item_text(item: Any) -> str:
    """One for-each item as a ``runs`` row shows it (``foreach_item_text_cut`` without the flag). Pure."""
    return foreach_item_text_cut(item)[0]


def _bounded_result(value: Any) -> Tuple[Dict[str, Any], bool]:
    """An item's (already scrubbed) result kept within ``FOREACH_ROW_RESULT_BYTES``: the object, or ``{"text": <the
    first part of its JSON>}`` and ``True``."""
    obj = value if isinstance(value, dict) else ({} if value is None else {"value": value})
    try:
        dumped = json.dumps(obj, separators=(",", ":"), default=str)
    except (TypeError, ValueError, RecursionError):
        return {"text": ""}, True
    raw = dumped.encode("utf-8")
    if len(raw) <= FOREACH_ROW_RESULT_BYTES:
        return obj, False
    return {"text": raw[:FOREACH_ROW_RESULT_BYTES].decode("utf-8", "ignore")}, True


def bound_step_results(value: Any, total_bytes: int) -> Tuple[Dict[str, Dict[str, Any]], bool]:
    """SB-16: an item's (already scrubbed) ``step_results`` kept within ``total_bytes`` of JSON in all, for a ``runs``
    row: each entry (a copy) in run order (``index``) while it fits; past it, the entry without its result
    (``result_omitted``), and with no room even for that, the entry left out. ``(entries, cut)``. Pure."""
    if not isinstance(value, dict):
        return {}, False
    entries = [(k, v) for k, v in value.items() if isinstance(k, str) and isinstance(v, dict)]
    entries.sort(key=lambda kv: kv[1].get("index") if isinstance(kv[1].get("index"), int) else 0)
    out: Dict[str, Dict[str, Any]] = {}
    used = 2  # the braces
    cut = len(entries) != len(value)
    for key, entry in entries:
        copy_ = dict(entry)
        size = _json_size({key: copy_})
        if used + size > total_bytes and copy_.get("result") is not None:
            copy_.pop("result_truncated", None)
            copy_.update({"result": None, "result_omitted": True})
            size = _json_size({key: copy_})
            cut = True
        if used + size > total_bytes:
            cut = True
            continue
        out[key] = copy_
        used += size
    return out, cut


def foreach_item_row(index: int, item: Any, status: str, data: Any = None, error: Any = None) -> Dict[str, Any]:
    """One row of a for-each Shuffle block's ``runs``: ``{index, item, status, execution_id, result, error}`` (every key
    always there, ``None`` when it doesn't apply), plus ``item_truncated`` when the item's text was cut (what each item
    ran with is in the block's stored inputs) and ``result_truncated`` when the result was. ``result`` only for an item that ended
    ``ok`` (bounded to ``FOREACH_ROW_RESULT_BYTES``), ``error`` (a fixed text) for any other. SB-15: an item whose read run
    reached a User Input step (an ``error`` flagged ``SHUFFLE_STOPPED_AT_INPUT_KEY``) is ``stopped_at_input``, with its
    text, execution id and ``abort_requested`` when CoPilot asked Shuffle to stop it; the loop stops after it
    (``FOREACH_STOP_ERRORS``). SB-16: an ``ok`` item of a workflow block also carries its ``step_results``
    (``bound_step_results``: at most ``FOREACH_ROW_RESULT_BYTES`` in all), with ``step_results_truncated`` when they were
    cut; a row whose data has none is unchanged. Pure."""
    data = data if isinstance(data, dict) else {}
    stopped = status == "error" and data.get(SHUFFLE_STOPPED_AT_INPUT_KEY) is True
    if stopped:
        status = "stopped_at_input"
    execution_id = data.get("execution_id")
    item_text, item_cut = foreach_item_text_cut(item)
    row: Dict[str, Any] = {
        "index": index,
        "item": item_text,
        "status": status if status in FOREACH_ROW_STATUSES else "error",
        "execution_id": execution_id if isinstance(execution_id, str) and SHUFFLE_ID.fullmatch(execution_id) else None,
        "result": None,
        "error": None,
    }
    if item_cut:
        row["item_truncated"] = True
    if stopped and data.get("abort_requested") is True:
        row["abort_requested"] = True
    if row["status"] == "ok":
        result, cut = _bounded_result(data.get("result"))
        row["result"] = result
        if cut or data.get("result_truncated") is True:
            row["result_truncated"] = True
        if isinstance(data.get("step_results"), dict):
            # SB-16: a workflow item's step results, re-bounded for the row (``items`` keeps the item's whole output).
            steps_kept, steps_cut = bound_step_results(data["step_results"], FOREACH_ROW_RESULT_BYTES)
            row["step_results"] = steps_kept
            if steps_cut or data.get("step_results_truncated") is True:
                row["step_results_truncated"] = True
    elif row["status"] != "empty":
        row["error"] = error if isinstance(error, str) and error else None
    return row


# --- SB-6: the recent runs of one of the customer's workflows (Shuffle's executions listing, a GET) -----------------
# "Recent runs of a Shuffle workflow" (``SHUFFLE_RUNS_TYPE``) reads Shuffle's own record of a workflow's last executions:
# the analyst-initiated way to see what a workflow did (a trigger in CoPilot would launch runs on its own; it doesn't
# exist). It starts nothing, so it is not an app run: ``MAX_SHUFFLE_BLOCKS_PER_RUN`` and SB-4's warning leave it out, and
# it has its own cap (``MAX_RUNS_BLOCKS_PER_RUN``). Its two inputs are choices (``select_must_be_literal``), so an item
# of a for-each could never change what it reads: it never runs in one (``RUNS_ISSUE_FOREACH``, ``RUNS_NOT_IN_FOREACH``).
# Any workflow of the customer's listing qualifies whatever its risk (nothing runs); CoPilot's helpers are never listed.
# Each row keeps only the run's id, status, times, steps (label, app, action, status) and scrubbed, bounded result: never
# the run's authorization, its argument, its workflow object, its org or a step's parameters, and every string read from
# the entry is scrubbed of the key, the org id, the authorization and the argument (``run_secrets``). SB-13: that
# builder (``scrub_secrets``, with ``target_secrets``) is the one every Shuffle answer CoPilot keeps or shows uses.

#: How many runs a block lists: 1 to 10, newest first (5 when not set).
RUNS_LIMIT_DEFAULT = 5
RUNS_LIMIT_MAX = 10
RUNS_LIMIT_OPTIONS: Tuple[str, ...] = tuple(str(n) for n in range(1, RUNS_LIMIT_MAX + 1))
#: The most steps one row lists (``steps_truncated`` and ``step_count`` say when there were more).
RUNS_MAX_STEPS = 25
#: How much of one run's result a row keeps (16 KB of JSON, then ``{"text": <its first part>}`` and ``result_truncated``).
RUNS_RESULT_BYTES = FOREACH_ROW_RESULT_BYTES
#: The most pages of the executions listing read, and the most entries kept of one page.
MAX_RUNS_PAGES = 2
MAX_RUNS_PAGE_ENTRIES = 200
#: The most "Recent runs" blocks one run may hold (they use no app run, so the app-run cap never counts them). Listings
#: are read one at a time per organization (``RUNS_READS_AT_ONCE``), each for at most ``RUNS_READ_SECONDS``, and a queued
#: one waits at most ``RUNS_SLOT_WAIT_SECONDS``: two in one wave fit while fewer than ``RUNS_READS_IN_PROCESS``
#: organizations list at once (SB-23); past that, a queued listing may read ``RUNS_READS_BUSY`` (retry).
MAX_RUNS_BLOCKS_PER_RUN = 2
#: The shortest of a run's argument values that is scrubbed from what is shown, and the most such values.
RUNS_ARG_SECRET_MIN = 8
RUNS_ARG_SECRETS_MAX = 64
#: Listings read at once per organization per event loop: their own slot, never SB-3's record slot, so a "Check in
#: Shuffle" never queues behind a playbook's listing. SB-23: per organization (one customer's slow Shuffle never makes
#: another's listing busy), and at most ``RUNS_READS_IN_PROCESS`` in the process (each page is parsed on the loop).
RUNS_READS_AT_ONCE = 1
RUNS_READS_IN_PROCESS = 4
#: Seconds: waiting for that slot, the listing's own read (two pages of ``CALL_DEADLINE``), and the whole block (the
#: wait, the read and a cold workflow listing). The block's DB session is closed before the wait (no connection held).
RUNS_SLOT_WAIT_SECONDS = 60.0
RUNS_READ_SECONDS = 55.0
RUNS_BLOCK_TIMEOUT = 180

RUNS_RATE_LIMITED = "Shuffle is rate-limiting this organization; the request for this workflow's recent runs was not sent (nothing was run)"
RUNS_READS_BUSY = "Another listing of Shuffle workflow runs is in progress; nothing was asked, try again shortly"
RUNS_TOO_LARGE = "This workflow's recent runs are too large for CoPilot to list; nothing was run"
RUNS_LIMIT_INVALID = "Choose how many runs to list: 1 to 10"
RUNS_NOT_IN_FOREACH = "Recent runs of a Shuffle workflow lists one workflow's runs, so it can't run once per item; nothing was sent"
RUNS_WORKFLOW_NEEDED = "Choose which of this customer's Shuffle workflows to list the recent runs of"

#: SB-6's validation codes (fixed texts: ``domain.validate.FIXED_MESSAGES``).
RUNS_ISSUE_TOO_MANY = "shuffle_runs_too_many_blocks"
RUNS_ISSUE_FOREACH = "shuffle_runs_in_foreach"
RUNS_ISSUE_LIMIT = "shuffle_runs_limit_invalid"

FIXED_TEXTS = FIXED_TEXTS + (
    RUNS_RATE_LIMITED,
    RUNS_READS_BUSY,
    RUNS_TOO_LARGE,
    RUNS_LIMIT_INVALID,
    RUNS_NOT_IN_FOREACH,
    RUNS_WORKFLOW_NEEDED,
)

#: The times a run's ``started_at`` / ``completed_at`` may be (Unix seconds, 2000-01-01 to 2100-01-01); anything else
#: (Shuffle's 0 for "not yet", garbage) is no time.
_EPOCH_MIN = 946684800
_EPOCH_MAX = 4102444800
_EPOCH_DIGITS = re.compile(r"[0-9]{1,20}")


def runs_limit(value: Any) -> Tuple[Optional[int], Optional[str]]:
    """``(how many runs to list, None)`` or ``(None, RUNS_LIMIT_INVALID)``: unset or blank is ``RUNS_LIMIT_DEFAULT``, one
    of ``RUNS_LIMIT_OPTIONS`` or a whole number 1..10 (never a bool) is that number. Pure."""
    if value is None:
        return RUNS_LIMIT_DEFAULT, None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return RUNS_LIMIT_DEFAULT, None
        return (int(text), None) if text in RUNS_LIMIT_OPTIONS else (None, RUNS_LIMIT_INVALID)
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= RUNS_LIMIT_MAX:
        return value, None
    return None, RUNS_LIMIT_INVALID


def _epoch_seconds(value: Any) -> Optional[float]:
    """A run's time as Unix seconds (milliseconds read as such), or ``None`` when it is no plausible time. Pure."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not _EPOCH_DIGITS.fullmatch(text):
            return None
        value = int(text)
    if not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if number > 1e12:
        number /= 1000.0
    if not _EPOCH_MIN <= number <= _EPOCH_MAX:
        return None
    return number


def epoch_iso(value: Any) -> Optional[str]:
    """A run's time as an ISO 8601 UTC time (whole seconds), or ``None`` (``_epoch_seconds``). Pure."""
    number = _epoch_seconds(value)
    if number is None:
        return None
    return datetime.fromtimestamp(int(number), timezone.utc).isoformat()


def _string_leaves(value: Any, out: List[str], depth: int = 0, secret_only: bool = False, under_secret: bool = False) -> None:
    if len(out) >= RUNS_ARG_SECRETS_MAX or depth > 3:
        return
    if isinstance(value, str):
        if len(value) >= RUNS_ARG_SECRET_MIN and (under_secret or not secret_only):
            out.append(value)
        return
    if isinstance(value, dict):
        pairs = [(SECRET_NAME.search(str(key)) is not None, item) for key, item in value.items()]
    else:
        pairs = [(False, item) for item in (value if isinstance(value, list) else ())]
    for named, item in pairs:
        if len(out) >= RUNS_ARG_SECRETS_MAX:
            return
        _string_leaves(item, out, depth + 1, secret_only, under_secret or named)


def scrub_secrets(base: Tuple[str, ...], authorization: Any = None, argument: Any = None, every_value: bool = True) -> Tuple[str, ...]:
    """SB-13: the one secrets builder for every Shuffle answer CoPilot keeps or shows (a run's result, inline, per item
    of a for-each or once approved; SB-3's outcome record; a datastore read, listing or delete preview; a "Recent runs"
    row). ``base`` (the key, the org id: ``target_secrets``), the run's ``authorization`` (any non-blank string), the
    whole ``argument`` CoPilot sent (at least ``RUNS_ARG_SECRET_MIN`` characters) and, when it is a JSON object, string
    values of that length (at most ``RUNS_ARG_SECRETS_MAX``, three levels deep): every one (``every_value``, SB-6's
    rule for "Recent runs", which lists runs whose arguments CoPilot never showed), else only those under a key named
    like a secret (``SECRET_NAME``). CoPilot's own runs use the latter: their other values are the analyst's own
    inputs (an IP, a hash, a host name), shown in clear in the block's inputs, and taking them out of the result would
    only break what reads it (a Decision, a Format, a comment). Longest first, so a value inside a longer one never
    breaks its replacement. Pure."""
    found: List[str] = [s for s in base if isinstance(s, str) and s]
    if isinstance(authorization, str) and authorization.strip():
        found.append(authorization)
    if isinstance(argument, str) and len(argument) >= RUNS_ARG_SECRET_MIN:
        found.append(argument)
    if isinstance(argument, (str, dict)):
        parsed, ok = parse_json_object(argument)
        if ok and parsed:
            leaves: List[str] = []
            _string_leaves(parsed, leaves, secret_only=not every_value)
            found.extend(leaves)
    return tuple(sorted(set(found), key=lambda s: (-len(s), s)))


def run_secrets(entry: Any, base: Tuple[str, ...], every_value: bool = True) -> Tuple[str, ...]:
    """What is scrubbed from everything a "Recent runs" row shows of ``entry`` (and, with ``every_value=False``, SB-3's
    outcome record of CoPilot's own run): ``base`` (the key, the org id), the run's own ``authorization``, its whole
    ``execution_argument`` and its JSON string values, as ``scrub_secrets`` builds them (this delegates to it). Pure."""
    if not isinstance(entry, dict):
        return scrub_secrets(base)
    return scrub_secrets(base, entry.get("authorization"), entry.get("execution_argument"), every_value)


def target_secrets(target: Any) -> Tuple[str, ...]:
    """SB-13: what every Shuffle answer is scrubbed of whatever the run: the target's key and its org id (non-blank
    strings). SB-1 keeps the raw org id out elsewhere (``org_ref``); the parent org is not carried by the target. Pure."""
    return tuple(s for s in (getattr(target, "api_key", None), getattr(target, "org_id", None)) if isinstance(s, str) and s)


def _runs_text(value: Any, limit: int, secrets: Tuple[str, ...]) -> str:
    """A string of a run as a row shows it: the secrets and anything secret-looking replaced, then cleaned and capped."""
    if value is None:
        return ""
    return clean(_scrub_text(str(value)[: limit * 8], secrets), limit)


def recent_run_row(entry: Dict[str, Any], secrets: Tuple[str, ...]) -> Dict[str, Any]:
    """One row of a "Recent runs" block: ``{execution_id, status, started_at, completed_at, duration_seconds, step_count,
    steps, steps_truncated, steps_listed, app_refused, result, result_truncated}``, every key always there. ``steps`` holds
    at most ``RUNS_MAX_STEPS`` ``{label, app, action, status}``; ``result`` is the run's (Shuffle's own, else its last
    step's) scrubbed of ``secrets`` and bounded to ``RUNS_RESULT_BYTES``, ``None`` when it returned none. Nothing else of
    the entry (its authorization, argument, workflow, org, a step's parameters) is copied. Pure."""
    rec = execution_record_of(entry, secrets)
    started = _epoch_seconds(entry.get("started_at"))
    completed = _epoch_seconds(entry.get("completed_at"))
    rows = step_rows(entry)
    steps = [
        {
            "label": _runs_text(r["label"] or r["name"], NAME_MAX, secrets),
            "app": _runs_text(r["app"], NAME_MAX, secrets),
            "action": _runs_text(r["name"], NAME_MAX, secrets),
            "status": _runs_text(r["status"], 32, secrets),
        }
        for r in rows[:RUNS_MAX_STEPS]
    ]
    result: Optional[Dict[str, Any]] = None
    cut = bool(rec.truncated)
    if rec.result or rec.truncated:
        result, bounded = _bounded_result(rec.result)
        cut = cut or bounded
    execution_id = entry.get("execution_id")
    return {
        "execution_id": execution_id if isinstance(execution_id, str) and SHUFFLE_ID.fullmatch(execution_id) else None,
        "status": _runs_text(rec.status, 32, secrets),
        "started_at": epoch_iso(started),
        "completed_at": epoch_iso(completed),
        "duration_seconds": int(completed - started) if started is not None and completed is not None and completed >= started else None,
        "step_count": len(rows),
        "steps": steps,
        "steps_truncated": len(rows) > RUNS_MAX_STEPS,
        "steps_listed": bool(rec.results_seen),
        "app_refused": bool(rec.vendor_refused),
        "result": result,
        "result_truncated": cut,
    }


def project_recent_runs(
    entries: Any, workflow_id: str, org_id: str, base_secrets: Tuple[str, ...], limit: int
) -> Tuple[List[Dict[str, Any]], int, int]:
    """``(rows, dropped, kept)`` from the executions listing's entries: the entries with an execution id in Shuffle's form,
    each id once, of this org and workflow (``execution_belongs``) are ``kept``; every other entry is ``dropped`` (counted,
    never shown). The kept ones newest first (``started_at``, then the id), cut to ``limit`` (1..10), each one
    ``recent_run_row`` with its own secrets (``run_secrets``). Pure."""
    kept: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    dropped = 0
    for entry in entries if isinstance(entries, list) else []:
        eid = entry.get("execution_id") if isinstance(entry, dict) else None
        if not isinstance(eid, str) or not SHUFFLE_ID.fullmatch(eid) or not execution_belongs(entry, workflow_id, org_id) or eid in seen:
            dropped += 1
            continue
        seen.add(eid)
        kept.append(entry)
    kept.sort(key=lambda e: (_epoch_seconds(e.get("started_at")) or 0.0, e["execution_id"]), reverse=True)
    cap = max(1, min(int(limit), RUNS_LIMIT_MAX))
    rows = [recent_run_row(e, run_secrets(e, base_secrets)) for e in kept[:cap]]
    return rows, dropped, len(kept)


# --- SB-15: a Shuffle run that stopped at a User Input step -------------------------------------------------------
FIXED_TEXTS = FIXED_TEXTS + (RUN_WAITING_INPUT, RUN_WAITING_INPUT_READ, OUTCOME_STILL_WAITING)


# --- SB-17: a read-only browse of the customer's Shuffle datastore ---------------------------------------------------
# Two GET routes (``/shuffle/datastore/categories`` and ``/shuffle/datastore/keys``) let the builder show what the
# customer's own workflows already keep: the org's categories, and one page of a category's keys with a short preview.
# Both go through Shuffle's ``GET list_cache`` only (``HandleListCacheKeys``): never a get, set or delete, and never a
# whole value (a datastore read block is for that). Shuffle has no count (``TotalAmount`` is -1), so a category's key
# count is what CoPilot saw among the newest keys, ``None`` when it saw none. On OpenSearch the categoryless listing is
# the whole org newest first, but on Cloud Datastore only the uncategorised keys, so counts can't be promised there.
# Shuffle's cursor (Datastore only; it encodes the entity key ``<org>_<key>_<category>``) never reaches the browser:
# the next page is a CoPilot token, encrypted and bound to the customer, the org and the category
# (``services.shuffle_datastore_browse``). A restricted category (``datastore_restricted``) is never listed or counted,
# and every value is projected as a read's (``project_datastore_entry``: SB-10's hiding, SB-13's scrubbing).

#: How many of the org's newest keys the categories route reads to count categories (one call), and the fallback when
#: that page is too large (categories only, no counts).
CATEGORY_SCAN_TOP = 100
CATEGORY_SCAN_FALLBACK_TOP = 1
#: The most categories one answer lists.
MAX_BROWSE_CATEGORIES = 200
#: The keys route's page size: at most, and by default.
MAX_BROWSE_LIMIT = 50
DEFAULT_BROWSE_LIMIT = 25
#: How deep the keys route pages when Shuffle gives no cursor (OpenSearch): each page re-reads the rows before it.
MAX_BROWSE_DEPTH = 250
#: The byte cap of every keys page (a page over it is read again with fewer keys: ``page_shortened``).
BROWSE_PAGE_CAP = 8 * 1024 * 1024
#: The longest key name the keys route shows (characters); a longer one is cut and says so (``key_truncated``).
BROWSE_KEY_MAX = 1024
#: The keys route offers no next page after this many pages in a row held no key of the category (all skipped).
BROWSE_EMPTY_PAGES_STOP = 3
#: The most one browse request waits for Shuffle (seconds), its calls together.
BROWSE_DEADLINE_SECONDS = 30.0
#: How long a next-page token stays valid (seconds).
BROWSE_CURSOR_TTL = 900
#: What a rate-limited browse tells the browser to wait (seconds).
BROWSE_RETRY_AFTER_SECONDS = 30
#: A Shuffle cursor CoPilot sends back: URL-safe base64 (Datastore) and the like; anything else is no cursor.
DATASTORE_CURSOR = re.compile(r"[A-Za-z0-9_=.~:+/-]{1,1024}")
#: CoPilot's own next-page token (a Fernet token: URL-safe base64).
BROWSE_TOKEN = re.compile(r"[A-Za-z0-9_=-]{1,2048}")
#: The kinds of value a key's row names.
DATASTORE_VALUE_KINDS: Tuple[str, ...] = ("json_object", "json_array", "text", "empty")

DATASTORE_BROWSE_RATE_LIMITED = "Shuffle is rate-limiting this organization; its datastore was not read"
DATASTORE_BROWSE_TOO_LARGE = (
    "Shuffle's answer for this datastore page is too large for CoPilot to read; read the key you need by name in a datastore read block"
)
DATASTORE_BROWSE_CURSOR_INVALID = "This page can't be continued; start again from the first page"
DATASTORE_BROWSE_COUNTS_NOTE = (
    "Key counts are from the newest keys Shuffle returned, which it can answer from a list it keeps for up to 30 "
    "minutes, so a category may hold more; a category with no count was not among the keys read and may still hold keys"
)
DATASTORE_BROWSE_COUNTS_UNAVAILABLE = "Key counts are not available: Shuffle's answer was too large, so only the category names were read"
DATASTORE_BROWSE_ORDER_NOTE = "Keys are listed newest first; a key edited while you page can move to another page"
DATASTORE_BROWSE_DEPTH_NOTE = (
    "CoPilot lists at most the newest 250 keys of a category here; read an older key by its name in a datastore read block"
)
DATASTORE_KEY_NOT_READABLE = "This key can't be read by name from CoPilot (its name holds characters CoPilot doesn't send, or looks secret)"
DATASTORE_KEY_NAME_TOO_LONG = "This key's name is longer than CoPilot shows, so a datastore block can't name it"
DATASTORE_KEY_NOT_DELETABLE = (
    "This key can't be deleted by name from CoPilot (its name holds characters CoPilot doesn't send, or looks secret)"
)
DATASTORE_CATEGORY_WORD_RESTRICTED = (
    "CoPilot doesn't list a category holding a word of Shuffle's protected or internal categories (Shuffle matches "
    "categories word by word)"
)
DATASTORE_BROWSE_DEFAULT_NOTE = (
    "On Shuffle with OpenSearch, keys with no category are looked for among the organization's newest keys of every "
    "category, so a page can hold fewer keys than asked for"
)
DATASTORE_BROWSE_DEFAULT_DEPTH_NOTE = (
    "CoPilot looks through at most the organization's newest 250 keys of every category for keys with no category; "
    "read an older key by its name in a datastore read block"
)
DATASTORE_BROWSE_SPARSE_NOTE = (
    "CoPilot stopped after 3 pages in a row held no key of this category; read an older key by its name in a datastore read block"
)
DATASTORE_BROWSE_END_NOTE = (
    "Shuffle can answer a listing from a list it keeps for up to 30 minutes, so this may not be the last key; try again "
    "later, or read an older key by its name in a datastore read block"
)
DATASTORE_BROWSE_SHORTENED_NOTE = "Shuffle's answer was too large, so this page holds fewer keys; the next page goes on from here"

DATASTORE_BROWSE_CURSOR_CODE = "shuffle_datastore_cursor_invalid"
DATASTORE_BROWSE_TOO_LARGE_CODE = "shuffle_datastore_too_large"
DATASTORE_CATEGORY_INVALID_CODE = "shuffle_datastore_category_invalid"
DATASTORE_CATEGORY_RESTRICTED_CODE = "shuffle_datastore_category_restricted"
DATASTORE_BROWSE_RATE_LIMITED_CODE = "shuffle_rate_limited"

FIXED_TEXTS = FIXED_TEXTS + (
    DATASTORE_BROWSE_RATE_LIMITED,
    DATASTORE_BROWSE_TOO_LARGE,
    DATASTORE_BROWSE_CURSOR_INVALID,
    DATASTORE_BROWSE_COUNTS_NOTE,
    DATASTORE_BROWSE_COUNTS_UNAVAILABLE,
    DATASTORE_BROWSE_ORDER_NOTE,
    DATASTORE_BROWSE_DEPTH_NOTE,
    DATASTORE_KEY_NOT_READABLE,
    DATASTORE_KEY_NAME_TOO_LONG,
    DATASTORE_KEY_NOT_DELETABLE,
    DATASTORE_CATEGORY_WORD_RESTRICTED,
    DATASTORE_BROWSE_DEFAULT_NOTE,
    DATASTORE_BROWSE_DEFAULT_DEPTH_NOTE,
    DATASTORE_BROWSE_SPARSE_NOTE,
    DATASTORE_BROWSE_END_NOTE,
    DATASTORE_BROWSE_SHORTENED_NOTE,
)

#: Words of Shuffle's protected and internal categories (split as ``_CATEGORY_WORD_SPLIT`` splits) that OpenSearch's word
#: match on ``category`` could reach from another name: ``protected.`` reads as ``protected``, and
#: ``x-security_vulns`` as ``x`` and ``security_vulns`` (a word of ``shuffle-security_vulns``).
DATASTORE_RESTRICTED_WORDS: FrozenSet[str] = frozenset(
    {"protected", "vulns", "vulnerabilities", "security_vulns", "security_vulnerabilities"},
)
#: Where OpenSearch's standard analyzer may split a category: anything but letters, digits and ``_`` (it never splits
#: inside such a run, so these words are never fewer than its own).
_CATEGORY_WORD_SPLIT = re.compile(r"[^a-z0-9_]+")


def datastore_word_match_restricted(category: Any) -> bool:
    """Whether listing ``category`` by name could make Shuffle's OpenSearch word match return entries of a category
    CoPilot never reads: one of its words (``_CATEGORY_WORD_SPLIT``, after ``datastore_norm_category``) is one of
    ``DATASTORE_RESTRICTED_WORDS`` or starts with ``shuffle``. ``default`` (no category) is not: on OpenSearch it lists
    the whole org, and every entry of another category is dropped by name (``datastore_browse_entry``). A word of an
    unknown ``shuffle-<x>`` category stays a residual (its entries are dropped by name, never shown). Pure."""
    norm = datastore_norm_category(category)
    for word in _CATEGORY_WORD_SPLIT.split(norm):
        if word and (word in DATASTORE_RESTRICTED_WORDS or word.startswith("shuffle")):
            return True
    return False


def datastore_own_entries(raw: Any, org_id: str) -> List[Dict[str, Any]]:
    """The entries of a ``list_cache`` answer that belong to ``org_id``, in Shuffle's order: a parent org's keys
    distributed to this org (Shuffle appends them after its ``top`` cut) and anything that isn't an entry dropped. Pure."""
    return [e for e in (raw if isinstance(raw, list) else []) if isinstance(e, dict) and not _other_org(e, org_id)]


def datastore_list_category(value: Any) -> Tuple[Optional[str], Optional[str]]:
    """``datastore_category(write=False)`` for a category whose keys are listed (the read block's list mode, SB-17's
    browse): also ``DATASTORE_CATEGORY_WORD_RESTRICTED`` when ``datastore_word_match_restricted``. Pure."""
    category, problem = datastore_category(value, write=False)
    if problem is None and category is not None and datastore_word_match_restricted(category):
        return None, DATASTORE_CATEGORY_WORD_RESTRICTED
    return category, problem


def _raw_value_text(value: Any) -> str:
    return value if isinstance(value, str) else argument_text(value)


def datastore_value_kind(text: Any) -> str:
    """What a stored value is: ``json_object``, ``json_array``, ``text`` or ``empty`` (only spaces). Parsed only when it
    starts with ``{`` or ``[`` and takes at most ``MAX_DATASTORE_VALUE_BYTES``; anything else is ``text``. Pure."""
    if not isinstance(text, str) or not text.strip():
        return "empty"
    head = text.lstrip()[:1]
    if head not in ("{", "[") or len(text) > MAX_DATASTORE_VALUE_BYTES or len(text.encode("utf-8", "replace")) > MAX_DATASTORE_VALUE_BYTES:
        return "text"
    try:
        parsed = json.loads(text)
    except (ValueError, RecursionError):
        return "text"
    if isinstance(parsed, dict):
        return "json_object"
    if isinstance(parsed, list):
        return "json_array"
    return "text"


def browse_category_name(value: Any) -> str:
    """A category as the browse names it: as Shuffle stores it (``datastore_norm_category``), ``default`` for none."""
    return datastore_norm_category(value) or "default"


def datastore_browse_entry(raw: Any, org_id: str, base_secrets: Tuple[str, ...], category: Any) -> Optional[Dict[str, Any]]:
    """One row of the keys route: ``{key, edited, value_bytes, preview, preview_truncated, value_kind, value_redacted,
    value_redacted_reason, readable, read_problem}``, or ``None`` for anything that isn't this org's entry of ``category``
    (OpenSearch matches the category as words, so another category's entries can come back). The value is projected as
    a read's (``project_datastore_entry``: SB-10's hiding, scrubbed of ``base_secrets`` plus the entry's own
    authorization and public authorization), then cut to ``DATASTORE_PREVIEW_MAX`` characters with line breaks kept
    (``_preview_text``). ``readable`` says whether a datastore read block can name this key (``datastore_key``, and the
    name shown is the name stored). Never its authorization, workflow, execution or org. Pure."""
    if not isinstance(raw, dict) or _other_org(raw, org_id):
        return None
    if datastore_norm_category(raw.get("category")) != datastore_norm_category(category):
        return None
    secrets = scrub_secrets(base_secrets, raw.get("authorization"))
    secrets = scrub_secrets(secrets, raw.get("public_authorization"))
    entry = project_datastore_entry(raw, org_id, secrets, value_max=DATASTORE_ITEM_VALUE_MAX, with_json=False)
    if entry is None:
        return None
    text = _raw_value_text(raw.get("value"))
    raw_key = raw.get("key")
    full_key = clean(scrub_result(raw_key, secrets), len(raw_key) + 1) if isinstance(raw_key, str) else ""
    shown_key = full_key[:BROWSE_KEY_MAX]
    key_truncated = len(full_key) > BROWSE_KEY_MAX
    exact = isinstance(raw_key, str) and raw_key == raw_key.strip() and shown_key == raw_key
    readable = exact and datastore_key(raw_key, datastore_norm_category(category))[1] is None
    delete_problem: Optional[str] = None
    if key_truncated:
        delete_problem = DATASTORE_KEY_NAME_TOO_LONG
    elif not exact:
        delete_problem = DATASTORE_KEY_NOT_DELETABLE
    else:
        delete_category, delete_problem = datastore_category(category, write=True)
        if delete_problem is None:
            delete_problem = datastore_key(raw_key, delete_category, write=True)[1]
            if delete_problem == DATASTORE_KEY_INVALID:
                delete_problem = DATASTORE_KEY_NOT_DELETABLE
        if delete_problem is None and not datastore_id_fits(org_id, raw_key, delete_category):
            delete_problem = DATASTORE_ID_TOO_LONG
    row: Dict[str, Any] = {
        "key": shown_key,
        "key_truncated": key_truncated,
        "edited": entry.get("edited"),
        "value_bytes": len(text.encode("utf-8", "replace")),
        "preview": "",
        "preview_truncated": False,
        "value_kind": None,
        "value_redacted": False,
        "value_redacted_reason": None,
        "readable": bool(readable),
        "read_problem": None if readable else (DATASTORE_KEY_NAME_TOO_LONG if key_truncated else DATASTORE_KEY_NOT_READABLE),
        "deletable": delete_problem is None,
        "delete_problem": delete_problem,
    }
    if entry.get("value_redacted"):
        row["value_redacted"] = True
        row["value_redacted_reason"] = DATASTORE_VALUE_HIDDEN
        return row
    preview, cut = _preview_text(entry["value"] if isinstance(entry.get("value"), str) else "")
    row["preview"] = preview
    row["preview_truncated"] = bool(cut or entry.get("value_truncated", False))
    row["value_kind"] = datastore_value_kind(text)
    return row


def _browse_category_ok(name: str, secrets: Tuple[str, ...]) -> bool:
    if not DATASTORE_READ_CATEGORY.fullmatch(name):
        return False
    return redact_secrets(name) == name and scrub_result(name, secrets) == name


def datastore_browse_categories(
    raw_categories: Any,
    raw_keys: Any,
    org_id: str,
    secrets: Tuple[str, ...],
    *,
    counted: bool,
) -> Dict[str, Any]:
    """The categories route's listing from one categoryless ``list_cache`` answer: Shuffle's ``categories`` plus the
    categories of this org's scanned keys (no category reads ``default``), each as Shuffle stores it, sorted, at most
    ``MAX_BROWSE_CATEGORIES`` (``truncated``). A restricted category (``datastore_restricted``) is dropped and never
    counted; a name of another shape, or one ``redact_secrets`` or the scrub would change, is dropped and counted in
    ``hidden_categories``. Each item: ``name``, ``keys_seen`` (with ``counted``: how many scanned keys it holds, ``None``
    when none was seen), ``writable`` (a write block may use it), ``values_hidden`` (SB-10: named like a secret) and
    ``uncategorised``. Also ``scanned`` (this org's keys counted) and ``listed_by_shuffle``. No value is read. Pure."""
    from_shuffle: Set[str] = set()
    names: Set[str] = set()
    hidden: Set[str] = set()
    # Shuffle lists the category of every key it returned, a parent org's keys distributed to this org included: a name
    # only such keys carry is the parent's, never listed as this customer's.
    own_names: Set[str] = set()
    other_names: Set[str] = set()
    for raw in raw_keys if isinstance(raw_keys, list) else []:
        if not isinstance(raw, dict):
            continue
        category = raw.get("category")
        if category is not None and not isinstance(category, str):
            continue
        (other_names if _other_org(raw, org_id) else own_names).add(browse_category_name(category or ""))
    parent_only = other_names - own_names

    def consider(value: Any) -> Optional[str]:
        if not isinstance(value, str) or len(value) > 256:
            return None
        name = browse_category_name(value)
        if datastore_restricted(name):
            return None
        if not _browse_category_ok(name, secrets):
            hidden.add(name)
            return None
        names.add(name)
        return name

    for value in raw_categories if isinstance(raw_categories, list) else []:
        if isinstance(value, str) and browse_category_name(value) in parent_only:
            continue
        name = consider(value)
        if name is not None:
            from_shuffle.add(name)
    counts: Dict[str, int] = {}
    scanned = 0
    for raw in raw_keys if isinstance(raw_keys, list) else []:
        if not isinstance(raw, dict) or _other_org(raw, org_id):
            continue
        category = raw.get("category")
        name = consider("" if category is None else category)
        if name is None:
            continue
        scanned += 1
        counts[name] = counts.get(name, 0) + 1
    ordered = sorted(names)
    items = [
        {
            "name": name,
            "keys_seen": counts.get(name) if counted else None,
            "writable": datastore_category(name, write=True, store=True)[1] is None,
            "deletable": datastore_category(name, write=True)[1] is None,
            "values_hidden": datastore_secret_named(None, name),
            "uncategorised": name == "default",
        }
        for name in ordered[:MAX_BROWSE_CATEGORIES]
    ]
    return {
        "categories": items,
        "hidden_categories": len(hidden),
        "truncated": len(ordered) > MAX_BROWSE_CATEGORIES,
        "scanned": scanned if counted else 0,
        "listed_by_shuffle": len(from_shuffle),
    }


# --- SB-28: the customer org's Shuffle notifications (read only) -----------------------------------------------------
# Shuffle (0.9.21+) records a notification for, e.g., a failed workflow run or an app error: ``GET /api/v1/notifications``
# (an alias of ``/api/v1/users/notifications``) answers ``{success, notifications: [...]}``, sorted by ``updated_at``
# newest first, with no paging and no limit (on OpenSearch at most the newest 1000). Its org is the caller's active org:
# Shuffle's API authentication switches it to the ``Org-Id`` header only when that org exists and the key's user belongs
# to it, else it answers silently for the user's own org (perhaps the parent org). So nothing about the answer's scope is
# trusted: an item is kept only when its own ``org_id`` is this org's. Mark-as-read and clear are separate GET routes
# CoPilot never calls.

#: The most notifications one answer lists, and how many by default.
MAX_NOTIFICATIONS_LIMIT = 50
DEFAULT_NOTIFICATIONS_LIMIT = 20
#: The most items of Shuffle's answer looked at (its own OpenSearch size).
NOTIFICATIONS_SCAN_MAX = 1000
#: The most one notifications request waits for Shuffle (seconds), its reads together.
NOTIFICATIONS_DEADLINE_SECONDS = 20.0
#: Bounds of a notification's texts (characters); a longer one is cut and the row says so (``truncated``).
NOTIFICATION_TITLE_MAX = 300
NOTIFICATION_TEXT_MAX = 1000
NOTIFICATION_NAME_MAX = NAME_MAX
#: The severities shown as such (lower case); anything else is no severity.
NOTIFICATION_SEVERITIES: Tuple[str, ...] = ("critical", "high", "medium", "low", "info")
_NOTIFICATION_SEVERITY_ALIASES = {"informational": "info", "information": "info"}
#: The path of a notification's link as CoPilot rebuilds it on Shuffle's UI (no query, no fragment).
_NOTIFICATION_REF_PATH = re.compile(r"/[A-Za-z0-9._~/-]{0,255}")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}")
#: An http(s) URL inside text, with its query or fragment (dropped: a token can ride in it).
_URL_QUERY = re.compile(r"(?i)(https?://[^\s?#\"'<>]+)[?#][^\s\"'<>]*")
#: Any other link-like token inside text (it holds a ``/``: ``/workflows/<id>?execution_id=..&authorization=..``), with
#: its query or fragment (dropped too: an execution id with its authorization reads that run).
_PATH_QUERY = re.compile(r"([^\s?#\"'<>]*/[^\s?#\"'<>]*)[?#][^\s\"'<>]*")
#: A credential-named parameter written as ``name=value`` anywhere in text (a query with no path before it).
_CRED_PARAM = re.compile(
    r"(?i)\b(authorization|authorisation|auth|bearer|token|access_token|apikey|api_key|api-key|secret|password|passwd)=[^\s&\"'<>#]+"
)
#: A ``user_id`` / ``modified_by`` of the item is scrubbed as a secret only when it looks like an id (at least 6
#: characters, a digit among them): a plain username such as ``admin`` would otherwise blank every word it is part of.
_PERSON_ID_MIN = 6
#: The only ``view`` of a notification's link CoPilot keeps.
_NOTIFICATION_REF_VIEW = "executions"

NOTIFICATIONS_RATE_LIMITED = "Shuffle is rate-limiting this organization; its notifications were not read"
NOTIFICATIONS_TOO_LARGE = "Shuffle's notifications for this organization are too large for CoPilot to read"
NOTIFICATIONS_UNSUPPORTED = "This Shuffle has no notifications API; a newer Shuffle lists them"
NOTIFICATIONS_UNREAD_ONLY_NOTE = "Shuffle's full list was too large, so only unread notifications were read"
NOTIFICATIONS_ORDER_NOTE = "Newest first, as Shuffle last updated them; Shuffle lists at most its newest 1000"
NOTIFICATIONS_TOO_LARGE_CODE = "shuffle_notifications_too_large"
NOTIFICATIONS_UNSUPPORTED_CODE = "shuffle_notifications_unsupported"

FIXED_TEXTS = FIXED_TEXTS + (
    NOTIFICATIONS_RATE_LIMITED,
    NOTIFICATIONS_TOO_LARGE,
    NOTIFICATIONS_UNSUPPORTED,
    NOTIFICATIONS_UNREAD_ONLY_NOTE,
    NOTIFICATIONS_ORDER_NOTE,
)


def _notification_text(value: Any, limit: int, secrets: Tuple[str, ...]) -> Tuple[str, bool]:
    """``(text, cut)``: a notification's string as a row shows it: the secrets and anything secret-looking replaced, any
    link's query and fragment dropped (relative links too), any ``credential=value`` replaced, e-mail addresses
    replaced, then cleaned and capped at ``limit`` (``cut`` when it was longer). Pure."""
    if value is None or isinstance(value, (dict, list)):
        return "", False
    raw = value if isinstance(value, str) else str(value)
    window = limit * 8
    text = raw[:window]
    # The secrets in any letter case first (an org id written upper case is still the org id).
    for secret in secrets:
        if isinstance(secret, str) and len(secret) >= 4:
            text = re.sub(re.escape(secret), REDACTED, text, flags=re.IGNORECASE)
    text = _scrub_text(text, secrets)
    text = _URL_QUERY.sub(r"\1", text)
    text = _PATH_QUERY.sub(r"\1", text)
    text = _CRED_PARAM.sub(lambda m: f"{m.group(1)}={REDACTED}", text)
    text = _EMAIL.sub(REDACTED, text)
    full = clean(text, window)
    return full[:limit], len(raw) > window or len(full) > limit


def _notification_id(value: Any, secrets: Tuple[str, ...]) -> Optional[str]:
    """An id of Shuffle's (``SHUFFLE_ID``) that is none of ``secrets`` (the org id, any case), else ``None``. Pure."""
    if not isinstance(value, str) or not SHUFFLE_ID.fullmatch(value):
        return None
    lowered = value.lower()
    if any(isinstance(s, str) and s and s.lower() == lowered for s in secrets):
        return None
    return value


def _notification_severity(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    text = _NOTIFICATION_SEVERITY_ALIASES.get(text, text)
    return text if text in NOTIFICATION_SEVERITIES else None


def _reference_parts(raw: Any, secrets: Tuple[str, ...], allowed_hosts: Tuple[str, ...]) -> Optional[Tuple[str, Dict[str, str]]]:
    """``(path, ids)`` of a notification's link CoPilot accepts (relative, or on ``allowed_hosts``: Shuffle's own), else
    ``None`` (another host, user info, a path with ``..``, ``//``, odd characters or a secret such as the org id). ``ids``
    holds only what Shuffle's own links carry, each checked: ``workflow_id`` from a ``/workflows/<id>`` path, and from that
    link's query ``execution_id`` and ``node`` (ids of Shuffle's that are no secret) and ``view`` (only ``executions``).
    No other parameter is read. Pure."""
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 2048:
        return None
    text = raw.strip()
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme or parts.netloc:
        hosts = {h.lower() for h in allowed_hosts if isinstance(h, str) and h}
        if parts.scheme.lower() not in ("http", "https") or not host or host not in hosts or parts.username or parts.password:
            return None
    elif not text.startswith("/"):
        return None
    path = parts.path or "/"
    if not _NOTIFICATION_REF_PATH.fullmatch(path) or "//" in path or ".." in path:
        return None
    lowered = path.lower()
    if any(isinstance(s, str) and len(s) >= 4 and s.lower() in lowered for s in secrets):
        return None
    ids: Dict[str, str] = {}
    segments = path.strip("/").split("/")
    workflow_id = _notification_id(segments[1], secrets) if len(segments) == 2 and segments[0] == "workflows" else None
    if workflow_id is not None:
        ids["workflow_id"] = workflow_id
        try:
            query = parse_qs(parts.query, keep_blank_values=False, max_num_fields=32)
        except ValueError:
            query = {}
        for name in ("execution_id", "node"):
            values = query.get(name) or []
            value = _notification_id(values[0], secrets) if len(values) == 1 else None
            if value is not None:
                ids[name] = value
        if query.get("view") == [_NOTIFICATION_REF_VIEW]:
            ids["view"] = _NOTIFICATION_REF_VIEW
    return path, ids


def notification_reference_url(
    raw: Any,
    ui_base: Optional[str],
    secrets: Tuple[str, ...],
    allowed_hosts: Tuple[str, ...] = (),
) -> Optional[str]:
    """A notification's link as CoPilot rebuilds it: Shuffle's UI base and the link's path, plus, for a
    ``/workflows/<id>`` link, only its checked ``execution_id`` (then ``view=executions`` and ``node`` when it had them),
    so it opens the run Shuffle pointed at; never any other parameter or the fragment. ``None`` without a UI base or for a
    link ``_reference_parts`` refuses. Pure."""
    if not ui_base:
        return None
    accepted = _reference_parts(raw, secrets, allowed_hosts)
    if accepted is None:
        return None
    path, ids = accepted
    query: List[Tuple[str, str]] = []
    if "execution_id" in ids:
        query.append(("execution_id", ids["execution_id"]))
        if "view" in ids:
            query.append(("view", ids["view"]))
        if "node" in ids:
            query.append(("node", ids["node"]))
    link = f"{ui_base.rstrip('/')}{path}"
    return f"{link}?{urlencode(query)}" if query else link


def _notification_time(item: Dict[str, Any]) -> float:
    for name in ("updated_at", "created_at"):
        number = _epoch_seconds(item.get(name))
        if number is not None:
            return number
    return 0.0


def _notification_secrets(
    item: Dict[str, Any],
    secrets: Tuple[str, ...],
    people: Tuple[str, ...] = ("user_id", "modified_by"),
) -> Tuple[str, ...]:
    """``secrets`` plus what this item says itself is someone's: the values of its authorization-named fields
    (``_auth_values``) and its ``people`` fields (``user_id`` / ``modified_by`` by default; SB-26's files name
    ``created_by`` / ``updated_by`` / ``lasteditor``) when they look like an id (``_PERSON_ID_MIN`` characters or
    more, a digit among them; an address is caught by ``_EMAIL`` anyway; a plain name such as ``admin`` is not one, or
    every word holding it would be blanked and every link holding it dropped), longest first."""
    found: List[str] = []
    _auth_values(item, found)
    ids = [
        v.strip()
        for v in (item.get(name) for name in people)
        if isinstance(v, str) and len(v.strip()) >= _PERSON_ID_MIN and any(c.isdigit() for c in v)
    ]
    every = {s for s in tuple(secrets) + tuple(found) + tuple(ids) if isinstance(s, str) and s}
    return tuple(sorted(every, key=lambda s: (-len(s), s)))


def project_notifications(
    raw: Any,
    org_id: str,
    secrets: Tuple[str, ...],
    limit: int,
    *,
    ui_base: Optional[str] = None,
    allowed_hosts: Tuple[str, ...] = (),
    workflow_names: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """SB-28: Shuffle's notifications (its ``HandleGetNotifications`` answer's list) as CoPilot shows them:
    ``{notifications, listed, dropped, dropped_personal, unread_count, more}``. At most ``NOTIFICATIONS_SCAN_MAX`` items
    are looked at. An item is dropped (counted) unless it is an object whose own ``org_id`` is ``org_id`` (fail closed:
    a missing or blank one is dropped, since Shuffle answers for the key's user's own org when it can't use ``Org-Id``)
    and not ``personal`` (one user's own; also counted in ``dropped_personal``). Each kept item is copied field by field
    (``{id, title, description, severity, created_at, updated_at, read, amount, workflow_id, workflow_name,
    execution_id, node_id, app_name, action_name, node_label, failure_reason, reference_url, truncated}``; Shuffle's own
    failure notifications carry the workflow, execution and node ids only in their link, so those are read from it when
    the item's fields are empty): every string scrubbed of ``secrets`` (the key and org id), the values of any
    authorization-named field of the item and its ``user_id``/``modified_by``, then of anything secret-looking, any
    link's query, any ``credential=value`` and every e-mail address; texts bounded (``truncated`` says one was cut).
    Never the org id or name, a user id, the image or the tags. ``workflow_name`` only from ``workflow_names``
    (CoPilot's cached list). Newest first (``updated_at``, else ``created_at``), at most ``limit``; ``unread_count``
    counts every kept unread item. Pure."""
    limit = max(1, min(int(limit), MAX_NOTIFICATIONS_LIMIT))
    want = org_norm(org_id)
    names = workflow_names or {}
    items = raw if isinstance(raw, list) else []
    own: List[Tuple[float, int, Dict[str, Any]]] = []
    dropped = 0
    dropped_personal = 0
    for index, item in enumerate(items[:NOTIFICATIONS_SCAN_MAX]):
        if not isinstance(item, dict):
            dropped += 1
            continue
        if item.get("personal") is True:
            dropped += 1
            dropped_personal += 1
            continue
        if not want or org_norm(item.get("org_id")) != want:
            dropped += 1
            continue
        own.append((_notification_time(item), index, item))
    # Newest first; Shuffle's own order among equal times.
    own.sort(key=lambda t: (-t[0], t[1]))
    unread = sum(1 for _when, _index, item in own if item.get("read") is not True)
    rows: List[Dict[str, Any]] = []
    for _when, _index, item in own[:limit]:
        item_secrets = _notification_secrets(item, secrets)
        cut = False

        def text(value: Any, bound: int) -> str:
            nonlocal cut
            shown, was_cut = _notification_text(value, bound, item_secrets)
            cut = cut or was_cut
            return shown

        accepted = _reference_parts(item.get("reference_url"), item_secrets, allowed_hosts)
        from_link = accepted[1] if accepted is not None else {}
        workflow_id = _notification_id(item.get("workflow_id"), item_secrets) or from_link.get("workflow_id")
        execution_id = _notification_id(item.get("execution_id"), item_secrets) or from_link.get("execution_id")
        node_id = _notification_id(item.get("node_id"), item_secrets) or from_link.get("node")
        known = names.get(workflow_id) if workflow_id is not None else None
        amount = item.get("amount")
        if isinstance(amount, bool) or not isinstance(amount, int) or not 0 <= amount <= 10**9:
            amount = 0
        rows.append(
            {
                "id": _notification_id(item.get("id"), item_secrets),
                "title": text(item.get("title"), NOTIFICATION_TITLE_MAX),
                "description": text(item.get("description"), NOTIFICATION_TEXT_MAX),
                "severity": _notification_severity(item.get("severity")),
                "created_at": epoch_iso(item.get("created_at")),
                "updated_at": epoch_iso(item.get("updated_at")),
                "read": item.get("read") is True,
                "amount": amount,
                "workflow_id": workflow_id,
                "workflow_name": (text(known, NOTIFICATION_NAME_MAX) or None) if isinstance(known, str) else None,
                "execution_id": execution_id,
                "node_id": node_id,
                "app_name": text(item.get("app_name"), NOTIFICATION_NAME_MAX) or None,
                "action_name": text(item.get("action_name"), NOTIFICATION_NAME_MAX) or None,
                "node_label": text(item.get("node_label"), NOTIFICATION_NAME_MAX) or None,
                "failure_reason": text(item.get("failure_reason"), NOTIFICATION_TEXT_MAX),
                "reference_url": notification_reference_url(item.get("reference_url"), ui_base, item_secrets, allowed_hosts),
                "truncated": cut,
            }
        )
    return {
        "notifications": rows,
        "listed": len(own),
        "dropped": dropped,
        "dropped_personal": dropped_personal,
        "unread_count": unread,
        "more": len(own) > limit,
    }


# --- SB-26: the customer org's Shuffle files (read only) --------------------------------------------------------------
# Shuffle's files API (shuffle-shared ``files.go``, routes in ``main.go``): ``GET /api/v1/files`` (``HandleGetFiles``:
# ``{success, files: [File...], namespaces}`` for the caller's active org, every file at once, sorted by ``updated_at``,
# deleted ones included; only an org admin may list), ``GET /api/v1/files/{id}`` (``HandleGetFileMeta``: the bare
# ``File``; 400 when no such file, 401 for a badly formed id or an org the key's user isn't in) and
# ``GET /api/v1/files/{id}/content`` (``HandleGetFileContent``: the raw bytes, 401 unless the file is ``active``). A file
# id is ``file_<uuid v4>`` (``HandleCreateFile``; a remote download's is a bare UUID v5). ``GetFile`` looks a file up by
# id alone, and the handlers accept it for any org the key's user belongs to (``user.Orgs``), which for CoPilot's key is
# every org: file ids are NOT scoped to an org on Shuffle's side. So CoPilot never lets other fetched data choose an id
# (``domain.taint.FILE_ID_INPUTS``; SB-26B, owner option B: only a Shuffle block of the same run may give it,
# ``domain.taint.file_id_source``), reads the metadata first and asks for the content only when the file is this org's
# own (its ``org_id``), the one asked for and ``active``. Upload, edit, delete, config, share and the namespace routes are
# never called.

#: A file id as Shuffle makes them: ``file_`` and a UUID, or a bare UUID. Never a ``/``, ``%``, ``?`` or ``..``.
SHUFFLE_FILE_ID = re.compile(r"(?:file_)?[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")
#: What a file without a namespace is called (Shuffle's UI calls it so too).
FILE_DEFAULT_NAMESPACE = "default"
#: The statuses shown as such; anything else is ``unknown``. Only ``active`` content can be read.
FILE_STATUSES: Tuple[str, ...] = ("active", "deleted", "uploading", "created")
FILE_ACTIVE = "active"
FILE_DELETED = "deleted"

#: The most files one listing shows, and how many by default; the most items of Shuffle's answer looked at.
MAX_FILES_LIMIT = 50
DEFAULT_FILES_LIMIT = 20
FILES_SCAN_MAX = 1000
#: The most one files listing waits for Shuffle (seconds).
FILES_LIST_DEADLINE_SECONDS = 20.0
#: Bounds of a file's texts (characters); a longer one is cut and the row says so (``truncated``).
FILE_NAME_MAX = 255
FILE_DESCRIPTION_MAX = 1000
FILE_TAGS_MAX = 10
FILE_TAG_MAX = 64
FILE_NAMESPACES_MAX = 100
#: The largest size Shuffle may state for a file (bytes); anything else is no size.
_FILE_SIZE_MAX = 10**13
#: A text file's content is returned up to this many bytes of UTF-8 (``content_truncated`` beyond); CoPilot reads
#: ``FILE_SCRUB_MARGIN`` more so a secret across the cut is replaced whole before the cut is made.
FILE_TEXT_MAX_BYTES = 256 * 1024
FILE_SCRUB_MARGIN = 4096
#: How much of the content decides whether it is read as text (``text_encoding``).
FILE_SNIFF_BYTES = 8192
#: Content not valid UTF-8 is still read as text (with replacement characters, ``content_lossy``) when at most this
#: many per hundred bytes of the sniff are invalid, or when Shuffle's content type names a text format.
FILE_LOSSY_PERCENT_MAX = 1
#: A content type that names a text format (``text/*``, JSON, XML, CSV, NDJSON, YAML, ``+json`` / ``+xml``).
FILE_TEXT_CONTENT_TYPE = re.compile(
    r"(?i)\s*(?:text/[A-Za-z0-9.+_-]+|[A-Za-z0-9.+_-]+/(?:[A-Za-z0-9._-]+\+)?(?:json|xml|csv|x-ndjson|ndjson|yaml|x-yaml))\s*(?:;.*)?"
)
#: The longest summary a "Read a Shuffle file" block writes (a 255-character name with every suffix fits whole).
FILE_SUMMARY_MAX = 500
#: The SHA-256 is computed while streaming over at most this many bytes; a larger file has none (``hash_complete``).
FILE_HASH_MAX_BYTES = 16 * 1024 * 1024
#: Seconds: one file read (its metadata and content together), waiting for a read slot, and the whole block.
FILE_READ_SECONDS = 60.0
FILE_SLOT_WAIT_SECONDS = 30.0
FILE_BLOCK_TIMEOUT = 120
#: File reads at once per organization, and in the process (each streams up to ``FILE_HASH_MAX_BYTES``).
FILE_READS_AT_ONCE = 1
FILE_READS_IN_PROCESS = 2
#: The most "Read a Shuffle file" blocks one run may hold.
MAX_FILE_BLOCKS_PER_RUN = 5

FILE_ID_NEEDED = "Choose which of this customer's Shuffle files to read"
FILE_ID_INVALID = "A Shuffle file id is file_ followed by a UUID, as Shuffle shows it; nothing was read"
FILE_ID_NOT_ONE = "Give one Shuffle file id, not a list; nothing was read"
FILE_NOT_FOUND = "No such file in this customer's Shuffle organization; nothing was read"
FILE_NOT_READABLE = "Shuffle refused to read this file: it is not this organization's, or CoPilot's Shuffle key can't read its files"
FILE_NOT_ACTIVE = "This Shuffle file is not active (deleted or not yet uploaded), so its content was not read"
FILE_CHANGED = "The Shuffle file's content was gone when CoPilot asked for it; check the file in Shuffle"
FILE_BINARY_NOTE = (
    "Not readable as text (it is not UTF-8 or UTF-16 text, or it holds NUL bytes): its content is never shown, only its size and SHA-256"
)
FILE_HASH_SKIPPED = "The file is larger than 16 MB, so its SHA-256 was not computed"
FILE_RATE_LIMITED = "Shuffle is rate-limiting this organization; the file was not read"
FILES_RATE_LIMITED = "Shuffle is rate-limiting this organization; its files were not listed"
FILE_READS_BUSY = "Another read of a Shuffle file is in progress; nothing was asked, try again shortly"
FILE_NOT_IN_FOREACH = "Read a Shuffle file reads one file the analyst chose, so it can't run once per item; nothing was sent"
FILE_UNTRUSTED_ID = (
    "A Shuffle file must be chosen while building the playbook (picked from the files list or typed) or come straight "
    "from a Shuffle block that runs earlier in this playbook: other fetched data can't choose which file is read"
)
#: The executor's refusal when fetched data reaches the block's file id (same prefix as its others).
FILE_UNTRUSTED_REFUSED = (
    "Refused for safety: a Shuffle file must be chosen while building the playbook or come straight from a Shuffle block "
    "of this run; other fetched data can't choose which file is read"
)
#: SB-26B: the engine's refusal when the Shuffle block that gives the file id ran but did not end ``ok`` in this run (it
#: failed, or found nothing): nothing was read.
FILE_ID_SOURCE_REFUSED = (
    "The Shuffle block that gives the file id did not finish with a result in this run (it failed or found nothing); nothing was read"
)
#: SB-26B: why a Shuffle block the file id is bound straight to still can't give it (``taint.file_id_shuffle_refusal``):
#: fetched data reaches the Shuffle block's own inputs (it could launder that data into the id), or it or the file read
#: runs once per item. /validate words them with the blocks' names; the builder mirrors both word for word.
FILE_SHUFFLE_SOURCE_FED = (
    "This Shuffle block can't give the file id: fetched data reaches its own inputs and could choose the id it returns. "
    "Bind those inputs to typed values or alert entities, or type the file id"
)
FILE_SHUFFLE_SOURCE_LOOPED = (
    "This Shuffle block can't give the file id while it, or this file read, runs once per item. "
    "Read the id from a Shuffle block that runs once, or type it"
)
#: The engine's refusals for the same two cases (same prefix as its other refusals).
FILE_SHUFFLE_SOURCE_FED_REFUSED = "Refused for safety: " + FILE_SHUFFLE_SOURCE_FED
FILE_SHUFFLE_SOURCE_LOOPED_REFUSED = "Refused for safety: " + FILE_SHUFFLE_SOURCE_LOOPED
FILES_LIST_REFUSED = (
    "Shuffle refused to list this organization's files: CoPilot's Shuffle key was rejected, or its user is not an admin "
    "of the organization"
)
FILES_TOO_LARGE = "Shuffle's file list for this organization is too large for CoPilot to read"
FILES_UNSUPPORTED = "This Shuffle has no files API; a newer Shuffle lists them"
FILES_NAMESPACE_INVALID = "A namespace is 1 to 128 characters, with no hidden, reordering or control characters"
FILES_ORDER_NOTE = "Newest first, as CoPilot sorted what Shuffle listed; Shuffle lists every file of the organization at once"
FILE_NO_RUN_NOTE = "Shuffle does not record which run made a file, only its workflow"

#: The browse route's ``code`` values (a 429 is ``DATASTORE_BROWSE_RATE_LIMITED_CODE``, as every browse's).
FILES_REFUSED_CODE = "shuffle_files_refused"
FILES_TOO_LARGE_CODE = "shuffle_files_too_large"
FILES_UNSUPPORTED_CODE = "shuffle_files_unsupported"
FILES_NAMESPACE_CODE = "shuffle_files_namespace_invalid"

#: SB-26's validation codes (fixed texts: ``domain.validate.FIXED_MESSAGES``).
FILE_ISSUE_FOREACH = "shuffle_file_read_in_foreach"
FILE_ISSUE_ID = "shuffle_file_id_invalid"
FILE_ISSUE_TOO_MANY = "shuffle_file_too_many_blocks"

FIXED_TEXTS = FIXED_TEXTS + (
    FILE_ID_NEEDED,
    FILE_ID_INVALID,
    FILE_ID_NOT_ONE,
    FILE_NOT_FOUND,
    FILE_NOT_READABLE,
    FILE_NOT_ACTIVE,
    FILE_CHANGED,
    FILE_BINARY_NOTE,
    FILE_HASH_SKIPPED,
    FILE_RATE_LIMITED,
    FILES_RATE_LIMITED,
    FILE_READS_BUSY,
    FILE_NOT_IN_FOREACH,
    FILE_UNTRUSTED_ID,
    FILE_UNTRUSTED_REFUSED,
    FILE_ID_SOURCE_REFUSED,
    FILE_SHUFFLE_SOURCE_FED,
    FILE_SHUFFLE_SOURCE_LOOPED,
    FILE_SHUFFLE_SOURCE_FED_REFUSED,
    FILE_SHUFFLE_SOURCE_LOOPED_REFUSED,
    FILES_LIST_REFUSED,
    FILES_TOO_LARGE,
    FILES_UNSUPPORTED,
    FILES_NAMESPACE_INVALID,
    FILES_ORDER_NOTE,
    FILE_NO_RUN_NOTE,
)

#: A file item's fields that name a person (scrubbed as secrets when they look like an id: ``_notification_secrets``).
_FILE_PEOPLE: Tuple[str, ...] = ("created_by", "updated_by", "lasteditor")
_HEX32 = re.compile(r"[0-9A-Fa-f]{32}")
_HEX64 = re.compile(r"[0-9A-Fa-f]{64}")


def file_id(value: Any) -> Tuple[Optional[str], Optional[str]]:
    """``(id, None)`` or ``(None, fixed text)``: one Shuffle file id (``SHUFFLE_FILE_ID``, trimmed); a list or object is
    ``FILE_ID_NOT_ONE``, nothing ``FILE_ID_NEEDED``, anything else ``FILE_ID_INVALID``. Never echoes the value. Pure."""
    if isinstance(value, (list, tuple, set, dict)):
        return None, FILE_ID_NOT_ONE
    if value is None:
        return None, FILE_ID_NEEDED
    if not isinstance(value, str):
        return None, FILE_ID_INVALID
    text = value.strip()
    if not text:
        return None, FILE_ID_NEEDED
    if len(text) > 64 or not SHUFFLE_FILE_ID.fullmatch(text):
        return None, FILE_ID_INVALID
    return text, None


def files_namespace(value: Any) -> Tuple[Optional[str], Optional[str]]:
    """``(namespace, None)`` (``None``: no filter) or ``(None, FILES_NAMESPACE_INVALID)``: trimmed, 1 to ``NAME_MAX``
    characters, unchanged by ``strip_unsafe_chars`` (strict). That is exactly what a listing's ``namespaces`` can hold
    (``project_file`` shows a namespace through the same strict cleaning and bound), so every namespace a listing names
    can be asked for. The filter is compared in CoPilot only, never sent to Shuffle. Pure."""
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, FILES_NAMESPACE_INVALID
    text = value.strip()
    if not text:
        return None, None
    if len(text) > NAME_MAX or strip_unsafe_chars(text, strict=True) != text:
        return None, FILES_NAMESPACE_INVALID
    return text, None


def _file_size(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= _FILE_SIZE_MAX:
        return None
    return value


def _file_status(value: Any) -> str:
    text = value.strip().lower() if isinstance(value, str) else ""
    return text if text in FILE_STATUSES else "unknown"


def _file_hash(value: Any, pattern: "re.Pattern[str]") -> Optional[str]:
    return value.lower() if isinstance(value, str) and pattern.fullmatch(value) else None


def project_file(
    raw: Any,
    org_id: str,
    secrets: Tuple[str, ...],
    workflow_names: Optional[Dict[str, str]] = None,
) -> Optional[Dict[str, Any]]:
    """SB-26: one of Shuffle's ``File`` records as CoPilot shows it, or ``None`` when it isn't an object, its own
    ``org_id`` is missing or not ``org_id`` (fail closed: Shuffle answers for any org the key's user is in), or its id
    is not a file id. Copied field by field (``{id, filename, namespace, status, content_type, size, created_at,
    updated_at, workflow_id, workflow_name, description, tags, shuffle_md5, shuffle_sha256, readable, truncated}``),
    every string scrubbed as a notification's is (the key, the org id, authorization values, people's ids, e-mail
    addresses, link queries, ``credential=value``) and bounded. Never the org id, the storage URL or path, the people,
    the distribution, the reference file, the subflows, the access times or the original hash. ``workflow_name`` only
    from ``workflow_names`` (CoPilot's cached list). Pure."""
    if not isinstance(raw, dict):
        return None
    want = org_norm(org_id)
    if not want or org_norm(raw.get("org_id")) != want:
        return None
    fid = raw.get("id")
    if not isinstance(fid, str) or not SHUFFLE_FILE_ID.fullmatch(fid):
        return None
    item_secrets = _notification_secrets(raw, secrets, people=_FILE_PEOPLE)
    cut = False

    def text(value: Any, bound: int) -> str:
        nonlocal cut
        shown, was_cut = _notification_text(value, bound, item_secrets)
        cut = cut or was_cut
        return shown

    namespace = text(raw.get("namespace"), NAME_MAX) or FILE_DEFAULT_NAMESPACE
    workflow_id = _notification_id(raw.get("workflow_id"), item_secrets)
    names = workflow_names or {}
    known = names.get(workflow_id) if workflow_id is not None else None
    tags_raw = raw.get("tags") if isinstance(raw.get("tags"), list) else []
    tags = [t for t in (text(tag, FILE_TAG_MAX) for tag in tags_raw[:FILE_TAGS_MAX] if isinstance(tag, str)) if t]
    if len(tags_raw) > FILE_TAGS_MAX:
        cut = True
    status = _file_status(raw.get("status"))
    content_type = text(raw.get("content_type"), NAME_MAX) or None
    return {
        "id": fid,
        "filename": text(raw.get("filename"), FILE_NAME_MAX),
        "namespace": namespace,
        "status": status,
        "content_type": content_type,
        "size": _file_size(raw.get("filesize")),
        "created_at": epoch_iso(raw.get("created_at")),
        "updated_at": epoch_iso(raw.get("updated_at")),
        "workflow_id": workflow_id,
        "workflow_name": (text(known, NAME_MAX) or None) if isinstance(known, str) else None,
        "description": text(raw.get("description"), FILE_DESCRIPTION_MAX),
        "tags": tags,
        "shuffle_md5": _file_hash(raw.get("md5_sum"), _HEX32),
        "shuffle_sha256": _file_hash(raw.get("sha256_sum"), _HEX64),
        "readable": status == FILE_ACTIVE,
        "truncated": cut,
    }


def _file_time(item: Dict[str, Any], name: str) -> float:
    number = _epoch_seconds(item.get(name))
    return number if number is not None else 0.0


def project_files(
    raw: Any,
    org_id: str,
    secrets: Tuple[str, ...],
    limit: int,
    *,
    namespace: Optional[str] = None,
    workflow_names: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """SB-26: Shuffle's files listing as CoPilot shows it: ``{files, listed, dropped, inactive, namespaces, more}``. At
    most ``FILES_SCAN_MAX`` items are looked at. An item is dropped (``dropped``) unless ``project_file`` keeps it (this
    org's own, a file id) and its id wasn't seen before; a deleted file is left out too (``inactive``). ``namespaces``
    (sorted, at most ``FILE_NAMESPACES_MAX``) come from the files kept, never from Shuffle's own list, which can name a
    parent org's. ``namespace`` keeps only the files of that namespace (exactly; ``default`` is the blank one).
    Newest first (``created_at``, then ``updated_at``, then Shuffle's order), at most ``limit``; ``listed`` counts every
    file the filter kept. Pure."""
    limit = max(1, min(int(limit), MAX_FILES_LIMIT))
    items = raw if isinstance(raw, list) else []
    seen: Set[str] = set()
    own: List[Tuple[float, float, int, Dict[str, Any]]] = []
    dropped = 0
    inactive = 0
    namespaces: Set[str] = set()
    for index, item in enumerate(items[:FILES_SCAN_MAX]):
        row = project_file(item, org_id, secrets, workflow_names)
        if row is None or row["id"] in seen:
            dropped += 1
            continue
        seen.add(row["id"])
        if row["status"] == FILE_DELETED:
            inactive += 1
            continue
        namespaces.add(row["namespace"])
        if namespace is not None and row["namespace"] != namespace:
            continue
        own.append((_file_time(item, "created_at"), _file_time(item, "updated_at"), index, row))
    own.sort(key=lambda t: (-t[0], -t[1], t[2]))
    return {
        "files": [row for _c, _u, _i, row in own[:limit]],
        "listed": len(own),
        "dropped": dropped,
        "inactive": inactive,
        "namespaces": sorted(namespaces)[:FILE_NAMESPACES_MAX],
        "more": len(own) > limit,
    }


def _sniff_decodes(data: bytes, encoding: str, final: bool) -> bool:
    try:
        codecs.getincrementaldecoder(encoding)("strict").decode(data, final=final)
    except UnicodeDecodeError:
        return False
    return True


def text_encoding(prefix: bytes, content_type: Optional[str] = None, final: bool = False) -> Optional[str]:
    """SB-26: how a file's first bytes are read as text: ``"utf-8"``, ``"utf-16"`` or ``None`` (not text: only a size
    and a SHA-256). UTF-16 only with its byte-order mark, strictly valid and without control characters (but tab, line
    breaks and form feed); UTF-32 never. Otherwise a NUL is never text; strict UTF-8 (a UTF-8 byte-order mark allowed)
    is; and UTF-8 that is not strictly valid still is (decoded with replacement, ``content_lossy``) when Shuffle's
    ``content_type`` names a text format (``FILE_TEXT_CONTENT_TYPE``: a Latin-1 CSV) or at most
    ``FILE_LOSSY_PERCENT_MAX`` per hundred bytes are invalid (a stray byte in a JSON report). With ``final`` false a
    sequence cut at the end of ``prefix`` is not held against it. Pure."""
    data = bytes(prefix or b"")
    if data.startswith(codecs.BOM_UTF32_LE) or data.startswith(codecs.BOM_UTF32_BE):
        return None
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        try:
            text = codecs.getincrementaldecoder("utf-16")("strict").decode(data, final=final)
        except UnicodeDecodeError:
            return None
        if any(ch not in "\t\n\r\f" and unicodedata.category(ch) == "Cc" for ch in text):
            return None
        return "utf-16"
    if b"\x00" in data:
        return None
    if data.startswith(codecs.BOM_UTF8):
        data = data[len(codecs.BOM_UTF8) :]
    if _sniff_decodes(data, "utf-8", final):
        return "utf-8"
    if isinstance(content_type, str) and FILE_TEXT_CONTENT_TYPE.fullmatch(content_type):
        return "utf-8"
    invalid = codecs.getincrementaldecoder("utf-8")("replace").decode(data, final=final).count("�")
    return "utf-8" if invalid * 100 <= len(data) * FILE_LOSSY_PERCENT_MAX else None


def _file_decode(data: bytes, encoding: str, final: bool) -> str:
    """``data`` decoded with replacement (``utf-16`` reads and drops its byte-order mark itself)."""
    if encoding == "utf-8" and data.startswith(codecs.BOM_UTF8):
        data = data[len(codecs.BOM_UTF8) :]
    return codecs.getincrementaldecoder(encoding)("replace").decode(data, final=final)


def _file_scrub(text: str, secrets: Tuple[str, ...]) -> str:
    """A file's text with hidden and reordering characters removed (newlines and tabs kept), ``secrets`` replaced in
    any letter case, anything secret-looking and any ``credential=value`` replaced."""
    text = strip_unsafe_chars(text, strict=False)
    for secret in secrets:
        if isinstance(secret, str) and len(secret) >= 4:
            text = re.sub(re.escape(secret), REDACTED, text, flags=re.IGNORECASE)
    text = _scrub_text(text, secrets)
    return _CRED_PARAM.sub(lambda m: f"{m.group(1)}={REDACTED}", text)


def _common_prefix(a: str, b: str) -> str:
    end = min(len(a), len(b))
    i = 0
    step = 4096
    while i < end:
        j = min(end, i + step)
        if a[i:j] == b[i:j]:
            i = j
            continue
        while i < j and a[i] == b[i]:
            i += 1
        break
    return a[:i]


def file_text(kept: bytes, cap: int, secrets: Tuple[str, ...], more: bool, encoding: str = "utf-8") -> Tuple[str, bool]:
    """SB-26: ``(text, truncated)``: a text file's first bytes as the block returns them, decoded with replacement
    (``encoding``, from ``text_encoding``; a sequence cut at the end dropped when ``more``: the file goes on), scrubbed
    (``_file_scrub``) and only then cut to ``cap`` bytes of UTF-8 on a character boundary. ``truncated`` when ``more`` or
    the cut removed something.

    When ``more``, the last ``FILE_SCRUB_MARGIN`` bytes of ``kept`` are read only as context, never returned: the
    stream stopped somewhere inside them, perhaps partway through a secret no pattern can match any more. The text
    returned is the longest common prefix of the scrubbed whole and the scrubbed part before that margin. Every
    character of it therefore comes from before the margin (removed characters and shorter replacements can't pull the
    margin's bytes forward), and a secret that crosses into the margin is replaced in the whole, so its fragment in the
    part ends the common prefix before it starts. Pure (CPU-bound on a large file: callers run it in a thread)."""
    data = bytes(kept or b"")
    text = _file_scrub(_file_decode(data, encoding, not more), secrets)
    if more:
        head = data[: max(0, len(data) - FILE_SCRUB_MARGIN)]
        text = _common_prefix(_file_scrub(_file_decode(head, encoding, False), secrets), text)
    encoded = text.encode("utf-8")
    if len(encoded) <= cap:
        return text, bool(more)
    return encoded[:cap].decode("utf-8", errors="ignore"), True


def file_text_lossy(kept: bytes, encoding: str, more: bool) -> bool:
    """SB-26: whether the text ``file_text`` returns from ``kept`` replaced bytes that were not valid ``encoding`` (the
    part before the margin when ``more``, as ``file_text`` returns it). Pure."""
    data = bytes(kept or b"")
    if more:
        data = data[: max(0, len(data) - FILE_SCRUB_MARGIN)]
    if encoding == "utf-8" and data.startswith(codecs.BOM_UTF8):
        data = data[len(codecs.BOM_UTF8) :]
    return not _sniff_decodes(data, encoding, not more)


def file_size_text(stated: Optional[int], bytes_read: int, finished: bool) -> Tuple[str, bool]:
    """SB-26: ``(text, mismatch)``: the file's size as a summary states it. The bytes read when the whole content was
    read; else Shuffle's recorded size, or ``at least`` the bytes read when that is more. ``mismatch`` (and Shuffle's
    figure named) when what was read shows Shuffle's record is wrong. Pure."""
    if finished:
        mismatch = stated is not None and stated != bytes_read
        shown = f"{bytes_read} bytes"
    else:
        mismatch = stated is not None and bytes_read > stated
        lower = max(bytes_read, stated or 0)
        shown = f"{lower} bytes" if stated is not None and not mismatch else f"at least {lower} bytes"
    if mismatch:
        return f"{shown}; Shuffle records {stated}", True
    return shown, False
