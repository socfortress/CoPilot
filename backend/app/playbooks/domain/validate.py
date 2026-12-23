"""Structural validation of a response-playbook graph — the pre-launch/pre-save safety gate (R07).

``PlaybookGraph`` only parses *shapes*: it accepts a graph with duplicate ids, dangling edges, unknown
block types, unknown or unbound inputs, a branch label on a non-Decision edge, and — the dangerous one —
a ``select`` input (which block runs) bound to another block's fetched output. This module is the one
place those are refused, so attacker-influenced data can never pick a remediation action and a malformed
graph never reaches ``create_run``.

``validate_graph`` is **pure**: it takes the parsed graph + the node registry and returns a list of
``Issue``s (``error`` or ``warning``). No I/O, no DB, no FastAPI — the callers (launch, save, the report
endpoint) decide what to do with the issues. It is the structural/choice layer; ``domain.taint`` is the
complementary data-flow layer (an ``action_name`` bound to a NodeRef is a *structural* refusal here; a
command bound to fetched data passes structure and is caught by the taint gate at run time).

CF-7, "on failure" edges (``branch == "failure"``): one may leave any block that can fail, a Decision, a Format, a
read, write or change block and a for-each block included, but never a Join, a Prompt or a Sub-playbook block
(``failure_branch_not_allowed``: they never end in an error; a sub-playbook's failure path is drawn inside it). Several
failure edges from one block fan out together (one failure path per block). A block's failure path and its normal path
may meet only at a Join (a "finally"): a block other than a Join reached from both, directly or further on, could
never run (``failure_branch_conflict``, a forward walk that stops at Joins). ``block_status`` / ``block_error`` are
read whole, never deeper, never as a for-each list (``invalid_block_meta_path``), and never of a Sub-playbook block,
which has no single result (``block_meta_of_subplaybook``). Failure edges count as dependencies, so a loop through one is
a ``data_cycle``.

CF-8, optional bindings (``NodeRef.optional`` / ``default``, read by ``executor._uses_default``): ``optional`` must be a
bool (``invalid_optional_flag``); a default is plain single-line text of at most ``BINDING_DEFAULT_MAX`` characters with
no control, format, surrogate, private-use, line/paragraph-separator or filler character, a finite number or a bool
(``invalid_binding_default``), and only on an optional binding (``default_without_optional``). No input of a change
block may be optional or carry a default (``optional_not_allowed_on_change``: an endpoint action never runs on a default
value; a target bound to a block's output is also ``change_target_binding``), nor a for-each list
(``optional_foreach_list``), nor any binding of a block a change block depends on, directly or further down
(``optional_reaches_change``, ``executor.change_ancestors``: a default must not write a change's command or decide
whether one is queued). ``optional`` on ``block_status`` / ``block_error`` is allowed and changes nothing (the
``optional_meta_path`` warning: they resolve for a block that ran or failed, and a skipped or decided block still
closes the reader). No message ever echoes the bound value or the default.

SB-7, Shuffle blocks in a for-each: only a Shuffle read block may run once per item (``shuffle_in_foreach`` for a write
or change one; a change one is also ``change_in_foreach``). Its list may hold at most ``MAX_SHUFFLE_FOREACH_ITEMS`` items:
a list the launch can count (``static_foreach_length``: a Merge or Filter whose every input is typed) and that is longer
is ``shuffle_foreach_too_many_items``; one only the run will know is the ``shuffle_foreach_items_capped`` warning (the run
cuts it and says so). ``shuffle_run_weight`` (each item one app run) is what the launch holds to the run's Shuffle cap
(``services.shuffle_catalogue``). No message names a value or a count.

SB-9, Shuffle datastore blocks in a for-each (``_datastore_foreach_issues``): a read in list mode never runs in one
(``shuffle_datastore_list_in_foreach``: every item would read the same keys), and a read or write binds its key,
category or (a write's) value to the item (``shuffle_datastore_foreach_item_unused``: else every item would make the
same call, ``datastore_reads_item``); a read or write runs over at most
``MAX_DATASTORE_FOREACH_ITEMS`` items, so a list the launch can count that is longer is
``shuffle_datastore_foreach_too_many_items`` and one only the run will know the ``shuffle_datastore_foreach_items_capped``
warning. A delete is ``change_in_foreach`` alone. The items make no app run (``shuffle_run_weight`` never counts them).

RB-2, logic blocks in a for-each: a Decision, Prompt, Join or Sub-playbook block never runs once per item
(``logic_in_foreach``, ``LOGIC_FOREACH_TYPES``, ``foreach_logic_refusal``): a looped Decision would decide nothing, a
looped Prompt would ignore its list. The message says to filter the list first, then loop the blocks that act.

SB-6, "Recent runs of a Shuffle workflow" (``_runs_issues``): never in a for-each (``shuffle_runs_in_foreach``), and a
limit of 1 to 10 (``shuffle_runs_limit_invalid`` for a typed number outside it). It makes no app run, so
``shuffle_run_weight`` never counts it; its own cap is the launch's (``shuffle_runs_too_many_blocks``).

RB-12, ``block_unavailable`` (``unavailable_block_issues``): a **warning** per block whose type /node-types reports
``available: false`` on this deployment (its app isn't configured), naming the type's label and its fixed reason. The
route computes availability (``services.apps``); this module only builds the issues. A warning that the block **may not
run**: the check is configuration (D03), stricter than some runners (a configured but unverified OpenCTI or Wazuh
connector still runs; Shuffle is judged per customer), so the run decides as before, and refuses only what it always did.

RB-27, size bounds (``domain.graph_limits``): ``PlaybookGraph`` itself refuses a graph past its bounds (a 422 in a
request, the codes of ``BOUND_TEXTS``, which ``FIXED_MESSAGES`` carries too, as a save's 400 names them); this module
still refuses past ``MAX_NODES`` blocks (``too_many_nodes``) or ``MAX_EDGES`` links (``too_many_edges``, for a graph
built without parsing) before any pass runs. ``_failure_conflicts`` walks each block's distinct successors once, so
duplicate links cost nothing.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from dataclasses import replace
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Set
from typing import Tuple

from app.playbooks.domain import shuffle as _shuffle
from app.playbooks.domain.block_names import names_by_id
from app.playbooks.domain.decision_reason import DECISION_REASON_MAX
from app.playbooks.domain.decision_reason import clean_decision_reason
from app.playbooks.domain.graph_limits import BOUND_TEXTS
from app.playbooks.domain.graph_limits import MAX_BLOCKS
from app.playbooks.domain.graph_limits import MAX_EDGES
from app.playbooks.domain.nodes import ACTION_PARAMETERS_NOT_OBJECT
from app.playbooks.domain.nodes import COLLECT_PARAMETERS_NOT_OBJECT
from app.playbooks.domain.nodes import EVENT_SEARCH_MAX_QUERY_CHARS
from app.playbooks.domain.nodes import LIST_CAPS
from app.playbooks.domain.nodes import REGISTRY
from app.playbooks.domain.nodes import NodeInput
from app.playbooks.domain.nodes import filter_items
from app.playbooks.domain.nodes import format_placeholders
from app.playbooks.domain.nodes import merge_items
from app.playbooks.domain.outputs import BLOCK_META_PATHS
from app.playbooks.domain.outputs import CANNOT_FAIL_TYPES
from app.playbooks.domain.sanitize import _FILLERS
from app.playbooks.domain.shuffle import ARG_INPUT as SHUFFLE_ARG_INPUT
from app.playbooks.domain.shuffle import ENVIRONMENT_NAME as SHUFFLE_ENVIRONMENT_NAME
from app.playbooks.domain.shuffle import MAX_ARG_INPUTS as SHUFFLE_MAX_ARG_INPUTS
from app.playbooks.domain.shuffle import MAX_SHUFFLE_BLOCKS_PER_RUN
from app.playbooks.domain.shuffle import RUNS_BLOCKED as SHUFFLE_RUNS_BLOCKED
from app.playbooks.domain.shuffle import SHARED_ORG
from app.playbooks.domain.shuffle import SHARED_ORG_CATEGORY
from app.playbooks.domain.shuffle import SHARED_ORG_CREDENTIAL
from app.playbooks.domain.shuffle import SHARED_ORG_NO_CLOUD
from app.playbooks.domain.shuffle import SHARED_ORG_WORKFLOWS
from app.playbooks.domain.shuffle import SHUFFLE_ACTION_TYPES
from app.playbooks.domain.shuffle import SHUFFLE_DATASTORE_TYPES
from app.playbooks.domain.shuffle import SHUFFLE_FILE_TYPES
from app.playbooks.domain.shuffle import SHUFFLE_RUNS_TYPES
from app.playbooks.domain.shuffle import SHUFFLE_TYPES
from app.playbooks.domain.shuffle import parse_json_object
from app.playbooks.domain.taint import DATASTORE_ID_INPUTS
from app.playbooks.domain.taint import FILE_ID_INPUTS
from app.playbooks.domain.taint import _taint_class
from app.playbooks.domain.taint import compute_output_taint
from app.playbooks.domain.taint import file_id_shuffle_refusal
from app.playbooks.domain.taint import unsafe_command_inputs
from app.playbooks.schema.playbooks import BINDING_DEFAULT_MAX
from app.playbooks.schema.playbooks import BRANCH_LABELS
from app.playbooks.schema.playbooks import FAILURE_BRANCH
from app.playbooks.schema.playbooks import EntityRef
from app.playbooks.schema.playbooks import ItemRef
from app.playbooks.schema.playbooks import NodeRef
from app.playbooks.schema.playbooks import PlaybookGraph

#: The most blocks a playbook may carry (``graph_limits.MAX_BLOCKS``, RB-27).
MAX_NODES = MAX_BLOCKS

#: A block id: 1–64 characters of letters, digits, ``.``, ``_`` or ``-``. When the graph is already
#: expanded (``expanded=True``), a namespaced id is slash-separated segments, each one an authored id
#: (``expand.py`` chains ``<sp_id>/<inner_id>`` — and nested, ``<sp>/<sp2>/<id>``). R47: no id, and no segment of an
#: expanded id, may be made only of dots (``_dot_only_segment``), which the patterns alone would accept.
_AUTHORED_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_EXPANDED_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}(?:/[A-Za-z0-9_.-]{1,64})*$")
#: A NodeRef output path: dotted field keys only — never control characters or anything exotic.
_NODEREF_PATH = re.compile(r"^[A-Za-z0-9_.-]*$")

#: Inputs that take a typed value or an alert entity, never another block's output (a Prompt's question
#: and options would otherwise let fetched data write what the analyst is asked).
LITERAL_OR_ENTITY_INPUTS: FrozenSet[Tuple[str, str]] = frozenset(
    # A quarantine's reason is the analyst's own words to whoever approves it, never text a block fetched.
    {("prompt", "question"), ("prompt", "options"), ("velociraptor_quarantine", "reason")}
    # SB-5: the datastore category a block reads, writes or deletes in is never another block's output.
    | {(t, "category") for t in SHUFFLE_DATASTORE_TYPES},
)
#: A change action's target: the host/IP it acts on must be a fixed value or an alert entity, never
#: fetched data — so an injected log line can never choose which host gets quarantined.
CHANGE_TARGET_INPUTS: FrozenSet[str] = frozenset({"hostname", "ip"})
#: R17: literal query inputs held to the event search's server-side length bound before launch.
QUERY_LENGTH_INPUTS: FrozenSet[Tuple[str, str]] = frozenset({("event_search", "query")})

#: CF-B2: the text of an ``untrusted_command_input`` issue. ``{source}`` is the origin block's validated name or id
#: (``_source_label``), never a bound value; ``FIXED_MESSAGES`` carries the generic form.
UNTRUSTED_COMMAND_SOURCE_FALLBACK = "an upstream block"
UNTRUSTED_COMMAND_INPUT_TEXT = (
    "This input would take fetched, untrusted data (from {source}) — the run would be refused. "
    "Bind it to a trusted value, or route the data through an approval."
)
#: SB-5: the same issue on a Shuffle datastore block's key or category (no approval makes fetched data acceptable there).
UNTRUSTED_DATASTORE_INPUT_TEXT = (
    "This input would take fetched, untrusted data (from {source}) — the run would be refused. " + _shuffle.DATASTORE_UNTRUSTED_ID + "."
)
#: SB-26: the same issue on "Read a Shuffle file"'s file id (Shuffle doesn't scope an id to an org).
UNTRUSTED_FILE_INPUT_TEXT = (
    "This input would take fetched, untrusted data (from {source}) — the run would be refused. " + _shuffle.FILE_UNTRUSTED_ID + "."
)
#: SB-26B: the same issue when the file id is bound straight to a Shuffle block that still can't give it (fetched data
#: reaches its own inputs, or it or the file read loops), so the analyst learns what to change. ``{shuffle}`` and
#: ``{source}`` are validated block names or ids (``_source_label``), never a bound value.
UNTRUSTED_FILE_SHUFFLE_FED_TEXT = (
    "This input would take its file id from {shuffle}, whose own inputs take fetched data (from {source}) — the run would "
    "be refused. " + _shuffle.FILE_SHUFFLE_SOURCE_FED + "."
)
UNTRUSTED_FILE_SHUFFLE_LOOPED_TEXT = (
    "This input would take its file id from {shuffle} — the run would be refused. " + _shuffle.FILE_SHUFFLE_SOURCE_LOOPED + "."
)

#: RB-2: the logic blocks that never run in a for-each. A looped Decision's items would decide nothing (an all-false list
#: still took the true branch), a looped Prompt asked once and ignored its list, and a Join or Sub-playbook block has no
#: per-item meaning. Filter the list first, then loop the blocks that act.
LOGIC_FOREACH_TYPES: FrozenSet[str] = frozenset({"decision", "prompt", "join", "subplaybook"})
#: RB-2: the one text for that refusal, in validation (``logic_in_foreach``), the executor's backstop, a dry run and a
#: sub-playbook's expansion. The builder's ``foreachRefusal`` mirrors it character for character.
LOGIC_IN_FOREACH = (
    "A Decision, Prompt, Join or Sub-playbook block can't run in a for-each. "
    "To act on the items that match, filter the list first, then loop."
)

#: Fixed text per code — never interpolates a bound value (a sub-playbook graph can carry another
#: tenant's text). The offending block/input ride in ``Issue.node_id`` / ``Issue.input`` instead.
FIXED_MESSAGES: Dict[str, str] = {
    # RB-27: every size bound's text (``too_many_nodes`` is the same sentence as before), so a save's 400 can name it.
    **BOUND_TEXTS,
    "duplicate_id": "Two or more blocks share the same id.",
    "invalid_id": "A block id must be 1–64 characters of letters, digits, '.', '_' or '-', and not only dots.",
    "unknown_node_type": "This block type is not in the vetted library.",
    "dangling_edge": "An edge points at a block that is not in the graph.",
    "self_edge": "An edge connects a block to itself.",
    "invalid_branch_label": "A branch label must be 'true', 'false' or 'failure'.",
    "branch_on_non_decision": "A true/false branch may only leave a Decision block.",
    # --- CF-7: "on failure" edges and every block's own result ---
    "failure_branch_not_allowed": (
        "A failure branch may only leave a block that can fail: not a Join, a Prompt or a Sub-playbook block "
        "(draw the failure path inside the sub-playbook)."
    ),
    "failure_branch_conflict": (
        "A block can't follow both a block's failure path and its normal path, directly or further on: that block "
        "could never run. Join them with a Join to run after either."
    ),
    "invalid_block_meta_path": "A block result is read as block_status or block_error, and is never a for-each list.",
    "block_meta_of_subplaybook": "A sub-playbook has no single result; read block_status or block_error of a block inside it.",
    # RB-27: /validate's report of a sub-playbook the launch couldn't inline (recursion, depth, a size or work bound). The
    # issue carries the launch's own refusal text (value-free, or naming only the caller's own playbook and block ids);
    # this is its generic form.
    "subplaybook_not_expandable": "A sub-playbook can't be inlined, so the launch would refuse this playbook.",
    # RB-35: /validate's report of a sub-playbook kept for a customer that isn't the launch context's (an error, located
    # on the top-level sub-playbook block; the issue carries the launch's own text, this is its generic form), and the
    # warning when the context has no customer, so the launch would refuse any customer's sub-playbook.
    "subplaybook_run_customer": "A sub-playbook here is kept for a customer that isn't this run's, so the launch would refuse it.",
    "subplaybook_needs_customer": (
        "A sub-playbook here is kept for one customer: set the customer in Run inputs (or launch from one of its alerts) "
        "before launching."
    ),
    # RB-35: a block reading the result of a sub-playbook that ends in a Join (a warning: a Join has no result).
    "subplaybook_result_empty": (
        "This block reads a sub-playbook's result, but that sub-playbook ends in a Join, which has no result: the value "
        "read will be empty. End the sub-playbook with a block after the Join that reads what you need."
    ),
    "unknown_input": "This block has no input by that name.",
    "missing_required_input": "A required input is not set.",
    "select_must_be_literal": "This choice input must be a fixed value, not another block's output.",
    "select_value_not_allowed": "This value is not one of the input's allowed options.",
    "literal_or_entity_only": "This input takes a typed value or an alert entity, not another block's output.",
    "change_target_binding": "A change action's target host or IP must be a fixed value or an alert entity, not another block's output.",
    "noderef_unknown_target": "This input is bound to a block that is not in the graph.",
    "invalid_noderef_path": "This input's output path contains characters that are not allowed.",
    "itemref_without_foreach": "This input reads the current for-each item, but the block has no for-each list.",
    "foreach_source_missing": "This block's for-each list points at a block that is not in the graph.",
    "change_in_foreach": "A change action cannot run inside a for-each.",
    "logic_in_foreach": LOGIC_IN_FOREACH,
    "write_in_foreach": "A write block inside a for-each may act once per item.",
    "data_cycle": "This block is part of a circular chain of block references.",
    "query_too_long": f"An event search query may be at most {EVENT_SEARCH_MAX_QUERY_CHARS:,} characters.",
    "quarantine_reason_not_allowed": (
        f"A reason is at most {DECISION_REASON_MAX} characters, with no control or invisible characters (tabs and new lines are fine)."
    ),
    "invalid_graph": "The playbook graph is not valid.",
    # --- SH1: Shuffle blocks (the structural ones here; the Shuffle-side ones from ``services.shuffle_catalogue``) ---
    "shuffle_too_many_arguments": f"A Shuffle block may bind at most {SHUFFLE_MAX_ARG_INPUTS} arguments one by one.",
    "shuffle_arguments_not_json": "A Shuffle block's arguments must be a JSON object.",
    # PB-12: a "any tool" change whose Value is empty and that sets no input by name would act on nothing typed.
    "shuffle_change_value_needed": "Type the value this change acts on in its Value, or set its inputs by name.",
    # PB-12: a Collect or CoPilot Action block's typed parameters that are not a JSON object (the run refuses them).
    "collect_parameters_not_object": COLLECT_PARAMETERS_NOT_OBJECT + ".",
    "action_parameters_not_object": ACTION_PARAMETERS_NOT_OBJECT + ".",
    # SB-7: only a Shuffle read block runs once per item, over at most MAX_SHUFFLE_FOREACH_ITEMS items, each one app run.
    "shuffle_in_foreach": f"Only a Shuffle read block can run inside a for-each (at most {_shuffle.MAX_SHUFFLE_FOREACH_ITEMS} items).",
    "shuffle_foreach_too_many_items": (
        f"A Shuffle block runs over at most {_shuffle.MAX_SHUFFLE_FOREACH_ITEMS} items, and this for-each list is longer."
    ),
    "shuffle_foreach_items_capped": (
        f"This Shuffle block runs over the first {_shuffle.MAX_SHUFFLE_FOREACH_ITEMS} items of its list at most; a longer list "
        "is cut and the block says so."
    ),
    "shuffle_foreach_run_budget": (
        f"With its for-each items this run could make more than {MAX_SHUFFLE_BLOCKS_PER_RUN} Shuffle app runs (each item is "
        "one); shorten the list or remove a Shuffle block."
    ),
    "shuffle_too_many_blocks": f"A run may hold at most {MAX_SHUFFLE_BLOCKS_PER_RUN} Shuffle blocks.",
    "shuffle_needs_customer": "Shuffle blocks need a customer: launch from an alert or choose one.",
    "shuffle_unavailable": "Shuffle is not available for this customer (not configured, or no Shuffle organization mapped).",
    # RB-12: the route replaces it with ``BLOCK_UNAVAILABLE_TEXT`` (the block type's label and its fixed reason).
    "block_unavailable": "This block may not run on this deployment.",
    "shuffle_unreachable": "Shuffle could not be read to check this playbook's Shuffle blocks.",
    # SB-1: a customer's Shuffle org shared with another customer (or the connector's parent org).
    "shuffle_org_shared": SHARED_ORG + ".",
    "shuffle_org_shared_workflow": SHARED_ORG_WORKFLOWS + ".",
    "shuffle_org_shared_no_cloud": SHARED_ORG_NO_CLOUD + ".",
    "shuffle_org_shared_credential": SHARED_ORG_CREDENTIAL + ".",
    "shuffle_category_shared": SHARED_ORG_CATEGORY + ".",
    # SB-14: Shuffle couldn't say whether the org has sub-organizations, and nothing recent says it has none (retryable).
    "shuffle_org_unconfirmed": _shuffle.ORG_FAMILY_UNKNOWN + ".",
    # SB-4: the org's app runs are known used up (a warning; approving a change is refused while it lasts).
    "shuffle_runs_blocked": SHUFFLE_RUNS_BLOCKED + ".",
    "shuffle_unknown_action": "This Shuffle app or action is not offered to this customer.",
    "shuffle_action_not_offered": "CoPilot does not offer this Shuffle action (it runs code, or needs a secret as an input).",
    "shuffle_unknown_workflow": "This Shuffle workflow is not one of this customer's.",
    "shuffle_credential_invalid": "This credential is not one of this customer's saved Shuffle credentials for the app.",
    "shuffle_credential_required": "Choose which saved Shuffle credential this action uses.",
    "shuffle_credential_none": "This Shuffle app needs a saved credential, and none is set up in this customer's Shuffle organization.",
    "shuffle_unknown_argument": "An argument is not one of this Shuffle action's inputs.",
    "shuffle_missing_argument": "A required input of this Shuffle action is not set.",
    "shuffle_risk_needs_write": (
        "Shuffle marks this action or workflow as writing, so a read-only block can't run it; use the write block of the same kind."
    ),
    "shuffle_risk_needs_change": (
        "Shuffle marks this action or workflow as destructive; use the destructive block of the same kind, which waits for approval."
    ),
    "shuffle_unchecked": "The Shuffle blocks could not be checked against Shuffle now; launching checks them again.",
    "shuffle_environment_unknown": "This Shuffle runner (environment) is not one of this customer's, or it is archived.",
    "shuffle_environment_invalid": (
        "Type a Shuffle runner (environment) name or leave it empty; it can't come from an alert entity or another block."
    ),
    # --- SH5: portable references (``name:<App>`` / ``name:<Workflow>``) and template fields left to fill ---
    "shuffle_app_missing": "This customer's Shuffle has no app with this name.",
    "shuffle_app_ambiguous": ("This customer's Shuffle has more than one app with this name and version; pick the app in the block."),
    "shuffle_credential_needed": (
        "Choose which saved Shuffle credential this action uses: this customer's Shuffle organization has none, or several, "
        "for this app."
    ),
    "shuffle_workflow_needed": "Choose which of this customer's Shuffle workflows this block runs.",
    "shuffle_workflow_ambiguous": ("This customer's Shuffle has more than one workflow with this name; pick the workflow in the block."),
    "shuffle_app_unresolved": (
        "This customer's Shuffle has more apps than CoPilot reads at once, so an app named this way can't be found "
        "reliably; pick the app in the block."
    ),
    # SB-25: the app is listed, but its actions were past what one catalogue read reads (never guessed).
    "shuffle_actions_unread": (
        "CoPilot didn't read this app's actions: this customer's Shuffle organization has more apps, or larger ones, than "
        "CoPilot reads actions for at once, or answered too slowly, so none of its actions can be checked; choose another app."
    ),
    # --- SH7b: "any tool" references (``category:<Category>`` + ``label:<Label>``); the catalogue names the app and label ---
    "shuffle_category_unknown": (
        "This block names a Shuffle tool category CoPilot does not offer; use SIEM, Communication, Assets, Cases, Network, "
        "Intel, EDR, IAM, Email or Other."
    ),
    "shuffle_category_label_needed": (
        "A block that names a tool category must name its action as label:<Label> (letters, digits, spaces, '_' or '-')."
    ),
    "shuffle_category_unset": "This customer's Shuffle has no tool chosen for this category.",
    "shuffle_category_no_action": "This customer's tool for this category has no action for this label.",
    "shuffle_category_ambiguous": (
        "This customer's tool for this category has more than one action for this label; pick the app and action in the block."
    ),
    "shuffle_category_not_offered": (
        "This customer's tool for this category has an action for this label, but CoPilot doesn't offer it (it runs code, "
        "or needs a secret input)."
    ),
    "shuffle_category_value_mapped": "The block's value goes to one input of this customer's tool; check it is the right one.",
    "shuffle_category_value_input": (
        "CoPilot can't tell which input of this customer's tool takes the block's value; set the input by its name."
    ),
    "format_value_needed": ("This Format block's JSON template uses a value that is not set: fill it in (or bind it) before running."),
    "shuffle_workflow_untrusted_destination": (
        "An untrusted (fetched) value would choose where this Shuffle workflow sends data, so the run would be refused. "
        "Bind a literal or a trusted value to that argument."
    ),
    "shuffle_workflow_sends_whole_argument": (
        "This Shuffle workflow sends its whole argument, or another step's output, to a destination, so no fetched value "
        "may be bound to any of its arguments: bind literals or trusted values, or change the workflow."
    ),
    "shuffle_workflow_json_untrusted_value": (
        "This Shuffle workflow puts this fetched value inside JSON: if the value holds a quote or backslash when the "
        "playbook runs, the block is refused (it could add a field). Bind a trusted value, or clean it first."
    ),
    "shuffle_customer_refused": (
        "The customer this playbook would run for is unknown or not one of yours, so its Shuffle blocks were not checked."
    ),
    # --- SB-5: the Shuffle datastore blocks ---
    _shuffle.DATASTORE_ISSUE_NEEDS_KEY: _shuffle.DATASTORE_NEEDS_KEY + ".",
    _shuffle.DATASTORE_ISSUE_KEY: _shuffle.DATASTORE_KEY_INVALID + ".",
    _shuffle.DATASTORE_ISSUE_WRITE_KEY: _shuffle.DATASTORE_WRITE_KEY_INVALID + ".",
    _shuffle.DATASTORE_ISSUE_CATEGORY_SHAPE: _shuffle.DATASTORE_CATEGORY_SHAPE + ".",
    _shuffle.DATASTORE_ISSUE_CATEGORY_RESTRICTED: _shuffle.DATASTORE_CATEGORY_RESTRICTED + ".",
    _shuffle.DATASTORE_ISSUE_CATEGORY: _shuffle.DATASTORE_CATEGORY_INVALID + ".",
    _shuffle.DATASTORE_ISSUE_CATEGORY_REFUSED: _shuffle.DATASTORE_CATEGORY_REFUSED + ".",
    _shuffle.DATASTORE_ISSUE_VALUE: _shuffle.DATASTORE_VALUE_INVALID + ".",
    _shuffle.DATASTORE_ISSUE_TOO_MANY: (f"A run may hold at most {_shuffle.MAX_DATASTORE_BLOCKS_PER_RUN} Shuffle datastore blocks."),
    # --- SB-10: never a write under a secret-named key or category ---
    _shuffle.DATASTORE_ISSUE_SECRET_NAME: _shuffle.DATASTORE_SECRET_NAME + ".",
    # --- SB-9: Shuffle datastore blocks in a for-each ---
    _shuffle.DATASTORE_ISSUE_LIST_IN_FOREACH: (
        "Listing a Shuffle datastore category reads the same keys every time, so it can't run inside a for-each; read one "
        "key per item instead."
    ),
    _shuffle.DATASTORE_ISSUE_FOREACH_TOO_MANY: (
        f"A Shuffle datastore block runs over at most {_shuffle.MAX_DATASTORE_FOREACH_ITEMS} items, and this for-each list is " "longer."
    ),
    _shuffle.DATASTORE_ISSUE_FOREACH_CAPPED: (
        f"This Shuffle datastore block runs over the first {_shuffle.MAX_DATASTORE_FOREACH_ITEMS} items of its list at most; a "
        "longer list is cut and the block says so."
    ),
    _shuffle.DATASTORE_ISSUE_FOREACH_ITEM_UNUSED: (
        "This Shuffle datastore block would read or write the same entry for every item of its for-each; bind its key (or "
        "its category or value) to the item."
    ),
    # --- SB-6: Recent runs of a Shuffle workflow ---
    _shuffle.RUNS_ISSUE_FOREACH: "Recent runs of a Shuffle workflow lists one workflow's runs; it can't run inside a for-each.",
    _shuffle.RUNS_ISSUE_LIMIT: _shuffle.RUNS_LIMIT_INVALID + ".",
    _shuffle.RUNS_ISSUE_TOO_MANY: (f"A run may hold at most {_shuffle.MAX_RUNS_BLOCKS_PER_RUN} Recent runs of a Shuffle workflow blocks."),
    # --- SB-26: Read a Shuffle file ---
    _shuffle.FILE_ISSUE_FOREACH: "Read a Shuffle file reads one file the analyst chose; it can't run inside a for-each.",
    _shuffle.FILE_ISSUE_ID: _shuffle.FILE_ID_INVALID + ".",
    _shuffle.FILE_ISSUE_TOO_MANY: f"A run may hold at most {_shuffle.MAX_FILE_BLOCKS_PER_RUN} Read a Shuffle file blocks.",
    # --- CF-8: optional bindings with a default ---
    "optional_not_allowed_on_change": ("A change action's inputs can't be optional: an endpoint action never runs on a default value."),
    "default_without_optional": ("A default value is set only on an optional binding (one that may read a block that didn't run)."),
    "invalid_optional_flag": "An optional binding's 'optional' setting must be true or false.",
    "invalid_binding_default": (
        f"An optional binding's default must be plain single-line text of at most {BINDING_DEFAULT_MAX:,} characters with "
        "no control or formatting characters, a number, or true/false."
    ),
    "optional_foreach_list": "A for-each list can't be optional: bind it to a block that always runs.",
    "optional_reaches_change": (
        "This block feeds a change action (its data or its flow reaches one), so its inputs can't be optional: an "
        "endpoint action never runs on, or because of, a default value."
    ),
    "optional_meta_path": (
        "block_status and block_error resolve for a block that ran or failed; a block that was skipped or decided still "
        "closes this reader, and 'optional' doesn't change that."
    ),
    # --- CF-B2: what the run's taint gate would refuse (the message names the source block: ``untrusted_command_issues``) ---
    "untrusted_command_input": UNTRUSTED_COMMAND_INPUT_TEXT.format(source=UNTRUSTED_COMMAND_SOURCE_FALLBACK),
}

#: R47: the codes a request could never carry in a valid body (a malformed block id) answer 422, like D08's bad block
#: name; every other structural refusal (a dangling edge, a duplicate id, a cycle...) stays a 400.
UNPROCESSABLE_CODES: FrozenSet[str] = frozenset({"invalid_id"})


#: CF-8: the Unicode categories a binding default may never hold (control, format, surrogate, private use, line and
#: paragraph separators): a newline or tab included, so a default is always one line of visible text.
_UNSAFE_DEFAULT_CATEGORIES: FrozenSet[str] = frozenset({"Cc", "Cf", "Cs", "Co", "Zl", "Zp"})


def binding_default_problem(value: Any) -> bool:
    """CF-8: whether ``value`` can't be an optional binding's default. Fine: ``None``; a bool; an int (not a bool) or a
    finite float whose text is at most ``BINDING_DEFAULT_MAX`` characters; a string of at most that many characters with
    no character in ``_UNSAFE_DEFAULT_CATEGORIES`` and no filler (``sanitize._FILLERS``). Anything else (a dict, a list,
    NaN or infinity, too long, an unsafe character) is a problem. Pure."""
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return True
        try:
            text = str(value)
        except ValueError:  # an int past Python's digit limit for text: far too long anyway
            return True
        return len(text) > BINDING_DEFAULT_MAX
    if isinstance(value, str):
        if len(value) > BINDING_DEFAULT_MAX:
            return True
        return any(unicodedata.category(ch) in _UNSAFE_DEFAULT_CATEGORIES or ch in _FILLERS for ch in value)
    return True


def optional_binding_allowed(node_type: Any, input_def: Any) -> bool:
    """CF-8: whether a block-output binding of this input may be optional: never on a change block (an endpoint action
    never runs on a default), a choice input (never bound to a block's output) or an input that takes only a typed value
    or an entity (``LITERAL_OR_ENTITY_INPUTS``). The builder hides the switch where this is False. Pure."""
    if getattr(node_type, "risk", None) == "change":
        return False
    if getattr(input_def, "kind", None) == "select":
        return False
    return (getattr(node_type, "type", None), getattr(input_def, "name", None)) not in LITERAL_OR_ENTITY_INPUTS


def _optional_issues(binding: NodeRef, node_id: str, name: str, is_change: bool) -> List["Issue"]:
    """CF-8: what is wrong with a NodeRef's ``optional`` / ``default`` (fixed texts, never the value)."""
    issues: List[Issue] = []
    if not isinstance(binding.optional, bool):
        issues.append(_issue("invalid_optional_flag", node_id=node_id, input=name))
    if binding_default_problem(binding.default):
        issues.append(_issue("invalid_binding_default", node_id=node_id, input=name))
    if binding.default is not None and binding.optional is not True:
        issues.append(_issue("default_without_optional", node_id=node_id, input=name))
    if is_change and (binding.optional is not False or binding.default is not None):
        issues.append(_issue("optional_not_allowed_on_change", node_id=node_id, input=name))
    if binding.optional is True and binding.path in BLOCK_META_PATHS:
        issues.append(_issue("optional_meta_path", node_id=node_id, input=name, severity="warning"))
    return issues


def _dot_only_segment(nid: str) -> bool:
    """Whether a block id, or any ``/``-separated segment of an expanded one, is made only of dots (R47): ``.``, ``..``,
    ``sp/..``, ``a/./b``. A proxy or a browser normalises ``.`` and ``..`` out of a node URL (``…/nodes/../approve``),
    so such a block could be decided through another path than its own. ``.a``, ``a..`` and ``..a`` are fine. Pure."""
    return any(seg and not seg.strip(".") for seg in nid.split("/"))


@dataclass(frozen=True)
class Issue:
    """One validation finding. ``message`` is the fixed text for ``code``; ``node_id``/``input`` locate it
    without echoing any bound value. ``severity`` is ``error`` (refuses launch/save) or ``warning``."""

    code: str
    message: str
    severity: str = "error"
    node_id: Optional[str] = None
    input: Optional[str] = None


def _issue(code: str, node_id: Optional[str] = None, input: Optional[str] = None, severity: str = "error") -> Issue:
    """Build an issue with the fixed message for ``code``, defensively capping the located ids/names so a
    pathological (or sub-playbook-supplied) value can never bloat the response."""
    return Issue(
        code=code,
        message=FIXED_MESSAGES.get(code, code),
        severity=severity,
        node_id=(node_id[:128] if isinstance(node_id, str) else node_id),
        input=(input[:64] if isinstance(input, str) else input),
    )


#: PB-12: the blocks whose typed ``parameters`` must be a JSON object, and the issue that says it isn't.
PARAMETERS_OBJECT_CODES: Dict[str, str] = {
    "velociraptor_collect": "collect_parameters_not_object",
    "copilot_action": "action_parameters_not_object",
}
_SHUFFLE_VALUE_INPUT = f"{_shuffle.ARG_PREFIX}{_shuffle.VALUE_ARG}"


def parameters_not_object(binding: Any) -> bool:
    """PB-12: whether a typed ``parameters`` is text that is not a JSON object (a list, a string, a number, null or
    no JSON at all), which the run refuses; blank and a binding are not judged here. Pure."""
    if not isinstance(binding, str) or not binding.strip():
        return False
    try:
        return not isinstance(json.loads(binding), dict)
    except (ValueError, TypeError, RecursionError):
        return True


def _blank_literal(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def shuffle_change_sets_nothing(bound: Mapping[str, Any]) -> bool:
    """PB-12: whether a Shuffle change block holds an empty Value (``arg._value``) and sets nothing else: no other
    ``arg.*`` and no ``arguments`` value (a bound one counts as set). The run would send the change with no target, so
    a template's Value left for the analyst to type is refused until it is typed. Pure."""
    if _SHUFFLE_VALUE_INPUT not in bound or not _blank_literal(bound[_SHUFFLE_VALUE_INPUT]):
        return False
    for name, value in bound.items():
        if isinstance(name, str) and name != _SHUFFLE_VALUE_INPUT and SHUFFLE_ARG_INPUT.fullmatch(name) and not _blank_literal(value):
            return False
    args = bound.get("arguments")
    if args is None or (isinstance(args, str) and not args.strip()):
        return True
    if not isinstance(args, str):
        return False
    parsed, ok = parse_json_object(args)
    if not ok:
        return False  # shuffle_arguments_not_json names it
    return not any(not _blank_literal(v) for v in (parsed or {}).values())


def foreach_logic_refusal(node: Any) -> Optional[str]:
    """RB-2: ``LOGIC_IN_FOREACH`` when ``node`` is a Decision, Prompt, Join or Sub-playbook block given a for-each list,
    else ``None`` (``None`` too for no block at all). Shared by ``validate_graph`` (``logic_in_foreach``), the executor's
    backstop and its dry run. Pure."""
    if getattr(node, "foreach", None) is not None and getattr(node, "type", None) in LOGIC_FOREACH_TYPES:
        return LOGIC_IN_FOREACH
    return None


def issue_as_dict(issue: Issue) -> Dict[str, object]:
    """An issue as a plain JSON-safe dict (for the ``issues`` array in a 400 body)."""
    return {"code": issue.code, "message": issue.message, "severity": issue.severity, "node_id": issue.node_id, "input": issue.input}


class GraphValidationError(ValueError):
    """Carries the error-severity issues of an invalid graph. ``message`` joins up to five fixed texts; it
    subclasses ``ValueError`` so an uncaught one still degrades to the app's ``{success, message}`` handler
    (the messages are fixed, so nothing leaks)."""

    def __init__(self, issues: List[Issue]) -> None:
        self.issues: List[Issue] = list(issues)
        seen: List[str] = []
        for issue in self.issues:
            if issue.severity == "error" and issue.message not in seen:
                seen.append(issue.message)
            if len(seen) >= 5:
                break
        self.message = "The playbook graph is not valid: " + " ".join(seen) if seen else FIXED_MESSAGES["invalid_graph"]
        super().__init__(self.message)

    @property
    def http_status(self) -> int:
        """The status the routes answer with (R47): 422 when an error is one a valid body could never carry
        (``UNPROCESSABLE_CODES``: a malformed block id), else 400."""
        return 422 if any(i.severity == "error" and i.code in UNPROCESSABLE_CODES for i in self.issues) else 400


def validate_graph(graph: PlaybookGraph, registry=REGISTRY, *, expanded: bool = False) -> List[Issue]:
    """Return every structural issue in ``graph`` (empty = valid). Pure — no I/O. ``expanded=True`` accepts
    the slash-separated ids ``expand.py`` produces when sub-playbooks are inlined."""
    issues: List[Issue] = []
    nodes = list(graph.nodes)
    id_re = _EXPANDED_ID if expanded else _AUTHORED_ID

    # Short-circuit: an oversized graph is refused before the O(n^2) cycle/taint passes run (they are
    # synchronous CPU work on the request's event loop, so a 10k-node body must never reach them).
    if len(nodes) > MAX_NODES:
        return [_issue("too_many_nodes")]
    # RB-27: the same for links (a parsed graph can't carry more; one built in Python, ``model_construct``, can).
    if len(graph.edges) > MAX_EDGES:
        return [_issue("too_many_edges")]

    by_id: Dict[str, object] = {}
    seen_ids: Set[str] = set()
    for node in nodes:
        nid = node.id
        if not isinstance(nid, str) or not id_re.fullmatch(nid) or _dot_only_segment(nid):
            issues.append(_issue("invalid_id", node_id=nid if isinstance(nid, str) else None))
        if nid in seen_ids:
            issues.append(_issue("duplicate_id", node_id=nid))
        seen_ids.add(nid)
        by_id.setdefault(nid, node)

    # Edges reference existing distinct blocks; a branch label is only true/false, only out of a Decision.
    for edge in graph.edges:
        if edge.source not in by_id or edge.target not in by_id:
            # Locate it on the originating block when that exists (the common dangling-target case), so the
            # issue is anchorable like every other code; None only when even the source is unknown.
            issues.append(_issue("dangling_edge", node_id=edge.source if edge.source in by_id else None))
            continue
        if edge.source == edge.target:
            issues.append(_issue("self_edge", node_id=edge.source))
        if edge.branch is not None:
            if edge.branch not in BRANCH_LABELS:
                issues.append(_issue("invalid_branch_label", node_id=edge.source))
            elif edge.branch == FAILURE_BRANCH:
                if getattr(by_id.get(edge.source), "type", None) in CANNOT_FAIL_TYPES:
                    issues.append(_issue("failure_branch_not_allowed", node_id=edge.source))
            else:
                source = by_id.get(edge.source)
                if getattr(source, "type", None) != "decision":
                    issues.append(_issue("branch_on_non_decision", node_id=edge.source))
    issues.extend(_failure_conflicts(graph, by_id))

    # Per-node: known type, declared/required inputs, and each binding's shape.
    for node in nodes:
        node_type = registry.get(node.type)
        if node_type is None:
            issues.append(_issue("unknown_node_type", node_id=node.id))
            continue
        defs_by_name = {i.name: i for i in node_type.inputs}
        is_change = node_type.risk == "change"
        bound = node.inputs or {}
        is_shuffle = node.type in SHUFFLE_TYPES
        if is_shuffle:
            # SH1: per-value bindings ``arg.<input>`` (checked against the action's inputs at launch), bounded.
            arg_names = [n for n in bound if isinstance(n, str) and SHUFFLE_ARG_INPUT.fullmatch(n)]
            if len(arg_names) > SHUFFLE_MAX_ARG_INPUTS:
                issues.append(_issue("shuffle_too_many_arguments", node_id=node.id))
            for name in ("arguments", "execution_argument"):
                literal = bound.get(name)
                if isinstance(literal, str) and literal.strip() and not parse_json_object(literal)[1]:
                    issues.append(_issue("shuffle_arguments_not_json", node_id=node.id, input=name))
            if getattr(node, "foreach", None) is not None:
                # SB-7: a read runs once per item over a bounded list; a write or change never runs in a for-each.
                if node.type not in _shuffle.SHUFFLE_FOREACH_TYPES:
                    issues.append(_issue(_shuffle.FOREACH_ISSUE_NOT_READ, node_id=node.id))
                else:
                    length = static_foreach_length(by_id, node.foreach)
                    if length is None:
                        issues.append(_issue(_shuffle.FOREACH_ISSUE_CAPPED, node_id=node.id, severity="warning"))
                    elif length > _shuffle.MAX_SHUFFLE_FOREACH_ITEMS:
                        issues.append(_issue(_shuffle.FOREACH_ISSUE_TOO_MANY, node_id=node.id))
            # SH3: a named runner is a typed name (checked against the org's runners at launch); empty = automatic.
            env = bound.get("environment")
            if node.type in SHUFFLE_ACTION_TYPES and env is not None and not isinstance(env, (NodeRef, ItemRef)):
                if not isinstance(env, str) or (env.strip() and not SHUFFLE_ENVIRONMENT_NAME.fullmatch(env.strip())):
                    issues.append(_issue("shuffle_environment_invalid", node_id=node.id, input="environment"))

        if is_shuffle and is_change and node.type in SHUFFLE_ACTION_TYPES and shuffle_change_sets_nothing(bound):
            issues.append(_issue("shuffle_change_value_needed", node_id=node.id, input=_SHUFFLE_VALUE_INPUT))
        params_code = PARAMETERS_OBJECT_CODES.get(node.type)
        if params_code and parameters_not_object(bound.get("parameters")):
            issues.append(_issue(params_code, node_id=node.id, input="parameters"))
        if node.type in SHUFFLE_DATASTORE_TYPES:
            issues.extend(_datastore_issues(node))
            issues.extend(_datastore_foreach_issues(node, by_id))
        if node.type in SHUFFLE_RUNS_TYPES:
            issues.extend(_runs_issues(node))
        if node.type in SHUFFLE_FILE_TYPES:
            issues.extend(_file_issues(node))

        for input_def in node_type.inputs:
            if input_def.required and input_def.name not in bound:
                issues.append(_issue("missing_required_input", node_id=node.id, input=input_def.name))

        for name, binding in bound.items():
            input_def = defs_by_name.get(name)
            if input_def is None and is_shuffle and isinstance(name, str) and SHUFFLE_ARG_INPUT.fullmatch(name):
                input_def = NodeInput(name, name, "literal", required=False)
            if input_def is None:
                issues.append(_issue("unknown_input", node_id=node.id, input=name))
                continue
            # A choice input (which action/shell/status runs) must be a fixed value or an entity, never a
            # NodeRef/ItemRef; a typed value must be one of the offered options (empty options = free id list).
            if input_def.kind == "select":
                if isinstance(binding, (NodeRef, ItemRef)):
                    issues.append(_issue("select_must_be_literal", node_id=node.id, input=name))
                elif isinstance(binding, str) and input_def.options and binding not in input_def.options:
                    # SB-6: a cleared limit (blank) is unset, 5, as the block reads it (``domain.shuffle.runs_limit``).
                    if not (node.type in SHUFFLE_RUNS_TYPES and name == "limit" and not binding.strip()):
                        issues.append(_issue("select_value_not_allowed", node_id=node.id, input=name))
                continue
            # R17: an event search's literal query over the server-side bound would only fail mid-run, after earlier
            # waves (write-backs included) ran; a bound value is still checked at run time.
            if (node.type, name) in QUERY_LENGTH_INPUTS and isinstance(binding, str):
                if len(binding.strip()) > EVENT_SEARCH_MAX_QUERY_CHARS:
                    issues.append(_issue("query_too_long", node_id=node.id, input=name))
            if (node.type, name) == ("velociraptor_quarantine", "reason") and isinstance(binding, str):
                try:
                    clean_decision_reason(binding)
                except ValueError:
                    issues.append(_issue("quarantine_reason_not_allowed", node_id=node.id, input=name))
            if (node.type, name) in LITERAL_OR_ENTITY_INPUTS and isinstance(binding, (NodeRef, ItemRef)):
                issues.append(_issue("literal_or_entity_only", node_id=node.id, input=name))
            if is_change and name in CHANGE_TARGET_INPUTS and isinstance(binding, (NodeRef, ItemRef)):
                issues.append(_issue("change_target_binding", node_id=node.id, input=name))
            if isinstance(binding, NodeRef):
                if binding.node not in by_id or binding.node == node.id:
                    issues.append(_issue("noderef_unknown_target", node_id=node.id, input=name))
                if binding.path and not _NODEREF_PATH.fullmatch(binding.path):
                    issues.append(_issue("invalid_noderef_path", node_id=node.id, input=name))
                if _deep_meta_path(binding.path):
                    issues.append(_issue("invalid_block_meta_path", node_id=node.id, input=name))
                elif binding.path in BLOCK_META_PATHS and getattr(by_id.get(binding.node), "type", None) == "subplaybook":
                    issues.append(_issue("block_meta_of_subplaybook", node_id=node.id, input=name))
                issues.extend(_optional_issues(binding, node.id, name, is_change))
            elif isinstance(binding, ItemRef) and getattr(node, "foreach", None) is None:
                issues.append(_issue("itemref_without_foreach", node_id=node.id, input=name))

        foreach = getattr(node, "foreach", None)
        if foreach is not None:
            if foreach.node not in by_id or foreach.node == node.id:
                issues.append(_issue("foreach_source_missing", node_id=node.id))
            if foreach.path in BLOCK_META_PATHS or _deep_meta_path(foreach.path):
                issues.append(_issue("invalid_block_meta_path", node_id=node.id))
            if foreach.optional is not False or foreach.default is not None:
                issues.append(_issue("optional_foreach_list", node_id=node.id))
            if node.type in LOGIC_FOREACH_TYPES:
                issues.append(_issue("logic_in_foreach", node_id=node.id))
            if is_change:
                issues.append(_issue("change_in_foreach", node_id=node.id))
            elif node_type.risk == "write":
                issues.append(_issue("write_in_foreach", node_id=node.id, severity="warning"))

    issues.extend(_optional_reach_issues(graph, by_id, registry))
    issues.extend(_data_cycles(graph))
    return issues


#: SB-7: the list blocks whose ``items`` a launch can count when every input is typed (``static_foreach_length``).
_COUNTABLE_LISTS = {"merge": merge_items, "filter": filter_items}


def static_foreach_length(by_id: Dict[str, object], ref: object) -> Optional[int]:
    """SB-7: how many items a for-each over ``ref`` will run over, when a launch can know it: ``ref`` reads ``items`` of
    a Merge or Filter block (not itself in a for-each) whose every input is typed. Counted by the blocks' own pure rules
    (``merge_items`` / ``filter_items``, each input as text, as the engine passes a typed value) and capped as they cap
    their list. ``None`` for anything else (a list known only at run time, an input bound to a block or an entity, a
    typed input the block would refuse). Pure."""
    if not isinstance(ref, NodeRef) or (ref.path or "") != "items":
        return None
    src = by_id.get(ref.node)
    pick_items = _COUNTABLE_LISTS.get(getattr(src, "type", None))
    if pick_items is None or getattr(src, "foreach", None) is not None:
        return None
    typed: Dict[str, str] = {}
    for name, binding in (getattr(src, "inputs", None) or {}).items():
        if isinstance(binding, (NodeRef, ItemRef, EntityRef)):
            return None
        typed[name] = "" if binding is None else str(binding)
    pick = pick_items(typed)
    if pick.error is not None:
        return None
    return min(len(pick.items), LIST_CAPS[src.type][1])


def shuffle_run_weight(graph: PlaybookGraph) -> int:
    """SB-7: the most Shuffle app runs ``graph`` can make: one per Shuffle run block, and for one in a for-each its
    items (``static_foreach_length``; ``MAX_SHUFFLE_FOREACH_ITEMS`` when only the run will know), at most
    ``MAX_SHUFFLE_FOREACH_ITEMS``. Datastore blocks make no app run and never count, nor do SB-6's "Recent runs" listings
    (a GET of Shuffle's record, no execution). Pure."""
    nodes = list(getattr(graph, "nodes", None) or [])
    by_id: Dict[str, object] = {}
    for node in nodes:
        by_id.setdefault(node.id, node)
    weight = 0
    for node in nodes:
        if node.type not in SHUFFLE_TYPES:
            continue
        foreach = getattr(node, "foreach", None)
        if foreach is None:
            weight += 1
            continue
        length = static_foreach_length(by_id, foreach)
        weight += _shuffle.MAX_SHUFFLE_FOREACH_ITEMS if length is None else min(length, _shuffle.MAX_SHUFFLE_FOREACH_ITEMS)
    return weight


def _literal_text(value: object) -> Optional[str]:
    """A typed value as text (a whole number too), or ``None`` for a binding or anything else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    return value if isinstance(value, str) else None


_DATASTORE_CATEGORY_CODES: Dict[str, str] = {
    _shuffle.DATASTORE_CATEGORY_REFUSED: _shuffle.DATASTORE_ISSUE_CATEGORY_REFUSED,
    _shuffle.DATASTORE_CATEGORY_SHAPE: _shuffle.DATASTORE_ISSUE_CATEGORY_SHAPE,
    _shuffle.DATASTORE_CATEGORY_RESTRICTED: _shuffle.DATASTORE_ISSUE_CATEGORY_RESTRICTED,
    _shuffle.DATASTORE_SECRET_NAME: _shuffle.DATASTORE_ISSUE_SECRET_NAME,
}


def _datastore_issues(node: object) -> List[Issue]:
    """SB-5: what is wrong with a Shuffle datastore block's typed key, category and value (fixed texts, never the value).
    Only typed values are judged here; a bound key or value is checked when the block runs, and a key or category bound
    to fetched data is the taint gate's (``untrusted_command_input``). A read in its list mode ignores the key; in its
    key mode a typed empty key is ``shuffle_datastore_needs_key``. Pure."""
    issues: List[Issue] = []
    node_id = getattr(node, "id", None)
    node_type = getattr(node, "type", None)
    bound = getattr(node, "inputs", None) or {}
    write = node_type != _shuffle.DATASTORE_TYPE["read"]
    store = node_type == _shuffle.DATASTORE_TYPE["write"]  # SB-10: never a write under a secret-named key or category
    key_value, category_value = bound.get("key"), bound.get("category")
    category: Optional[str] = None
    category_text = _literal_text(category_value)
    if category_value is None or category_text is not None:
        category, problem = _shuffle.datastore_category(category_text, write=write, store=store)
        if problem is not None:
            code = _DATASTORE_CATEGORY_CODES.get(problem, _shuffle.DATASTORE_ISSUE_CATEGORY)
            issues.append(_issue(code, node_id=node_id, input="category"))
    if not write and _shuffle.datastore_list_mode(bound.get("mode")):
        # SB-17: a listing whose category OpenSearch's word match could widen to a restricted one reads it too.
        if category is not None and _shuffle.datastore_word_match_restricted(category):
            issues.append(_issue(_shuffle.DATASTORE_ISSUE_CATEGORY_RESTRICTED, node_id=node_id, input="category"))
        return issues
    key_text = _literal_text(key_value)
    if key_value is None and write:
        pass  # missing_required_input says so
    elif key_value is None or (key_text is not None and _shuffle.datastore_blank(key_text)):
        code = _shuffle.DATASTORE_ISSUE_KEY if write else _shuffle.DATASTORE_ISSUE_NEEDS_KEY
        issues.append(_issue(code, node_id=node_id, input="key"))
    elif key_text is not None:
        problem = _shuffle.datastore_key(key_text, category, write=write, store=store)[1]
        if problem == _shuffle.DATASTORE_SECRET_NAME:
            issues.append(_issue(_shuffle.DATASTORE_ISSUE_SECRET_NAME, node_id=node_id, input="key"))
        elif problem == _shuffle.DATASTORE_WRITE_KEY_INVALID:
            issues.append(_issue(_shuffle.DATASTORE_ISSUE_WRITE_KEY, node_id=node_id, input="key"))
        elif problem is not None:
            issues.append(_issue(_shuffle.DATASTORE_ISSUE_KEY, node_id=node_id, input="key"))
    return issues + _datastore_value_issues(node_type, bound, node_id)


def _datastore_foreach_issues(node: object, by_id: Dict[str, object]) -> List[Issue]:
    """SB-9: what is wrong with a Shuffle datastore block in a for-each beyond ``change_in_foreach`` (a delete) and
    ``write_in_foreach`` (a write's warning): a read in its typed list mode never runs once per item
    (``shuffle_datastore_list_in_foreach``, alone); otherwise one of its entry inputs must read the item
    (``shuffle_datastore_foreach_item_unused``, ``datastore_reads_item``), and its list may hold at most
    ``MAX_DATASTORE_FOREACH_ITEMS`` items (``shuffle_datastore_foreach_too_many_items`` for a longer list the launch can count, the
    ``shuffle_datastore_foreach_items_capped`` warning for one only the run will know). No message names a value or a
    count. Pure."""
    foreach = getattr(node, "foreach", None)
    node_type = getattr(node, "type", None)
    if foreach is None or node_type == _shuffle.DATASTORE_TYPE["delete"]:
        return []
    node_id = getattr(node, "id", None)
    bound = getattr(node, "inputs", None) or {}
    if node_type == _shuffle.DATASTORE_TYPE["read"] and _shuffle.datastore_list_mode(bound.get("mode")):
        return [_issue(_shuffle.DATASTORE_ISSUE_LIST_IN_FOREACH, node_id=node_id, input="mode")]
    issues: List[Issue] = []
    if not datastore_reads_item(node_type, bound):
        issues.append(_issue(_shuffle.DATASTORE_ISSUE_FOREACH_ITEM_UNUSED, node_id=node_id, input="key"))
    length = static_foreach_length(by_id, foreach)
    if length is None:
        issues.append(_issue(_shuffle.DATASTORE_ISSUE_FOREACH_CAPPED, node_id=node_id, severity="warning"))
    elif length > _shuffle.MAX_DATASTORE_FOREACH_ITEMS:
        issues.append(_issue(_shuffle.DATASTORE_ISSUE_FOREACH_TOO_MANY, node_id=node_id))
    return issues


def datastore_reads_item(node_type: Any, bound: Any) -> bool:
    """SB-9: whether a datastore read or write in a for-each binds at least one of the inputs that choose its entry
    (``_shuffle.DATASTORE_ITEM_INPUTS``: key and category, and a write's value) to the current item. A block none of
    whose such inputs reads the item would make the same call for every item. ``True`` for any other type. Pure."""
    names = _shuffle.DATASTORE_ITEM_INPUTS.get(node_type)
    if not names:
        return True
    bindings = bound if isinstance(bound, dict) else {}
    return any(isinstance(bindings.get(name), ItemRef) for name in names)


def _runs_issues(node: object) -> List[Issue]:
    """SB-6: what is wrong with a "Recent runs of a Shuffle workflow" block beyond its inputs' shapes: it never runs in a
    for-each (both its inputs are choices, so an item could never change what it reads: ``shuffle_runs_in_foreach``), and
    a typed limit that isn't text (a number the select's options never check) must still be 1..10
    (``shuffle_runs_limit_invalid``). A missing workflow is ``missing_required_input``, a bound one
    ``select_must_be_literal``, a text limit outside the options ``select_value_not_allowed`` (a blank one is unset: 5,
    as the block reads it). Pure."""
    issues: List[Issue] = []
    node_id = getattr(node, "id", None)
    if getattr(node, "foreach", None) is not None:
        issues.append(_issue(_shuffle.RUNS_ISSUE_FOREACH, node_id=node_id))
    limit = (getattr(node, "inputs", None) or {}).get("limit")
    if limit is not None and not isinstance(limit, (str, NodeRef, ItemRef, EntityRef)) and _shuffle.runs_limit(limit)[1] is not None:
        issues.append(_issue(_shuffle.RUNS_ISSUE_LIMIT, node_id=node_id, input="limit"))
    return issues


def _file_issues(node: object) -> List[Issue]:
    """SB-26: what is wrong with a "Read a Shuffle file" block beyond its input's shape: it never runs in a for-each (its
    file id is never fetched data, so an item could never choose it: ``shuffle_file_read_in_foreach``), and a typed file
    id must be one (``shuffle_file_id_invalid``; a bound one is judged where it runs, and an untrusted one is
    ``untrusted_command_input``). A missing id is ``missing_required_input``. Pure."""
    issues: List[Issue] = []
    node_id = getattr(node, "id", None)
    if getattr(node, "foreach", None) is not None:
        issues.append(_issue(_shuffle.FILE_ISSUE_FOREACH, node_id=node_id))
    binding = (getattr(node, "inputs", None) or {}).get("file_id")
    if isinstance(binding, str) and binding.strip() and _shuffle.file_id(binding)[1] is not None:
        issues.append(_issue(_shuffle.FILE_ISSUE_ID, node_id=node_id, input="file_id"))
    return issues


def _datastore_value_issues(node_type: object, bound: Dict[str, object], node_id: object) -> List[Issue]:
    if node_type != _shuffle.DATASTORE_TYPE["write"]:
        return []
    value = bound.get("value")
    if isinstance(value, (str, int, float)) and not isinstance(value, bool) and _shuffle.datastore_value(value)[1] is not None:
        return [_issue(_shuffle.DATASTORE_ISSUE_VALUE, node_id=node_id, input="value")]
    return []


def _optional_reach_issues(graph: PlaybookGraph, by_id: Dict[str, object], registry=REGISTRY) -> List[Issue]:
    """CF-8: one ``optional_reaches_change`` per optional binding (not on ``block_status`` / ``block_error``, where it is a
    no-op) of a block that a change block depends on, directly or further down (``executor.change_ancestors``: NodeRefs,
    for-each lists and edges of any branch). A default must never write a change action's command (a Format between
    them) nor decide whether one is queued (a Decision gating it). A change block's own optional input is
    ``optional_not_allowed_on_change`` instead. Only the blocks drawn here are seen: a change inside a sub-playbook is
    caught when the expanded graph is validated at launch, and at run time (``executor._uses_default``)."""
    # Function-local, as in ``_data_cycles``: the dependency map lives in the engine.
    from app.playbooks.services.executor import _dependency_map
    from app.playbooks.services.executor import change_ancestors

    candidates = [
        node
        for node in graph.nodes
        if any(isinstance(b, NodeRef) and b.optional is True and b.path not in BLOCK_META_PATHS for b in (node.inputs or {}).values())
        and getattr(registry.get(node.type), "risk", None) != "change"
    ]
    if not candidates:
        return []
    feeding = change_ancestors(graph, _dependency_map(graph))
    issues: List[Issue] = []
    for node in candidates:
        if node.id not in feeding:
            continue
        for name, binding in (node.inputs or {}).items():
            if isinstance(binding, NodeRef) and binding.optional is True and binding.path not in BLOCK_META_PATHS:
                issues.append(_issue("optional_reaches_change", node_id=node.id, input=name))
    return issues


def _deep_meta_path(path: Optional[str]) -> bool:
    """CF-7: a NodeRef path that walks into ``block_status`` / ``block_error`` (``block_status.x``): they are text."""
    return isinstance(path, str) and any(path.startswith(meta + ".") for meta in BLOCK_META_PATHS)


def _failure_conflicts(graph: PlaybookGraph, by_id: Dict[str, object]) -> List[Issue]:
    """CF-7: one ``failure_branch_conflict`` per source whose failure path and normal path (any other edge of it: plain,
    true or false) meet at a block other than a Join, directly (both edges into one block) or further on (``A -> B``,
    ``A -failure-> C -> B``). The two paths are never both taken, and a block needs every incoming edge taken, so the
    meeting block (and all after it) could never run. Each side is walked forward over every edge (a failure edge of a
    block on it included) and stops at a Join, which merges (OR) and runs either way: that is the point of one. A path
    caught in a loop is walked once (a loop is a ``data_cycle`` of its own). Located on the source.

    RB-27: each source's ``(target, branch)`` pairs are kept once (in first-seen order), so duplicate links never make a
    walk revisit an out-list: the pass is O(sources x distinct links), and its issues are those of the deduplicated
    graph."""
    succ: Dict[str, List[Tuple[str, Optional[str]]]] = {}
    seen_pairs: Set[Tuple[str, str, Optional[str]]] = set()
    for edge in graph.edges:
        if edge.source not in by_id or edge.target not in by_id or edge.source == edge.target:
            continue
        if edge.branch is not None and edge.branch not in BRANCH_LABELS:
            continue
        key = (edge.source, edge.target, edge.branch)
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        succ.setdefault(edge.source, []).append((edge.target, edge.branch))

    def is_join(nid: str) -> bool:
        return getattr(by_id.get(nid), "type", None) == "join"

    def reach(starts: Set[str]) -> Set[str]:
        """Every non-Join block reachable from ``starts`` (themselves included) without passing through a Join."""
        seen: Set[str] = set()
        stack = [t for t in starts if not is_join(t)]
        while stack:
            nid = stack.pop()
            if nid in seen:
                continue
            seen.add(nid)
            stack.extend(t for t, _branch in succ.get(nid, ()) if t not in seen and not is_join(t))
        return seen

    issues: List[Issue] = []
    for source in sorted(succ):
        out = succ[source]
        failure_side = {t for t, branch in out if branch == FAILURE_BRANCH}
        normal_side = {t for t, branch in out if branch != FAILURE_BRANCH}
        if not failure_side or not normal_side:
            continue
        if reach(failure_side) & reach(normal_side):
            issues.append(_issue("failure_branch_conflict", node_id=source))
    return issues


def _data_cycles(graph: PlaybookGraph) -> List[Issue]:
    """Every block caught in a circular dependency (NodeRef, for-each or edge), by Kahn's algorithm over
    ``executor._dependency_map`` — the exact dependency set the engine settles as a runtime cycle."""
    # Function-local: the dependency map lives in the engine, and this keeps ``validate`` free of a
    # module-level services import (executor never imports validate, so there is no module-load cycle).
    from app.playbooks.services.executor import _dependency_map

    remaining: Dict[str, Set[str]] = {nid: set(preds) for nid, preds in _dependency_map(graph).items()}
    changed = True
    while changed:
        changed = False
        for nid in list(remaining):
            if not remaining[nid]:
                del remaining[nid]
                for preds in remaining.values():
                    preds.discard(nid)
                changed = True
    return [_issue("data_cycle", node_id=nid) for nid in sorted(remaining)]


def format_fill_issues(graph: PlaybookGraph) -> List[Issue]:
    """SH5: a JSON-mode Format block whose template uses ``{{N}}`` with nothing in value N (unbound, or typed empty):
    a template's field left for the analyst to fill (a mail's recipient, an IRIS customer). Checked at launch, dry run
    and ``/validate``, never at save (a half-filled copy still saves). Pure."""
    issues: List[Issue] = []
    for node in graph.nodes:
        if node.type != "format":
            continue
        inputs = node.inputs or {}
        mode = inputs.get("mode")
        if not (isinstance(mode, str) and mode.strip() == "json"):
            continue
        for slot in format_placeholders(inputs.get("template")):
            binding = inputs.get(f"value{slot}")
            if binding is None or (isinstance(binding, str) and not binding.strip()):
                issues.append(_issue("format_value_needed", node_id=node.id, input=f"value{slot}"))
    return issues


def _source_label(origin: object, names: Dict[str, str]) -> str:
    """CF-B2: how an ``untrusted_command_input`` issue names the block the untrusted data came from: its block name
    (``[A-Za-z0-9_]{1,50}``), else its id when it is a well-formed (possibly expanded) block id of at most 128
    characters, else a fixed phrase. Never a bound value: ``origin`` is a graph node id from the taint pass."""
    if isinstance(origin, str):
        name = names.get(origin)
        if name:
            return name
        if len(origin) <= 128 and _EXPANDED_ID.fullmatch(origin) and not _dot_only_segment(origin):
            return origin
    return UNTRUSTED_COMMAND_SOURCE_FALLBACK


#: RB-12: a ``block_unavailable`` warning's text: the block type's registry label and the fixed reason /node-types sends
#: as its ``unavailable_reason`` (``services.apps``: never upstream text).
BLOCK_UNAVAILABLE_TEXT = "{label} may not run on this deployment: {reason}."


def unavailable_block_issues(
    graph: PlaybookGraph,
    unavailable: Mapping[str, str],
    registry: Optional[Mapping[str, Any]] = None,
    skip_types: Iterable[str] = (),
) -> List[Issue]:
    """RB-12: one ``block_unavailable`` **warning** per block whose type isn't available on this deployment
    (``unavailable``: ``{type: fixed reason}``, from ``services.apps.AppStatusReport.unavailable``, the source /node-types
    uses). A warning that the block may not run: the check is configuration and, for some blocks (OpenCTI, the Wazuh
    ones, Shuffle), stricter than the runner, so the run still decides as it always did. ``skip_types`` leaves out types already
    reported another way (the Shuffle blocks when ``shuffle_unavailable`` is). An expanded ``sp/inner`` id is kept (the
    builder maps it to its sub-playbook block). Pure: no I/O."""
    registry = REGISTRY if registry is None else registry
    nodes = list(graph.nodes)
    if not unavailable or len(nodes) > MAX_NODES:
        return []
    skip = set(skip_types or ())
    issues: List[Issue] = []
    for node in nodes:
        type_name = node.type
        if not isinstance(type_name, str) or type_name in skip or type_name not in unavailable:
            continue
        node_type = registry.get(type_name)
        if node_type is None:
            continue
        reason = str(unavailable[type_name]).rstrip(".")
        base = _issue("block_unavailable", node_id=node.id, severity="warning")
        issues.append(replace(base, message=BLOCK_UNAVAILABLE_TEXT.format(label=node_type.label, reason=reason)))
    return issues


def untrusted_command_issues(graph: PlaybookGraph) -> List[Issue]:
    """CF-B2: one ``untrusted_command_input`` error per free-text command input the run would refuse because fetched
    (untrusted) data reaches it. This is the exact check ``executor.execute_run`` refuses with
    (``compute_output_taint`` once, then ``unsafe_command_inputs`` per block), so ``/validate`` and the run can never
    disagree when given the same (expanded) graph. Needs no customer. Pure: no I/O."""
    nodes = list(graph.nodes)
    # Same short-circuit as ``validate_graph``: an oversized body never reaches the recursive taint pass.
    if len(nodes) > MAX_NODES or len(graph.edges) > MAX_EDGES:
        return []
    taint = compute_output_taint(graph)
    names = names_by_id(nodes)
    by_id = {n.id: n for n in nodes}
    cyclic: Optional[Set[str]] = None
    issues: List[Issue] = []
    for node in nodes:
        unsafe = unsafe_command_inputs(graph, node.id, taint)
        for input_name in sorted(unsafe):
            origin = unsafe[input_name]
            source = by_id.get(origin)
            if source is not None and _taint_class(source.type) != "untrusted":
                # The origin walk ends on a non-fetching block only in a data cycle, which the taint pass resolves to
                # untrusted (fail safe): nothing was fetched, so this text would send the analyst looking for a fetch
                # block that isn't there. The cycle is the error (``data_cycle``, which the launch refuses too).
                if cyclic is None:
                    cyclic = {i.node_id for i in _data_cycles(graph)}
                if origin in cyclic:
                    continue
            base = _issue("untrusted_command_input", node_id=node.id, input=input_name)
            label = _source_label(origin, names)
            if input_name in (DATASTORE_ID_INPUTS.get(node.type) or ()):
                text = UNTRUSTED_DATASTORE_INPUT_TEXT
            elif input_name in (FILE_ID_INPUTS.get(node.type) or ()):
                text = UNTRUSTED_FILE_INPUT_TEXT
                # SB-26B: bound straight to a Shuffle block that still can't give the id: say why, naming both blocks.
                why = file_id_shuffle_refusal(graph, node, input_name, taint)
                if why is not None:
                    kind, shuffle_id, fed_from = why
                    shuffle = _source_label(shuffle_id, names)
                    if kind == "fed":
                        message = UNTRUSTED_FILE_SHUFFLE_FED_TEXT.format(shuffle=shuffle, source=_source_label(fed_from, names))
                    else:
                        message = UNTRUSTED_FILE_SHUFFLE_LOOPED_TEXT.format(shuffle=shuffle)
                    issues.append(replace(base, message=message))
                    continue
            else:
                text = UNTRUSTED_COMMAND_INPUT_TEXT
            issues.append(replace(base, message=text.format(source=label)))
    return issues
