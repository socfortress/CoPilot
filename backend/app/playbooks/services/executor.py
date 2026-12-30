"""Run a response-playbook graph — as the signed-in analyst, re-applying the permission checks.

Two entry points:

* ``run_playbook`` — the simple synchronous fan-out: every node runs from the shared entities, each in
  its own session, at most ``max_parallel_blocks()`` at a time (RB-8), results returned inline. Kept for the unit
  tests and any inline use.
* ``launch_run`` / ``execute_run`` — the async engine. ``launch_run`` persists a run and schedules it in
  the background (the route returns a run id at once); ``execute_run`` runs the nodes in **topological
  waves** so a node bound to an upstream node's output waits for it, independent nodes run in parallel (at most
  ``max_parallel_blocks()`` of a run, ``_user_cap()``'s of one launcher's runs and ``_block_cap()``'s across every run
  of the process, at once: RB-8),
  and each node's status/result is persisted as it goes for the builder to poll. A dry run resolves and
  records what *would* run without calling any service.

Guards (both paths): the module route already limited the caller to admin/analyst; a per-node scope
check is applied here, and each node re-applies its own customer/tenant check inside ``run``. One bad
node never sinks the run — its failure becomes an ``error`` result beside the others.

Single-flight (R02): a run has at most one active ``execute_run`` at a time. ``_ACTIVE`` /
``_RESUME_REQUESTED`` are module-level and per-process (the same single-uvicorn-process assumption as
``_RUNNING_TASKS``): a resume of an already-active run only sets the resume flag, and the active executor
re-sweeps the persisted rows instead of a second executor starting. The DB-level claims
(``claim_node_for_execution`` and the approver/prompter claims) keep every node's side effect single even
across workers; only the finalize coordination is per-process. The run's ``_flight_lock`` (RB-36: one per run)
serializes every read and write of the run's entries in those two sets *and* its finalize, so an answered prompt's resume and the executor's
finalize never interleave: the executor commits the answer and drops (or keeps) the active mark under the
same lock as its terminal write, so a resume either folds into the running executor or starts its own — it
is never folded into an executor that has already left, and no terminal status is ever written from a
snapshot that a pending resume is about to change. Every finalize and run-status is computed from the
persisted node rows (``compute_run_status``), never from in-memory results, so a concurrent decision can
neither regress a decided node nor finalize a run while a node is still pending or running. RB-26: every decision
(a prompt answer, an approved change's result, a deny, a withdraw, an expiry) commits its row and folds into an active
executor in one critical section of the run's flight lock (``_commit_and_fold``), and a folded decision starts no resume of its
own; the executor's own finalize never freezes a run that a re-sweep over the rows would still change
(``resweep_would_run``).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import weakref
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import FrozenSet
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Set
from typing import Tuple

from fastapi import HTTPException
from loguru import logger

from app.audit.models.audit import AuditResult
from app.audit.services.audit import record_audit_event
from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.auth.utils import role_scopes
from app.db.db_session import DB_MAX_OVERFLOW
from app.db.db_session import DB_POOL_SIZE
from app.db.db_session import AsyncSessionLocal
from app.middleware.customer_access import customer_access_handler
from app.middleware.customer_access import scoped_customer_codes
from app.playbooks.domain import node_io
from app.playbooks.domain import shuffle as shuffle_rules
from app.playbooks.domain.block_names import names_by_id
from app.playbooks.domain.block_names import untrusted_sources
from app.playbooks.domain.budgets import is_indicator_lookup
from app.playbooks.domain.budgets import is_lookup_cap_text
from app.playbooks.domain.budgets import lookup_blocks_by_type
from app.playbooks.domain.budgets import lookup_cap_text
from app.playbooks.domain.budgets import max_indicator_lookups
from app.playbooks.domain.budgets import max_parallel_blocks
from app.playbooks.domain.budgets import process_parallel_limit
from app.playbooks.domain.budgets import user_parallel_limit
from app.playbooks.domain.decision_reason import clean_decision_reason
from app.playbooks.domain.errors import INTERNAL_FAILURE
from app.playbooks.domain.errors import exception_chain_names
from app.playbooks.domain.errors import failure_for
from app.playbooks.domain.errors import failure_for_text_kind
from app.playbooks.domain.errors import failure_location
from app.playbooks.domain.errors import has_leak_marker
from app.playbooks.domain.errors import is_safe_text
from app.playbooks.domain.errors import loop_stop_kind
from app.playbooks.domain.nodes import CASE_CREATING_TYPES
from app.playbooks.domain.nodes import LIST_CAPS
from app.playbooks.domain.nodes import LOOKUP_PRE_EGRESS_ERRORS
from app.playbooks.domain.nodes import REGISTRY
from app.playbooks.domain.nodes import NodeContext
from app.playbooks.domain.nodes import NodeResult
from app.playbooks.domain.nodes import comment_target_customer
from app.playbooks.domain.nodes import flow_bound_timeout_seconds
from app.playbooks.domain.nodes import is_collector_agent
from app.playbooks.domain.nodes import loop_stop_text_kind
from app.playbooks.domain.nodes import node_timeout_seconds
from app.playbooks.domain.nodes import prompt_options
from app.playbooks.domain.nodes import require_host
from app.playbooks.domain.nodes import simulate_endpoints
from app.playbooks.domain.nodes import upstream_label
from app.playbooks.domain.outputs import BLOCK_ERROR_PATH
from app.playbooks.domain.outputs import BLOCK_META_PATHS
from app.playbooks.domain.outputs import BLOCK_STATUS_PATH
from app.playbooks.domain.outputs import block_status_of
from app.playbooks.domain.outputs import result_may_have_run
from app.playbooks.domain.outputs import truncation
from app.playbooks.domain.prompt_expiry import PROMPT_EXPIRED_CODE
from app.playbooks.domain.prompt_expiry import PROMPT_EXPIRED_REFUSAL
from app.playbooks.domain.prompt_expiry import PROMPT_EXPIRED_SKIP
from app.playbooks.domain.prompt_expiry import is_prompt_type
from app.playbooks.domain.prompt_expiry import prompt_deadline
from app.playbooks.domain.prompt_expiry import prompt_row_is_stale
from app.playbooks.domain.prompt_expiry import prompt_ttl_hours
from app.playbooks.domain.prompt_expiry import stale_prompt_ids
from app.playbooks.domain.result_bounds import RESULT_BLOCK_BYTES
from app.playbooks.domain.result_bounds import RESULT_CUT_NOTE
from app.playbooks.domain.result_bounds import RESULT_ITEM_BYTES
from app.playbooks.domain.result_bounds import RESULT_QUICK_BYTES
from app.playbooks.domain.result_bounds import RUN_RESULT_CUT_NOTE
from app.playbooks.domain.result_bounds import RunResultBudget
from app.playbooks.domain.result_bounds import bound_data
from app.playbooks.domain.result_bounds import bound_text
from app.playbooks.domain.result_bounds import stored_size
from app.playbooks.domain.result_bounds import unstorable
from app.playbooks.domain.run_cursor import run_cursor_key
from app.playbooks.domain.sanitize import redact_secrets
from app.playbooks.domain.sanitize import render_untrusted
from app.playbooks.domain.taint import DATASTORE_ID_INPUTS
from app.playbooks.domain.taint import FILE_ID_INPUTS
from app.playbooks.domain.taint import compute_output_taint
from app.playbooks.domain.taint import file_id_shuffle_refusal
from app.playbooks.domain.taint import file_id_source
from app.playbooks.domain.taint import unsafe_command_inputs
from app.playbooks.domain.taint import untrusted_input_sources
from app.playbooks.domain.validate import datastore_reads_item
from app.playbooks.domain.validate import foreach_logic_refusal
from app.playbooks.domain.validate import static_foreach_length
from app.playbooks.schema.playbooks import FAILURE_BRANCH
from app.playbooks.schema.playbooks import EntityRef
from app.playbooks.schema.playbooks import ItemRef
from app.playbooks.schema.playbooks import NodeRef
from app.playbooks.schema.playbooks import PlaybookGraph
from app.playbooks.services import run_access
from app.playbooks.services.block_slots import CURRENT_LEASE
from app.playbooks.services.block_slots import BlockLease
from app.playbooks.services.block_slots import SlotCap
from app.playbooks.services.run_access import can_answer_prompt
from app.playbooks.services.run_access import can_decide_node
from app.playbooks.services.run_access import can_view_run
from app.playbooks.services.run_access import cancel_basis
from app.playbooks.services.run_access import launcher_matches
from app.playbooks.services.run_access import recovery_basis
from app.playbooks.services.runs import ENGINE_FAILED_SUMMARY
from app.playbooks.services.runs import FROZEN_RUN_STATUSES
from app.playbooks.services.runs import GENERIC_SKIP_SUMMARY
from app.playbooks.services.runs import LOST_RESUME_SKIP_SUMMARY
from app.playbooks.services.runs import TERMINAL_RUN_STATUSES
from app.playbooks.services.runs import acquire_host_lock
from app.playbooks.services.runs import approval_rank
from app.playbooks.services.runs import awaiting_approval_nodes
from app.playbooks.services.runs import awaiting_prompt_nodes
from app.playbooks.services.runs import block_may_have_run
from app.playbooks.services.runs import cancel_run_rows
from app.playbooks.services.runs import cancelled_read_orphans
from app.playbooks.services.runs import claim_node_for_approval
from app.playbooks.services.runs import claim_node_for_execution
from app.playbooks.services.runs import claim_node_for_prompt
from app.playbooks.services.runs import claim_summary_post
from app.playbooks.services.runs import compute_run_status
from app.playbooks.services.runs import count_recent_approvals
from app.playbooks.services.runs import create_run
from app.playbooks.services.runs import deferred_skipped_ids
from app.playbooks.services.runs import deny_node
from app.playbooks.services.runs import expire_node
from app.playbooks.services.runs import expire_prompt_node
from app.playbooks.services.runs import fail_run_rows
from app.playbooks.services.runs import failed_read_settle_work
from app.playbooks.services.runs import finalize_run
from app.playbooks.services.runs import host_lock_key
from app.playbooks.services.runs import interrupt_run
from app.playbooks.services.runs import last_activity
from app.playbooks.services.runs import list_runs
from app.playbooks.services.runs import load_node_run
from app.playbooks.services.runs import load_run
from app.playbooks.services.runs import load_run_light
from app.playbooks.services.runs import load_run_status
from app.playbooks.services.runs import load_summary_posted
from app.playbooks.services.runs import mark_node_awaiting
from app.playbooks.services.runs import mark_node_prompting
from app.playbooks.services.runs import mark_run_running
from app.playbooks.services.runs import new_run_uuid
from app.playbooks.services.runs import own_lock_until
from app.playbooks.services.runs import read_would_settle
from app.playbooks.services.runs import reap_budget
from app.playbooks.services.runs import reap_loaded
from app.playbooks.services.runs import recovery_kind
from app.playbooks.services.runs import refresh_cancelled_ok_count
from app.playbooks.services.runs import relabel_skipped_nodes
from app.playbooks.services.runs import release_approval_claim
from app.playbooks.services.runs import release_host_lock
from app.playbooks.services.runs import release_prompt_claim
from app.playbooks.services.runs import release_summary_post
from app.playbooks.services.runs import resume_run_rows
from app.playbooks.services.runs import run_stored_bytes
from app.playbooks.services.runs import save_approved_node_result
from app.playbooks.services.runs import save_node_result
from app.playbooks.services.runs import set_activity_probe
from app.playbooks.services.runs import settle_failed_run_rows
from app.playbooks.services.runs import settle_node_row
from app.playbooks.services.runs import settle_orphaned_running
from app.playbooks.services.runs import settle_outcomes
from app.playbooks.services.runs import settle_stuck_node
from app.playbooks.services.runs import skip_pending_nodes
from app.playbooks.services.runs import skip_queued_node
from app.playbooks.services.runs import snapshot_block_names
from app.playbooks.services.runs import snapshot_graph
from app.playbooks.services.runs import snapshot_launcher_id
from app.playbooks.services.runs import snapshot_lookup_limit
from app.playbooks.services.runs import snapshot_summary_posted
from app.playbooks.services.runs import stale_run_minutes
from app.playbooks.services.runs import stamp_heartbeat
from app.playbooks.services.runs import withdraw_node
from app.time_utils import now_utc

#: A change action awaiting approval longer than this is settled as expired and can't run — the host
#: state may have drifted since launch (§1.2). Measured from when the node began awaiting (awaiting_since),
#: falling back to the run's launch time for a pre-R11 row.
APPROVAL_TTL_MINUTES = 60

#: R15 approver cap: the most change actions one approver may approve in an hour (env
#: ``PLAYBOOKS_MAX_APPROVALS_PER_HOUR``, read on each approval). Counted from the node rows, never the audit log.
DEFAULT_MAX_APPROVALS_PER_HOUR = 20
MAX_APPROVALS_ENV = "PLAYBOOKS_MAX_APPROVALS_PER_HOUR"
#: R15 per-host lock lifetime beyond the Velociraptor flow timeout: a crashed holder frees the host after this.
HOST_LOCK_MARGIN_SECONDS = 120
#: R15: what a change action's target host looked like when it was queued (read from the agents table only).
TARGET_SNAPSHOT_FIELDS = ("customer_code", "agent_id", "velociraptor_id", "os", "quarantined", "critical_asset")
#: A difference in one of these means the host may be a different machine now: refused, never acknowledged.
TARGET_IDENTITY_FIELDS = ("customer_code", "agent_id", "velociraptor_id")
_BOOL_FIELDS = ("quarantined", "critical_asset")
#: R15: stored as the target snapshot when the host couldn't be read as the action was queued (the lookup failed,
#: or the name didn't resolve to one host). Approval then has no baseline and asks the approver to acknowledge
#: that; a NULL snapshot is a row queued before R15.
UNAVAILABLE_SNAPSHOT: Dict[str, Any] = {"unavailable": True}
#: PB-4: a change action whose host resolves to the Wazuh manager (agent 000, the collector of Office 365 and syslog
#: events) is refused when it would be queued and when it would be approved.
WAZUH_MANAGER_REFUSAL = "'{host}' is the Wazuh manager (agent 000); a playbook never runs a change action on it"
#: The drift diff's key for a missing queue-time baseline.
BASELINE_FIELD = "baseline"
#: How a refusal names a changed field to the analyst (``diff`` keeps the raw keys for the approval card).
FIELD_LABELS = {
    "customer_code": "customer",
    "agent_id": "Wazuh agent ID",
    "velociraptor_id": "Velociraptor client ID",
    "os": "OS",
    "quarantined": "quarantine state",
    "critical_asset": "critical-asset flag",
    BASELINE_FIELD: "no record of the host from when it was queued",
}
#: SH3: a Shuffle change block's snapshot fields (its drift diff's keys) are named here too.
FIELD_LABELS = {**FIELD_LABELS, **shuffle_rules.SNAPSHOT_FIELD_LABELS}
#: What every refusal that can never succeed tells the approver to do with the card.
CLOSE_HINT = "Deny it to close this action (the launcher can withdraw it)."
#: R17: what a decision on a cancelled run is told (409).
_CANCELLED_APPROVAL = "This run was cancelled, so its actions can't be approved"
_CANCELLED_PROMPT = "This run was cancelled, so its prompts can't be answered"
#: R18: what a decision on an interrupted run is told (409): a person resumes it first. Neutral: R17's timeouts freeze a run
#: 'interrupted' too.
#: SH3: an approver of a Shuffle change block without access to the run's customer (a 403, before Shuffle is asked).
_NO_CUSTOMER_ACCESS = "You do not have access to this run's customer, so you can't approve its Shuffle action"
_INTERRUPTED_DECISION = "This run was interrupted (a backend restart, or a block that timed out); resume it before deciding its blocks"
#: RB-5: what a decision or a prompt answer on a run the engine crashed on ('failed') is told (409). Nothing on it runs.
_FAILED_DECISION = "This run stopped because CoPilot hit an internal error, so its blocks can't be decided. Re-launch the playbook to act"
_FAILED_PROMPT = "This run stopped because CoPilot hit an internal error, so its prompts can't be answered. Re-launch the playbook to act"
#: RB-5: what a decision on a finished ('completed') run is told (409): a row still open on it is never acted on.
_FINISHED_DECISION = "This run has finished, so its blocks can't be decided"
_FINISHED_PROMPT = "This run has finished, so its prompts can't be answered"
_FINISHED_WITHDRAW = "This run has finished, so its actions can't be withdrawn"
_FAILED_WITHDRAW = "This run stopped because CoPilot hit an internal error, so its actions can't be withdrawn. Nothing on it will run"
#: RB-5: what a resume of a run the engine crashed on is told (409).
_FAILED_RESUME = "This run stopped because CoPilot hit an internal error, so it can't be resumed. Re-launch the playbook to act"
#: RB-6: how a prompt refused for a changed endpoint mode is closed (Deny doesn't apply to a prompt).
PROMPT_CLOSE_HINT = "Cancel the run to close this prompt."
#: RB-29: the 503 of an answer CoPilot couldn't save (the claim was put back, so nothing ran and the prompt still waits).
PROMPT_NOT_SAVED = "The answer wasn't saved. The prompt is still waiting: answer it again"
#: RB-29: the 503 of an answer CoPilot couldn't save and couldn't put back either (the database failed both times, or the
#: prompt moved meanwhile): the answer was not recorded, and the prompt is settled by CoPilot's recovery.
PROMPT_MAYBE_NOT_SAVED = "The answer may not have been saved. If the prompt stays stuck, Resume the run to be asked again"
#: RB-29: the ``Counter`` key a for-each item's size cut is counted under (logged apart from the item failures).
RESULT_CUT_COUNT = "result cut"
#: RB-6: the summary of a block a resume skipped because the run's endpoint mode no longer matches the switch.
MODE_CHANGED_SKIP_SUMMARY = "Not run: endpoint actions changed mode since this run was launched"


def _finished_refusal(status: Optional[str], prompt: bool = False, withdraw: bool = False) -> Optional[str]:
    """The 409 text for deciding a block (or, ``prompt``, answering one; ``withdraw``, withdrawing one) on a run in
    ``status``, or None when the run is still open (RB-5). Cancelled and interrupted keep their R17/R18 texts; a run the
    engine crashed on ('failed') and a finished one ('completed') are refused too, so nothing on a frozen run is ever
    claimed. Pure."""
    if status == "cancelled":
        return _CANCELLED_PROMPT if prompt else _CANCELLED_APPROVAL
    if status == "interrupted":
        return _INTERRUPTED_DECISION
    if status == "failed":
        if prompt:
            return _FAILED_PROMPT
        return _FAILED_WITHDRAW if withdraw else _FAILED_DECISION
    if status == "completed":
        if prompt:
            return _FINISHED_PROMPT
        return _FINISHED_WITHDRAW if withdraw else _FINISHED_DECISION
    return None


#: R15 hourly-cap recount: concurrent claims at the cap wait this many times (this long each) for a later-ranked
#: contender to give its claim back, so the last free slot goes to the earliest claim instead of to nobody.
CAP_RECHECK_ATTEMPTS = 10
CAP_RECHECK_DELAY_SECONDS = 0.05


def field_labels(fields: Any) -> str:
    """The changed fields of a diff as the analyst reads them, in order ("OS, critical-asset flag")."""
    return ", ".join(FIELD_LABELS.get(f, str(f)) for f in fields)


def drift_labels(node_type: Any, fields: Any) -> str:
    """``field_labels`` for a change block of ``node_type``: a Shuffle block's missing baseline names the Shuffle
    action or workflow, not a host (SB-5: a datastore delete, the datastore entry)."""
    if node_type in shuffle_rules.SHUFFLE_SNAPSHOT_TYPES:
        fields = list(fields)
        if BASELINE_FIELD in fields:
            # A missing baseline lists every field as it is now: the refusal names only what is missing.
            if node_type in shuffle_rules.SHUFFLE_DATASTORE_TYPES:
                return shuffle_rules.SNAPSHOT_BASELINE_LABEL_DATASTORE
            return shuffle_rules.SNAPSHOT_BASELINE_LABEL
        return ", ".join(FIELD_LABELS.get(f, str(f)) for f in fields)
    return field_labels(fields)


async def _approver_sees_customer(approver: User, run: Any) -> bool:
    """SH3: whether the approver has access to the run's customer now (an admin always; a run with no customer: no).
    Read with its own session, like ``can_view_run``."""
    if run.customer_code is None:
        return False
    async with AsyncSessionLocal() as session:
        return bool(await customer_access_handler.check_customer_access(approver, run.customer_code, session))


def _drift_subject(node_type: Any, target_host: str) -> str:
    """What a drift refusal says changed: the quoted host, or (SH3) the Shuffle action or workflow."""
    if node_type == shuffle_rules.BLOCK_TYPE[("workflow", "change")]:
        return "the Shuffle workflow"
    if node_type in shuffle_rules.SHUFFLE_DATASTORE_TYPES:
        return "the Shuffle datastore entry"
    if node_type in shuffle_rules.SHUFFLE_CHANGE_TYPES:
        return "the Shuffle action"
    return f"'{target_host}'"


def is_unavailable_snapshot(snapshot: Any) -> bool:
    """Is this the R15 marker for a target that couldn't be read at queue time?"""
    return isinstance(snapshot, dict) and snapshot.get("unavailable") is True


def max_approvals_per_hour() -> int:
    """The approver hourly cap: ``PLAYBOOKS_MAX_APPROVALS_PER_HOUR`` when it is a positive integer, else 20."""
    raw = os.environ.get(MAX_APPROVALS_ENV)
    if raw is None or not str(raw).strip():
        return DEFAULT_MAX_APPROVALS_PER_HOUR
    try:
        value = int(str(raw).strip())
    except ValueError:
        value = 0
    if value <= 0:
        logger.warning(f"{MAX_APPROVALS_ENV} is not a positive integer; using {DEFAULT_MAX_APPROVALS_PER_HOUR}")
        return DEFAULT_MAX_APPROVALS_PER_HOUR
    return value


def change_node_types() -> Tuple[str, ...]:
    """Every registered change (endpoint-modifying) node type, read at call time."""
    return tuple(name for name, nt in REGISTRY.items() if nt.risk == "change")


def host_lock_ttl() -> timedelta:
    """How long a per-host change lock lives: the engine's limit for a flow-bound block plus a margin (420 s + 120 s by
    default), so the lock always outlives the action it guards, an action the engine stopped waiting for included."""
    return timedelta(seconds=flow_bound_timeout_seconds() + HOST_LOCK_MARGIN_SECONDS)


def _naive(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value.replace(tzinfo=None) if getattr(value, "tzinfo", None) is not None else value


def approval_deadline(awaiting_since: Optional[datetime], created_at: Optional[datetime]) -> Optional[datetime]:
    """When an approval expires (naive UTC): ``APPROVAL_TTL_MINUTES`` after the node began awaiting, falling back
    to the run's launch for a pre-R11 row. None when neither time is known."""
    reference = _naive(awaiting_since) or _naive(created_at)
    if reference is None:
        return None
    return reference + timedelta(minutes=APPROVAL_TTL_MINUTES)


def _approval_is_stale(node_run: Any, run: Any, now_naive: datetime) -> bool:
    """Has this awaiting approval outlived its TTL? The one definition approval and expiry-on-read share."""
    deadline = approval_deadline(getattr(node_run, "awaiting_since", None), getattr(run, "created_at", None))
    return deadline is not None and now_naive > deadline


def stale_awaiting_node_ids(nodes: Any, run: Any, now_naive: datetime) -> List[str]:
    """The ids of a run's nodes still awaiting approval past their TTL."""
    return [n.node_id for n in (nodes or []) if getattr(n, "status", None) == "awaiting_approval" and _approval_is_stale(n, run, now_naive)]


def _norm(field: str, value: Any) -> Any:
    if field in _BOOL_FIELDS:
        return bool(value)
    if value is None:
        return None
    return str(value).strip() or None


def target_snapshot_of(agent: Any) -> Dict[str, Any]:
    """The six snapshot fields of an agents row, normalized (text stripped, '' → None, flags as bools)."""
    return {f: _norm(f, getattr(agent, f, None)) for f in TARGET_SNAPSHOT_FIELDS}


def target_drift(
    snapshot: Optional[Dict[str, Any]],
    current: Dict[str, Any],
    node_type_name: str,
    pending_inputs: Dict[str, Any],
) -> Tuple[Optional[str], Dict[str, Dict[str, Any]]]:
    """Compare a change action's target as queued with the agents row now (R15). Pure.

    Returns ``(code, diff)``: ``diff`` is ``{field: {"queued", "now"}}`` for each snapshot field that changed (a
    field missing from the snapshot is skipped); ``code`` is ``target_changed`` when an identity field changed
    (customer, agent id or Velociraptor client: possibly another machine), else ``already_in_state`` when the
    current row makes the action a no-op (quarantining a quarantined host, releasing a free one — no snapshot
    needed), else None (any remaining diff needs the approver's acknowledgement)."""
    diff: Dict[str, Dict[str, Any]] = {}
    if isinstance(snapshot, dict):
        for f in TARGET_SNAPSHOT_FIELDS:
            if f not in snapshot:
                continue
            queued = _norm(f, snapshot.get(f))
            now = _norm(f, current.get(f))
            if queued != now:
                diff[f] = {"queued": queued, "now": now}
    if any(f in diff for f in TARGET_IDENTITY_FIELDS):
        return "target_changed", diff
    if node_type_name == "velociraptor_quarantine":
        action = str((pending_inputs or {}).get("action") or "quarantine").strip()
        quarantined = bool(current.get("quarantined"))
        if (action == "quarantine" and quarantined) or (action == "remove_quarantine" and not quarantined):
            return "already_in_state", diff
    return None, diff


def drift_fingerprint(diff: Dict[str, Any]) -> str:
    """A short, stable digest of a drift diff: an acknowledgement names the diff the approver actually saw."""
    return hashlib.sha256(json.dumps(diff, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


class ApprovalRefused(HTTPException):
    """An approval refused by an R15 approval-time guard, with a reason code (target_changed, already_in_state,
    drift, host_locked, lock_unavailable, rate_limited; R47: mode_changed, which RB-6 also raises on a prompt answer) and what
    the approval card needs to explain it. An
    ``HTTPException``, so every existing caller and handler keeps working; the approve route answers it with
    ``ApprovalRefusalOut``. Only a ``drift`` refusal carries a fingerprint: it is the only one an acknowledgement
    can get past."""

    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str,
        *,
        diff: Optional[Dict[str, Any]] = None,
        holder_run_id: Optional[str] = None,
        retry_after: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.code = code
        self.diff = dict(diff or {})
        self.fingerprint = drift_fingerprint(self.diff) if (code == "drift" and self.diff) else None
        self.holder_run_id = holder_run_id
        self.retry_after = retry_after
        self.extra = dict(extra or {})


class DecisionRefused(HTTPException):
    """RB-37: a refused approve, deny, withdraw or answer that is not an R15 guard (the role check, a critical asset
    without its re-typed hostname, a self-approval without the override, a host not of the run's customer, a node
    no longer awaiting…), with a fixed reason code for its audit row. Not an ``ApprovalRefused``: the routes answer it
    as CoPilot's plain ``{success, message}``, with the status and text it always had, never ``ApprovalRefusalOut``.
    ``_audited_decision`` records it as a failed decision (``_audit_decision_refusal``). ``extra`` holds fixed facts only
    (lengths, flags), never text the caller typed."""

    def __init__(self, status_code: int, code: str, detail: str, **extra: Any) -> None:
        super().__init__(status_code=status_code, detail=detail)
        self.code = code
        self.extra = dict(extra)


def _mark_audited(exc: HTTPException) -> HTTPException:
    """RB-37: mark a refusal its own path already audited, so ``_audit_decision_refusal`` never records it twice."""
    exc.decision_audited = True
    return exc


#: RB-37: the reason code of a refused decision that carries none of its own, by status.
_REFUSAL_FALLBACK_CODES = {400: "invalid_request", 403: "forbidden", 404: "not_found", 409: "conflict", 503: "unavailable"}

#: RB-37: the longest queued hostname a refusal's audit row records as text (``agents.hostname``'s width).
AUDIT_HOSTNAME_MAX = 256


def _audit_hostname(node_run: Any, hostname: Any) -> Dict[str, Any]:
    """RB-37: what a refused approval's audit row says of the queued target host. Its name when the analyst's graph
    chose it; never the text when it came from fetched data (the row's ``untrusted_inputs`` names ``hostname``) or is
    longer than any enrolled host's name: then ``hostname_untrusted`` / ``hostname_length`` only. Always a
    ``hostname`` key, so every failed ``playbook.approve`` row has one shape."""
    text = str(hostname or "").strip()
    if not text:
        return {"hostname": None}
    data = getattr(node_run, "data", None)
    untrusted = data.get("untrusted_inputs") if isinstance(data, dict) else None
    tainted = isinstance(untrusted, dict) and "hostname" in untrusted
    if tainted or len(text) > AUDIT_HOSTNAME_MAX:
        facts: Dict[str, Any] = {"hostname": None, "hostname_length": len(text)}
        if tainted:
            facts["hostname_untrusted"] = True
        return facts
    return {"hostname": text}


class SummaryRefused(HTTPException):
    """CF-5: a run summary refused (409) because the run isn't final (``summary_not_final``) or its summary was
    already posted (``summary_already_posted``, with ``posted`` = ``{"by", "at"}``). An ``HTTPException``, so any other
    caller gets CoPilot's ``{success, message}``; the post-summary route answers it with ``SummaryRefusalOut``."""

    def __init__(self, code: str, detail: str, posted: Optional[Dict[str, Optional[str]]] = None) -> None:
        super().__init__(status_code=409, detail=detail)
        self.code = code
        self.posted = posted


#: CF-5: the fixed texts of a refused run summary.
SUMMARY_NOT_FINAL = (
    "This run hasn't finished yet. Post its summary once it has completed, failed or been cancelled and no block is still running."
)
SUMMARY_ALREADY_POSTED = "This run's summary was already posted to its alert."


#: The most change (endpoint-modifying) actions one run may contain (§1.2 change-volume cap). A playbook
#: with more than this is refused at launch, so a single run can't fan out dozens of quarantines/commands
#: (for-each already can't contain a change node). Counted on the fully-expanded graph.
MAX_CHANGE_NODES_PER_RUN = 10


def count_change_nodes(graph: PlaybookGraph) -> int:
    """How many of a graph's nodes are change (endpoint-modifying, approval-gated) actions."""
    return sum(1 for n in graph.nodes if (REGISTRY.get(n.type) is not None and REGISTRY[n.type].risk == "change"))


#: The write-backs that post free text into a customer-visible comment.
COMMENT_NODE_TYPES = frozenset({"alert_comment", "case_comment"})
#: The most comments one run may post (for-each items included). Each comment is customer-visible and
#: fires the SLA recorder, an audit row and a portal notification, so a for-each over a fetched list must
#: not be able to post hundreds of them. Checked at launch (comment blocks) and while running (posts).
MAX_COMMENT_WRITES_PER_RUN = 10


def count_comment_nodes(graph: PlaybookGraph) -> int:
    """How many of a graph's blocks post a comment (a for-each one counts once here, per post at run time)."""
    return sum(1 for n in graph.nodes if n.type in COMMENT_NODE_TYPES)


def _settled_comment_writes(results: Dict[str, NodeResult]) -> int:
    """Comments already posted by the settled nodes of a resumed run (so a resume can't reset the cap)."""
    used = 0
    for r in results.values():
        if r.type not in COMMENT_NODE_TYPES:
            continue
        data = r.data if isinstance(r.data, dict) else {}
        if "results" in data and "count" in data:  # a for-each node: one post per ok item (or interrupted, R17)
            used += int(data.get("ok") or 0)
            rows = data.get("results")
            if isinstance(rows, list):
                used += sum(1 for row in rows if isinstance(row, dict) and row.get("status") == "interrupted")
        elif r.status in ("ok", "interrupted", "dismissed"):  # R17/R18: an interrupted comment may have been posted
            used += 1
    return used


#: The most items a for-each block runs over (R46: a longer list is cut, and the block's output says so).
MAX_FOREACH_ITEMS = 200

_COMMENT_CAP_ERROR = f"Not posted: a run may post at most {MAX_COMMENT_WRITES_PER_RUN} comments (they are customer-visible)"

#: R16: the most write-tier actions one run may make (alert/case write-backs, for-each items included). Writes run
#: inline without approval, so each attempt counts before its handler is called, across inline blocks and every
#: for-each item; a resume starts from what the settled nodes already used. The comment cap is a narrower limit
#: inside this one.
MAX_WRITE_ACTIONS_PER_RUN = 25

_WRITE_CAP_ERROR = f"Not run: a run may make at most {MAX_WRITE_ACTIONS_PER_RUN} writes (to its alert, its cases and Shuffle)"
#: SB-5: the cap's text before Shuffle datastore writes counted toward it, still recognised in rows saved with it.
_WRITE_CAP_ERROR_BEFORE_SB5 = f"Not run: a run may make at most {MAX_WRITE_ACTIONS_PER_RUN} writes to its alert and cases"
#: SB-9: a for-each datastore write's ``runs`` row the write budget left unsent (never SB-7's app-run text).
_WRITE_CAP_NOT_SENT = (
    f"{shuffle_rules.NOT_SENT_PREFIX}a run may make at most {MAX_WRITE_ACTIONS_PER_RUN} writes (to its alert, its cases and Shuffle)"
)


def _is_write(node_type: Any) -> bool:
    """Whether a registered block is write-tier (an inline alert/case write-back)."""
    return getattr(node_type, "risk", None) == "write"


def write_blocks_by_type(graph: PlaybookGraph) -> Dict[str, int]:
    """How many write-tier blocks a graph has, by type (a for-each block counts once here, per item at run time)."""
    counts: Counter = Counter(n.type for n in graph.nodes if _is_write(REGISTRY.get(n.type)))
    return dict(sorted(counts.items()))


def count_write_nodes(graph: PlaybookGraph) -> int:
    """How many of a graph's blocks are write-tier (a for-each block counts once)."""
    return sum(write_blocks_by_type(graph).values())


def _datastore_untrusted_error(type_name: str, unsafe: Any, shuffle_refusal: Optional[str] = None) -> Optional[str]:
    """SB-5: the refusal when fetched data reaches a datastore block's key or category (they choose an entry, they aren't
    a command), else ``None`` (the generic text). SB-26B: ``shuffle_refusal`` is ``taint.file_id_shuffle_refusal``'s kind
    when a file id is bound straight to a Shuffle block that still can't give it, so the refusal says why."""
    names = DATASTORE_ID_INPUTS.get(type_name) or []
    if unsafe and names and all(name in names for name in unsafe):
        return shuffle_rules.DATASTORE_UNTRUSTED_REFUSED
    # SB-26: a Shuffle file id (Shuffle doesn't scope it to an org: fetched data never chooses one).
    files = FILE_ID_INPUTS.get(type_name) or []
    if unsafe and files and all(name in files for name in unsafe):
        if shuffle_refusal == "fed":
            return shuffle_rules.FILE_SHUFFLE_SOURCE_FED_REFUSED
        if shuffle_refusal == "looped":
            return shuffle_rules.FILE_SHUFFLE_SOURCE_LOOPED_REFUSED
        return shuffle_rules.FILE_UNTRUSTED_REFUSED
    return None


def _file_shuffle_refusal(graph: PlaybookGraph, graph_node: Any, taint: Optional[Dict[str, bool]]) -> Optional[str]:
    """SB-26B: ``taint.file_id_shuffle_refusal``'s kind for a Shuffle file read's file id (``"fed"``, ``"looped"``), else
    ``None`` (any other block, or no Shuffle block bound straight to it)."""
    if graph_node.type not in shuffle_rules.SHUFFLE_FILE_TYPES:
        return None
    why = file_id_shuffle_refusal(graph, graph_node, "file_id", taint)
    return why[0] if why is not None else None


def _is_cap_note(entry: Any) -> bool:
    """Whether a for-each ``results`` row is a per-run cap's note (it stopped the loop) rather than a run item."""
    error = entry.get("error") if isinstance(entry, dict) else None
    if is_lookup_cap_text(error):  # RB-7: the run's indicator-lookup budget
        return True
    return isinstance(error, str) and error.startswith(
        (_WRITE_CAP_ERROR, _WRITE_CAP_ERROR_BEFORE_SB5, _WRITE_CAP_NOT_SENT, _COMMENT_CAP_ERROR, shuffle_rules.RUN_CAP_REACHED),
    )


def _loop_items_ran(data: Dict[str, Any]) -> Optional[int]:
    """How many items a settled for-each ran: its ``count``. A row saved before ``count`` left out the cap's note
    counted that note too (``count == len(results)`` with the note last), so it is taken off there."""
    count = data.get("count")
    if not isinstance(count, int) or isinstance(count, bool):
        return None
    rows = data.get("results")
    if isinstance(rows, list) and rows and len(rows) == count and _is_cap_note(rows[-1]):
        count -= 1
    return max(count, 0)


def _settled_write_attempts(results: Dict[str, NodeResult], by_id: Dict[str, Any]) -> Counter:
    """Write attempts already made by the settled nodes of a resumed run, by type (so a resume can't reset the
    budget). Conservative: an inline write counts once whatever its outcome, a for-each one per item it ran (its
    ``count``, never a cap's note), and a for-each left 'running' with no count (progress unknown after a crash)
    the whole budget — so does one a restart interrupted, or a person then dismissed (R18), with no count."""
    used: Counter = Counter()
    for nid, r in results.items():
        graph_node = by_id.get(nid)
        type_name = graph_node.type if graph_node is not None else r.type
        if not _is_write(REGISTRY.get(type_name)):
            continue
        if r.status in _RERUN_STATUSES:
            continue
        data = r.data if isinstance(r.data, dict) else {}
        is_loop = (graph_node is not None and getattr(graph_node, "foreach", None) is not None) or ("results" in data and "count" in data)
        if is_loop:
            count = _loop_items_ran(data)
            if count is not None:
                used[type_name] += count
            elif r.status in ("running", "interrupted", "dismissed"):
                used[type_name] += MAX_WRITE_ACTIONS_PER_RUN
        else:
            used[type_name] += 1
    return used


def _loop_weight(graph_node: Any, by_id: Dict[str, Any], limit: int) -> int:
    """The most items one attempt of a for-each block can have run: its list's length when the launch can know it
    (``static_foreach_length``: a typed Merge or Filter), else ``limit``, never more. Pure; never raises (anything
    unreadable is the whole ``limit``)."""
    ref = getattr(graph_node, "foreach", None)
    if ref is None:
        return limit
    try:
        known = static_foreach_length(by_id, ref)
    except Exception:
        known = None
    return limit if known is None else max(0, min(limit, known))


def _shuffle_loop_weight(graph_node: Any, by_id: Dict[str, Any]) -> int:
    """SB-7: the most Shuffle app runs one attempt of a for-each Shuffle block can have made (``_loop_weight`` capped at
    ``MAX_SHUFFLE_FOREACH_ITEMS``)."""
    return _loop_weight(graph_node, by_id, shuffle_rules.MAX_SHUFFLE_FOREACH_ITEMS)


#: The fixed text of a block the launcher's role may not run (refused before anything is called).
SCOPE_REFUSAL = "You don't have permission to run this action"


def _settled_lookups(results: Dict[str, NodeResult], by_id: Dict[str, Any]) -> int:
    """RB-7: the indicator lookups the settled nodes of a resumed run already sent (so a resume can't reset the run's
    lookup budget). As ``_settled_shuffle_runs``: an inline lookup counts once whatever its outcome (but the budget's own
    refusal and a refusal before any call, which sent nothing: the scope refusal, or one of the block's own
    ``LOOKUP_PRE_EGRESS_ERRORS``), a for-each one per item it ran (its ``count``, never a cap's note), and a for-each left
    'running', interrupted or dismissed with no count as many as it could have sent (its typed list's length, else
    ``MAX_FOREACH_ITEMS``)."""
    used = 0
    for nid, r in results.items():
        graph_node = by_id.get(nid)
        type_name = graph_node.type if graph_node is not None else r.type
        if not is_indicator_lookup(REGISTRY.get(type_name)) or r.status in _RERUN_STATUSES:
            continue
        data = r.data if isinstance(r.data, dict) else {}
        is_loop = (graph_node is not None and getattr(graph_node, "foreach", None) is not None) or ("results" in data and "count" in data)
        if is_loop:
            count = _loop_items_ran(data)
            if count is not None:
                used += count
            elif r.status in ("running", "interrupted", "dismissed"):
                used += _loop_weight(graph_node, by_id, MAX_FOREACH_ITEMS) if graph_node is not None else MAX_FOREACH_ITEMS
        elif not (is_lookup_cap_text(r.error) or r.error == SCOPE_REFUSAL or r.error in LOOKUP_PRE_EGRESS_ERRORS.get(type_name, ())):
            used += 1
    return used


def _settled_shuffle_runs(results: Dict[str, NodeResult], by_id: Dict[str, Any]) -> int:
    """SB-7: the Shuffle app runs the settled nodes of a resumed run already used (so a resume can't reset the run's
    Shuffle cap). As ``_settled_write_attempts``: an inline Shuffle block counts once whatever its outcome, a for-each one
    per item it ran (its ``count``, never a cap's note), and a for-each left 'running', interrupted or dismissed with no
    count as many as it could have sent (``_shuffle_loop_weight``: its typed list's length, else the whole cap)."""
    used = 0
    for nid, r in results.items():
        graph_node = by_id.get(nid)
        type_name = graph_node.type if graph_node is not None else r.type
        if type_name not in shuffle_rules.SHUFFLE_TYPES or r.status in _RERUN_STATUSES:
            continue
        data = r.data if isinstance(r.data, dict) else {}
        is_loop = (graph_node is not None and getattr(graph_node, "foreach", None) is not None) or ("results" in data and "count" in data)
        if is_loop:
            count = _loop_items_ran(data)
            if count is not None:
                used += count
            elif r.status in ("running", "interrupted", "dismissed"):
                used += _shuffle_loop_weight(graph_node, by_id) if graph_node is not None else shuffle_rules.MAX_SHUFFLE_FOREACH_ITEMS
        else:
            used += 1
    return used


def _shuffle_foreach_data(
    data: Dict[str, Any],
    to_run: List[Any],
    item_results: List[NodeResult],
    total: int,
    stop_reason: Optional[str],
    cap_note: Optional[str],
    summary: str,
    *,
    limit: int,
    cut_note: str,
    cap_unsent: Optional[str],
    records: bool = True,
) -> str:
    """SB-7: add a for-each Shuffle block's own keys to its ``data`` (the generic wrapper's are unchanged) and return its
    summary. ``runs``: one row per item it was given (``to_run``, in order), each ``foreach_item_row``; an item never
    reached is ``not_sent`` with the reason (the stop's text, ``cap_unsent`` when a per-run cap stopped the loop, else
    ``FOREACH_STOPPED``). ``not_sent``: how many. ``shuffle_item_runs`` (``records``, a Shuffle run block): the start
    records the items' own results carry (the row's live ones are added when it is saved, ``runs._carry_shuffle_run``).
    ``item_cap`` (``limit``, ``cut_note``) and a summary note when the list was longer than the block runs over.

    SB-9: a datastore block passes ``records=False`` (it starts no Shuffle run, so it has no start record to keep), and
    each row's ``result`` is the item's own datastore output (``found``, ``key``, ``category``...), bounded. Pure."""
    if stop_reason is not None:
        unsent = shuffle_rules.not_sent_text(stop_reason)
    elif cap_note is not None and cap_unsent is not None:
        unsent = cap_unsent
    else:
        unsent = shuffle_rules.FOREACH_STOPPED
    rows: List[Dict[str, Any]] = []
    starts: List[Dict[str, Any]] = []
    for index, item in enumerate(to_run):
        if index < len(item_results):
            r = item_results[index]
            row_data = r.data if records else {"result": r.data}
            rows.append(shuffle_rules.foreach_item_row(index, item, r.status, row_data, r.error))
            record = shuffle_rules.parse_start_record(r.data) if records else None
            if record is not None:
                starts.append({**record, "item": index})
        else:
            rows.append(shuffle_rules.foreach_item_row(index, item, "not_sent", error=unsent))
    data["runs"] = rows
    data["not_sent"] = max(len(to_run) - len(item_results), 0)
    if records:
        data[shuffle_rules.SHUFFLE_ITEM_RUNS_KEY] = shuffle_rules.merge_item_start_records([], starts)
    if total > limit:
        data["item_cap"] = {"limit": limit, "total": total, "note": cut_note}
        summary = f"{summary}; cut to the first {limit} of {total} items ({cut_note})"
    return summary


def run_created_case_ids(results: Dict[str, NodeResult]) -> frozenset:
    """The cases this run opened itself (an ok 'Create case from alert', inline or per for-each item)."""
    found: Set[int] = set()

    def keep(value: Any) -> None:
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            found.add(value)

    for r in results.values():
        if r.type not in CASE_CREATING_TYPES or r.status != "ok" or not isinstance(r.data, dict):
            continue
        keep(r.data.get("case_id"))
        items = r.data.get("items")
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    keep(item.get("case_id"))
    return frozenset(found)


class _WriteBudget:
    """One pass's comment and write budgets (R16), seeded from the settled nodes so a resume can't reset either.

    ``take`` checks and takes synchronously (no await in between), so concurrent nodes of a wave can't both take
    the last slot; it counts attempts, before the handler is called. The counters feed the run's write audit.

    SB-7: it also counts the run's Shuffle app runs (``shuffle_runs``): an inline Shuffle block is counted
    (``count_shuffle``, never refused: the launch bounds those), and each item of a for-each Shuffle block takes one
    (``take_shuffle``), refused once the run's ``MAX_SHUFFLE_BLOCKS_PER_RUN`` is spent. Neither touches the write audit.

    RB-7: it also counts the run's indicator lookups (``lookups``, blocks whose egress is ``"indicator"``): each inline
    lookup block and each for-each item that calls out takes one (``take_lookup``), refused once the run's
    lookup limit (``lookup_limit``: the one the run was launched with, stored with it, else ``max_indicator_lookups()``
    read once per pass) is spent. They never touch the write audit."""

    def __init__(
        self,
        results: Dict[str, NodeResult],
        by_id: Dict[str, Any],
        attempts: Optional[Dict[str, int]] = None,
        lookup_limit: Optional[int] = None,
    ) -> None:
        self.comments = _settled_comment_writes(results)
        self.writes = sum(_settled_write_attempts(results, by_id).values())
        self.shuffle_runs = _settled_shuffle_runs(results, by_id)
        # RB-7: the run's indicator lookups, and their budget for this pass.
        pinned = lookup_limit if isinstance(lookup_limit, int) and not isinstance(lookup_limit, bool) and lookup_limit > 0 else None
        self.lookup_limit = pinned if pinned is not None else max_indicator_lookups()
        self.lookups = _settled_lookups(results, by_id)
        # R18: a block run again after an interruption (``attempt`` > 0) may have written each earlier time too: those
        # attempts stay charged, so a Re-run never frees the slot the interrupted attempt used.
        for nid, attempt in (attempts or {}).items():
            graph_node = by_id.get(nid)
            type_name = graph_node.type if graph_node is not None else None
            if type_name is None or not isinstance(attempt, int) or attempt <= 0:
                continue
            if _is_write(REGISTRY.get(type_name)):
                self.writes += attempt
            if type_name in COMMENT_NODE_TYPES:
                self.comments += attempt
            if type_name in shuffle_rules.SHUFFLE_TYPES:
                # SB-7: each earlier attempt of a Shuffle block may have made an app run; one of a for-each read as many
                # as it could have sent (its typed list's length, else the whole cap), since a re-run clears its count.
                foreach = getattr(graph_node, "foreach", None) is not None
                self.shuffle_runs += attempt * (_shuffle_loop_weight(graph_node, by_id) if foreach else 1)
            if is_indicator_lookup(REGISTRY.get(type_name)):
                # RB-7: likewise each earlier attempt of a lookup block may have sent (a for-each, as many as it could).
                foreach = getattr(graph_node, "foreach", None) is not None
                self.lookups += attempt * (_loop_weight(graph_node, by_id, MAX_FOREACH_ITEMS) if foreach else 1)
        self.taken: Counter = Counter()
        self.ok: Counter = Counter()
        self.failed: Counter = Counter()
        self.refused: Counter = Counter()

    def take(self, type_name: str, node_type: Any) -> Optional[str]:
        """``None`` when the write may go ahead (its slots taken), else the cap's fixed text (nothing taken)."""
        is_comment = type_name in COMMENT_NODE_TYPES
        is_write = _is_write(node_type)
        if is_comment and self.comments >= MAX_COMMENT_WRITES_PER_RUN:
            self.refused[type_name] += 1
            return _COMMENT_CAP_ERROR
        if is_write and self.writes >= MAX_WRITE_ACTIONS_PER_RUN:
            self.refused[type_name] += 1
            return _WRITE_CAP_ERROR
        if is_comment:
            self.comments += 1
        if is_write:
            self.writes += 1
            self.taken[type_name] += 1
        return None

    def count_shuffle(self, type_name: str) -> None:
        """SB-7: an inline Shuffle block is about to run: one of the run's Shuffle app runs (never refused here)."""
        if type_name in shuffle_rules.SHUFFLE_TYPES:
            self.shuffle_runs += 1

    def take_shuffle(self) -> Optional[str]:
        """SB-7: ``None`` when one more for-each item may run a Shuffle app (its slot taken), else the cap's fixed text
        (nothing taken). Read at call time, so the cap is ``shuffle_rules.MAX_SHUFFLE_BLOCKS_PER_RUN`` as it is now."""
        if self.shuffle_runs >= shuffle_rules.MAX_SHUFFLE_BLOCKS_PER_RUN:
            return shuffle_rules.RUN_CAP_REACHED
        self.shuffle_runs += 1
        return None

    def take_lookup(self, type_name: str) -> Optional[str]:
        """RB-7: ``None`` when the block isn't an indicator lookup, or one more lookup may be sent (its slot taken); else
        the budget's fixed text (nothing taken, nothing sent). Synchronous, so concurrent nodes can't both take the last."""
        if not is_indicator_lookup(REGISTRY.get(type_name)):
            return None
        if self.lookups >= self.lookup_limit:
            return lookup_cap_text(self.lookup_limit)
        self.lookups += 1
        return None

    def give_back(self, type_name: str, node_type: Any) -> None:
        """Undo a ``take`` whose block never began (R17: a run cancel landed between the take and the block), so the
        write audit never reports an attempt that didn't happen. SB-7: a Shuffle block's app run too. RB-7: and a
        lookup's slot."""
        if type_name in shuffle_rules.SHUFFLE_TYPES and self.shuffle_runs > 0:
            self.shuffle_runs -= 1
        if is_indicator_lookup(REGISTRY.get(type_name)) and self.lookups > 0:
            self.lookups -= 1
        if type_name in COMMENT_NODE_TYPES and self.comments > 0:
            self.comments -= 1
        if _is_write(node_type) and self.taken[type_name] > 0:
            self.writes -= 1
            self.taken[type_name] -= 1
            if self.taken[type_name] == 0:
                del self.taken[type_name]

    def refuse_rest(self, type_name: str, left: int) -> None:
        """A for-each stopped by a cap: count every item it didn't run as refused, not just the take that stopped it
        (``take`` already counted that one)."""
        if left > 1:
            self.refused[type_name] += left - 1

    def record(self, type_name: str, node_type: Any, status: str) -> None:
        """A write's outcome ('empty' and the like count in neither: attempted − ok − failed)."""
        if not _is_write(node_type):
            return
        if status == "ok":
            self.ok[type_name] += 1
        elif status == "error":
            self.failed[type_name] += 1


async def _audit_pass_writes(
    run_uuid: str,
    user: User,
    customer_code: Optional[str],
    alert_id: Optional[int],
    budget: _WriteBudget,
) -> None:
    """Best effort: one ``playbook.writes`` row per pass that wrote or was refused, with counts by type only (never a
    case id, value or body)."""
    try:
        if not (budget.taken or budget.refused):
            return
        await record_audit_event(
            action="playbook.writes",
            actor_user_id=getattr(user, "id", None),
            actor_username=user.username,
            customer_code=customer_code,
            entity_type="playbook_run",
            entity_id=run_uuid,
            new_value={
                "alert_id": alert_id,
                "attempted": dict(sorted(budget.taken.items())),
                "ok": dict(sorted(budget.ok.items())),
                "failed": dict(sorted(budget.failed.items())),
                "refused_over_limit": dict(sorted(budget.refused.items())),
                "run_total": budget.writes,
                "limit": MAX_WRITE_ACTIONS_PER_RUN,
            },
        )
    except Exception as exc:
        logger.warning(f"Response Builder run {run_uuid}: write audit not recorded ({exception_chain_names(exc)})")


#: Strong references to in-flight run tasks so the event loop does not garbage-collect them.
_RUNNING_TASKS: Set[asyncio.Task] = set()


def _schedule(coro) -> asyncio.Task:
    """Run ``coro`` in the background, keeping a strong reference so the event loop can't garbage-collect it
    mid-await (asyncio holds only a weak one — the scheduler-listener ``_pending_metadata_writes`` footgun).
    A decision's slow part (an approved change action's up-to-300 s Velociraptor flow, or a resumed graph) is
    scheduled through here so the route returns at once; the work settles a beat later and the builder polls
    it. A crash is logged here; a crash of the engine inside a resume has already closed the run 'failed'
    (``resume_run``, RB-5). ``CancelledError`` (a BaseException) still propagates, so ``asyncio.run`` cancels cleanly at loop
    teardown."""

    async def _guarded() -> None:
        try:
            await coro
        except Exception as exc:
            logger.error(
                f"backgrounded playbook decision failed: {exception_chain_names(exc)} at {failure_location(exc)}",
            )

    task = asyncio.create_task(_guarded())
    _RUNNING_TASKS.add(task)
    task.add_done_callback(_RUNNING_TASKS.discard)
    return task


#: Runs with an ``execute_run`` currently sweeping (R02 single-flight) and runs whose active executor has
#: been asked to re-sweep after a decision landed. Per process; see the module docstring.
_ACTIVE: Set[str] = set()
_RESUME_REQUESTED: Set[str] = set()
#: Serializes every read/write of the two sets above and every finalize, so a decision (an answered prompt)
#: and the executor's finalize can't interleave (R02). Held only for the brief bookkeeping + the compute-
#: from-rows finalize — never across node execution or across an ``execute_run`` call — so nothing it guards
#: re-enters it and it can't deadlock. RB-26: a decision's guarded write is committed under it too
#: (``_commit_and_fold``), so a finalize never reads a decided row without the re-sweep flag that goes with it.
#: RB-36: one lock per run (``_flight_lock``), no longer one for every run: every guarded section names a single run and
#: reads or writes only that run's entries of these sets (``_ACTIVE``, ``_RESUME_REQUESTED``, ``_CANCEL_REQUESTED``,
#: ``_HALTS``, ``_STOP_EVENTS``, ``_NODE_TASKS``) and rows, and the approver's hourly cap is held by the database's rank
#: (``_recheck_cap``), not by this lock, so the single-flight and fold guarantees are per run and unchanged, while one
#: slow run's database round trip never stalls another run's decisions or finalize. A section must never take two
#: runs' locks.
_FLIGHT_LOCKS: "weakref.WeakValueDictionary[Tuple[str, int], asyncio.Lock]" = weakref.WeakValueDictionary()


def _flight_lock(run_uuid: str) -> asyncio.Lock:
    """RB-36: the run's flight lock (see ``_FLIGHT_LOCKS``), made on first use and kept while anyone holds or waits on
    it. Keyed by the running event loop too, so a lock is never shared across loops (a test's loop, a worker's)."""
    key = (str(run_uuid), id(asyncio.get_running_loop()))
    lock = _FLIGHT_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _FLIGHT_LOCKS[key] = lock
    return lock


#: R17: runs whose active executor was asked to stop (a cancel). Per process, like ``_ACTIVE``; read only by an
#: active executor (between waves, before each for-each item and before each block), and cleared when it leaves.
_CANCEL_REQUESTED: Set[str] = set()
#: RB-34: runs whose active executor must stop claiming (its launcher's account is no longer active, or the run's endpoint
#: mode changed), each with ``(the final skip summary, whether the deferred skips are relabelled)``. Per process, like
#: ``_ACTIVE``: set only while the run is in ``_ACTIVE``, under the run's ``_flight_lock`` by a caller that found the run active
#: (``_halt_active``) or by the executor's own between-wave launcher check; read only by the active executor (before each
#: wave, before and after a block's claim, before each for-each item), which skips and labels its own rows and closes the
#: run (``_close_halted``); cleared when it leaves. The first reason wins. Never written to the rows behind its back.
_HALTS: Dict[str, Tuple[str, bool]] = {}
#: RB-5: runs whose executor crashed and whose crash is still being settled (``_settle_crashed_run``). Per process, set by
#: the crashing executor as it leaves and cleared once the crash is settled. Read where a cancel is (``_stopping``): a
#: block of the crashed wave that hasn't started yet never starts, and a read stopped in flight saves the crash's result.
_CRASHED: Set[str] = set()
#: RB-5b: failed runs a read is settling right now in this process (``settle_failed_run_on_read``), each with what that
#: read found: a second reader of the same run writes nothing and waits for the first (at most
#: ``READ_SETTLE_WAIT_SECONDS``), so its answer shows the settled rows too. Check-and-add has no await in between, so
#: it is single-flight per process.
_READ_SETTLING: Dict[str, "_ReadSettle"] = {}
#: RB-5b: the most a second reader of a failed run waits for the read already settling it (seconds).
READ_SETTLE_WAIT_SECONDS = 5.0
#: RB-34: the most ``GET /runs/{id}`` waits for the expiry settle it started (seconds). The settle runs detached
#: (``_schedule``, waited on with ``asyncio.wait``, which never cancels it): past this the read answers and the settle
#: finishes in the background, and a client that leaves never cancels it. Read at call time.
EXPIRY_READ_WAIT_SECONDS = 5.0
#: RB-34: the most an approval refused as expired waits for the settle it started (seconds): short, since the Approve
#: button waits on it and the builder reads the run again after a refusal anyway. Read at call time.
APPROVE_EXPIRY_WAIT_SECONDS = 0.5
#: RB-34: how long an executor waits before each further try at reading its launcher between waves, when a read failed
#: (a transient database error): one retry after 0.5 s, then one after 2 s. Still unreadable, the run is settled
#: ``interrupted`` at once (``_interrupt_unreadable``), never left reading 'running' for the reaper. Read at call time.
LAUNCHER_READ_RETRY_SECONDS: Tuple[float, ...] = (0.5, 2.0)


class _ReadSettle:
    """RB-5b: one in-flight settle-on-read of a failed run: done when it finishes, and whether it settled anything."""

    __slots__ = ("done", "settled")

    def __init__(self) -> None:
        self.done = asyncio.Event()
        self.settled = False


def _halted(run_uuid: Optional[str]) -> Optional[str]:
    """RB-34: the skip summary of a halt asked of this run's active executor, or None."""
    halt = _HALTS.get(run_uuid) if run_uuid is not None else None
    return halt[0] if halt is not None else None


def _halt_stop_phrase(summary: str) -> str:
    """RB-34: a halt's skip summary worded as what stopped a for-each between its items ("stopped: <phrase>, N item(s)
    not run"): lower case, never the whole skip sentence. Pure."""
    if summary == LAUNCHER_SKIP_SUMMARY:
        return "the launcher's account is no longer active"
    if summary == MODE_CHANGED_SKIP_SUMMARY:
        return "endpoint mode changed"
    text = (summary or "").strip().rstrip(".")
    return (text[:1].lower() + text[1:]) if text else "the run was halted"


def _halt_unsent_text(summary: str) -> str:
    """RB-34: the error of a bounded for-each's item a halt left unsent ("Not sent: ..."), one prefix only. Pure."""
    if summary == MODE_CHANGED_SKIP_SUMMARY:
        return shuffle_rules.not_sent_text("endpoint actions changed mode since this run was launched")
    return shuffle_rules.not_sent_text(_halt_stop_phrase(summary))


def _stopping(run_uuid: Optional[str]) -> bool:
    """Whether a run's blocks must start nothing more: a cancel was asked for (R17) or its engine crashed (RB-5)."""
    return run_uuid is not None and (run_uuid in _CANCEL_REQUESTED or run_uuid in _CRASHED)


#: R17: each run's in-flight block tasks (``_run_node``), which a cancel stops. Never the executor's own task or a
#: request's: an approved change action and a request hosting an inline resume are never cancelled from here.
_NODE_TASKS: Dict[str, Set[asyncio.Task]] = {}
#: R17: how long a cancel waits (no session held) for the run's executor to leave, so in-flight blocks read settled.
CANCEL_SETTLE_SECONDS = 3
#: R17: the node rows this process has claimed ``running`` and will settle itself (an executor's block, an approved action,
#: an answered prompt), per run, counted (two claimants of one node may both be registered for a moment; one loses). Taken
#: before the claim and dropped after the result is saved, so a cancel never mistakes an owned row for an orphan.
_OWNED_NODES: Dict[str, Counter] = {}


def _own(run_uuid: str, node_id: str) -> None:
    _OWNED_NODES.setdefault(run_uuid, Counter())[node_id] += 1


def _disown(run_uuid: str, node_id: str) -> None:
    owned = _OWNED_NODES.get(run_uuid)
    if owned is None:
        return
    owned[node_id] -= 1
    if owned[node_id] <= 0:
        del owned[node_id]
    if not owned:
        _OWNED_NODES.pop(run_uuid, None)


def _is_owned(run_uuid: str, node_id: str) -> bool:
    return (_OWNED_NODES.get(run_uuid) or Counter())[node_id] > 0


#: RB-8: this process's cap on blocks executing at once across every run, one per event loop (``SlotCap``). Held weakly,
#: as ``shuffle_client``'s run and read slots are: a cap lives exactly as long as a block holds, waits for or (detached)
#: is charged to it, so it is never replaced under a holder (which would admit more blocks than the cap), and a changed
#: environment applies once the process is idle. Never a bare module-level cap: it would bind to the first event loop.
_BLOCK_CAPS: "weakref.WeakValueDictionary[int, SlotCap]" = weakref.WeakValueDictionary()
#: RB-8: each launcher's cap (half the process's, ``user_parallel_limit``), per event loop and user, held weakly the same
#: way: one analyst's runs, of whatever customer, never hold every process slot while another's blocks wait.
_USER_CAPS: "weakref.WeakValueDictionary[Tuple[int, str], SlotCap]" = weakref.WeakValueDictionary()
#: RB-8: per run, its blocks waiting for a slot now and which cap they wait on (``run_limit``: the run's own,
#: ``user_limit``: the launcher's runs together, ``process_limit``: every playbook of this process). Per process; read
#: by the run view (``queued_blocks``) so a queued block isn't mistaken for a stuck one.
_QUEUED: Dict[str, Dict[str, str]] = {}
#: RB-8: each active executor's stop signal, set with a cancel (R17) or a crash (RB-5), so a block queued for a slot
#: leaves at once instead of waiting for someone else's slot to free. Dropped as the executor leaves.
_STOP_EVENTS: Dict[str, asyncio.Event] = {}


def _block_cap() -> SlotCap:
    """RB-8: this event loop's cap on blocks executing at once across every run of the process
    (``process_parallel_limit``, at most half the database pool). Keep the returned object while waiting and holding."""
    key = id(asyncio.get_running_loop())
    cap = _BLOCK_CAPS.get(key)
    if cap is None:
        cap = SlotCap(process_parallel_limit(DB_POOL_SIZE + DB_MAX_OVERFLOW))
        _BLOCK_CAPS[key] = cap
    return cap


def _launcher_key(user: Any) -> str:
    """Who a run's blocks are charged to: the launcher's username (unique), else their id."""
    name = getattr(user, "username", None)
    return str(name) if name else f"id:{getattr(user, 'id', None)}"


def _user_cap(user: Any) -> SlotCap:
    """RB-8: this event loop's cap on one launcher's blocks across their runs (``user_parallel_limit``, half the
    process's). Keep the returned object while waiting and holding."""
    process = _block_cap()
    key = (id(asyncio.get_running_loop()), _launcher_key(user))
    cap = _USER_CAPS.get(key)
    if cap is None:
        cap = SlotCap(user_parallel_limit(process.limit))
        _USER_CAPS[key] = cap
    return cap


def _signal_stop(run_uuid: str) -> None:
    """RB-8: wake the run's blocks queued for a slot (a cancel or a crash): they start nothing and take no slot."""
    event = _STOP_EVENTS.get(run_uuid)
    if event is not None:
        event.set()


def _halt_active(run_uuid: str, summary: str, relabel: bool) -> bool:
    """RB-34: ask the run's active executor to stop claiming and close the run itself, its open blocks skipped with
    ``summary`` (and, with ``relabel``, the skips deferred behind a decided block relabelled with it too). Synchronous;
    the caller holds the run's ``_flight_lock``, so the ``_ACTIVE`` test can't race the executor's leave. True when an executor was
    signalled (the caller then writes nothing to the rows: the executor does); False when none is active here (the caller
    settles the rows itself, still under the lock). The first reason asked for wins."""
    if run_uuid not in _ACTIVE:
        return False
    _HALTS.setdefault(run_uuid, (summary, relabel))
    _signal_stop(run_uuid)
    return True


async def _close_halted(run_uuid: str, summary: str, relabel: bool, run_row: Any = None) -> None:
    """RB-34: close a run nothing more may run on: its still-pending blocks skipped with ``summary``, the deferred skips
    relabelled with it when ``relabel`` (``run_row`` or a fresh read gives the graph), then the run finalized from its rows.
    Called holding the run's ``_flight_lock`` and never taking it: none of ``skip_pending_nodes``, ``load_run_light(reap=False)``,
    ``relabel_skipped_nodes`` (through ``_relabel_deferred_skips``) or ``_finalize_from_rows`` takes the lock (keep it so),
    so holding it across them can't deadlock (as ``_commit_and_fold`` commits under it)."""
    await skip_pending_nodes(run_uuid, summary)
    if relabel:
        row = run_row
        if row is None:
            row = ((await load_run_light(run_uuid, reap=False)) or {}).get("run")
        if row is not None:
            await _relabel_deferred_skips(row, run_uuid, summary)
    await _finalize_from_rows(run_uuid)


def queued_blocks(run_uuid: str) -> Dict[str, str]:
    """RB-8: the run's blocks waiting for a slot in this process now, and the cap each waits on (``run_limit``,
    ``user_limit`` or ``process_limit``). Empty when none waits, or when another process runs the run."""
    return dict(sorted((_QUEUED.get(run_uuid) or {}).items()))


async def _take_block_slots(
    run_uuid: Optional[str],
    node_id: str,
    run_cap: SlotCap,
    user: Any,
    stop: Optional[asyncio.Event],
) -> Optional[List[SlotCap]]:
    """RB-8: take a block's slots in the one fixed order (the run's, the launcher's, the process's), first come first
    served: the caps held, or None (nothing held) when the run was stopped while it waited. A holder never waits on
    another block, so even caps of 1 can't deadlock. While it waits, the block is listed in ``_QUEUED`` with the cap it
    waits on; it is a plain 'pending' row that nothing owns or registers."""
    held: List[SlotCap] = []
    try:
        for reason, cap in (("run_limit", run_cap), ("user_limit", _user_cap(user)), ("process_limit", _block_cap())):
            if run_uuid is not None and not cap.free_now():
                _QUEUED.setdefault(run_uuid, {})[node_id] = reason
            if not await cap.acquire(stop):
                _release_block_slots(held)
                return None
            held.append(cap)
        return held
    except BaseException:
        _release_block_slots(held)
        raise
    finally:
        if run_uuid is not None:
            queued = _QUEUED.get(run_uuid)
            if queued is not None:
                queued.pop(node_id, None)
                if not queued:
                    _QUEUED.pop(run_uuid, None)


def _release_block_slots(held: List[SlotCap]) -> None:
    """RB-8: give a block's slots back, the last taken first."""
    for cap in reversed(held):
        cap.release()


def run_is_live_here(run_uuid: str) -> bool:
    """Whether this process still holds a run (R18): an executor sweeping it, a block it owns, a read in flight, or a
    write or change it stopped waiting for that is still finishing. The reaper never settles such a run."""
    return run_uuid in _ACTIVE or bool(_OWNED_NODES.get(run_uuid)) or bool(_NODE_TASKS.get(run_uuid)) or bool(_DETACHED_NODES.get(run_uuid))


def node_is_busy(run_uuid: str, node_id: str) -> bool:
    """Whether a block of a run is still being worked on in this process (owned, or detached and finishing, R18)."""
    return _is_owned(run_uuid, node_id) or (_DETACHED_NODES.get(run_uuid) or Counter())[node_id] > 0


set_activity_probe(run_is_live_here)

#: R18: how often a run's heartbeat is stamped while one of its blocks runs (a wave also stamps it when it settles).
HEARTBEAT_SECONDS = 30
#: R18: the heartbeat tickers running now (asyncio keeps only a weak reference to a task).
_TICKERS: Set[asyncio.Task] = set()


async def _beat(run_uuid: str) -> Optional[str]:
    """Stamp a run's heartbeat (R18), never raising: None when stamped, else the run's status as ``stamp_heartbeat`` read
    it (``interrupted`` when a read settled the run meanwhile). A failure is logged by class name only."""
    try:
        return await stamp_heartbeat(run_uuid)
    except Exception as exc:
        logger.warning(f"Response Builder run {run_uuid}: heartbeat not recorded ({exception_chain_names(exc)})")
        return None


@asynccontextmanager
async def _heartbeat_ticker(run_uuid: str):
    """Stamp the run's heartbeat every ``HEARTBEAT_SECONDS`` while the body runs (R18), so a long block never reads as an
    orphan. Each stamp opens and closes its own session (none is held across the sleep), and the ticker is cancelled as
    the body leaves, however it leaves."""

    async def _tick() -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            await _beat(run_uuid)

    task = asyncio.create_task(_tick())
    _TICKERS.add(task)
    task.add_done_callback(_TICKERS.discard)
    try:
        yield
    finally:
        task.cancel()


#: A seeded node in one of these is re-evaluated on a resume; everything else (including a node another
#: worker claimed and left ``running``, and every terminal status) is kept and never re-run (side effects).
_RERUN_STATUSES = ("pending", "skipped")


def user_scopes(user: User) -> Set[str]:
    """The scopes the user's role grants (``admin`` → {"admin"}, ``responder`` → {"responder","analyst"})."""
    try:
        return set(role_scopes(RoleEnum(user.role_id).name))
    except Exception:
        return set()


def _scalar_str(value: object) -> str:
    """One value as a string for a bound input: ``None`` → ``''`` (so a Decision is_empty matches a null), a bool →
    lowercase ``'true'``/``'false'`` (so ``equals true`` matches it), a dict/list → compact JSON, else ``str``."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list)):
        return json.dumps(value, separators=(",", ":"))
    return str(value)


def _block_meta_value(path: str, result: NodeResult) -> str:
    """CF-7: a block result's meta datapath. ``block_status`` is how the block ended (``outputs.block_status_of``: success,
    failed, or unknown when it may have run); ``block_error`` is its stored error text when it failed, else ``''``. The
    stored text already went through R46's guard; it is checked again here and, should it ever not be a safe fixed text,
    read as ``INTERNAL_FAILURE``, so no raw upstream text can leave through it. Pure."""
    if path == BLOCK_STATUS_PATH:
        return block_status_of(result.status, result.data)
    if path == BLOCK_ERROR_PATH and result.status == "error":
        return result.error if is_safe_text(result.error) else INTERNAL_FAILURE
    return ""


def _resolve_node_ref(ref: NodeRef, results: Dict[str, NodeResult]) -> str:
    """An upstream node's output as a string: the whole data (JSON) or a dotted path into it. CF-7: ``block_status`` and
    ``block_error`` are answered from the result itself, before (and never from) its data, so a block's own data can
    never shadow them; an errored block (data None) still reads them."""
    upstream = results.get(ref.node)
    if ref.path in BLOCK_META_PATHS:
        return "" if upstream is None else _block_meta_value(ref.path, upstream)
    if upstream is None or upstream.data is None:
        return ""
    cur = upstream.data
    if ref.path:
        for part in ref.path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            elif isinstance(cur, list) and part.lstrip("-").isdigit() and -len(cur) <= int(part) < len(cur):
                cur = cur[int(part)]
            else:
                return ""
    return _scalar_str(cur)


def _path_into(data: object, path: str) -> object:
    """Walk a dotted path into dict/list data; returns ``None`` if any step is missing."""
    cur = data
    if not path:
        return cur
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.lstrip("-").isdigit() and -len(cur) <= int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _as_str(value: object) -> str:
    return _scalar_str(value)


def _resolve_list(ref: NodeRef, results: Dict[str, NodeResult]) -> list:
    """The actual list at an upstream node's datapath (for a for-each), or ``[]``. CF-7: never a meta datapath
    (``block_status`` / ``block_error`` are scalars the engine answers, and validation refuses them as a list): ``[]``,
    so a block's own data under such a key is never iterated (the taint layer reads a list path as the block's data)."""
    upstream = results.get(ref.node)
    if upstream is None or upstream.data is None:
        return []
    if (ref.path or "").split(".")[0] in BLOCK_META_PATHS:
        return []
    cur = _path_into(upstream.data, ref.path or "")
    return cur if isinstance(cur, list) else []


def _resolve_inputs(
    bindings: Dict[str, object],
    entities: Dict[str, str],
    results: Optional[Dict[str, NodeResult]] = None,
    item: object = None,
    defaulted: Optional[Set[str]] = None,
) -> Dict[str, str]:
    """Resolve each node input: a literal is used as-is; an entity ref pulls from the run's entities; a
    node ref pulls from an upstream node's result; an item ref pulls from the current for-each item.

    CF-8: a NodeRef input named in ``defaulted`` (``_defaulted_inputs``: an optional binding whose source didn't run)
    resolves to its ``default`` (``''`` when unset) instead; every other binding is resolved as before."""
    results = results or {}
    defaulted = defaulted or set()
    resolved: Dict[str, str] = {}
    for name, binding in (bindings or {}).items():
        if isinstance(binding, EntityRef):
            resolved[name] = entities.get(binding.entity, "")
        elif isinstance(binding, NodeRef) and name in defaulted:
            resolved[name] = _scalar_str(binding.default)
        elif isinstance(binding, NodeRef):
            resolved[name] = _resolve_node_ref(binding, results)
        elif isinstance(binding, ItemRef):
            resolved[name] = _as_str(_path_into(item, binding.item or ""))
        else:
            resolved[name] = "" if binding is None else str(binding)
    return resolved


#: #1473: the blocks whose list input reads a source's whole list (``NodeResult.full_lists``), and that input's name.
_FULL_LIST_READERS = {"filter": "source"}


def _full_merge_sources(graph_node, results: Dict[str, NodeResult], defaulted: Optional[Set[str]] = None) -> Dict[str, List[Any]]:
    """#1473: a Merge block's ``sourceN`` inputs whose block kept its whole list in memory, by input name, so the Merge
    (and a Filter after it) works on every item, not the first 200 each source stored."""
    if getattr(graph_node, "type", "") != "merge":
        return {}
    found: Dict[str, List[Any]] = {}
    for i in range(1, 5):
        name = f"source{i}"
        if name in (defaulted or set()):
            continue
        binding = (graph_node.inputs or {}).get(name)
        if not isinstance(binding, NodeRef) or not binding.path:
            continue
        upstream = results.get(binding.node)
        whole = (upstream.full_lists or {}).get(binding.path) if upstream is not None else None
        if isinstance(whole, list):
            found[name] = whole
    return found


def _full_list_source(
    graph_node,
    results: Dict[str, NodeResult],
    defaulted: Optional[Set[str]] = None,
) -> Tuple[Optional[List[Any]], Optional[Tuple[int, int]]]:
    """#1473: what a Filter's list source really holds. ``(whole list, None)`` when the block it reads kept its whole
    list in memory; ``(None, (kept, total))`` when that list was cut and its whole is gone (a run resumed from the
    database, a block that keeps none); ``(None, None)`` otherwise (not a Filter, not a block's list, nothing cut).
    Without this a Filter searched the first 100 of a collection's 10,490 rows and its count read as the answer."""
    name = _FULL_LIST_READERS.get(getattr(graph_node, "type", ""))
    if name is None or name in (defaulted or set()):
        return None, None
    binding = (graph_node.inputs or {}).get(name)
    if not isinstance(binding, NodeRef) or not binding.path:
        return None, None
    upstream = results.get(binding.node)
    if upstream is None:
        return None, None
    whole = (upstream.full_lists or {}).get(binding.path)
    if isinstance(whole, list):
        return whole, None
    data = upstream.data if isinstance(upstream.data, dict) else {}
    cut = data.get("truncated")
    if isinstance(cut, dict) and cut.get("field") == binding.path:
        kept, total = cut.get("kept"), cut.get("total")
        if isinstance(kept, int) and isinstance(total, int) and not isinstance(kept, bool) and not isinstance(total, bool):
            return None, (kept, total)
    return None, None


def _node_io(
    graph,
    node_id: str,
    values: Dict[str, Any],
    taint: Optional[Dict[str, bool]],
    where: str,
    defaulted: Optional[Set[str]] = None,
) -> Optional[Dict[str, Any]]:
    """R21: what a block ran with and where each value came from, ready for its row (``domain.node_io``: redacted, then
    capped). ``values`` are the very values the block runs with (never resolved again); the sources are worked out from
    the graph the run executed, ``untrusted`` from R08's taint. CF-8: ``defaulted`` names the inputs that read their
    default (``default_used`` on their source). Never raises: a failure is logged by class name and the block is saved
    without its inputs."""
    try:
        return node_io.build_node_io(values, node_io.input_sources(graph, node_id, taint, defaulted))
    except Exception as exc:
        logger.warning(f"Response Builder could not record a block's inputs: {exception_chain_names(exc)} [{where}]")
        return None


# --- R46: one choke point between a block's runner and what is shown, stored and logged ----------------------------


def _failure_result(
    node_id: str,
    type_name: str,
    exc: BaseException,
    label: Optional[str],
    *,
    where: str,
    counter: Optional[Counter] = None,
    change: bool = False,
) -> NodeResult:
    """The error result for an exception a block raised: a fixed text per failure class (``domain.errors``), never the
    exception's message. Logged at warning by class chain, kind, block type, run/node and code location only (never a
    URL, key or message); CoPilot's own refusals are not logged. With ``counter`` (a for-each), counted instead. A block
    that changes an endpoint (``change``) reads "may have run" when the class can't tell sent from never sent, and carries
    ``data.may_have_run`` (CF-7: its outcome is unknown, so neither its normal nor its failure path runs)."""
    kind, text = failure_for(exc, label, change=change)
    if counter is not None:
        counter[kind] += 1
    elif kind != "refused":
        logger.warning(
            f"Response Builder block {type_name} failed ({kind}): {exception_chain_names(exc)} at {failure_location(exc)} [{where}]",
        )
    data = {"may_have_run": True} if change and kind == "unconfirmed" else None
    return NodeResult(node_id, type_name, "error", error=text, data=data)


async def _bound_data_async(
    data: Any,
    cap: int,
    list_field: Optional[str] = None,
    restamp: bool = True,
    note: str = RESULT_CUT_NOTE,
) -> Tuple[Any, bool]:
    """RB-29: ``(data bounded to cap bytes, whether it was cut)`` (``domain.result_bounds.bound_data``). A result of at
    most ``RESULT_QUICK_BYTES`` is measured on the event loop (the walk stops early, so that never costs more); a heavier
    one is measured and cut in a worker thread. Neither ever weighs more of a text than the limit it is held to (a
    string longer than the room left is over by its length alone), so a block that returned tens of megabytes never
    stalls the loop. ``restamp``: ``bound_data``'s (a for-each keeps its ``truncated`` note). A failure while bounding
    keeps only the result's top-level flags with a fixed note (``unstorable``). Never raises (a cancellation of the
    caller still does)."""
    if data is None:
        return data, False
    quick = min(RESULT_QUICK_BYTES, cap)
    try:
        if stored_size(data, quick) <= quick:
            return data, False
        return await asyncio.to_thread(bound_data, data, cap, list_field=list_field, restamp=restamp, note=note)
    except Exception as exc:
        logger.warning(f"Response Builder could not bound a block's result, keeping its flags only: {exception_chain_names(exc)}")
        return unstorable(data, cap), True


async def _seed_result_bytes(run_uuid: Optional[str]) -> int:
    """RB-36: what the run's rows already store as results (``run_stored_bytes``), to seed its ``RunResultBudget``.
    Fails open to 0 (a warning by class name only): the budget is a resource guard, and a database hiccup must never cut
    every later result to the floor."""
    if not run_uuid:
        return 0
    try:
        return await run_stored_bytes(run_uuid)
    except Exception as exc:
        logger.warning(f"Response Builder run {run_uuid}: stored result size not read, budget seeded at 0 ({type(exc).__name__})")
        return 0


async def _stored_weight(data: Any, cap: int) -> int:
    """RB-36: ``stored_size(data, cap)``, off the event loop when the data is heavier than ``RESULT_QUICK_BYTES``.
    ``cap`` when it can't be measured."""
    try:
        quick = min(RESULT_QUICK_BYTES, cap)
        size = stored_size(data, quick)
        if size <= quick:
            return size
        return min(await asyncio.to_thread(stored_size, data, cap), cap)
    except Exception:
        return cap


async def _bound_within_run(
    data: Any,
    cap: int,
    budget: Optional[RunResultBudget],
    list_field: Optional[str] = None,
    restamp: bool = True,
) -> Tuple[Any, bool]:
    """RB-36: ``_bound_data_async`` within the run's stored-result budget. The result is granted ``cap`` while the run
    has room (``RunResultBudget.reserve``, synchronous, so two blocks of a wave never both take the last room), else
    less, never under the floor; a result cut to a grant under ``cap`` carries ``RUN_RESULT_CUT_NOTE`` and
    ``run_limit_bytes`` (the run's limit; ``limit_bytes`` stays the grant). What was stored is
    charged once it is known (the grant when it can't be told). Without a budget, exactly ``_bound_data_async``."""
    if budget is None:
        return await _bound_data_async(data, cap, list_field, restamp=restamp)
    if data is None:
        return data, False
    grant = budget.reserve(cap)
    weight = grant
    try:
        note = RUN_RESULT_CUT_NOTE if grant < cap else RESULT_CUT_NOTE
        out, cut = await _bound_data_async(data, grant, list_field, restamp=restamp, note=note)
        if cut and grant < cap and isinstance(out, dict) and isinstance(out.get("result_cut"), dict):
            # The marker's ``limit_bytes`` is what this block was granted; ``run_limit_bytes`` names the run's own limit.
            out = {**out, "result_cut": {**out["result_cut"], "run_limit_bytes": budget.limit}}
        weight = await _stored_weight(out, grant)
        return out, cut
    finally:
        budget.settle(grant, weight)


async def _bound_result(
    res: NodeResult,
    type_name: str,
    cap: int,
    counter: Optional[Counter],
    where: str,
    run_budget: Optional[RunResultBudget] = None,
) -> NodeResult:
    """RB-29: a returned result's data bounded to ``cap`` bytes before anything reads it: what later blocks bind to is
    what is stored, so a live pass and a resume agree, and the leak check below only ever serializes bounded data. The
    block's own list (``LIST_CAPS``) is cut from the end. A cut is counted (a for-each item: ``counter``'s ``result
    cut``, logged apart from the item failures) or logged by block type only, never a value. The summary and error are
    bounded too (``bound_text``: MySQL's ``TEXT`` column refuses more than 64 KiB, and a summary can carry a bound
    value), so the save never fails for their size. RB-36: with ``run_budget`` (a stored block of a run), within the
    run's stored-result budget too (``_bound_within_run``)."""
    res.summary = bound_text(res.summary)
    res.error = bound_text(res.error)
    if res.data is None:
        return res
    list_field = LIST_CAPS.get(type_name, (None, 0))[0]
    data, cut = await _bound_within_run(res.data, cap, run_budget, list_field)
    if cut:
        res.data = data
        if counter is not None:
            counter[RESULT_CUT_COUNT] += 1
        else:
            logger.info(f"Response Builder block {type_name}: its result was cut to its size limit [{where}]")
    return res


def _guard_returned(res: NodeResult, type_name: str, label: Optional[str], where: str, counter: Optional[Counter]) -> NodeResult:
    """A result a block *returned*: an error text that carries a location, a dump or a secret is replaced by its
    class's fixed text (its data dropped when that leaks too), and an error's summary is blanked unless it is safe."""
    if res.status != "error":
        return res
    kind, text = failure_for_text_kind(res.error, label)
    if kind is not None:
        res.error = text
        if res.data is not None:
            try:
                leaky = has_leak_marker(json.dumps(res.data, default=str))
            except Exception:
                leaky = True
            if leaky:
                res.data = None
        if counter is not None:
            counter[f"returned {kind}"] += 1
        else:
            logger.warning(f"Response Builder block {type_name} returned an unsafe error text, shown as {kind} [{where}]")
    if res.summary and not is_safe_text(res.summary):
        res.summary = ""
    return res


class _BlockRaisedTimeout(Exception):
    """A block's *own* ``TimeoutError`` (its client gave up), carried past the engine's timeout so R46 still classifies
    it as before ("did not answer in time"), never as the engine stopping the block."""


class _SessionUnavailable(Exception):
    """The block's own session could not be opened, so the block never began. ``_run_node`` raises the cause to its
    caller, which handles it as before (a for-each stops; any other block gets its fixed failure text)."""


#: ``_call_block_in_session``: the block has not returned yet.
_UNSET = object()


async def _call_block(node_type, ctx: NodeContext, inputs: Dict[str, Any], started: list) -> Any:
    """The block's ``run``, as the inner task the engine times and may cancel (R17). ``started`` records that the block
    began, so a block cancelled before it ran never reads as 'may have run'."""
    started.append(True)
    try:
        return await node_type.run(ctx, inputs)
    except TimeoutError as exc:
        raise _BlockRaisedTimeout() from exc


async def _call_block_in_session(
    node_type,
    factory: Callable[[], object],
    make_ctx: Callable[[Any], NodeContext],
    inputs: Dict[str, Any],
    started: list,
    close_errors: list,
) -> Any:
    """The block run in a session the inner task owns (R17), so a write or change the engine stopped waiting for keeps a
    live session until its route has finished its bookkeeping (audit, SLA, notification). A session that can't open is
    ``_SessionUnavailable``; one that fails to close after the block returned is recorded in ``close_errors`` and the
    block's result kept."""
    opened = False
    result: Any = _UNSET
    try:
        async with factory() as session:
            opened = True
            result = await _call_block(node_type, make_ctx(session), inputs, started)
    except Exception as exc:
        if not opened:
            raise _SessionUnavailable() from exc
        if result is _UNSET:
            raise
        close_errors.append(exc)
    return result


#: R17: write and change blocks the engine stopped waiting for (a timeout, or a shutdown of the caller), kept running
#: to completion with a strong reference (asyncio holds only a weak one). Never cancelled from here.
_DETACHED_BLOCKS: Set[asyncio.Task] = set()
#: R18: which (run, block) those detached tasks belong to, counted, so the reaper never takes a run whose write is still
#: finishing in this process for an orphan, and a settle waits for it. Kept apart from ``_OWNED_NODES`` (R17's rows this
#: process will settle itself): nothing settles a detached block's row.
_DETACHED_NODES: Dict[str, Counter] = {}


def _detach(task: asyncio.Task, type_name: str, where: str, key: Optional[Tuple[str, str]] = None) -> None:
    """Let a started write or change block finish on its own (R17): its route commits first and then records its audit
    row, SLA milestone and notification, and cancelling it in between would leave the change unrecorded. Its outcome is
    logged by class only; the node row keeps 'interrupted' (``may_have_run``) for R18 to settle. With ``key`` (run,
    block) it is counted in ``_DETACHED_NODES`` until it finishes (R18). RB-8: inside a block's lease (``CURRENT_LEASE``)
    it stays charged to the launcher's and the process's caps until it finishes."""
    _DETACHED_BLOCKS.add(task)
    if key is not None:
        _DETACHED_NODES.setdefault(key[0], Counter())[key[1]] += 1
    # RB-8: it keeps its database session until it finishes, so the launcher's and the process's caps count it until then
    # (the block's own slots are given back as the engine moves on; no new block starts while a count is over its cap).
    lease = CURRENT_LEASE.get()
    if lease is not None:
        lease.charge_detached(task)

    def _done(t: asyncio.Task) -> None:
        _DETACHED_BLOCKS.discard(t)
        if key is not None:
            counts = _DETACHED_NODES.get(key[0])
            if counts is not None:
                counts[key[1]] -= 1
                if counts[key[1]] <= 0:
                    del counts[key[1]]
                if not counts:
                    _DETACHED_NODES.pop(key[0], None)
        if t.cancelled():
            logger.warning(f"Response Builder block {type_name} was cancelled after the engine stopped waiting [{where}]")
            return
        exc = t.exception()
        if exc is not None:
            logger.warning(
                f"Response Builder block {type_name} failed after the engine stopped waiting ({exception_chain_names(exc)}) [{where}]",
            )
        else:
            logger.info(f"Response Builder block {type_name} finished after the engine stopped waiting [{where}]")

    task.add_done_callback(_done)


def _changes_something(node_type: Any) -> bool:
    """A write (alert/case write-back) or change (endpoint) block: stopped mid-way, its side effect may have happened."""
    return getattr(node_type, "risk", None) in ("write", "change")


def _timed_out_result(
    node_id: str,
    type_name: str,
    node_type: Any,
    seconds: float,
    *,
    where: str,
    counter: Optional[Counter] = None,
) -> NodeResult:
    """The result of a block the engine stopped at its time limit (R17): ``error`` for a read block, ``interrupted``
    with ``data.may_have_run`` for a write or change block, whose side effect may have happened (R18 settles it)."""
    if counter is not None:
        counter["timed out"] += 1
    else:
        logger.warning(f"Response Builder block {type_name} timed out after {seconds:g}s [{where}]")
    if _changes_something(node_type):
        return NodeResult(
            node_id,
            type_name,
            "interrupted",
            summary=f"Timed out after {seconds:g}s — the outcome is unknown",
            error=f"Timed out after {seconds:g}s; it may have run, so check before running it again",
            data={"may_have_run": True, "timed_out": True, "timeout_seconds": seconds},
        )
    return NodeResult(
        node_id,
        type_name,
        "error",
        error=f"Timed out after {seconds:g}s",
        data={"timed_out": True, "timeout_seconds": seconds},
    )


#: R17: the summary of a block a cancel stopped before it began.
_NOT_STARTED_SUMMARY = "Cancelled before it ran"


def _cancelled_result(node_id: str, type_name: str, node_type: Any, started: bool, crashed: bool = False) -> NodeResult:
    """The result of a block a run cancel stopped (R17): ``cancelled`` when it never began or only read. A write or
    change block is never cancelled once begun (``_run_node``); ``interrupted`` (``may_have_run``) is kept for one that
    somehow was, since its side effect may have happened. ``crashed`` (RB-5): the same rule, stopped because the run's
    engine crashed, with the crash's summary (``ENGINE_FAILED_SUMMARY``) in place of the cancel's texts."""
    if crashed:
        if started and _changes_something(node_type):
            return NodeResult(
                node_id,
                type_name,
                "interrupted",
                summary=ENGINE_FAILED_SUMMARY,
                error="It was stopped mid-way when CoPilot hit an internal error; it may have run, so check before running it again",
                data={"may_have_run": True, "engine_error": True},
            )
        return NodeResult(node_id, type_name, "cancelled", summary=ENGINE_FAILED_SUMMARY)
    if not started:
        return NodeResult(node_id, type_name, "cancelled", summary=_NOT_STARTED_SUMMARY)
    if _changes_something(node_type):
        return NodeResult(
            node_id,
            type_name,
            "interrupted",
            summary="Stopped by a cancel — the outcome is unknown",
            error="It was stopped mid-way when the run was cancelled; it may have run, so check before running it again",
            data={"may_have_run": True, "cancelled": True},
        )
    return NodeResult(node_id, type_name, "cancelled", summary="Cancelled while it ran")


async def _run_node(
    node_type,
    ctx: NodeContext,
    inputs: Dict[str, Any],
    *,
    node_id: str,
    type_name: str,
    where: str,
    counter: Optional[Counter] = None,
    run_uuid: Optional[str] = None,
    session_factory: Optional[Callable[[], object]] = None,
    make_ctx: Optional[Callable[[Any], NodeContext]] = None,
    detach_key: Optional[Tuple[str, str]] = None,
    result_cap: int = RESULT_BLOCK_BYTES,
    run_budget: Optional[RunResultBudget] = None,
) -> NodeResult:
    """Run one block as the caller and guard what it gives back (R46). RB-29: a returned result's data is bounded to
    ``result_cap`` bytes (``_bound_result``) before it is guarded, read by later blocks or stored. RB-36: and within
    ``run_budget``, the run's stored-result budget, when the result is stored as a block's own. Catches ``Exception`` only: a test tripwire
    (``pytest.fail``) and a cancellation of the caller still escape.

    R17: the block runs as an inner task, limited to ``node_timeout_seconds``. With ``session_factory`` and
    ``make_ctx`` the inner task opens its own session and builds its context (``ctx`` unused); a session that can't
    open raises its cause to the caller, and one that fails to close after the block returned is counted (``counter``)
    or logged, the block's result kept.

    A read block is stopped at its limit (``error``) and, with ``run_uuid``, registered so a run cancel can stop it.
    A write or change block is never cancelled once begun, by a timeout, a run cancel or a shutdown of the caller: its
    route commits first and then records its audit, SLA and notification, so it is left to finish detached
    (``_detach``) and a timeout reads ``interrupted`` (``may_have_run``). A read call blocked in a worker thread (anyio
    defers cancellation) or blocking the event loop is only stopped when it returns. R18: a detached block is counted
    under ``detach_key`` (default: ``(run_uuid, node_id)`` when both are given), so the reaper knows it still runs."""
    label = upstream_label(type_name)
    key = detach_key or ((run_uuid, node_id) if run_uuid and node_id else None)
    # No await between the cancel check and the registration: a cancel either came first (this block never starts)
    # or finds the task registered and stops it.
    if _stopping(run_uuid):
        return _cancelled_result(node_id, type_name, node_type, started=False, crashed=run_uuid in _CRASHED)
    seconds = node_timeout_seconds(node_type)
    changes = _changes_something(node_type)
    started: list = []
    close_errors: list = []
    if session_factory is not None and make_ctx is not None:
        inner = asyncio.ensure_future(_call_block_in_session(node_type, session_factory, make_ctx, inputs, started, close_errors))
    else:
        inner = asyncio.ensure_future(_call_block(node_type, ctx, inputs, started))
    registered = run_uuid is not None and not changes
    if registered:
        _NODE_TASKS.setdefault(run_uuid, set()).add(inner)
    try:
        try:
            done, _ = await asyncio.wait({inner}, timeout=seconds)
        except asyncio.CancelledError:
            # The caller itself was cancelled (a shutdown): a read is stopped too; a started write or change finishes.
            if changes:
                _detach(inner, type_name, where, key)
            else:
                inner.cancel()
            raise
        if not done:
            if changes:
                _detach(inner, type_name, where, key)
                return _timed_out_result(node_id, type_name, node_type, seconds, where=where, counter=counter)
            inner.cancel()
            await asyncio.wait({inner})
            if inner.cancelled() or inner.exception() is not None:
                exc = None if inner.cancelled() else inner.exception()
                if exc is not None and not isinstance(exc, Exception):
                    raise exc
                return _timed_out_result(node_id, type_name, node_type, seconds, where=where, counter=counter)
            # The block swallowed the stop and finished: its own result is the truth.
        if inner.cancelled():
            if _stopping(run_uuid):
                return _cancelled_result(node_id, type_name, node_type, started=bool(started), crashed=run_uuid in _CRASHED)
            raise asyncio.CancelledError()
        exc = inner.exception()
        if exc is not None:
            if not isinstance(exc, Exception):
                raise exc
            if isinstance(exc, _SessionUnavailable):
                raise (exc.__cause__ or exc)
            if isinstance(exc, _BlockRaisedTimeout):
                exc = exc.__cause__ or exc
            return _failure_result(node_id, type_name, exc, label, where=where, counter=counter, change=node_type.risk == "change")
        res = inner.result()
    finally:
        if registered:
            tasks = _NODE_TASKS.get(run_uuid)
            if tasks is not None:
                tasks.discard(inner)
                if not tasks:
                    _NODE_TASKS.pop(run_uuid, None)
    for close_exc in close_errors:
        if counter is not None:
            counter["session close"] += 1  # the block ran; only closing its session failed
        else:
            logger.warning(
                f"Response Builder block {type_name}: session close failed after the block settled "
                f"({exception_chain_names(close_exc)}) [{where}]",
            )
    if not isinstance(res, NodeResult):
        logger.warning(f"Response Builder block {type_name} returned no result [{where}]")
        return NodeResult(node_id, type_name, "error", error=INTERNAL_FAILURE)
    res = await _bound_result(res, type_name, result_cap, counter, where, run_budget)
    return _guard_returned(res, type_name, label, where, counter)


async def run_playbook(
    graph: PlaybookGraph,
    entities: Dict[str, str],
    ctx: NodeContext,
    session_factory: Optional[Callable[[], object]] = None,
) -> List[NodeResult]:
    """Synchronous fan-out: every node runs from the shared entities, each in its own session, at most
    ``max_parallel_blocks()`` at a time and within the launcher's and the process's caps (``_user_cap``,
    ``_block_cap``, RB-8)."""
    scopes = user_scopes(ctx.user)
    factory = session_factory or AsyncSessionLocal
    slots = SlotCap(max_parallel_blocks())

    async def run_one(graph_node) -> NodeResult:
        held = await _take_block_slots(None, graph_node.id, slots, ctx.user, None)
        token = CURRENT_LEASE.set(BlockLease(tuple(held[1:])))
        try:
            return await run_held(graph_node)
        finally:
            CURRENT_LEASE.reset(token)
            _release_block_slots(held)

    async def run_held(graph_node) -> NodeResult:
        node_type = REGISTRY.get(graph_node.type)
        if node_type is None:
            return NodeResult(graph_node.id, graph_node.type, "error", error="Unknown node type")
        if not (set(node_type.required_scopes) & scopes):
            return NodeResult(graph_node.id, graph_node.type, "error", error=SCOPE_REFUSAL)
        resolved = _resolve_inputs(graph_node.inputs, entities)
        where = f"node {graph_node.id}"
        try:
            async with factory() as session:
                node_ctx = NodeContext(user=ctx.user, session=session, customer_code=ctx.customer_code)
                result = await _run_node(node_type, node_ctx, resolved, node_id=graph_node.id, type_name=graph_node.type, where=where)
        except Exception as exc:  # fail open: a session failure must not sink the whole run (and is never an upstream's)
            result = _failure_result(graph_node.id, graph_node.type, exc, None, where=where)
        result.node_id = graph_node.id
        result.type = graph_node.type
        return result

    return list(await asyncio.gather(*(run_one(node) for node in graph.nodes)))


#: A node whose upstream produced one of these is on a closed branch and is skipped. A *decided* change
#: action closes its dependents too: ``denied``/``expired``/``withdrawn`` (``withdrawn`` is forward-looking
#: — nothing produces it yet) settle a node after the change as ``skipped`` with the decision's reason.
_BLOCKING_STATUSES = ("blocked", "skipped", "denied", "expired", "withdrawn", "cancelled", "dismissed")


def _dependency_map(graph: PlaybookGraph) -> Dict[str, Set[str]]:
    """For each node, the set of node ids it must run after — its NodeRef sources **and** its edge
    sources. Edges are flow: a node runs after the nodes wired into it, which also lets a decision
    gate its downstream (a false decision blocks the branch)."""
    by_id = {n.id: n for n in graph.nodes}
    deps: Dict[str, Set[str]] = {n.id: set() for n in graph.nodes}
    for node in graph.nodes:
        for binding in (node.inputs or {}).values():
            if isinstance(binding, NodeRef) and binding.node in by_id and binding.node != node.id:
                deps[node.id].add(binding.node)
        # A for-each node runs after the node whose list it iterates.
        if getattr(node, "foreach", None) is not None and node.foreach.node in by_id and node.foreach.node != node.id:
            deps[node.id].add(node.foreach.node)
    for edge in graph.edges:
        if edge.target in deps and edge.source in by_id and edge.source != edge.target:
            deps[edge.target].add(edge.source)
    return deps


@dataclass(frozen=True, eq=False)
class EdgeIndex:
    """RB-27: what the skip rules read about a graph's edges, built once per graph instead of once per block. Before,
    ``_branch_skipped`` rebuilt the edge list and both failure sets, and scanned every edge for each block's incoming
    ones, on every call: O(blocks x edges) per wave, on the event loop.

    ``incoming[n]``: the edges into ``n`` from another block, in graph order (exactly the old
    ``[e for e in graph.edges if e.target == n and e.source != n]``). ``failure_sources`` / ``failure_pairs``: the
    sources and ``(source, target)`` pairs of the "on failure" edges. ``deps``: ``_dependency_map(graph)``, read only.
    ``graph`` is the graph it was built from: a function handed an index for another graph builds its own."""

    graph: Any
    incoming: Dict[str, Tuple[Any, ...]]
    failure_sources: FrozenSet[str]
    failure_pairs: FrozenSet[Tuple[str, str]]
    deps: Dict[str, Set[str]]


def edge_index(graph: PlaybookGraph, deps: Optional[Dict[str, Set[str]]] = None) -> EdgeIndex:
    """Build ``graph``'s ``EdgeIndex`` in one pass over its edges (``deps``, when the caller already has it). Pure."""
    incoming: Dict[str, List[Any]] = {}
    failure_sources: Set[str] = set()
    failure_pairs: Set[Tuple[str, str]] = set()
    for edge in graph.edges:
        if edge.target != edge.source:
            incoming.setdefault(edge.target, []).append(edge)
        if getattr(edge, "branch", None) == FAILURE_BRANCH:
            failure_sources.add(edge.source)
            failure_pairs.add((edge.source, edge.target))
    return EdgeIndex(
        graph=graph,
        incoming={target: tuple(found) for target, found in incoming.items()},
        failure_sources=frozenset(failure_sources),
        failure_pairs=frozenset(failure_pairs),
        deps=deps if deps is not None else _dependency_map(graph),
    )


def _index_for(graph: PlaybookGraph, index: Optional[EdgeIndex]) -> EdgeIndex:
    """``index`` when it was built from this very graph, else a fresh one."""
    return index if index is not None and index.graph is graph else edge_index(graph)


def change_ancestors(graph: PlaybookGraph, deps: Optional[Dict[str, Set[str]]] = None) -> Set[str]:
    """CF-8: every block a change block depends on, directly or further up (its NodeRef sources, its for-each list and
    the blocks wired into it, on any branch, ``_dependency_map``): the blocks whose output or outcome can reach an
    endpoint action. An optional binding is refused on any of them (``validate``'s ``optional_reaches_change``) and
    never reads its default there at run time (``_uses_default``), so a default can neither write a change action's
    command nor decide whether one is queued, however many blocks lie between. Pure."""
    deps = deps if deps is not None else _dependency_map(graph)
    risk = {n.id: getattr(REGISTRY.get(n.type), "risk", None) for n in graph.nodes}
    stack = [nid for nid, r in risk.items() if r == "change"]
    seen: Set[str] = set()
    while stack:
        nid = stack.pop()
        for dep in deps.get(nid, ()):
            if dep not in seen:
                seen.add(dep)
                stack.append(dep)
    return seen


#: A source that ran and did not output "false"/block — the "true" branch is taken from it.
_TRUE_STATUSES = ("ok", "empty")
#: Statuses that defer the downstream (skip it for now): a closed branch (blocked/skipped, or a change
#: action that was denied/expired/withdrawn), a change action still ``awaiting_approval`` (R04 — a node
#: wired after it does not run until the decision lands: an approval then resumes it, a deny/expiry settles
#: it skipped with the decision's reason), a Prompt still unanswered (on resume, after the answer, the
#: prompt is "ok" and the downstream is re-run), or a node another worker has claimed and left ``running``
#: (in flight — its data is half-written, so its downstream must wait).
#: R17: a block ``interrupted`` (a write or change stopped mid-way; it may have run) defers its downstream too, until
#: R18 settles it.
#: RB-1: a Join is held only by an *open* incoming source (``_OPEN_STATUSES``) or a deferred skip, never by a settled
#: closure (blocked, a final skip, denied…): those are simply branches not taken, which keeps the Join's OR rule.
_DEFER_STATUSES = _BLOCKING_STATUSES + ("awaiting_approval", "awaiting_prompt", "running", "interrupted")
#: RB-1: the statuses of a block that has not settled yet (still to run, in flight, waiting for a human, or stopped
#: mid-way until R18 settles it). A Join waits while any incoming source is one of these (or a deferred skip), so
#: nothing after a Join runs before a change action's decision or a prompt's answer (R04).
_OPEN_STATUSES = frozenset({"pending", "running", "awaiting_approval", "awaiting_prompt", "interrupted"})

#: The skipped node's summary when a branch closed for an ordinary reason (a false Decision, a blocked or
#: skipped upstream) rather than a decided change action.
_DEFAULT_SKIP = GENERIC_SKIP_SUMMARY
#: Statuses on a NodeRef source that defer the reader (its data is absent or not yet final). Deliberately
#: NO ``blocked``: a false-branch node may read a blocked Decision's real ``value``/``result`` (acceptance 4).
#: CF-8: an *optional* binding whose source has settled without running (``_uses_default``) no longer defers or closes
#: its reader, which reads the binding's default instead; a source still pending (awaiting a human, running,
#: interrupted, or skipped behind one of those) defers it exactly as before.
_NODEREF_DEFER = ("skipped", "awaiting_prompt", "awaiting_approval", "running")
#: Statuses only a *decided* change action reaches; a node after one is skipped with the decision's reason.
_CHANGE_DECIDED = ("denied", "expired", "withdrawn")
#: CF-7: why a block was skipped around an "on failure" path. Fixed texts, never a value.
FAILURE_ROUTED_SKIP = "Skipped: an upstream block failed, so its failure path was taken instead of this one"
FAILURE_NOT_TAKEN_SKIP = "Skipped: on a failure path, and the upstream block did not fail"
#: CF-7: a block with a failure path ended in an error after it may have run (``outputs.result_may_have_run``): its
#: outcome is unknown, so neither path is taken (an approver must never be steered into a second endpoint action).
OUTCOME_UNKNOWN_SKIP = "Skipped: an upstream block may have run but did not confirm it, so neither of its paths ran"
DRY_RUN_FAILURE_SKIP = "Dry run — would run only if an upstream block fails"
#: RB-2: a Decision, Prompt, Join or Sub-playbook block given a for-each is refused (``LOGIC_IN_FOREACH``, nothing runs);
#: every block after it (by an edge, a NodeRef or its for-each list) is skipped with this fixed text, and a Join never
#: counts it as a branch taken.
LOGIC_LOOP_SKIP = "Skipped: a block before it can't run in a for-each"


def _looped_logic(src: str, by_id: Dict[str, Any]) -> bool:
    """RB-2: whether ``src`` is a logic block given a for-each (refused at run time, ``foreach_logic_refusal``). Static:
    a graph without such a block is judged exactly as before."""
    return foreach_logic_refusal(by_id.get(src)) is not None


# --- CF-8: optional bindings read a default when their source didn't run -------------------------------------------
#: The statuses of a source after which an optional binding reads its default: it settled without running (skipped,
#: denied, expired, withdrawn, dismissed) or failed. Each still has to pass ``_uses_default``'s other rules (a final
#: skip, nothing upstream whose outcome is unknown, no ``may_have_run``).
_OPTIONAL_DEFAULT_STATUSES = ("skipped", "error", "denied", "expired", "withdrawn", "dismissed")


class _DefaultMemo:
    """What ``_uses_default`` needs about the whole graph, built lazily once per call over ``results``: the dependency
    map, the blocks that can reach a change block (``change_ancestors``), the skips that are only deferred
    (``runs.deferred_skipped_ids``) and, per source, whether anything in its dependency closure has an unknown outcome.

    ``status_only``: ``results`` were built from statuses alone (``deferred_skips``, ``settled_skip_reasons``), so an
    ``error`` row carries no ``may_have_run`` to read; every ``error`` then counts as an unknown outcome (fail closed),
    and an optional reader of it is judged exactly as before CF-8."""

    def __init__(
        self,
        graph: PlaybookGraph,
        results: Dict[str, NodeResult],
        status_only: bool = False,
        deps: Optional[Dict[str, Set[str]]] = None,
    ) -> None:
        self.graph = graph
        self.results = results
        self.status_only = status_only
        # RB-27: a caller that already has the dependency map (an ``EdgeIndex``) passes it; read only.
        self._deps: Optional[Dict[str, Set[str]]] = deps
        self._deferred: Optional[Set[str]] = None
        self._change_ancestors: Optional[Set[str]] = None
        self._unknown: Dict[str, bool] = {}
        self._expired_prompt: Dict[str, bool] = {}

    @property
    def deps(self) -> Dict[str, Set[str]]:
        if self._deps is None:
            self._deps = _dependency_map(self.graph)
        return self._deps

    @property
    def change_ancestors(self) -> Set[str]:
        if self._change_ancestors is None:
            self._change_ancestors = change_ancestors(self.graph, self.deps)
        return self._change_ancestors

    @property
    def deferred(self) -> Set[str]:
        if self._deferred is None:
            self._deferred = deferred_skipped_ids(self.deps, {nid: r.status for nid, r in self.results.items()})
        return self._deferred

    def unknown_upstream(self, src: str) -> bool:
        """Whether ``src`` or any block it depends on (NodeRefs, for-each lists and edges, transitively) may have run
        without saying so (``outputs.result_may_have_run``; an interrupted or dismissed block that may have run; a
        cancelled one). A default must never stand in for something that may have happened."""
        if src in self._unknown:
            return self._unknown[src]
        seen: Set[str] = set()
        stack = [src]
        found = False
        while stack and not found:
            nid = stack.pop()
            if nid in seen:
                continue
            seen.add(nid)
            r = self.results.get(nid)
            if r is not None and _outcome_unknown(r, self.status_only):
                found = True
                break
            stack.extend(d for d in self.deps.get(nid, ()) if d not in seen)
        self._unknown[src] = found
        return found

    def expired_prompt_upstream(self, src: str) -> bool:
        """PB-5: whether ``src`` is a Prompt that expired unanswered, or a block skipped behind one: walked through
        skipped blocks only (NodeRefs, for-each lists and edges, transitively), so a block that ran, failed or was
        decided on its own stops the walk. A block after an expired prompt never reads a default, however many skipped
        blocks lie between them (``p -> X(skipped) -> Y(optional on X)``, ``p -> Decision -> Y``)."""
        if src in self._expired_prompt:
            return self._expired_prompt[src]
        seen: Set[str] = set()
        stack = [src]
        found = False
        while stack:
            nid = stack.pop()
            if nid in seen:
                continue
            seen.add(nid)
            r = self.results.get(nid)
            if r is None:
                continue
            if r.status == "expired" and is_prompt_type(r.type):
                found = True
                break
            if r.status == "skipped":
                stack.extend(d for d in self.deps.get(nid, ()) if d not in seen)
        self._expired_prompt[src] = found
        return found

    def expired_prompt_skip(self, src: str, r: NodeResult) -> Optional[str]:
        """PB-5: ``PROMPT_EXPIRED_SKIP`` for a reader of ``src`` when ``src`` is skipped for good behind an expired
        prompt (``expired_prompt_upstream``; not a skip only deferred behind a block still open), else ``None``."""
        if r.status != "skipped" or src in self.deferred:
            return None
        return PROMPT_EXPIRED_SKIP if self.expired_prompt_upstream(src) else None


def _outcome_unknown(r: NodeResult, status_only: bool = False) -> bool:
    """CF-8: a result whose side effect may have happened unconfirmed: an error with ``may_have_run``, an interrupted or
    dismissed block that may have run (``runs.block_may_have_run``), or a cancelled one (it may have been mid-run). In a
    status-only view (``status_only``: no data to read ``may_have_run`` from) every error counts, failing closed."""
    if result_may_have_run(r.status, r.data):
        return True
    if status_only and r.status == "error":
        return True
    if r.status in ("interrupted", "dismissed") and block_may_have_run(r.data):
        return True
    return r.status == "cancelled"


def _uses_default(reader, binding: Any, graph: PlaybookGraph, results: Dict[str, NodeResult], memo: Optional[_DefaultMemo] = None) -> bool:
    """CF-8: whether ``reader``'s ``binding`` reads its default instead of its source. True only when all hold:

    1. it is a NodeRef with ``optional`` exactly ``True``;
    2. it doesn't read ``block_status`` / ``block_error`` (optional is a no-op there: they resolve for a block that ran
       or failed, and a block that was skipped or decided still closes the reader);
    3. the reader is not a change block, and no change block depends on it, directly or further down
       (``change_ancestors``). Validation refuses both (``optional_not_allowed_on_change``,
       ``optional_reaches_change``); this is the runtime second check: an endpoint action never runs on a default,
       nor on a command written from one, nor because a Decision read one;
    4. the source has no result (not in the run) or ended in ``_OPTIONAL_DEFAULT_STATUSES``;
    5. a ``skipped`` source is skipped for good, not only deferred behind a block still open (``deferred_skipped_ids``):
       a pending source keeps deferring the reader, and the resume after the decision or answer judges it again;
    6. neither the source nor anything it depends on has an unknown outcome (``_DefaultMemo.unknown_upstream``);
    7. (PB-5) the source is not a Prompt that expired unanswered, nor a block skipped behind one, however far
       (``_DefaultMemo.expired_prompt_upstream``): nothing after an expired prompt runs on a default.

    Otherwise the binding behaves exactly as a non-optional one: optional either substitutes the default or changes
    nothing. Pure."""
    if not isinstance(binding, NodeRef) or binding.optional is not True:
        return False
    if binding.path in BLOCK_META_PATHS:
        return False
    reader_type = REGISTRY.get(getattr(reader, "type", ""))
    if reader_type is None or reader_type.risk == "change":
        return False
    memo = memo if memo is not None else _DefaultMemo(graph, results)
    if getattr(reader, "id", None) in memo.change_ancestors:
        return False
    r = results.get(binding.node)
    if r is None:
        return True
    # PB-5: an expired prompt never feeds a default, directly or through blocks skipped behind it: nothing after a
    # prompt nobody answered reads anything from it.
    if memo.expired_prompt_upstream(binding.node):
        return False
    if r.status not in _OPTIONAL_DEFAULT_STATUSES:
        return False
    if r.status == "skipped" and binding.node in memo.deferred:
        return False
    return not memo.unknown_upstream(binding.node)


def _defaulted_inputs(reader, graph: PlaybookGraph, results: Dict[str, NodeResult], deps: Optional[Dict[str, Set[str]]] = None) -> Set[str]:
    """CF-8: the names of ``reader``'s inputs that read their default (``_uses_default``); empty for a block with no
    optional binding, and always for a change block. ``deps``: the graph's dependency map, when the caller has it. Pure."""
    bindings = getattr(reader, "inputs", None) or {}
    if not any(isinstance(b, NodeRef) and b.optional is True for b in bindings.values()):
        return set()
    memo = _DefaultMemo(graph, results, deps=deps)
    return {name for name, binding in bindings.items() if _uses_default(reader, binding, graph, results, memo)}


def _change_block_reason(result: Optional[NodeResult], is_change: bool = False) -> Optional[str]:
    """The skip summary for a node closed by a *decided* or *failed* change action, or ``None``. Only a
    change action ever reaches ``denied``/``expired``/``withdrawn``, so the reason names the decision
    directly. A change action that was approved and ran but ended in ``error`` (``is_change``) closes its
    downstream too — named as a failure, not the misleading generic 'an upstream condition was not met', so
    a 'containment done' step is never labelled as if a condition simply did not match. A plain ``error`` on
    an ordinary (non-change) upstream is not a change outcome and returns ``None``."""
    if result is None:
        return None
    # R17: a cancelled block, or one interrupted mid-way, closes whatever reads it, whatever its kind.
    if result.status == "cancelled":
        return "Skipped: the run was cancelled"
    # R18: "may have run" unless a restart cut it and it can't have (a read, a dry run's block): ``restart_may_have_run``.
    may_have_run = block_may_have_run(result.data)
    if result.status == "interrupted":
        if shuffle_rules.waiting_for_input(result.status, result.data):
            return shuffle_rules.WAITING_INPUT_SKIP  # SB-15: it waits for an answer in Shuffle, then is judged again
        if may_have_run:
            return "Skipped: an upstream block was interrupted and may have run"
        return "Skipped: an upstream block was interrupted"
    # R18: an interrupted block a person chose not to run again closes what reads it, for good.
    if result.status == "dismissed":
        if may_have_run:
            return "Skipped: an upstream block was interrupted and not re-run (it may have run)"
        return "Skipped: an upstream block was interrupted and not re-run"
    # PB-5: a prompt nobody answered in time closes what follows it, for good.
    if result.status == "expired" and is_prompt_type(result.type):
        return PROMPT_EXPIRED_SKIP
    if result.status in _CHANGE_DECIDED:
        return f"Skipped: the change action was {result.status}"
    if is_change and result.status == "error":
        return "Skipped: the change action failed"
    return None


def _is_change_node(node_id: str, by_id: Dict[str, Any]) -> bool:
    """Is ``node_id`` a change (endpoint-modifying, approval-gated) action?"""
    node = by_id.get(node_id)
    if node is None:
        return False
    nt = REGISTRY.get(node.type)
    return nt is not None and nt.risk == "change"


def _edge_taken(
    branch: Optional[str],
    status: str,
    change_source: bool = False,
    failure_routed: bool = False,
    outcome_unknown: bool = False,
) -> bool:
    """Is the edge from a source with ``status`` taken, given its branch label? In order:

    - ``failure`` (CF-7): taken only when the source ended ``error``, a change action's included (one whose approved run
      errored, or that was refused when queued). Denied, expired, withdrawn, awaiting or interrupted is not a failure,
      nor is an error after which the block may have run (``outcome_unknown``: ``outputs.result_may_have_run``).
    - ``true``: taken when the source ran (a Decision that matched → ``ok``/``empty``).
    - ``false``: taken only when a Decision did NOT match (``blocked``).
    - a plain edge (no branch) out of a source with a failure edge (``failure_routed``) that ended ``error``: NOT taken,
      the failure path replaces the normal one.
    - a plain edge out of a change action (``change_source``): taken only when it actually ran ``ok``/``empty``, so a
      failed, denied, expired or still-awaiting change never lets a 'containment done' step run.
    - any other plain edge: taken unless the source was deferred.

    A source without a failure edge (``failure_routed`` False) gets exactly the rule from before CF-7."""
    if branch == FAILURE_BRANCH:
        return status == "error" and not outcome_unknown
    if branch == "true":
        return status in _TRUE_STATUSES
    if branch == "false":
        return status == "blocked"
    if failure_routed and status == "error":
        return False
    if change_source:
        return status in _TRUE_STATUSES
    return status not in _DEFER_STATUSES


def _unresolved_shuffle_name(graph_node) -> Optional[str]:
    """SH5: what a Shuffle block's still-unresolved ``name:`` reference names, for the dry-run summary: the app or
    workflow name when it is plainly printable (``APP_NAME_SHOWN``), else a fixed phrase; ``None`` for any other block,
    or one whose reference was resolved at launch. SH7b: a ``category:`` reference names the customer's tool for it."""
    if graph_node.type not in shuffle_rules.SHUFFLE_TYPES and graph_node.type not in shuffle_rules.SHUFFLE_RUNS_TYPES:
        return None
    field_name = "app_id" if graph_node.type in shuffle_rules.SHUFFLE_ACTION_TYPES else "workflow_id"
    if field_name == "app_id" and shuffle_rules.is_category_ref((graph_node.inputs or {}).get("app_id")):
        # SH7b: "this customer's EDR tool (Isolate host)", from the fixed category table and the label's plain grammar.
        key = shuffle_rules.category_key(shuffle_rules.category_ref((graph_node.inputs or {}).get("app_id")))
        label = shuffle_rules.label_ref((graph_node.inputs or {}).get("action"))
        if key is None:
            return "this customer's chosen tool"
        tool = f"this customer's {shuffle_rules.category_name(key)} tool"
        return f"{tool} ({shuffle_rules.label_display(key, label)})" if label else tool
    name = shuffle_rules.name_ref((graph_node.inputs or {}).get(field_name))
    if name is None:
        return None
    if shuffle_rules.APP_NAME_SHOWN.fullmatch(name):
        return name
    return "the app" if field_name == "app_id" else "the workflow"


def _branch_skipped(
    graph_node,
    graph: PlaybookGraph,
    results: Dict[str, NodeResult],
    by_id: Dict[str, Any],
    status_only: bool = False,
    *,
    index: Optional[EdgeIndex] = None,
) -> Optional[str]:
    """Should this node be skipped, and why? Returns the skip summary (a decided change action names its
    decision; otherwise the default) or ``None`` to run. Yes if a NodeRef it reads produced no usable
    output, or its incoming edges rule it out. Edge semantics differ by node kind: a normal node needs
    *every* incoming edge taken (AND); a ``join`` needs only *one* (OR-merge), so a Decision's true/false
    branches can reconverge into a shared downstream that runs exactly once.

    CF-7, "on failure" edges (every rule below applies only to a source with a failure edge out, so a graph without
    one is judged exactly as before):

    - A read of an errored source's ``block_status`` / ``block_error``, and any read by a block the source's failure
      edge leads to directly, is allowed (the failure path may read what the block it handles left).
    - Any other block that reads an errored source with a failure path (a NodeRef or its for-each list) is skipped
      with ``FAILURE_ROUTED_SKIP``: it never runs on the empty data of a failed block.
    - A not-taken failure edge whose source ran (ok/empty/blocked) skips with ``FAILURE_NOT_TAKEN_SKIP``; a plain edge
      a failure suppressed skips with ``FAILURE_ROUTED_SKIP``. A decided or failed change action keeps its own reason;
      a source still deferred keeps the generic one (a resume decides it again).
    - A source with a failure path that errored after it may have run (``outputs.result_may_have_run``) takes neither
      path: every block on either (and every other reader of its data) skips with ``OUTCOME_UNKNOWN_SKIP``. Only its
      ``block_status`` (``unknown``) / ``block_error`` may still be read, by a block no edge of it closes.
    - A Join stays an OR-merge: fed by a block's plain and failure edges, it runs either way (but not after an
      unknown outcome, which closes both).

    CF-8: an optional NodeRef whose source settled without running (``_uses_default``: skipped for good, denied, expired,
    withdrawn, dismissed or failed, with nothing upstream whose outcome is unknown) never skips the reader, which reads
    the binding's default. A source still pending defers it as before; an unknown outcome closes it as before; edges,
    for-each lists and Joins are judged exactly as before. ``status_only``: ``results`` were built from statuses alone
    (``deferred_skips``, ``settled_skip_reasons``), so an ``error`` source counts as an unknown outcome for CF-8 (fail
    closed: its optional reader is judged as before CF-8, never as if the block surely didn't run).

    RB-1, a Join waits for every incoming branch to settle: while any incoming source is still open (pending, running,
    awaiting an approval or an answer, interrupted: ``_OPEN_STATUSES``) or is a skip only deferred behind one
    (``runs.deferred_skipped_ids``), the Join is deferred (``_DEFAULT_SKIP``) and judged again on resume. Once every
    source has settled it OR-merges as before: after a deny, expiry or withdraw it runs exactly once through another
    branch that was really taken, or is skipped if none was. A sub-playbook's synthetic ``__exit`` join (``expand.py``)
    is an ordinary Join, so it holds the parent's downstream the same way. Settled closures (a false Decision, a final
    skip, a decided change) never hold a Join: they are branches not taken.

    RB-2, a logic block (Decision, Prompt, Join, Sub-playbook) given a for-each is refused at run time
    (``foreach_logic_refusal``); a block that reads it (a NodeRef or its for-each list) or follows it by a plain edge is
    skipped with ``LOGIC_LOOP_SKIP``, and a Join never counts it as a branch taken. Static: a graph without such a block
    is judged exactly as before.

    RB-27: ``index`` is the graph's ``EdgeIndex`` (built here when not given, or when built from another graph), so a
    caller judging many blocks reads the edges once."""
    index = _index_for(graph, index)
    memo = _DefaultMemo(graph, results, status_only=status_only, deps=index.deps)
    failure_sources = index.failure_sources
    failure_pairs = index.failure_pairs

    def failure_read(src: str, r: NodeResult, path: Optional[str]) -> bool:
        """CF-7: a read of an errored source that its failure path may make (closures skipped)."""
        return r.status == "error" and (path in BLOCK_META_PATHS or (src, graph_node.id) in failure_pairs)

    def failure_routed_away(src: str, r: NodeResult) -> bool:
        """CF-7: the source errored and its author drew a failure path for it: a normal-path reader never runs."""
        return r.status == "error" and src in failure_sources

    def unknown_outcome(src: str, r: NodeResult) -> bool:
        """CF-7: the source has a failure path and errored after it may have run: neither path is taken."""
        return src in failure_sources and result_may_have_run(r.status, r.data)

    # NodeRef data deps: a decided or failed change action closes the reader with the change's reason;
    # otherwise no (or not-yet) data upstream → nothing to run on. A ``blocked`` Decision does NOT defer here
    # — a false-branch node may read its real value (acceptance 4) — nor does an ordinary (non-change) error.
    for binding in (graph_node.inputs or {}).values():
        if isinstance(binding, NodeRef) and binding.node != graph_node.id:
            r = results.get(binding.node)
            if r is not None:
                if _looped_logic(binding.node, by_id):
                    return LOGIC_LOOP_SKIP
                if binding.path in BLOCK_META_PATHS and failure_read(binding.node, r, binding.path):
                    continue
                if unknown_outcome(binding.node, r):
                    return OUTCOME_UNKNOWN_SKIP
                if failure_read(binding.node, r, binding.path):
                    continue
                if _uses_default(graph_node, binding, graph, results, memo):
                    continue
                reason = _change_block_reason(r, _is_change_node(binding.node, by_id)) or memo.expired_prompt_skip(binding.node, r)
                if reason is not None:
                    return reason
                if r.status in _NODEREF_DEFER:
                    return _DEFAULT_SKIP
                if failure_routed_away(binding.node, r):
                    return FAILURE_ROUTED_SKIP
    # A for-each over a deferred list source is deferred too (a decided/failed change action closes it by reason).
    fe = getattr(graph_node, "foreach", None)
    if fe is not None and fe.node != graph_node.id:
        r = results.get(fe.node)
        if r is not None and _looped_logic(fe.node, by_id):
            return LOGIC_LOOP_SKIP
        if r is not None and unknown_outcome(fe.node, r):
            return OUTCOME_UNKNOWN_SKIP
        if r is not None and not failure_read(fe.node, r, fe.path):
            reason = _change_block_reason(r, _is_change_node(fe.node, by_id)) or memo.expired_prompt_skip(fe.node, r)
            if reason is not None:
                return reason
            if r.status in _DEFER_STATUSES:
                return _DEFAULT_SKIP
            if failure_routed_away(fe.node, r):
                return FAILURE_ROUTED_SKIP
    incoming = list(index.incoming.get(graph_node.id, ()))
    # A Join is an OR-merge: it runs when at least one incoming branch was taken, and is skipped only if
    # it has incoming edges and none of them were taken (every branch routed away / was blocked/skipped/decided).
    if graph_node.type == "join":
        # RB-1: wait while any incoming branch is still open (or a skip only deferred behind one), so a Join never runs
        # (and never settles 'ok' for good) before a change action's decision or a prompt's answer on a sibling branch.
        for e in incoming:
            r = results.get(e.source)
            if r is not None and (r.status in _OPEN_STATUSES or (r.status == "skipped" and e.source in memo.deferred)):
                return _DEFAULT_SKIP
        if incoming and not any(
            results.get(e.source) is not None
            and not _looped_logic(e.source, by_id)
            and _edge_taken(
                getattr(e, "branch", None),
                results[e.source].status,
                change_source=_is_change_node(e.source, by_id),
                failure_routed=e.source in failure_sources,
                outcome_unknown=unknown_outcome(e.source, results[e.source]),
            )
            for e in incoming
        ):
            if any(results.get(e.source) is not None and unknown_outcome(e.source, results[e.source]) for e in incoming):
                return OUTCOME_UNKNOWN_SKIP
            if any(results.get(e.source) is not None and _looped_logic(e.source, by_id) for e in incoming):
                return LOGIC_LOOP_SKIP
            return _DEFAULT_SKIP
        return None
    # A normal node needs every incoming edge taken: any not-taken edge (its Decision routed the other way,
    # an upstream node was blocked/skipped, or a change action it follows was denied/expired/failed) skips it
    # — with the change's outcome named when that is what closed the branch.
    for edge in incoming:
        r = results.get(edge.source)
        if r is None:
            continue
        if _looped_logic(edge.source, by_id):
            return LOGIC_LOOP_SKIP
        is_change = _is_change_node(edge.source, by_id)
        branch = getattr(edge, "branch", None)
        routed = edge.source in failure_sources
        unknown = unknown_outcome(edge.source, r)
        if not _edge_taken(branch, r.status, change_source=is_change, failure_routed=routed, outcome_unknown=unknown):
            if unknown:
                return OUTCOME_UNKNOWN_SKIP
            reason = _change_block_reason(r, is_change) or memo.expired_prompt_skip(edge.source, r)
            if reason is not None:
                return reason
            if branch == FAILURE_BRANCH and r.status in ("ok", "empty", "blocked"):
                return FAILURE_NOT_TAKEN_SKIP
            if routed and r.status == "error" and branch != FAILURE_BRANCH:
                return FAILURE_ROUTED_SKIP
            return _DEFAULT_SKIP
    return None


def _dry_run_refusal(graph: PlaybookGraph, node_id: str, node_type: Any, taint: Optional[Dict[str, bool]], scopes: Any) -> Optional[str]:
    """Why a dry run's block would be refused by the real run, or ``None``: the untrusted-command refusal, then the scope
    check. A change/prompt block is exempt from the scope check (a change action is queued for approval, so the launcher
    need not hold its role; a prompt is answered, not scope-gated), matching the real path. Fixed texts naming only input
    names. Shared by the dry run's preview of a block it would run and (CF-7) of one on a failure path. RB-2: a logic
    block given a for-each is refused first (``LOGIC_IN_FOREACH``), as the real run refuses it."""
    looped = foreach_logic_refusal(next((n for n in graph.nodes if n.id == node_id), None))
    if looped is not None:
        return looped
    unsafe = unsafe_command_inputs(graph, node_id, taint)
    if unsafe:
        return f"untrusted data from an upstream block reaches this block's free-text input ({', '.join(sorted(unsafe))})"
    if node_type.risk not in ("change", "prompt") and not (set(node_type.required_scopes) & scopes):
        return "you do not have permission to run this action"
    return None


def _dry_run_skipped(
    graph_node,
    graph: PlaybookGraph,
    results: Dict[str, NodeResult],
    defaulted: Optional[Set[str]] = None,
    *,
    index: Optional[EdgeIndex] = None,
) -> bool:
    """CF-7: whether a dry run previews this block as on a failure path (a dry run never takes a failure edge: nothing
    fails in a preview). A block is skipped when an incoming edge is a failure edge or comes from a block the dry run
    skipped, or it reads a skipped block (a NodeRef or its for-each list). A Join is skipped only when it has incoming
    edges and every one of them is a failure edge or comes from a skipped block. Without a failure edge in the graph
    nothing is ever skipped (a dry run records every other block ``ok``). CF-8: a NodeRef that reads its default
    (``defaulted``, from ``_defaulted_inputs`` when not given) doesn't skip the block, as in the real run. RB-27:
    ``index`` as in ``_branch_skipped``. Pure."""
    index = _index_for(graph, index)

    def skipped(nid: str) -> bool:
        r = results.get(nid)
        return r is not None and r.status == "skipped"

    incoming = list(index.incoming.get(graph_node.id, ()))
    closed = [getattr(e, "branch", None) == FAILURE_BRANCH or skipped(e.source) for e in incoming]
    if graph_node.type == "join":
        return bool(incoming) and all(closed)
    if any(closed):
        return True
    if defaulted is None:
        defaulted = _defaulted_inputs(graph_node, graph, results, deps=index.deps)
    for name, binding in (graph_node.inputs or {}).items():
        if isinstance(binding, NodeRef) and binding.node != graph_node.id and skipped(binding.node) and name not in defaulted:
            return True
    fe = getattr(graph_node, "foreach", None)
    return fe is not None and fe.node != graph_node.id and skipped(fe.node)


#: R17: node states a ``skipped`` node may be deferred behind (never settled for good); ``deferred_skips`` reads them
#: as 'pending'.
_OPEN_FOR_CANCEL = _OPEN_STATUSES


def deferred_skips(graph: PlaybookGraph, statuses: Dict[str, str]) -> Set[str]:
    """The ``skipped`` nodes a cancel settles ``cancelled`` (R17): those only waiting for a resume. A skip is deferred
    when it is behind an open node or another deferred skip (``runs.deferred_skipped_ids``), or when its upstream has
    settled since in its favour, so ``_branch_skipped`` over the rows as they are now would run it (a prompt answered,
    an approved change saved 'ok', just before the cancel and before the resume). A skip whose upstream settled against
    it (a false Decision, a denied change) gives the same reason now and is kept. CF-8: a skip that reads a decided
    change (or another block that didn't run) through an optional binding would now run with its default, so it is
    deferred by the same ``_branch_skipped`` predicate. The view holds statuses only, so an errored source counts as
    one that may have run (``status_only``): a skip closed behind it stays final, never relabelled cancelled. Pure."""

    by_id = {n.id: n for n in graph.nodes}
    deps = _dependency_map(graph)
    index = edge_index(graph, deps)  # RB-27: the edges read once for every block judged below
    deferred: Set[str] = set()
    changed = True
    while changed:
        changed = False
        before = len(deferred)
        deferred |= deferred_skipped_ids(deps, {nid: ("pending" if nid in deferred else st) for nid, st in statuses.items()})
        changed = len(deferred) != before
        view = {
            nid: NodeResult(nid, getattr(by_id.get(nid), "type", ""), "pending" if (nid in deferred or st in _OPEN_FOR_CANCEL) else st)
            for nid, st in statuses.items()
        }
        for nid, st in statuses.items():
            if st != "skipped" or nid in deferred or nid not in by_id:
                continue
            if _branch_skipped(by_id[nid], graph, view, by_id, status_only=True, index=index) is None:
                deferred.add(nid)
                changed = True
    return {nid for nid in deferred if statuses.get(nid) == "skipped"}


def settled_skip_reasons(graph: PlaybookGraph, statuses: Dict[str, str]) -> Dict[str, str]:
    """R47: for a run whose every block has settled, the ``skipped`` blocks a decided or failed change action (or a
    cancelled / interrupted upstream) closed, with the reason ``_branch_skipped`` gives over the rows as they are now,
    as R04's resume would have written it. Blocks closed for an ordinary reason (the generic ``_DEFAULT_SKIP``) are left
    out. Statuses only (``status_only``): an optional reader of an errored change keeps 'the change action failed'.
    Pure."""
    by_id = {n.id: n for n in graph.nodes}
    index = edge_index(graph)  # RB-27
    view = {nid: NodeResult(nid, getattr(by_id.get(nid), "type", ""), st) for nid, st in statuses.items()}
    out: Dict[str, str] = {}
    for nid, st in statuses.items():
        if st != "skipped" or nid not in by_id:
            continue
        reason = _branch_skipped(by_id[nid], graph, view, by_id, status_only=True, index=index)
        if reason and reason != _DEFAULT_SKIP:
            out[nid] = reason
    return out


def resweep_would_run(graph: PlaybookGraph, rows: Any) -> Set[str]:
    """RB-26: the ``skipped`` blocks a re-sweep over these persisted rows would run now: ``_branch_skipped`` over the rows
    seeded exactly as ``execute_run``'s re-sweep seeds them (status, summary, **data**, error) gives no reason to skip.
    Non-empty means a decision settled after the pass that skipped them (an approved change saved 'ok', a deny whose
    optional reader now reads its default…) and the run must not be frozen yet.

    Data-aware on purpose, unlike ``runs._leaves_a_deferred_skip``: that status-only view (``deferred_skips``) reads a
    CF-7 source that errored with ``may_have_run`` as still deferring its failure target, and fails closed when the
    graph snapshot can't be read; either would hold a quiet run 'running' until the reaper interrupts it. Pure."""
    by_id = {n.id: n for n in graph.nodes}
    index = edge_index(graph)  # RB-27
    nodes = list(rows or [])
    results = {
        n.node_id: NodeResult(n.node_id, n.node_type, str(n.status), summary=n.summary or "", data=n.data, error=n.error) for n in nodes
    }
    return {
        nid
        for nid, r in results.items()
        if r.status == "skipped" and nid in by_id and _branch_skipped(by_id[nid], graph, results, by_id, index=index) is None
    }


def _wave_runs_something(
    ready: List[str],
    graph: PlaybookGraph,
    results: Dict[str, NodeResult],
    by_id: Dict[str, Any],
    index: EdgeIndex,
    dry_run: bool,
) -> bool:
    """RB-34: whether a wave holds a block that will do more than settle skipped (``_branch_skipped`` says it runs), so the
    launcher must be re-read before it. A dry run always reads (its previews judge the launcher's scopes); a judgement
    that fails reads too (fail closed). Pure: the wave's blocks see exactly these ``results``."""
    if dry_run:
        return True
    for nid in ready:
        try:
            if _branch_skipped(by_id[nid], graph, results, by_id, index=index) is None:
                return True
        except Exception:
            return True
    return False


async def _persisted_result(run_uuid: str, node_id: str) -> NodeResult:
    """The persisted row's result — returned when a claim failed because another worker owns the node
    (cross-process; in a single process the active executor always wins the claim). Never re-executes."""
    row = await load_node_run(run_uuid, node_id)
    if row is None:
        return NodeResult(node_id, "", "error", error=INTERNAL_FAILURE)
    return NodeResult(row.node_id, row.node_type, row.status, summary=row.summary or "", data=row.data, error=row.error)


async def _skip_claimed_for_halt(run_uuid: str, node_id: str, type_name: str, halt: str) -> NodeResult:
    """RB-34: a claimed block a halt reached before it ran or was queued for a human: saved 'skipped' with the halt's
    text and no start (it never ran), never left 'running'."""
    res = NodeResult(node_id, type_name, "skipped", summary=halt)
    await save_node_result(run_uuid, node_id, res, started=False)
    return res


async def _unqueue_for_halt(run_uuid: str, node_id: str, type_name: str, from_status: str, halt: str) -> NodeResult:
    """RB-34: check after act. A halt that landed while a block was being queued for a human (``from_status``) takes the
    fresh queue back: the row is settled 'skipped' with the halt's text, so a halted run never leaves a new approval or
    question behind. A row someone already claimed or decided keeps it (the persisted row is returned)."""
    if await skip_queued_node(run_uuid, node_id, from_status, halt):
        return NodeResult(node_id, type_name, "skipped", summary=halt)
    return await _persisted_result(run_uuid, node_id)


async def _refresh_frozen_ok_count(run_uuid: str) -> None:
    """RB-5: refresh the ``ok_count`` of a frozen run (cancelled, interrupted or failed) from its rows, and do nothing
    to a run in any other status: unlike ``_finalize_from_rows`` it never writes a run status, so a block saving after
    its executor crashed can't finalize the run before the crash handler fails it. Never raises. RB-36: statuses only
    (``load_run_light``), never a block's data."""
    try:
        loaded = await load_run_light(run_uuid, reap=False)
        if loaded is None:
            return
        row_status = str(loaded["run"].status)
        if row_status not in ("cancelled", "interrupted", "failed"):
            return
        ok = sum(1 for n in loaded["nodes"] if str(n.status) == "ok")
        await refresh_cancelled_ok_count(run_uuid, ok, status=row_status)
    except Exception as exc:
        logger.warning(f"Response Builder run {run_uuid}: ok_count not refreshed ({exception_chain_names(exc)})")


async def _finalize_from_rows(
    run_uuid: str,
    *,
    judged: Optional[Dict[str, str]] = None,
    graph: Optional[PlaybookGraph] = None,
) -> None:
    """Finalize a run from its persisted node rows — the single compute-from-rows path (R02), so the run is
    never 'completed' while a node is still pending/running and a decided node's status is never regressed.
    Raises rather than swallowing a ``finalize_run`` failure (the template harness asserts the crash).

    RB-26 backstop, only for the executor's own finalize (``judged``: the statuses its last pass saw, and the ``graph``
    it ran): a terminal status is never written when a row settled after that pass and a re-sweep over the rows would
    still run a skipped block (``resweep_would_run``): a decision that wasn't folded into this executor (a Shuffle
    outcome, or a decision from another process) is about to resume the run. The run is kept 'running' (heartbeat
    stamped, no ``completed_at``) for that resume to finish; if none comes, R18's reaper settles it 'interrupted' after
    ``stale_run_minutes`` and a person resumes it. Every other caller (no ``judged``) finalizes as before.

    RB-36: it reads the blocks' statuses only (``load_run_light``), since it runs under the run's flight lock: never
    every block's stored data. Only the backstop's rare branch (a terminal status, after a row changed) reads the full
    rows, once, for ``resweep_would_run``, which judges by data too."""
    loaded = await load_run_light(run_uuid)
    if loaded is None:
        return
    statuses = [str(n.status) for n in loaded["nodes"]]
    ok = sum(1 for s in statuses if s == "ok")
    row_status = str(loaded["run"].status)
    if row_status in ("cancelled", "interrupted", "failed"):
        # R17: a cancelled run is frozen, but its ok_count still follows the blocks that settled after the cancel.
        # R18: so is an interrupted one, until a person resumes it or settles its blocks. RB-5: and a run the engine
        # crashed on, whose in-flight blocks may save their result after the crash.
        await refresh_cancelled_ok_count(run_uuid, ok, status=row_status)
        return
    target = compute_run_status(statuses)
    if judged is not None and graph is not None and target in TERMINAL_RUN_STATUSES and not getattr(loaded["run"], "dry_run", False):
        changed = any(str(n.status) != judged.get(n.node_id) for n in loaded["nodes"] if n.node_id in judged)
        if changed:
            full = await load_run(run_uuid, reap=False)
            would_run = resweep_would_run(graph, (full or {}).get("nodes", []))
            if would_run:
                logger.warning(
                    f"Response Builder run {run_uuid}: not finalized, {len(would_run)} skipped block(s) a resume would still run",
                )
                await mark_run_running(run_uuid)
                return
    await finalize_run(run_uuid, target, ok)


async def execute_run(
    run_uuid: str,
    graph: PlaybookGraph,
    entities: Dict[str, str],
    user: User,
    customer_code: Optional[str],
    dry_run: bool,
    alert_id: Optional[int] = None,
    session_factory: Optional[Callable[[], object]] = None,
    seed_results: Optional[Dict[str, NodeResult]] = None,
    seed_attempts: Optional[Dict[str, int]] = None,
    lookup_limit: Optional[int] = None,
) -> Dict[str, NodeResult]:
    """Run the graph in topological waves, persisting each node's status/result as it goes. On a resume
    (``seed_results``), already-settled nodes are kept and only pending/skipped nodes are (re-)run.
    ``seed_attempts`` (R18) are the blocks' earlier attempts (``attempt``), charged to the write budget.
    ``lookup_limit`` (RB-7) is the run's indicator-lookup limit as launched (stored with the run); ``None`` reads it now.

    Single-flight (R02): at most one ``execute_run`` sweeps a given run. A resume of an already-active run
    only flags it (``_RESUME_REQUESTED``) and the active executor re-sweeps the persisted rows; it never
    starts a second executor. The run is finalized once, from the persisted rows (``_finalize_from_rows``).

    RB-8: at most ``max_parallel_blocks()`` of the run's blocks execute at once, ``_user_cap()``'s limit across the
    launcher's runs and ``_block_cap()``'s across every run of the process; a for-each runs its items one after another
    inside its block's one slot. A write or change the engine stops waiting for stays charged to the launcher's and the
    process's caps until it finishes. A cancel or a crash wakes the blocks queued for a slot (``_STOP_EVENTS``): they
    start nothing and take no slot.

    RB-28: a folded re-sweep re-reads the launcher first (``_resweep_launcher``) and runs as that fresh account (its
    current role and scopes). An account gone or disabled since: its open blocks settle skipped
    (``LAUNCHER_SKIP_SUMMARY``) and the run closes, nothing claimed. One that can't be read: the executor stops without
    running anything, and the reaper or a person's resume takes over.

    RB-34: the launcher is also re-read before every wave (but the first of a fresh launch, and the first after a folded
    re-read), and the wave runs as that fresh account; gone or disabled, the pass halts. A read that fails is tried again
    (``LAUNCHER_READ_RETRY_SECONDS``); still unreadable, nothing more is claimed and the run is settled 'interrupted' at
    once (``_interrupt_unreadable``) for a person's Resume. Nothing else writes ``skip_pending_nodes`` on a run while its
    executor is active: a caller that finds the launcher inactive or the endpoint mode changed signals the active executor
    instead (``_halt_active``, ``_HALTS``), which stops claiming (before each wave, before and after a block's claim,
    before and after a block is queued for a human, before each for-each item) and closes the run itself
    (``_close_halted``).
    """
    scopes = user_scopes(user)
    factory = session_factory or AsyncSessionLocal
    by_id = {n.id: n for n in graph.nodes}
    deps = _dependency_map(graph)
    # RB-27: the edges read once for the whole run (``graph`` is never rebound below), not once per block per wave.
    edges_index = edge_index(graph, deps)
    # Command-injection safety (§1.1): which node outputs are untrusted (fetched/endpoint-reported), so a
    # change action whose command binds to such data is refused, and the approval card can show provenance.
    taint = compute_output_taint(graph)
    # Block names (display only) for the approval card's provenance: which named block supplied a value.
    block_names = names_by_id(graph.nodes)
    # The last pass's write budget, for its write audit (R16).
    pass_state: Dict[str, Any] = {}
    # R18: each block's earlier attempts (run again after an interruption), charged to the write budget.
    attempts: Dict[str, int] = dict(seed_attempts or {})
    # RB-8: at most this many of the run's blocks at once, shared by every pass of this executor.
    run_slots = SlotCap(max_parallel_blocks())
    # RB-8: set by a cancel or a crash (``_signal_stop``), so the blocks queued for a slot leave at once. RB-34: and by a
    # halt (``_halt_active``), after which this executor always leaves at the end of its pass.
    stop_event = asyncio.Event()
    # RB-34: the run row the between-wave launcher check reads the launcher from (read once: its creator and launcher
    # stamp never change during a run), and whether the next wave is exempt from that check (the first wave of a fresh
    # launch, which the launch itself authorized, and the first wave after a folded re-sweep's own re-read).
    launcher_row: Dict[str, Any] = {}
    pass_state["launcher_fresh"] = seed_results is None

    async def _one_pass(seed: Dict[str, NodeResult]) -> Dict[str, NodeResult]:
        # RB-34: the between-wave launcher check rebinds the account the pass runs as.
        nonlocal user, scopes
        # Keep settled seeded nodes (never re-run a node that already executed, or one another worker left
        # 'running' — side effects); pending/skipped nodes are re-evaluated so an answered prompt's
        # downstream can proceed.
        results: Dict[str, NodeResult] = {nid: r for nid, r in (seed or {}).items() if r.status not in _RERUN_STATUSES}
        # The customer-visible comment budget (section 1.5) and the per-run write budget (R16) for this pass, seeded
        # from the settled nodes. Checked and taken synchronously before each write, so concurrent nodes of a wave
        # can't both take the last slot.
        # RB-36: the run's stored-result budget for this pass, seeded from what its rows already store.
        result_budget = RunResultBudget(await _seed_result_bytes(run_uuid))
        budget = _WriteBudget(results, by_id, attempts, lookup_limit=lookup_limit)
        pass_state["budget"] = budget

        async def run_one(graph_node) -> NodeResult:
            # Claim the node first (pending/skipped → running): exactly one worker ever executes it, so a
            # concurrent resume can't run it twice. A lost claim means another worker owns it — return the
            # persisted row and execute nothing. Every path below now runs on a 'running' row, which the
            # guarded save/mark writes require.
            # R17: a cancelled run starts nothing more (the claim would refuse too: its check-after-act). RB-5: nor
            # does a run whose engine crashed while this block of its last wave hadn't started yet.
            if _stopping(run_uuid):
                return await _persisted_result(run_uuid, graph_node.id)
            # RB-34: a halted run claims nothing more; the row stays 'pending' and the halt's close skips it.
            halt = _halted(run_uuid)
            if halt is not None:
                return NodeResult(graph_node.id, graph_node.type, "skipped", summary=halt)
            # RB-8: wait for one of the run's slots, then one of the launcher's, then one of the process's (always in that
            # order, and no slot holder ever waits on another block, so even caps of 1 can't deadlock). The slots are taken
            # before the claim: a queued block is still a 'pending' row that nothing owns (``_OWNED_NODES``) or registers
            # (``_NODE_TASKS``), so a cancel (``cancel_run_rows``) or a crash (``fail_run_rows``) settles it like any
            # pending block, and it never counts as in flight (R17, RB-5). A cancel or a crash also wakes it
            # (``stop_event``): it leaves at once, holding no slot and reading nothing, with a stopped block's result (its
            # row is the cancel's or the crash's to settle, and the run is finalized from the rows).
            held = await _take_block_slots(run_uuid, graph_node.id, run_slots, user, stop_event)
            if held is None or _stopping(run_uuid) or run_uuid in _HALTS:
                if held is not None:
                    _release_block_slots(held)
                halt = _halted(run_uuid)
                if halt is not None and not _stopping(run_uuid):
                    # RB-34: halted while it waited for a slot: nothing claimed, the halt's close skips the row.
                    return NodeResult(graph_node.id, graph_node.type, "skipped", summary=halt)
                return _cancelled_result(
                    graph_node.id,
                    graph_node.type,
                    REGISTRY.get(graph_node.type),
                    started=False,
                    crashed=run_uuid in _CRASHED,
                )
            token = CURRENT_LEASE.set(BlockLease(tuple(held[1:])))
            try:
                # R17: owned from before the claim until the result is saved, so a cancel never settles it as an orphan.
                _own(run_uuid, graph_node.id)
                try:
                    if not await claim_node_for_execution(run_uuid, graph_node.id):
                        return await _persisted_result(run_uuid, graph_node.id)
                    # RB-34: check after act. A halt that landed during the claim's await runs nothing: the claimed row
                    # is settled skipped with the halt's text (it never ran), never left 'running'.
                    halt = _halted(run_uuid)
                    if halt is not None:
                        res = NodeResult(graph_node.id, graph_node.type, "skipped", summary=halt)
                        await save_node_result(run_uuid, graph_node.id, res, started=False)
                        return res
                    res = await run_claimed(graph_node)
                finally:
                    _disown(run_uuid, graph_node.id)
                if run_uuid not in _ACTIVE:
                    # RB-5: this block outlived its executor (the engine crashed while it ran, and ``gather`` left it
                    # running): a frozen run's ok_count follows the result it just saved. Never a finalize.
                    await _refresh_frozen_ok_count(run_uuid)
                return res
            except Exception:
                # RB-5/RB-8: an exception out of a block crashes the engine (``gather`` → ``execute_run``'s handler).
                # The run is marked stopping before this block's slots are given back, so a sibling granted one of them
                # starts nothing (the handler marks it too; ``_settle_crash_or_fail`` clears it).
                _CRASHED.add(run_uuid)
                _signal_stop(run_uuid)
                raise
            finally:
                CURRENT_LEASE.reset(token)
                _release_block_slots(held)

        async def run_claimed(graph_node) -> NodeResult:
            # The node is claimed 'running' by this executor (``run_one``).
            node_type = REGISTRY.get(graph_node.type)
            if node_type is None:
                res = NodeResult(graph_node.id, graph_node.type, "error", error="Unknown node type")
                await save_node_result(run_uuid, graph_node.id, res)
                return res
            # CF-8: the optional bindings whose source didn't run read their default, in the run and its preview alike.
            defaulted = _defaulted_inputs(graph_node, graph, results, deps=deps)
            # A node whose branch was not taken (a decision routed the other way, or an upstream node was
            # blocked/skipped) is skipped — branch-aware so true/false edges route to different paths.
            if not dry_run:
                skip_reason = _branch_skipped(graph_node, graph, results, by_id, index=edges_index)
                if skip_reason is not None:
                    res = NodeResult(graph_node.id, graph_node.type, "skipped", summary=skip_reason)
                    await save_node_result(run_uuid, graph_node.id, res, started=False)  # R48: it never ran
                    return res
            elif _dry_run_skipped(graph_node, graph, results, defaulted, index=edges_index):
                # CF-7: a dry run never takes a failure edge; the blocks on a failure path are previewed as skipped, and
                # still say when the real run would refuse them (an untrusted command input, a missing scope), so the
                # analyst learns it before an upstream failure triggers that path mid-incident.
                refusal = _dry_run_refusal(graph, graph_node.id, node_type, taint, scopes)
                skipped_data: Dict[str, Any] = {"dry_run": True, "failure_path": True}
                skipped_summary = DRY_RUN_FAILURE_SKIP
                if refusal is not None:
                    skipped_data["would_refuse"] = refusal
                    skipped_summary = f"{DRY_RUN_FAILURE_SKIP}; would be refused: {refusal}"
                res = NodeResult(graph_node.id, graph_node.type, "skipped", summary=skipped_summary, data=skipped_data)
                await save_node_result(run_uuid, graph_node.id, res, started=False)
                return res
            resolved = _resolve_inputs(graph_node.inputs, entities, results, defaulted=defaulted)
            # R21: what this block is called with and where each value came from, stored with every result it saves below
            # (a for-each block's item inputs: the list of what each item ran with, filled in once its items ran).
            item_names = node_io.item_input_names(graph_node) if getattr(graph_node, "foreach", None) is not None else []
            no_items = {n: None for n in item_names}  # None until an item runs (a refusal or a dry run attempts none)
            io = _node_io(
                graph,
                graph_node.id,
                {**resolved, **no_items},
                taint,
                f"run {run_uuid} node {graph_node.id}",
                defaulted,
            )
            if dry_run:
                # Honest preview: apply the same untrusted-command refusal and scope check the real run would,
                # so a node that would be refused reports "would be refused: …" instead of "would execute".
                # A change/prompt node is exempt from the scope check — a change action is queued for approval
                # (the launcher need not hold its role) and a prompt is answered, not scope-gated — matching the
                # real path. The run still succeeds as a preview, so the status stays "ok".
                reason = _dry_run_refusal(graph, graph_node.id, node_type, taint, scopes)
                summary = "Dry run — would execute" if reason is None else f"Dry run — would be refused: {reason}"
                # SH5: a dry run reads only the cached Shuffle catalogue; a ``name:`` reference it couldn't resolve (nothing
                # cached yet) is said, so the preview never promises a run the launch may refuse (``shuffle_app_missing``).
                unresolved = _unresolved_shuffle_name(graph_node)
                if reason is None and unresolved is not None:
                    summary = (
                        f"Dry run — would execute if {unresolved} is found in this customer's Shuffle "
                        "(not checked: Shuffle not read yet)"
                    )
                item_limit = shuffle_rules.foreach_item_limit(graph_node.type)
                if reason is None and item_limit is not None and getattr(graph_node, "foreach", None) is not None:
                    # SB-7 / SB-9: nothing is sent; the preview says how the run would go through the list.
                    summary = f"{summary}; would run once per item, at most {item_limit}"
                    if graph_node.type in shuffle_rules.SHUFFLE_DATASTORE_TYPES and _is_write(node_type):
                        # SB-9: other write blocks of the run can cut this loop, or be cut by it.
                        summary = f"{summary}; each item is one of the run's {MAX_WRITE_ACTIONS_PER_RUN} writes"
                # RB-7: an indicator lookup is one of the run's lookups (each for-each item one); nothing is taken here.
                lookup_limit: Optional[int] = None
                if reason is None and is_indicator_lookup(node_type):
                    lookup_limit = budget.lookup_limit
                    if getattr(graph_node, "foreach", None) is not None:
                        summary = (
                            f"{summary}; would run once per item, at most {MAX_FOREACH_ITEMS}; "
                            f"each item is one of the run's {lookup_limit} indicator lookups"
                        )
                    else:
                        summary = f"{summary}; one of the run's {lookup_limit} indicator lookups"
                # R21: the data copy of the inputs is the stored one (named secrets replaced whole, values capped), so the
                # two never disagree; the old per-value redaction only when the inputs couldn't be built.
                shown = (io or {}).get("resolved_inputs")
                if not isinstance(shown, dict):
                    shown = {k: redact_secrets(v) for k, v in resolved.items()}
                data = {"resolved_inputs": dict(shown), "dry_run": True}
                if defaulted:
                    data["defaulted_inputs"] = sorted(defaulted)
                if reason is not None:
                    data["would_refuse"] = reason
                if unresolved is not None:
                    data["shuffle_unchecked"] = True
                if lookup_limit is not None:
                    data["indicator_lookup_limit"] = lookup_limit
                res = NodeResult(graph_node.id, graph_node.type, "ok", summary=summary, data=data)
                await save_node_result(run_uuid, graph_node.id, res, io=io)
                return res
            # RB-2 backstop: a Decision, Prompt, Join or Sub-playbook block given a for-each (an old snapshot, a resume, a
            # graph validation never saw) is refused before anything happens: no item is judged, no question is asked.
            # Validation refuses it first (``logic_in_foreach``); its downstream is skipped with ``LOGIC_LOOP_SKIP``.
            looped_refusal = foreach_logic_refusal(graph_node)
            if looped_refusal is not None:
                res = NodeResult(graph_node.id, graph_node.type, "error", error=looped_refusal)
                await save_node_result(run_uuid, graph_node.id, res, io=io)
                return res
            # SOAR Prompt: pause and ask the analyst. Recorded awaiting the answer; the downstream is deferred
            # (skipped) until the analyst responds, then resume_run re-runs it with the answer available.
            if node_type.risk == "prompt":
                question = (resolved.get("question") or "Continue?").strip() or "Continue?"
                options = prompt_options(resolved.get("options", ""))
                # RB-34: a halted run asks nothing more: checked with no await before the queueing write, and again
                # after it (a halt that landed during the write takes the question back).
                halt = _halted(run_uuid)
                if halt is not None:
                    return await _skip_claimed_for_halt(run_uuid, graph_node.id, graph_node.type, halt)
                if not await mark_node_prompting(run_uuid, graph_node.id, question, options):
                    # R17: the run was cancelled meanwhile (the row now reads 'cancelled'), or another worker owns it.
                    return await _persisted_result(run_uuid, graph_node.id)
                halt = _halted(run_uuid)
                if halt is not None:
                    return await _unqueue_for_halt(run_uuid, graph_node.id, graph_node.type, "awaiting_prompt", halt)
                return NodeResult(
                    graph_node.id,
                    graph_node.type,
                    "awaiting_prompt",
                    summary=f"Waiting for an answer: {question}",
                    data={"question": question, "options": options},
                )
            # Which of this node's inputs carry untrusted (fetched/endpoint) data — a free-text write-back
            # escapes those so they render literally in a customer-visible comment (§1.5).
            untrusted = frozenset(untrusted_input_sources(graph, graph_node.id, taint))
            # A block that runs inline (no approval) but has a free-text command surface — the read-only collect
            # block's artifact and parameters — is refused when fetched data reaches it, for-each items included.
            # Change nodes are checked below, before they are queued for approval.
            if node_type.risk != "change":
                unsafe_inline = unsafe_command_inputs(graph, graph_node.id, taint)
                if unsafe_inline:
                    names = ", ".join(sorted(unsafe_inline))
                    res = NodeResult(
                        graph_node.id,
                        graph_node.type,
                        "error",
                        error=_datastore_untrusted_error(graph_node.type, unsafe_inline, _file_shuffle_refusal(graph, graph_node, taint))
                        or (
                            f"Refused for safety: untrusted data from an upstream block reaches this block's "
                            f"free-text input ({names}). Bind it to a literal or an alert entity, not to fetched "
                            f"data (intel, events, comments, collections)."
                        ),
                        data={"unsafe_inputs": unsafe_inline},
                    )
                    await save_node_result(run_uuid, graph_node.id, res, io=io)
                    return res
            # SB-26B: a Shuffle file read whose id comes straight from a Shuffle block of this run (the one fetched source it
            # takes, ``file_id_source``) reads it only when that block ended ``ok`` in this run; else nothing is asked, and
            # nothing is counted.
            # CF-8: an optional binding whose source didn't run reads its (typed, trusted) default: no source to check, and
            # none recorded.
            file_from = None
            if graph_node.type in shuffle_rules.SHUFFLE_FILE_TYPES and "file_id" not in defaulted:
                file_from = file_id_source(graph, graph_node, "file_id", taint)
            if file_from is not None:
                supplier = results.get(file_from)
                if supplier is None or supplier.status != "ok":
                    res = NodeResult(
                        graph_node.id,
                        graph_node.type,
                        "error",
                        error=shuffle_rules.FILE_ID_SOURCE_REFUSED,
                        data={"file_id_from": file_from},
                    )
                    await save_node_result(run_uuid, graph_node.id, res, io=io)
                    return res
            # SOAR for-each: run this node once per item of an upstream list, its ItemRef inputs reading
            # each item. A change action is refused here — it would bypass the per-item approval gate.
            if getattr(graph_node, "foreach", None) is not None:
                if node_type.risk == "change":
                    res = NodeResult(
                        graph_node.id,
                        graph_node.type,
                        "error",
                        error="A change action can't run in a for-each (it needs per-item approval)",
                    )
                    await save_node_result(run_uuid, graph_node.id, res, io=io)
                    return res
                # SB-7: of the Shuffle app-run blocks only a read runs once per item (an old snapshot or a resume that
                # validation never saw is refused here too, before any item is sent).
                is_shuffle = graph_node.type in shuffle_rules.SHUFFLE_TYPES
                if is_shuffle and graph_node.type not in shuffle_rules.SHUFFLE_FOREACH_TYPES:
                    res = NodeResult(graph_node.id, graph_node.type, "error", error=shuffle_rules.FOREACH_NOT_READ)
                    await save_node_result(run_uuid, graph_node.id, res, io=io)
                    return res
                if graph_node.type in shuffle_rules.SHUFFLE_RUNS_TYPES:
                    # SB-6: a Recent-runs listing reads one workflow chosen by a typed input: never once per item.
                    res = NodeResult(graph_node.id, graph_node.type, "error", error=shuffle_rules.RUNS_NOT_IN_FOREACH)
                    await save_node_result(run_uuid, graph_node.id, res, io=io)
                    return res
                if graph_node.type in shuffle_rules.SHUFFLE_FILE_TYPES:
                    # SB-26: a Shuffle file read reads one file the analyst chose (never fetched data): never once per item.
                    res = NodeResult(graph_node.id, graph_node.type, "error", error=shuffle_rules.FILE_NOT_IN_FOREACH)
                    await save_node_result(run_uuid, graph_node.id, res, io=io)
                    return res
                if graph_node.type == shuffle_rules.DATASTORE_TYPE["read"] and (
                    shuffle_rules.datastore_list_mode(resolved.get("mode"))
                    or isinstance((graph_node.inputs or {}).get("mode"), (NodeRef, ItemRef))
                ):
                    # SB-9: a category listing reads the same keys for every item (and a mode an item could pick is never
                    # valid): an old snapshot or a resume validation never saw is refused here, before any item is sent.
                    res = NodeResult(graph_node.id, graph_node.type, "error", error=shuffle_rules.DATASTORE_LIST_NOT_IN_FOREACH)
                    await save_node_result(run_uuid, graph_node.id, res, io=io)
                    return res
                if not datastore_reads_item(graph_node.type, graph_node.inputs or {}):
                    # SB-9: no entry input reads the item, so every item would make the same call (a write spending the
                    # run's write budget on one entry): refused before any item is sent, as validation does.
                    res = NodeResult(graph_node.id, graph_node.type, "error", error=shuffle_rules.DATASTORE_SAME_EVERY_ITEM)
                    await save_node_result(run_uuid, graph_node.id, res, io=io)
                    return res
                if not (set(node_type.required_scopes) & scopes):
                    res = NodeResult(graph_node.id, graph_node.type, "error", error=SCOPE_REFUSAL)
                    await save_node_result(run_uuid, graph_node.id, res, io=io)
                    return res
                # The claim already set the node 'running' + started_at.
                the_list = _resolve_list(graph_node.foreach, results)
                # SB-7: a Shuffle block runs over at most MAX_SHUFFLE_FOREACH_ITEMS items, one after another; every count
                # of items left (a cap, a stop, a cancel) is of those, and a longer list's cut is said on its own.
                # SB-9: a datastore block is bounded the same way (MAX_DATASTORE_FOREACH_ITEMS, its own stop set), but its
                # items make no Shuffle app run: only ``is_shuffle`` takes one.
                is_datastore = graph_node.type in shuffle_rules.SHUFFLE_DATASTORE_TYPES
                bounded = is_shuffle or is_datastore
                limit = shuffle_rules.foreach_item_limit(graph_node.type) or MAX_FOREACH_ITEMS
                to_run = the_list[:limit]
                span = len(to_run) if bounded else len(the_list)
                stop_reason: Optional[str] = None  # SB-7: an item's error that would be every later item's too
                stop_kind: Optional[str] = None  # RB-7: its class, when a (non-bounded) loop stopped on it
                stop_left = 0
                item_results: List[NodeResult] = []
                item_values: Dict[str, List[str]] = {n: [] for n in item_names}  # R21: what each item that ran was called with
                where = f"run {run_uuid} node {graph_node.id}"
                failures: Counter = Counter()
                ran = 0  # items actually run (a cap's note is not one)
                run_cases = run_created_case_ids(results)
                stop_exc: Optional[Exception] = None
                cap_note: Optional[str] = None  # a per-run cap's full text, when one stopped the loop
                cap_stop: Optional[str] = None  # the same, worded for the block's summary
                cap_unsent: Optional[str] = None  # the same, for a bounded block's ``runs`` rows it left unsent
                # R17: items a cancel left unrun, and the circuit breaker (an item that timed out, was interrupted or
                # cancelled stops the loop, so a hung service is asked once, not once per item).
                cancel_left: Optional[int] = None
                breaker: Optional[str] = None
                left_after = 0
                halted_before_items: Optional[str] = None
                # RB-34: a halt that stopped the loop after its first item, and the items it left. Kept apart from SB-7's
                # ``stop_reason`` (an item's own answer every later item would meet): a halt never stands in for what the
                # items that ran met, and it is worded as a stop, never as its whole skip sentence.
                halt_stop: Optional[str] = None
                halt_left = 0
                try:
                    for index, item in enumerate(to_run):
                        if _stopping(run_uuid):
                            cancel_left = span - index
                            break
                        halt = _halted(run_uuid)
                        if halt is not None:
                            # RB-34: a halt stops the loop between items (the item running finishes): the items left
                            # say why, as any loop stop does. Before the first item nothing ran at all.
                            if index == 0:
                                halted_before_items = halt
                            else:
                                halt_stop = halt
                                halt_left = span - index
                            break
                        if is_shuffle:
                            # SB-7: each item is one of the run's Shuffle app runs; once they are spent nothing more is
                            # sent (the cap's note says so; it is not a write, so the write audit never counts it).
                            shuffle_refusal = budget.take_shuffle()
                            if shuffle_refusal is not None:
                                left = span - index
                                cap_stop = (
                                    f"stopped at the per-run limit of {shuffle_rules.MAX_SHUFFLE_BLOCKS_PER_RUN} Shuffle app runs, "
                                    f"{left} item(s) not sent"
                                )
                                cap_note = f"{shuffle_refusal} — {left} item(s) not sent"
                                cap_unsent = shuffle_rules.RUN_CAP_REACHED
                                break
                        # RB-7: each item of an indicator lookup is one of the run's lookups; once they are spent nothing
                        # more is sent (the cap's note says so; it is not a write, so the write audit never counts it).
                        lookup_refusal = budget.take_lookup(graph_node.type)
                        if lookup_refusal is not None:
                            left = span - index
                            cap_stop = f"stopped at the per-run limit of {budget.lookup_limit} indicator lookups, {left} item(s) not sent"
                            cap_note = f"{lookup_refusal} — {left} item(s) not sent"
                            cap_unsent = lookup_refusal
                            break
                        refusal = budget.take(graph_node.type, node_type)
                        if refusal is not None:
                            if is_shuffle:
                                budget.shuffle_runs -= 1  # the app run just taken is not made
                            if is_indicator_lookup(node_type) and budget.lookups > 0:
                                budget.lookups -= 1  # RB-7: nor the lookup just taken
                            left = span - index
                            budget.refuse_rest(graph_node.type, left)
                            if refusal == _COMMENT_CAP_ERROR:
                                noun = "not posted"
                                cap_stop = f"stopped at the per-run limit of {MAX_COMMENT_WRITES_PER_RUN} comments, {left} item(s) {noun}"
                            else:
                                # SB-9: a bounded (datastore) loop's unsent rows read "Not sent", so its summary and
                                # cap note say the same, never "not run".
                                noun = "not sent" if bounded else "not run"
                                cap_stop = f"stopped at the per-run limit of {MAX_WRITE_ACTIONS_PER_RUN} writes, {left} item(s) {noun}"
                                cap_unsent = _WRITE_CAP_NOT_SENT
                                if bounded and refusal == _WRITE_CAP_ERROR:
                                    refusal = _WRITE_CAP_NOT_SENT
                            cap_note = f"{refusal} — {left} item(s) {noun}"
                            break
                        per = _resolve_inputs(graph_node.inputs, entities, results, item=item, defaulted=defaulted)

                        # R16: a fresh session per item — an item whose write fails (an IntegrityError leaves its
                        # session needing a rollback) is rolled back when its own session closes, never poisoning
                        # the items after it. R17: the block's inner task owns that session (a write the engine
                        # stopped waiting for keeps it until it finishes); a close failure is counted as "session close".
                        # SB-7: a Shuffle item records its run on the block's row under its index (bound now, per item).
                        def item_ctx(
                            session,
                            _cases=run_cases,
                            _ref=((run_uuid, graph_node.id) if is_shuffle else None),
                            _idx=(index if is_shuffle else None),
                        ) -> NodeContext:
                            return NodeContext(
                                user=user,
                                session=session,
                                customer_code=customer_code,
                                alert_id=alert_id,
                                untrusted_inputs=untrusted,
                                run_case_ids=_cases,
                                node_ref=_ref,
                                item_index=_idx,
                            )

                        try:
                            # Fail open per item: each failure gets its fixed text and is counted, then logged once below.
                            r = await _run_node(
                                node_type,
                                None,
                                per,
                                node_id="",
                                type_name=graph_node.type,
                                where=where,
                                counter=failures,
                                run_uuid=run_uuid,
                                session_factory=factory,
                                make_ctx=item_ctx,
                                detach_key=(run_uuid, graph_node.id),
                                # RB-29: a native item is bounded as Shuffle bounds a result (64 KiB); a Shuffle or
                                # datastore item is bounded already (SB-16, SB-9), so it keeps the block's cap.
                                result_cap=RESULT_BLOCK_BYTES if bounded else RESULT_ITEM_BYTES,
                            )
                        except Exception as exc:  # the item's session couldn't open: stop here, the rest never run
                            stop_exc = exc
                            break
                        if r.status == "cancelled" and r.summary == _NOT_STARTED_SUMMARY:
                            # Stopped by a cancel before it began: not an item run, and its write slot is given back.
                            budget.give_back(graph_node.type, node_type)
                            cancel_left = span - index
                            break
                        budget.record(graph_node.type, node_type, r.status)
                        item_results.append(r)
                        for n in item_names:
                            item_values[n].append(per.get(n, ""))
                        ran += 1
                        if r.status in ("interrupted", "cancelled") or (isinstance(r.data, dict) and r.data.get("timed_out") is True):
                            breaker = "timeout" if isinstance(r.data, dict) and r.data.get("timed_out") is True else r.status
                            left_after = span - index - 1
                            break
                        if r.status == "error":
                            # SB-7: an answer every later item would get too (a 429, the app-run limit, a shared org...)
                            # stops the loop: nothing more is sent, and the items left say why. SB-9: a datastore block's
                            # set adds its own 429, a timeout and an unreachable Shuffle.
                            stop_reason = shuffle_rules.foreach_stop_reason(r.error, graph_node.type) if bounded else None
                            if stop_reason is None and isinstance(r.error, str):
                                # RB-7: any loop stops on its app's 429 or not-configured text (every later item would
                                # get it too); a block with no app label never does.
                                kind = loop_stop_kind(r.error, upstream_label(graph_node.type)) or loop_stop_text_kind(
                                    graph_node.type,
                                    r.error,
                                )
                                if kind is not None:
                                    stop_reason, stop_kind = r.error, kind
                            if stop_reason is not None and span - index - 1 <= 0:
                                # RB-7: the last item's answer stops nothing: the block went through the whole list.
                                stop_reason, stop_kind = None, None
                            if stop_reason is not None:
                                stop_left = span - index - 1
                                break
                except Exception as exc:  # a crash in the iteration itself (not a node)
                    stop_exc = exc
                if halted_before_items is not None and ran == 0 and stop_exc is None:
                    res = NodeResult(graph_node.id, graph_node.type, "skipped", summary=halted_before_items)
                    await save_node_result(run_uuid, graph_node.id, res, io=io, started=False)
                    return res
                if stop_exc is not None:
                    logger.warning(
                        f"Response Builder for-each block {graph_node.type} failed: {exception_chain_names(stop_exc)} at "
                        f"{failure_location(stop_exc)} [{where}]",
                    )
                # RB-29: an item whose result was only cut for size succeeded: it is logged apart, never as a failure.
                logged = {k: n for k, n in failures.items() if k not in ("refused", RESULT_CUT_COUNT)}
                if failures.get(RESULT_CUT_COUNT):
                    logger.info(
                        f"Response Builder for-each block {graph_node.type}: {failures[RESULT_CUT_COUNT]} item result(s) cut to their size limit [{where}]",
                    )
                if logged:
                    logger.warning(
                        f"Response Builder for-each block {graph_node.type} item failures by kind: {dict(sorted(logged.items()))} [{where}]",
                    )
                # ``item_results`` holds only the items that ran (``ran`` of them); a cap's note is kept apart, as
                # the last row of ``results`` and in the summary, never counted as an item.
                ok_items = sum(1 for r in item_results if r.status == "ok")
                errors = [r.error for r in item_results if r.status == "error"]
                # SB-15: an item whose Shuffle read reached a User Input step (asked to stop in Shuffle) is counted on
                # its own, never as a failure; it still decides the block's status as an error does.
                stopped_at_input = sum(
                    1
                    for r in item_results
                    if r.status == "error" and isinstance(r.data, dict) and r.data.get(shuffle_rules.SHUFFLE_STOPPED_AT_INPUT_KEY) is True
                )
                failed = len(errors) - stopped_at_input
                total = len(the_list)
                over = "the list" if ran == total else f"{ran} of {total} items"
                summary = f"Ran {ran} time(s) over {over} — {ok_items} ok" + (f", {failed} failed" if failed else "")
                if stopped_at_input:
                    summary = f"{summary}, {stopped_at_input} stopped at a User Input step"
                if stop_exc is not None:
                    summary = f"{summary}; {span - ran} item(s) never ran"
                if cap_stop is not None:
                    summary = f"{summary}; {cap_stop}"
                if stop_reason is not None:
                    # RB-7: a loop that sends nothing out (no egress) leaves its items "not run".
                    noun = "not sent" if (bounded or getattr(node_type, "egress", None)) else "not run"
                    summary = f"{summary}; stopped: {stop_reason}, {stop_left} item(s) {noun}"
                if halt_stop is not None:
                    # RB-34: a halt between items ("stopped: the launcher's account is no longer active, 3 item(s) not run").
                    noun = "not sent" if (bounded or getattr(node_type, "egress", None)) else "not run"
                    summary = f"{summary}; stopped: {_halt_stop_phrase(halt_stop)}, {halt_left} item(s) {noun}"
                interrupted_idx = next((i for i, r in enumerate(item_results) if r.status == "interrupted"), None)
                cancelled = cancel_left is not None or any(r.status == "cancelled" for r in item_results)
                if breaker == "timeout":
                    summary = f"{summary}; stopped after an item timed out, {left_after} item(s) not run"
                elif breaker is not None:
                    summary = f"{summary}; cancelled, {left_after} item(s) not run"
                elif cancel_left is not None:
                    summary = f"{summary}; cancelled, {cancel_left} item(s) not run"
                if interrupted_idx is not None:
                    summary = f"{summary}; 1 interrupted"
                rows = [{"status": r.status, "summary": r.summary, "error": r.error} for r in item_results]
                if cap_note is not None:
                    rows.append({"status": "error", "summary": "", "error": cap_note})
                data = {
                    "count": ran,
                    "ok": ok_items,
                    "failed": failed,
                    **({"stopped_at_input": stopped_at_input} if stopped_at_input else {}),
                    "items": [r.data for r in item_results],
                    "results": rows,
                    # What ``items`` holds against the whole list: the 200-item cap, a per-run cap, or a stop cut it.
                    **truncation("items", ran, total),
                }
                if stop_kind is not None and not bounded:
                    # RB-7: why a (non-Shuffle) loop stopped early; a bounded loop says it in its ``runs`` rows instead.
                    data["stopped"] = {"kind": stop_kind, "reason": stop_reason, "items_left": stop_left}
                if bounded:
                    summary = _shuffle_foreach_data(
                        data,
                        to_run,
                        item_results,
                        total,
                        stop_reason if stop_reason is not None else (_halt_unsent_text(halt_stop) if halt_stop is not None else None),
                        cap_note,
                        summary,
                        limit=limit,
                        cut_note=shuffle_rules.foreach_cut_note(graph_node.type),
                        cap_unsent=cap_unsent,
                        records=is_shuffle,
                    )
                # RB-29: the whole for-each result is bounded too (its ``items`` cut from the end, the counts, ``results``
                # rows and ``runs`` kept), off the event loop when it is large, before anything reads or stores it.
                # The ``truncated`` note keeps saying what ran against the list (D21); the byte cut is named in
                # ``result_cut`` (``field``, ``kept``, ``of``), so ``results`` (every row kept) is never mislabelled.
                data, data_cut = await _bound_within_run(data, RESULT_BLOCK_BYTES, result_budget, "items", restamp=False)
                if data_cut:
                    logger.info(f"Response Builder for-each block {graph_node.type}: its result was cut to its size limit [{where}]")
                if interrupted_idx is not None:
                    # R17: an item stopped mid-way may have written: the block's outcome is unknown, never 'error'.
                    status = "interrupted"
                    error = f"Item {interrupted_idx + 1} of {total} was interrupted and may have run; check before running it again"
                elif cancelled:
                    status, error = "cancelled", None
                elif stop_exc is not None and ran == 0:
                    # The iteration couldn't start: never an empty list, and the items it never reached are counted.
                    status, error = "error", INTERNAL_FAILURE
                elif ok_items == 0 and (errors or stop_exc is not None or cap_note is not None):
                    # Nothing succeeded and something failed or stopped it: the block failed (R16), never 'empty'.
                    status = "error"
                    if stop_exc is not None:
                        error = INTERNAL_FAILURE
                    elif stop_reason is not None:
                        error = stop_reason  # SB-7: what stopped the loop is what every item would have met
                    elif not errors:
                        error = cap_note  # nothing that ran failed (or nothing ran): the cap is the reason
                    else:
                        if len(errors) == ran:
                            reason = errors[0] if len(set(errors)) == 1 and errors[0] else f"All {ran} item(s) failed"
                        else:
                            reason = f"No item succeeded: {len(errors)} of {ran} item(s) failed"
                        error = reason if cap_stop is None else f"{reason}; {cap_stop}"
                else:
                    status, error = ("ok" if ok_items else "empty"), None
                res = NodeResult(graph_node.id, graph_node.type, status, summary=summary, data=data, error=error)
                if item_names:
                    io = _node_io(graph, graph_node.id, {**resolved, **item_values}, taint, where, defaulted)
                await save_node_result(run_uuid, graph_node.id, res, io=io)
                return res
            # A change node is never executed inline — it is recorded awaiting approval and run later by an
            # approver (the backend gate for anything that modifies an endpoint). The launcher need not hold
            # the action's role: an analyst may *request* it, and the approver's role is checked at approval.
            if node_type.risk == "change":
                # §1.1 command-injection guard: refuse if untrusted (fetched) data reaches a free-text command
                # surface — an approver would otherwise rubber-stamp an injection. Bind commands to literals or
                # entities, not to fetched data.
                unsafe = unsafe_command_inputs(graph, graph_node.id, taint)
                if unsafe:
                    names = ", ".join(sorted(unsafe))
                    res = NodeResult(
                        graph_node.id,
                        graph_node.type,
                        "error",
                        error=_datastore_untrusted_error(graph_node.type, unsafe)
                        or (
                            f"Refused for safety: untrusted data from an upstream block reaches this action's "
                            f"command input ({names}). Bind it to a literal or an alert entity, not to fetched "
                            f"data (intel, events, comments, collections)."
                        ),
                        data={"unsafe_inputs": unsafe},
                    )
                    await save_node_result(run_uuid, graph_node.id, res, io=io)
                    return res
                # Record which of the action's inputs carry untrusted data, so the approval card can flag them.
                provenance = untrusted_input_sources(graph, graph_node.id, taint)
                # Named graphs also say which block (id, name, type) supplied each untrusted value; an unnamed
                # graph stores exactly what it did before.
                sources = untrusted_sources(provenance, by_id, block_names) if (provenance and block_names) else {}
                # R15: what the target host looks like now (agents table only), so approval can tell a host that
                # was re-enrolled, moved to another customer or already contained since. Never in the result data.
                if graph_node.type in shuffle_rules.SHUFFLE_SNAPSHOT_TYPES:
                    # SH3: a Shuffle change block has no host: what it would run, read from the run's customer's Shuffle
                    # (SB-5: a datastore delete, the entry it would delete).
                    from app.playbooks.services import shuffle_approval

                    refused: Optional[str] = None
                    if graph_node.type in shuffle_rules.SHUFFLE_DATASTORE_TYPES:
                        # SB-5: a delete whose resolved key or category CoPilot never deletes is refused now, with its
                        # reason, rather than queued for an approval that could only fail.
                        from app.playbooks.services import shuffle_datastore

                        refused = shuffle_datastore.queue_problem(resolved)
                    snapshot = None
                    if refused is None:
                        snapshot = await shuffle_approval.capture_snapshot(customer_code, graph_node.type, resolved, factory)
                        refused = snapshot.pop("refused", None) if isinstance(snapshot, dict) else None
                    if refused is not None:
                        res = NodeResult(graph_node.id, graph_node.type, "error", error=refused)
                        await save_node_result(run_uuid, graph_node.id, res, io=io)
                        return res
                else:
                    snapshot = await capture_target_snapshot(customer_code, resolved.get("hostname"), user, factory)
                    if isinstance(snapshot, dict) and is_collector_agent(snapshot.get("agent_id")):
                        # PB-4: the host is the Wazuh manager (agent 000): refused now, never queued for an approval that
                        # could only be refused (the approval-time check in _check_change_target says the same).
                        res = NodeResult(
                            graph_node.id,
                            graph_node.type,
                            "error",
                            error=WAZUH_MANAGER_REFUSAL.format(host=resolved.get("hostname")) + ". Nothing was queued.",
                        )
                        await save_node_result(run_uuid, graph_node.id, res, io=io)
                        return res
                # RB-34: a halt that landed while the snapshot was read (the launcher went inactive, the endpoint mode
                # changed) queues nothing: checked with no await before the queueing write, so a halted run never leaves
                # a new approvable change behind.
                halt = _halted(run_uuid)
                if halt is not None:
                    return await _skip_claimed_for_halt(run_uuid, graph_node.id, graph_node.type, halt)
                # The node is already 'running' (claimed), so this guarded transition wins unless the run was cancelled
                # meanwhile (R17: the row now reads 'cancelled') or, cross-process, another worker owns it: either way
                # the persisted row is what this node is.
                if not await mark_node_awaiting(
                    run_uuid,
                    graph_node.id,
                    resolved,
                    provenance,
                    untrusted_sources=sources,
                    target_snapshot=snapshot,
                ):
                    return await _persisted_result(run_uuid, graph_node.id)
                # RB-34: check after act: a halt that landed during the write takes the fresh approval back.
                halt = _halted(run_uuid)
                if halt is not None:
                    return await _unqueue_for_halt(run_uuid, graph_node.id, graph_node.type, "awaiting_approval", halt)
                data = {"pending_inputs": resolved, "untrusted_inputs": provenance}
                if sources:
                    data["untrusted_sources"] = sources
                return NodeResult(
                    graph_node.id,
                    graph_node.type,
                    "awaiting_approval",
                    summary="Awaiting approval to run a change action",
                    data=data,
                )
            # For nodes the launcher executes directly, enforce their role now.
            if not (set(node_type.required_scopes) & scopes):
                res = NodeResult(graph_node.id, graph_node.type, "error", error=SCOPE_REFUSAL)
                await save_node_result(run_uuid, graph_node.id, res, io=io)
                return res
            # R17: a cancel that landed since the claim starts nothing (checked with no await before the take, so a write
            # the run never attempted is never counted as one).
            if _stopping(run_uuid):
                res = _cancelled_result(graph_node.id, graph_node.type, node_type, started=False, crashed=run_uuid in _CRASHED)
                await save_node_result(run_uuid, graph_node.id, res, io=io, started=False)
                return res
            # RB-34: nor does a halt (the launcher went inactive, the endpoint mode changed): checked with no await before
            # the take, so a block a halted run never attempted is never counted or run as the old account.
            halt = _halted(run_uuid)
            if halt is not None:
                res = NodeResult(graph_node.id, graph_node.type, "skipped", summary=halt)
                await save_node_result(run_uuid, graph_node.id, res, io=io, started=False)
                return res
            refusal = budget.take(graph_node.type, node_type)
            if refusal is not None:
                res = NodeResult(graph_node.id, graph_node.type, "error", error=refusal)
                await save_node_result(run_uuid, graph_node.id, res, io=io)
                return res
            # RB-7: an inline indicator lookup is one of the run's lookups; once they are spent it is never sent.
            lookup_refusal = budget.take_lookup(graph_node.type)
            if lookup_refusal is not None:
                res = NodeResult(graph_node.id, graph_node.type, "error", error=lookup_refusal)
                await save_node_result(run_uuid, graph_node.id, res, io=io)
                return res
            # SB-7: an inline Shuffle block is one of the run's Shuffle app runs (counted, never refused: launch bounds it).
            budget.count_shuffle(graph_node.type)
            # The claim already set the node 'running' + started_at.
            where = f"run {run_uuid} node {graph_node.id}"
            run_cases_now = run_created_case_ids(results)

            # #1473: a Filter searches its source's whole list (held in memory for this run, never stored), recorded inputs
            # unchanged; when the whole list is gone, it is told how much it searched.
            whole, source_cut = _full_list_source(graph_node, results, defaulted)
            if whole is not None:
                resolved = {**resolved, _FULL_LIST_READERS[graph_node.type]: whole}
            merge_whole = _full_merge_sources(graph_node, results, defaulted)
            if merge_whole:
                resolved = {**resolved, **merge_whole}

            def inline_ctx(session) -> NodeContext:
                return NodeContext(
                    user=user,
                    session=session,
                    customer_code=customer_code,
                    alert_id=alert_id,
                    untrusted_inputs=untrusted,
                    run_case_ids=run_cases_now,
                    node_ref=(run_uuid, graph_node.id),  # SB-3: a Shuffle block records its run on this row as it starts
                    file_id_from=file_from,  # SB-26B: the Shuffle block that gave a file read its id, recorded on its result
                    source_cut=source_cut,
                )

            try:
                # R17: the block's inner task owns its session (a close failure after it settled is logged, its result kept).
                res = await _run_node(
                    node_type,
                    None,
                    resolved,
                    node_id=graph_node.id,
                    type_name=graph_node.type,
                    where=where,
                    run_uuid=run_uuid,
                    session_factory=factory,
                    make_ctx=inline_ctx,
                    detach_key=(run_uuid, graph_node.id),
                    run_budget=result_budget,
                )
            except Exception as exc:  # fail open (a session failure: never an upstream's)
                res = _failure_result(graph_node.id, graph_node.type, exc, None, where=where)
            if res.status == "cancelled" and res.summary == _NOT_STARTED_SUMMARY:
                budget.give_back(graph_node.type, node_type)
            budget.record(graph_node.type, node_type, res.status)
            res.node_id = graph_node.id
            res.type = graph_node.type
            await save_node_result(run_uuid, graph_node.id, res, io=io)
            return res

        done: Set[str] = set(results)
        remaining = set(by_id) - done
        while remaining:
            # R17: a cancelled run starts no later wave. RB-34: nor does a halted one.
            if run_uuid in _CANCEL_REQUESTED or run_uuid in _HALTS:
                break
            ready = sorted(nid for nid in remaining if deps[nid] <= done)
            if not ready:  # a cycle, or a ref to a node that never ran: settle the rest as errors
                for nid in sorted(remaining):
                    res = NodeResult(nid, by_id[nid].type, "error", error="Circular or unresolvable node dependency")
                    results[nid] = res
                    # Claim the still-'pending' node so the guarded save lands (these never ran, no side effect).
                    _own(run_uuid, nid)
                    try:
                        await claim_node_for_execution(run_uuid, nid)
                        await save_node_result(run_uuid, nid, res, started=False)
                    finally:
                        _disown(run_uuid, nid)
                break
            # RB-34: RB-28's rule (a run executes only as an active launcher) holds between waves too: the launcher is
            # re-read before every wave (but the exempt one, ``launcher_fresh``), and the wave runs as that fresh account
            # (its current role and scopes). Gone or disabled: halt (its open blocks settle skipped, the deferred skips
            # relabelled, and the run closes after the pass). Unreadable, after its retries (``_launcher_between_waves``):
            # stop, fail closed: nothing more is claimed, and the run is settled 'interrupted' after the pass
            # (``_interrupt_unreadable``) for a person's Resume. A wave whose every block will only settle skipped (a
            # closed branch, a deferred downstream) runs nothing as anyone, so it needs no read.
            exempt = pass_state.pop("launcher_fresh", False)
            if not exempt and _wave_runs_something(ready, graph, results, by_id, edges_index, dry_run):
                verdict, fresh = await _launcher_between_waves(run_uuid, launcher_row, user)
                if run_uuid in _CANCEL_REQUESTED or run_uuid in _HALTS:
                    break
                if verdict == "inactive":
                    logger.info(f"Response Builder run {run_uuid}: stopped between waves, its launcher's account is no longer active")
                    _HALTS.setdefault(run_uuid, (LAUNCHER_SKIP_SUMMARY, True))
                    break
                if verdict != "active" or fresh is None:
                    logger.info(f"Response Builder run {run_uuid}: stopped between waves, its launcher could not be read")
                    pass_state["unreadable"] = True
                    break
                user = fresh
                scopes = user_scopes(fresh)
            wave = await asyncio.gather(*(run_one(by_id[nid]) for nid in ready))
            for nid, res in zip(ready, wave):
                results[nid] = res
                done.add(nid)
                remaining.discard(nid)
            # R18: a settled wave is a sign of life.
            await _beat(run_uuid)
        return results

    # Single-flight: one active executor per run, with the active mark taken under the run's flight lock so a resume
    # that is deciding under the same lock either folds in here or starts its own executor — never both.
    async with _flight_lock(run_uuid):
        if run_uuid in _ACTIVE:
            _RESUME_REQUESTED.add(run_uuid)
            return dict(seed_results or {})
        _ACTIVE.add(run_uuid)
        _STOP_EVENTS[run_uuid] = stop_event
    try:
        # R18 entry gate: the heartbeat, guarded on a status that isn't frozen, is stamped before any block is claimed.
        # A run a read settled 'interrupted' (a restart left it behind) waits for a person: this executor leaves and runs
        # nothing. RB-26: so does any other frozen run (completed, failed, cancelled), so a stale resume snapshot never
        # sweeps a run another executor froze; R17's check-after-act still covers a cancel that lands after this point.
        # SB-3 and R18 take a run back to 'running' before they resume it, so ``_beat`` stamps it and returns None.
        if await _beat(run_uuid) in FROZEN_RUN_STATUSES:
            async with _flight_lock(run_uuid):
                _leave_active(run_uuid)
            return dict(seed_results or {})
        seed = dict(seed_results or {})
        async with _heartbeat_ticker(run_uuid):
            while True:
                results = await _one_pass(seed)
                if not dry_run and pass_state.get("budget") is not None:
                    await _audit_pass_writes(run_uuid, user, customer_code, alert_id, pass_state["budget"])
                async with _flight_lock(run_uuid):
                    # RB-34: a halted run closes itself here, in the same critical section as it leaves (a cancel still
                    # wins): its open blocks skipped with the halt's text, then finalized. Before ``_RESUME_REQUESTED``:
                    # a halted executor never loops into another pass (its stop signal stays set).
                    if run_uuid not in _CANCEL_REQUESTED and run_uuid in _HALTS:
                        halt_summary, halt_relabel = _HALTS[run_uuid]
                        logger.info(f"Response Builder run {run_uuid}: closed by a halt ({halt_summary})")
                        await _close_halted(run_uuid, halt_summary, halt_relabel, launcher_row.get("run"))
                        _leave_active(run_uuid)
                        return results
                    if run_uuid not in _CANCEL_REQUESTED and pass_state.pop("unreadable", False):
                        # RB-34: the launcher couldn't be read between waves, even after its retries: fail closed. The run
                        # is settled 'interrupted' now (never a terminal status from rows a resume would still run, and
                        # never a 'running' run nothing works on until the reaper), for a person's Resume.
                        await _interrupt_unreadable(run_uuid)
                        _leave_active(run_uuid)
                        return results
                    # R17: a cancelled run leaves at once (its finalize is a no-op on the frozen 'cancelled' row).
                    if run_uuid in _CANCEL_REQUESTED or run_uuid not in _RESUME_REQUESTED:
                        # Nothing pending, and nothing can slip in under the lock: finalize from the persisted
                        # rows and leave the active set in the SAME critical section as the terminal write, so a
                        # resume arriving next sees us gone and starts its own executor — a decided node is never
                        # regressed and no terminal status is written from a snapshot a pending resume will change.
                        # RB-26: judged against what this pass saw, so a decision that settled after it without folding
                        # in never freezes the run over the skips its resume will run (``_finalize_from_rows``).
                        if run_uuid in _CANCEL_REQUESTED:
                            await _finalize_from_rows(run_uuid)
                        else:
                            await _finalize_from_rows(run_uuid, judged={nid: r.status for nid, r in results.items()}, graph=graph)
                        _leave_active(run_uuid)
                        return results
                    _RESUME_REQUESTED.discard(run_uuid)
                loaded = await load_run(run_uuid)
                # RB-28: a folded decision re-sweeps as the launcher **now**, never the launch-time object: re-read before
                # anything is claimed. Gone or disabled: its open blocks settle skipped and the run closes. Unreadable:
                # stop without running anything (the reaper and a person's resume take over).
                verdict, fresh = await _resweep_launcher(loaded, user)
                if verdict == "inactive":
                    logger.info(f"Response Builder run {run_uuid}: not re-swept, its launcher's account is no longer active")
                    async with _flight_lock(run_uuid):
                        await _close_halted(run_uuid, LAUNCHER_SKIP_SUMMARY, True, loaded["run"] if loaded else None)
                        _leave_active(run_uuid)
                    return results
                if verdict != "active" or fresh is None:
                    logger.info(f"Response Builder run {run_uuid}: not re-swept, its launcher could not be read")
                    async with _flight_lock(run_uuid):
                        await _finalize_from_rows(run_uuid, judged={nid: r.status for nid, r in results.items()}, graph=graph)
                        _leave_active(run_uuid)
                    return results
                user = fresh
                scopes = user_scopes(fresh)
                # RB-34: this re-read covers the next pass's first wave.
                pass_state["launcher_fresh"] = True
                if loaded is not None:
                    launcher_row["run"] = loaded["run"]
                    seed = {
                        n.node_id: NodeResult(n.node_id, n.node_type, n.status, summary=n.summary or "", data=n.data, error=n.error)
                        for n in loaded["nodes"]
                    }
                    attempts.clear()
                    attempts.update(_attempts_of(loaded["nodes"]))
                else:
                    seed = results
    except BaseException as exc:
        # A crash in the engine itself (or a monkeypatched finalize_run, which the template harness asserts
        # still propagates): drop the active mark so the run isn't wedged, then re-raise for the caller
        # (``_execute_run_safe`` at launch, ``resume_run`` on every resume) to settle the whole run failed.
        async with _flight_lock(run_uuid):
            if isinstance(exc, Exception):
                # RB-5: ``asyncio.gather`` leaves the crashed wave's other blocks running. The run is marked crashed
                # (``_CRASHED``, cleared once the crash is settled), so a sibling that hasn't started yet starts nothing,
                # and its in-flight **read** blocks are stopped here, as a cancel stops them (``decide_cancel``), before
                # their task registry is dropped: each saves the crash's result. A write or change already running is
                # never in ``_NODE_TASKS``: it finishes and saves its true result.
                _CRASHED.add(run_uuid)
                _signal_stop(run_uuid)  # RB-8: the wave's blocks queued for a slot leave without one
                for task in [t for t in _NODE_TASKS.get(run_uuid, ()) if not t.done()]:
                    task.cancel()
            _leave_active(run_uuid)
        raise


def _leave_active(run_uuid: str) -> None:
    """Drop every per-process mark of a run's executor (R02, R17, RB-34). Called under the run's ``_flight_lock`` as it leaves."""
    _ACTIVE.discard(run_uuid)
    _HALTS.pop(run_uuid, None)
    _RESUME_REQUESTED.discard(run_uuid)
    _CANCEL_REQUESTED.discard(run_uuid)
    _NODE_TASKS.pop(run_uuid, None)
    _STOP_EVENTS.pop(run_uuid, None)


async def _refresh_run_status(run_uuid: str) -> None:
    """After a decision/answer, reconcile the run status from the persisted rows (R02). If an executor is
    sweeping this run, fold into it (flag a re-sweep) so a second finalize can't race; otherwise finalize
    directly from the rows — which keeps the run 'running' while a sibling is still in flight (never a
    premature 'completed') and never regresses a decided node. Under the run's ``_flight_lock``, the ``_ACTIVE`` test
    and the finalize are one atomic step, so this never folds into an executor that is already leaving nor
    races its terminal write."""
    async with _flight_lock(run_uuid):
        if run_uuid in _ACTIVE:
            _RESUME_REQUESTED.add(run_uuid)
            return
        await _finalize_from_rows(run_uuid)


async def _commit_and_fold(
    run_uuid: str,
    commit: Callable[[], Awaitable[Any]],
    won: Callable[[Any], bool] = bool,
    after: Optional[Callable[[], Awaitable[Any]]] = None,
) -> Tuple[Any, bool]:
    """RB-26: commit a decided row and flag an active executor in ONE critical section of the run's flight lock, as
    ``_answer_prompt`` does for a prompt. The executor finalizes under the same lock, so it can never read the decided
    row without also seeing the re-sweep flag: a decision that settles while another branch of the run is still running
    folds into that executor, which re-sweeps the deferred downstream before it finalizes (never 'completed' frozen over
    a skip the decision just opened). Returns ``(commit's result, folded)``; ``won(result)`` says whether the commit
    decided anything (a guarded write that lost folds nothing). A folded decision starts no resume of its own; an
    unfolded one starts its own (``_resume_after_decision``), as before.

    ``after`` (the decision's own audit row) runs in the same critical section once the commit won, before the executor
    is flagged: an executor waiting on the lock re-sweeps (and audits what the decision opened) only after the decision
    itself is on record, so the audit trail never shows an effect before its cause. It must never take the run's ``_flight_lock``
    (``record_audit_event`` doesn't, and never raises).

    ``commit`` must be one guarded write that never takes the run's ``_flight_lock`` (the ``runs.py`` writers never do).
    RB-36: the lock is the run's own (``_flight_lock``, per run and per event loop), so another run's slow section never
    delays this one."""
    async with _flight_lock(run_uuid):
        out = await commit()
        decided = bool(won(out))
        if decided and after is not None:
            await after()
        fold = decided and run_uuid in _ACTIVE
        if fold:
            _RESUME_REQUESTED.add(run_uuid)
    return out, fold


async def _resume_after_decision(run, session_factory: Optional[Callable[[], object]] = None) -> None:
    """After a change node is approved, denied or expired, re-evaluate the run's remaining nodes **as the
    launcher** (R03): an approval lets the deferred downstream run exactly once, a deny/expiry settles it
    ``skipped`` with the decision's reason (``_branch_skipped``). CF-8: a block that reads the decided change (or a
    block skipped because of it) through an optional binding runs instead, with its default, as the launcher and under
    the run's write budget (R16): a deny, expiry or withdraw may now run blocks, writes included. ``resume_run`` folds into an active
    executor under the run's ``_flight_lock`` (R02 single-flight), so a second finalize can't race. A launcher whose
    account is gone/disabled can't resume, so the run only reconciles its status from the rows (the deferred
    downstream stays ``skipped``) — never a spurious 409 on an approval whose action already ran. RB-26: called only when
    the decision did not fold into an executor still sweeping the run (``_commit_and_fold``); a folded one is re-swept
    by that executor. RB-28: an inactive launcher's reconcile may still fold into an executor that became active since;
    that executor re-reads the launcher before its re-sweep and closes the run itself, running nothing."""
    try:
        launcher = await load_launcher(run, session_factory)
    except HTTPException as exc:
        if exc.detail == LAUNCHER_INACTIVE:
            await _refresh_run_status(run.run_uuid)
            return
        raise
    await resume_run(run.run_uuid, launcher, session_factory=session_factory)


async def capture_target_snapshot(
    customer_code: Optional[str],
    hostname: Optional[str],
    user: User,
    factory,
) -> Optional[Dict[str, Any]]:
    """The target host's agents row as a change action is queued (R15). Read through ``require_host``, scoped to
    the run's customer and as the launcher, from the agents table only (never Velociraptor). None only when there
    is no host or customer (nothing to tie the action to). When the host doesn't resolve to one row, or the lookup
    fails (logged by class name only), it is ``UNAVAILABLE_SNAPSHOT``: approval then knows the identity was never
    recorded and asks the approver to acknowledge that, instead of reading it as a row queued before R15. Never
    raises."""
    name = str(hostname or "").strip()
    if not name or not customer_code:
        return None
    try:
        async with factory() as session:
            resolved = await require_host(NodeContext(user=user, session=session, customer_code=customer_code), name)
        if isinstance(resolved, NodeResult):
            return dict(UNAVAILABLE_SNAPSHOT)
        return target_snapshot_of(resolved)
    except Exception as exc:
        logger.warning(f"change-target snapshot failed: {exception_chain_names(exc)} at {failure_location(exc)}")
        return dict(UNAVAILABLE_SNAPSHOT)


async def _name_matches_collector(customer_code: str, hostname: str, factory) -> bool:
    """Whether any of the run's customer's agents rows named ``hostname`` (``require_host``'s own match: lowercased, scoped
    to the customer) is the Wazuh manager's (agent 000). PB-4, for a legacy row whose name matches several rows. A lookup
    failure refuses (503), as ``_check_change_target``'s own does."""
    from sqlalchemy import func
    from sqlalchemy import select as _select

    from app.db.universal_models import Agents

    name = (hostname or "").strip().lower()
    try:
        async with factory() as session:
            rows = await session.execute(
                _select(Agents.agent_id).where(func.lower(Agents.hostname) == name, Agents.customer_code == customer_code),
            )
            agent_ids = [row[0] for row in rows.all()]
    except Exception as exc:
        logger.warning(f"change-target collector lookup failed: {exception_chain_names(exc)} at {failure_location(exc)}")
        raise DecisionRefused(503, "target_lookup_failed", "Couldn't verify the action's target host right now. Try again.")
    return any(is_collector_agent(agent_id) for agent_id in agent_ids)


async def _check_change_target(
    customer_code: Optional[str],
    hostname: str,
    approver: User,
    factory,
    queued: bool = False,
) -> Tuple[bool, Optional[Any]]:
    """Pin a change action's target host to the run's customer; return whether it is a critical asset, and the
    resolved agents row (None when there is no host or the match is ambiguous / access-uncertain).

    The response routes resolve a hostname across every customer and check only the approver's access (an
    admin reaches them all), so the run's own customer is enforced here, through the same ``require_host``
    resolver the host nodes use (scoped to the run's customer, so another tenant's same-named host is never
    read): the action is refused (409) unless the hostname names an enrolled host of the run's customer, and
    the resolved agent's ``critical_asset`` decides whether the re-typed confirmation is required. An
    ambiguous match (a same-customer duplicate hostname) or an access-uncertain resolution counts as critical
    — fail safe, so the approver must re-type the hostname. A lookup failure refuses too (503): this check
    decides which tenant is acted on. With ``queued`` (the action has an R15 target snapshot, so the host was
    enrolled for this customer, once, when it was queued) a host gone since, or a name that now matches several
    of the customer's hosts (a re-enrolment that left the old row beside the new one), is the ``target_changed``
    refusal: the queued identity can't be confirmed any more. A queued host the approver may no longer reach is
    a plain 403. The critical-asset fallback for an ambiguous match applies only to rows without a snapshot.
    """
    if not hostname:
        return False, None  # nothing to pin: the change node itself refuses an empty host
    if not customer_code:
        raise DecisionRefused(409, "no_customer", "This run has no customer, so a change action can't be tied to one of its hosts")
    try:
        async with factory() as session:
            resolved = await require_host(NodeContext(user=approver, session=session, customer_code=customer_code), hostname)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"change-target lookup failed: {exception_chain_names(exc)} at {failure_location(exc)}")
        raise DecisionRefused(503, "target_lookup_failed", "Couldn't verify the action's target host right now. Try again.")
    if isinstance(resolved, NodeResult):
        if resolved.status == "empty":
            if queued:
                raise ApprovalRefused(
                    409,
                    "target_changed",
                    (
                        f"'{hostname}' is not an enrolled host of this run's customer any more (it was when this action "
                        f"was queued), so the change action can't run. Nothing ran. {CLOSE_HINT}"
                    ),
                )
            raise DecisionRefused(
                409,
                "target_not_in_customer",
                f"'{hostname}' is not an enrolled host of this run's customer, so the change action can't run",
            )
        if queued:
            if str(resolved.error or "").startswith("You do not have access"):
                raise DecisionRefused(403, "no_customer_access", "You do not have access to this host's customer")
            raise ApprovalRefused(
                409,
                "target_changed",
                (
                    f"'{hostname}' now matches several enrolled hosts of this run's customer (it matched one when this "
                    f"action was queued), so it may be a different machine. Nothing ran. {CLOSE_HINT}"
                ),
            )
        # A row queued before R15: ambiguous (a same-customer duplicate hostname) or access-uncertain, so act as
        # if critical and the approver must re-type the hostname before anything runs. PB-4: unless one of the rows the
        # name matches is the Wazuh manager's (agent 000): the action may be meant for it, so it is refused.
        if await _name_matches_collector(customer_code, hostname, factory):
            raise DecisionRefused(409, "wazuh_manager", WAZUH_MANAGER_REFUSAL.format(host=hostname) + ". Nothing ran.")
        return True, None
    if is_collector_agent(getattr(resolved, "agent_id", None)):
        # PB-4: the Wazuh manager receives Office 365 and syslog events; it is never the endpoint a change acts on.
        raise DecisionRefused(409, "wazuh_manager", WAZUH_MANAGER_REFUSAL.format(host=hostname) + ". Nothing ran.")
    return bool(resolved.critical_asset), resolved


class _ApprovalPlan(NamedTuple):
    """The decided approval the execution step runs (R12). ``run`` is the detached run row (plain columns
    only are read off it); ``node_type`` is the REGISTRY block to run and ``node_type_name`` its stored name;
    ``pending_inputs`` is what the approver's action runs with; ``self_approval`` / ``on_critical_asset`` go
    into the audit row."""

    run: Any
    node_type: Any
    node_type_name: str
    pending_inputs: Dict[str, Any]
    self_approval: bool
    on_critical_asset: bool
    #: R15: the (customer_code, hostname_key) host lock this approval holds, released once the node settles.
    lock_key: Optional[Tuple[str, str]] = None
    #: R15: the target drift the approver acknowledged, recorded in the success audit row.
    drift: Optional[Dict[str, Any]] = None
    #: R15: the node's ``started_at`` before the claim, restored if the claim is put back (nothing ran).
    prior_started_at: Optional[datetime] = None
    #: R18: what the queued row's data says beyond its inputs (``APPROVAL_CARRY_KEYS``): its untrusted-input provenance and
    #: a re-queue's earlier approvals, kept on the saved result so a timeout or a later re-queue never loses them.
    carry: Optional[Dict[str, Any]] = None
    #: SH3: a Shuffle change block's target as approved (``services.shuffle_approval``), handed to its runner.
    shuffle_pin: Optional[Dict[str, Any]] = None


#: R18: the keys of an awaiting change's data that its approved result keeps: always ``requeued`` (who approved an earlier
#: attempt that may have run), and the provenance too when the action is interrupted (so a re-queue still shows it).
APPROVAL_CARRY_KEYS = ("requeued", "untrusted_inputs", "untrusted_sources")


async def _audit_approval_refusal(run: Any, node_run: Any, approver: User, hostname: str, exc: ApprovalRefused) -> None:
    """Record an R15 refusal as a failed ``playbook.approve`` with its reason code. Best-effort, like every audit."""
    new_value: Dict[str, Any] = {
        "node_id": node_run.node_id,
        "node_type": node_run.node_type,
        "reason": exc.code,
        **_audit_hostname(node_run, hostname),
    }
    if exc.diff:
        new_value["diff"] = exc.diff
    if exc.holder_run_id:
        new_value["held_by_run"] = exc.holder_run_id
    if exc.extra:
        new_value.update(exc.extra)
    await record_audit_event(
        action="playbook.approve",
        actor_user_id=getattr(approver, "id", None),
        actor_username=approver.username,
        customer_code=run.customer_code,
        entity_type="playbook_run",
        entity_id=run.run_uuid,
        result=AuditResult.FAILURE,
        details=exc.code,
        new_value=new_value,
    )
    _mark_audited(exc)  # RB-37: recorded here, never again by ``_audit_decision_refusal``


def _refusal_code(exc: HTTPException) -> str:
    """RB-37: the fixed reason code a refused decision is audited with: its own code (``DecisionRefused``,
    ``ApprovalRefused``); ``launcher_inactive`` for ``load_launcher``'s 409; else one by status. Never the refusal's text."""
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        return code
    if exc.detail == LAUNCHER_INACTIVE:  # read at call time: defined further down this module
        return "launcher_inactive"
    return _REFUSAL_FALLBACK_CODES.get(exc.status_code, "refused")


def _confirmation_facts(confirm_hostname: Any) -> Dict[str, Any]:
    """RB-37: what a critical-asset refusal's audit row says of the re-typed hostname: whether one was sent and its
    length, never the text itself."""
    text = confirm_hostname if isinstance(confirm_hostname, str) else ""
    return {"confirmation_sent": bool(text.strip()), "confirmation_length": len(text)}


async def _audit_decision_refusal(action: str, user: User, seen: Dict[str, Any], exc: HTTPException) -> None:
    """RB-37: record a refused approve, deny, withdraw or answer as a failed ``action`` with a fixed reason code
    (``_refusal_code``). Only once the caller was shown the run (``seen["run"]``, set after the view check): an unknown
    run, a run the caller can't see, or another analyst's withdraw writes nothing, so an id probe never names a run in the
    audit log. A refusal its own path already audited (``_mark_audited``) is skipped. ``node_id`` and ``node_type`` come
    from the loaded row (never the URL's text); ``hostname`` is the queued target of an approval (``_audit_hostname``,
    always present on an approve row); ``extra`` (a
    ``DecisionRefused``'s) holds fixed facts only. Best effort: a failed audit is logged by class name and the refusal
    stands unchanged."""
    run = seen.get("run")
    if run is None or getattr(exc, "decision_audited", False):
        return
    code = _refusal_code(exc)
    node_run = seen.get("node_run")
    new_value: Dict[str, Any] = {
        "node_id": getattr(node_run, "node_id", None),
        "node_type": getattr(node_run, "node_type", None),
        "reason": code,
        "status_code": exc.status_code,
    }
    if action == "playbook.approve":
        new_value.update(_audit_hostname(node_run, seen.get("hostname")))
    if isinstance(exc, DecisionRefused) and exc.extra:
        new_value.update(exc.extra)
    try:
        await record_audit_event(
            action=action,
            actor_user_id=getattr(user, "id", None),
            actor_username=user.username,
            customer_code=run.customer_code,
            entity_type="playbook_run",
            entity_id=run.run_uuid,
            result=AuditResult.FAILURE,
            details=code,
            new_value=new_value,
        )
    except Exception as audit_exc:  # best effort, like every audit: the refusal stands
        logger.warning(f"could not audit a refused decision: {exception_chain_names(audit_exc)}")
    _mark_audited(exc)


async def _audited_decision(action: str, user: User, decide: Callable[[Dict[str, Any]], Awaitable[Any]]) -> Any:
    """RB-37: run a decision's checks (``decide(seen)``) and audit any refusal it raises as a failed ``action``
    (``_audit_decision_refusal``), then re-raise it unchanged."""
    seen: Dict[str, Any] = {}
    try:
        return await decide(seen)
    except HTTPException as exc:
        await _audit_decision_refusal(action, user, seen, exc)
        raise


def _rate_limited(used: int, limit: int, oldest: Optional[datetime], now_naive: datetime) -> ApprovalRefused:
    """The 429 for an approver at their hourly cap, with when a slot frees (the oldest counted approval + 1 h)."""
    if oldest is not None:
        retry_after = max(1, math.ceil((oldest + timedelta(hours=1) - now_naive).total_seconds()))
    else:
        retry_after = 3600
    minutes = max(1, math.ceil(retry_after / 60))
    return ApprovalRefused(
        429,
        "rate_limited",
        f"You have approved {used} change actions in the last hour (the limit is {limit}). Try again in {minutes} min.",
        retry_after=retry_after,
        extra={"approvals_last_hour": used, "limit": limit},
    )


async def _judge_target(
    run: Any,
    target_host: str,
    approver: User,
    factory,
    snapshot: Optional[Dict[str, Any]],
    baseline_missing: bool,
    node_type_name: str,
    pending_inputs: Dict[str, Any],
) -> Tuple[bool, Dict[str, Dict[str, Any]]]:
    """Resolve a change action's target host now and compare it with how it was queued (R15). Raises the
    ``target_changed`` / ``already_in_state`` refusals (never acknowledgeable: both close with ``CLOSE_HINT``);
    returns whether the host is a critical asset and the remaining diff, which needs ``acknowledge_drift``. A
    queue-time baseline that couldn't be read (``UNAVAILABLE_SNAPSHOT``) is itself a diff to acknowledge."""
    on_critical_asset, agent = await _check_change_target(
        run.customer_code,
        target_host,
        approver,
        factory,
        queued=snapshot is not None,
    )
    code, diff = (None, {})
    if agent is not None:
        code, diff = target_drift(snapshot, target_snapshot_of(agent), node_type_name, pending_inputs)
    if code == "target_changed":
        fields = field_labels(f for f in TARGET_IDENTITY_FIELDS if f in diff)
        raise ApprovalRefused(
            409,
            "target_changed",
            (
                f"'{target_host}' changed since this action was queued ({fields}), so it may be a different machine "
                f"now. Nothing ran. {CLOSE_HINT} Re-launch the playbook to act on the host as it is now."
            ),
            diff=diff,
        )
    if code == "already_in_state":
        if str(pending_inputs.get("action") or "quarantine").strip() == "remove_quarantine":
            text = f"'{target_host}' is not quarantined, so there is nothing to release. Nothing ran. {CLOSE_HINT}"
        else:
            text = f"'{target_host}' is already quarantined, so there is nothing to do. Nothing ran. {CLOSE_HINT}"
        raise ApprovalRefused(409, "already_in_state", text, diff=diff)
    if baseline_missing and target_host:
        now = "recorded at approval" if agent is not None else "not resolved to one host"
        diff = {**diff, BASELINE_FIELD: {"queued": "not recorded", "now": now}}
    return on_critical_asset, diff


async def _put_claim_back(run_uuid: str, node_id: str, approver: User, started_at: Optional[datetime]) -> None:
    """Undo an approval claim nothing ran under (R15): back to awaiting_approval, ``started_at`` restored, and the
    run status reconciled. Never raises; a claim that couldn't be put back is logged (the node would otherwise
    read 'running' with nothing running)."""
    try:
        if not await release_approval_claim(run_uuid, node_id, approver.username, started_at=started_at):
            logger.warning(f"approval claim not put back (run {run_uuid} node {node_id}): the row no longer matched the claim")
    except Exception as exc:
        logger.warning(f"could not release an approval claim: {exception_chain_names(exc)}")
    try:
        await _refresh_run_status(run_uuid)
    except Exception as exc:
        logger.warning(f"could not refresh a run after releasing an approval claim: {exception_chain_names(exc)}")


async def _recheck_cap(approver: User, run_uuid: str, node_id: str, limit: int, since: datetime, now_naive: datetime) -> None:
    """The hourly cap counted again with this claim in it (R15), so it is never exceeded. Over the cap, the claim
    is refused only if it ranks past the limit by ``(decided_at, id)``; an earlier-ranked claim waits briefly for
    the later contenders to give theirs back, so concurrent approvals for the last free slot leave exactly one
    winner instead of none. Raises the 429."""
    types = change_node_types()
    after, oldest = 0, None
    for attempt in range(CAP_RECHECK_ATTEMPTS):
        after, oldest, rank = await approval_rank(approver.username, since, types, run_uuid, node_id)
        if after <= limit:
            return
        if rank is None or rank > limit:
            break
        if attempt + 1 < CAP_RECHECK_ATTEMPTS:
            await asyncio.sleep(CAP_RECHECK_DELAY_SECONDS)
    raise _rate_limited(max(after - 1, limit), limit, oldest, now_naive)


async def _approval_decision(
    run_uuid: str,
    node_id: str,
    approver: User,
    factory,
    allow_self: bool,
    confirm_hostname: Optional[str],
    acknowledge_drift: bool = False,
    drift_fingerprint_sent: Optional[str] = None,
) -> _ApprovalPlan:
    """``_approval_checks``, with every refusal audited as a failed ``playbook.approve`` (RB-37)."""
    return await _audited_decision(
        "playbook.approve",
        approver,
        lambda seen: _approval_checks(
            run_uuid,
            node_id,
            approver,
            factory,
            allow_self,
            confirm_hostname,
            acknowledge_drift,
            drift_fingerprint_sent,
            seen=seen,
        ),
    )


async def _approval_checks(
    run_uuid: str,
    node_id: str,
    approver: User,
    factory,
    allow_self: bool,
    confirm_hostname: Optional[str],
    acknowledge_drift: bool = False,
    drift_fingerprint_sent: Optional[str] = None,
    *,
    seen: Dict[str, Any],
) -> _ApprovalPlan:
    """Every check an approval must pass **and** the guarded one-winner claim — all synchronous (R12). A
    refusal keeps its 404/409/403; the guarded ``claim_node_for_approval`` (not the later execution) is the
    serialization point, so a double-approve still yields exactly one execution — the loser gets a 409 here.
    Returns the decided ``_ApprovalPlan`` only after the claim wins; the caller then runs it (inline or
    backgrounded). The expiry branch (RB-34) starts its settle detached (``_after_expiry`` through ``_schedule``) and
    waits for it at most ``APPROVE_EXPIRY_WAIT_SECONDS`` before its 409.

    R15 approval-time guards, after the role check: the approver's hourly cap (first, so an approver at the cap
    isn't asked to re-type a hostname for nothing); then the target host is resolved again and compared with its
    queue-time snapshot (``target_changed`` / ``already_in_state`` refuse; any other drift, or a missing
    baseline, needs ``acknowledge_drift``). After the claim: the cap is counted again (with this claim in it), the
    per-host change lock is taken, and the host is judged again under the lock (a same-host change that settled
    meanwhile may have moved it); a refusal there frees the lock and puts the claim back, ``started_at``
    included. Every R15 refusal is audited as a failed ``playbook.approve`` with its reason code
    (``_audit_approval_refusal``); RB-37: every other refusal once the caller may see the run, by ``_approval_decision``
    (``seen`` names the run, the node and its queued host as they are read)."""
    loaded = await load_run(run_uuid, reap=False)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Run not found")
    run = loaded["run"]
    # R13: the launcher, an admin, or an in-tenant responder may decide. The view check opens its own
    # ``AsyncSessionLocal`` (never ``factory`` — a test passes a factory that raises on entry for the
    # target-host lookup; an admin short-circuits before any query, RB-28: a launcher reads their customer and the
    # alert's visibility like a responder). Unauthorised → 404.
    async with AsyncSessionLocal() as vs:
        if not await can_view_run(approver, run, vs):
            raise HTTPException(status_code=404, detail="Run not found")
    # R18: the reaper looks only once the caller may see the run, so a refused request changes nothing.
    run = (await reap_loaded(loaded))["run"]
    seen["run"] = run  # RB-37: from here on, a refusal is audited
    # R17/R18/RB-5: nothing on a cancelled, interrupted, failed or finished run is decided.
    refused = _finished_refusal(run.status)
    if refused:
        raise DecisionRefused(409, "run_finished", refused)
    node_run = await load_node_run(run_uuid, node_id)
    if node_run is None:
        raise DecisionRefused(404, "node_not_found", "Node not found")
    seen["node_run"] = node_run
    pending_inputs = (node_run.data or {}).get("pending_inputs", {}) if isinstance(node_run.data, dict) else {}
    if not isinstance(pending_inputs, dict):
        pending_inputs = {}
    target_host = str(pending_inputs.get("hostname") or "").strip()
    seen["hostname"] = target_host or None  # RB-37: the queued host, named by every refusal's audit row from here on
    if node_run.status != "awaiting_approval":
        raise DecisionRefused(409, "not_awaiting", f"This action is '{node_run.status}', not awaiting approval")
    # §1.2 stale approvals: a change that waited too long must not run — the host state may have drifted
    # since it was queued. Settle it as expired and refuse; the analyst re-launches to act on current state.
    # R11: measured from when the node began awaiting (awaiting_since) so a change queued late in a run still
    # has its full window, falling back to the run's launch time for a pre-R11 row with no awaiting_since.
    if _approval_is_stale(node_run, run, now_utc().replace(tzinfo=None)):
        _won, fold = await _commit_and_fold(run_uuid, lambda: expire_node(run_uuid, node_id))
        # R04: re-evaluate the downstream as the launcher — a node after the expired change settles
        # 'skipped' with the decision's reason, never runs. RB-26: folded into an executor still sweeping the run.
        # RB-34: the settle runs detached (``_schedule``: nothing cancels it) and the 409 waits for it at most
        # ``APPROVE_EXPIRY_WAIT_SECONDS`` (a quick settle shows in the same answer; a slow downstream, CF-8's optional
        # readers, never holds the refusal: the builder reads the run again after one). ``asyncio.wait`` never cancels
        # what it waits on. It never raises, and a crash in it can't turn the 409 into a 500.
        if not fold:
            settle = _schedule(_after_expiry(run, factory))
            await asyncio.wait({settle}, timeout=APPROVE_EXPIRY_WAIT_SECONDS)
        raise DecisionRefused(
            409,
            "expired",
            (
                f"This approval expired (older than {APPROVAL_TTL_MINUTES} minutes). Re-launch the "
                f"playbook to act on the host's current state."
            ),
        )
    node_type = REGISTRY.get(node_run.node_type)
    if node_type is None:
        raise DecisionRefused(400, "unknown_node_type", "Unknown node type")
    node_data = node_run.data if isinstance(node_run.data, dict) else {}
    # Role-by-DB-role: the approver must themselves hold the scope the action requires.
    if not (set(node_type.required_scopes) & user_scopes(approver)):
        raise DecisionRefused(403, "role_refused", "You do not have permission to approve this action")
    # The target must be a host of the run's customer only (the response route would otherwise act on any
    # customer's host of that name). §1.2 critical-asset protection: a change action on a critical asset
    # (DC / server) requires the approver to re-type the hostname — a speed-bump against an accidental
    # quarantine/command. (``pending_inputs`` and ``target_host`` were read with the row, above.)
    # R15: the target as it was queued (R11's column, written at queue time from the agents table). The
    # UNAVAILABLE_SNAPSHOT marker means it couldn't be read then: no identity baseline, which the approver
    # acknowledges. NULL is a row queued before R15.
    raw_snapshot = node_run.target_snapshot if isinstance(getattr(node_run, "target_snapshot", None), dict) else None
    baseline_missing = is_unavailable_snapshot(raw_snapshot)
    snapshot = None if baseline_missing else raw_snapshot
    prior_started_at = node_run.started_at
    shuffle_pin: Optional[Dict[str, Any]] = None
    subject = _drift_subject(node_run.node_type, target_host)
    try:
        # R18 + R47: a change runs only under the endpoint mode (live or simulated) its run was launched in, never the
        # switch as it is now. Refused after the role check (a caller without the scope still gets its 403) and before
        # the cap, any claim or lock, so nothing runs; inside this try, so it is audited like every coded refusal. Deny
        # and Withdraw stay open (``can_decide`` is unchanged), so such an action can still be closed. A dry run is exempt.
        mismatch = mode_mismatch(run)
        if mismatch:
            raise ApprovalRefused(409, "mode_changed", f"{mismatch}. Nothing ran. {CLOSE_HINT}")
        # R15 approver cap first: it doesn't depend on the target, so an approver at the cap is told before any
        # re-typed hostname or self-approval confirmation (counted again with the claim in it, below).
        limit = max_approvals_per_hour()
        now_naive = now_utc().replace(tzinfo=None)
        since = now_naive - timedelta(hours=1)
        used, oldest = await count_recent_approvals(approver.username, since, change_node_types())
        if used >= limit:
            raise _rate_limited(used, limit, oldest, now_naive)
        on_critical_asset, diff = await _judge_target(
            run,
            target_host,
            approver,
            factory,
            snapshot,
            baseline_missing,
            node_run.node_type,
            pending_inputs,
        )
        if on_critical_asset and (not confirm_hostname or confirm_hostname.strip().lower() != target_host.lower()):
            raise DecisionRefused(
                409,
                "critical_asset_unconfirmed",
                f"'{target_host}' is a critical asset — re-type the hostname to confirm this change action before it runs.",
                **_confirmation_facts(confirm_hostname),
            )
        # §1.2 separation of duties: the analyst who launched the run can't approve their own change action by
        # default. A solo responder may override by confirming — it is recorded as a self-approval below. RB-28: the
        # launcher is ``launcher_matches`` (by user id when the run carries one), so a namesake of a deleted launcher is
        # never refused or audited as approving their own run.
        self_approval = launcher_matches(approver, run)
        if self_approval and not allow_self:
            raise DecisionRefused(
                403,
                "self_approval_unconfirmed",
                (
                    "You launched this run, so a different admin should approve a change action you set up. "
                    "Re-approve with confirmation to override and record it as a self-approval."
                ),
            )
        is_shuffle_change = node_run.node_type in shuffle_rules.SHUFFLE_SNAPSHOT_TYPES
        if is_shuffle_change:
            # SH3: only an approver who may decide is answered from Shuffle. A Shuffle block has no host, so the host
            # check above never ties the approver to the run's customer: check it here, before Shuffle is read (a
            # launcher who lost the customer gets a 403 and learns nothing of its Shuffle; the node keeps waiting).
            if not await _approver_sees_customer(approver, run):
                raise DecisionRefused(403, "no_customer_access", _NO_CUSTOMER_ACCESS)
            # The Shuffle action or workflow read again from the run's customer's Shuffle and compared with how it was
            # queued (target_changed / shuffle_check_failed refuse; any other difference is drift to acknowledge).
            from app.playbooks.services import shuffle_approval

            # SB-4: an org known to be refusing runs refuses the approval (nothing spent), except under simulated
            # endpoint actions, where the block sends Shuffle nothing (``mode_mismatch`` above keeps the run's mode and
            # the switch equal, and the runner decides on the switch).
            shuffle_diff, shuffle_pin = await shuffle_approval.judge_approval(
                run.customer_code,
                node_run.node_type,
                pending_inputs,
                raw_snapshot,
                factory,
                refuse_runs_blocked=not simulate_endpoints(),
            )
            diff = {**diff, **shuffle_diff}
        # R15: any other difference (the OS string, the critical flag…) is shown to the approver, who approves
        # knowingly; a fingerprint, when sent, must name the diff as it is now. SH3: for a Shuffle change block the
        # fingerprint is required, since the approved Shuffle state is what runs (an edit after the diff was shown
        # would otherwise run unreviewed).
        if diff:
            changed = drift_labels(node_run.node_type, diff)
            if not acknowledge_drift or (is_shuffle_change and not drift_fingerprint_sent):
                raise ApprovalRefused(
                    409,
                    "drift",
                    (
                        f"{subject[:1].upper()}{subject[1:]} changed since this action was queued ({changed}). Review what changed and "
                        f"approve again acknowledging it."
                    ),
                    diff=diff,
                )
            if drift_fingerprint_sent and drift_fingerprint_sent != drift_fingerprint(diff):
                raise ApprovalRefused(
                    409,
                    "drift",
                    f"What changed on {subject} has changed again ({changed}). Review it and approve again acknowledging it.",
                    diff=diff,
                )
        # Exactly one approver executes it (the serialization point — synchronous, before any background work).
        # R17: owned from before the claim; ``_execute_approved`` (or a put-back below) drops it.
        _own(run_uuid, node_id)
        try:
            claimed = await claim_node_for_approval(run_uuid, node_id, decided_by=approver.username)
        except BaseException:
            _disown(run_uuid, node_id)
            raise
        if not claimed:
            _disown(run_uuid, node_id)
            now_row = await load_node_run(run_uuid, node_id)
            if now_row is not None and now_row.status == "cancelled":
                raise DecisionRefused(409, "cancelled", "This action was cancelled with its run; nothing ran")
            raise DecisionRefused(409, "already_decided", "This action was already decided")
        lock_key: Optional[Tuple[str, str]] = None
        try:
            # Counted again with this claim in it: concurrent approvals at the limit never all pass.
            await _recheck_cap(approver, run_uuid, node_id, limit, since, now_naive)
            if target_host:
                key = host_lock_key(target_host)
                try:
                    holder = await acquire_host_lock(run.customer_code, key, run_uuid, node_id, approver.username, host_lock_ttl())
                except Exception as exc:
                    logger.warning(f"playbook host lock failed: {exception_chain_names(exc)} at {failure_location(exc)}")
                    raise ApprovalRefused(
                        503,
                        "lock_unavailable",
                        (
                            f"Couldn't take the change lock for '{target_host}' right now (the lock store didn't answer). "
                            f"Nothing ran. Try again."
                        ),
                    )
                if holder is not None:
                    raise ApprovalRefused(
                        409,
                        "host_locked",
                        (
                            f"Another change action is running on '{target_host}' (run {holder or 'unknown'}). "
                            f"Try again when it finishes."
                        ),
                        holder_run_id=holder or None,
                    )
                lock_key = (run.customer_code, key)
                # The host's state, read again under the lock: a change on the same host that finished while this
                # approval was being checked may have moved it (quarantined it, re-enrolled it). Judged by the
                # same rules; anything that differs from what the approver approved refuses.
                critical_now, diff_now = await _judge_target(
                    run,
                    target_host,
                    approver,
                    factory,
                    snapshot,
                    baseline_missing,
                    node_run.node_type,
                    pending_inputs,
                )
                if critical_now and (not confirm_hostname or confirm_hostname.strip().lower() != target_host.lower()):
                    raise DecisionRefused(
                        409,
                        "critical_asset_unconfirmed",
                        (f"'{target_host}' is a critical asset — re-type the hostname to confirm this change action " f"before it runs."),
                        **_confirmation_facts(confirm_hostname),
                    )
                on_critical_asset = on_critical_asset or critical_now
                if diff_now != diff:
                    raise ApprovalRefused(
                        409,
                        "drift",
                        (
                            f"What changed on '{target_host}' has changed again ({field_labels(diff_now) or 'nothing now'}). "
                            f"Review it and approve again acknowledging it."
                        ),
                        diff=diff_now,
                    )
            # R17: a cancel that landed while the checks above ran stops the action here (nothing has run yet); the
            # claim is put back below and lands 'cancelled'. R18: so does a read that settled the run 'interrupted'.
            # RB-5: and an engine crash that failed the run (the claim put back lands 'cancelled' with its summary).
            now_status = await load_run_status(run_uuid)
            refused_now = _finished_refusal(now_status)
            if refused_now:
                raise DecisionRefused(409, "run_finished", refused_now)
        except BaseException:
            # Free the host and put the claim back so the node can still be decided (its TTL keeps running from
            # awaiting_since; started_at as before the claim, since nothing ran).
            try:
                if lock_key is not None:
                    await release_host_lock(lock_key[0], lock_key[1], run_uuid, node_id)
                await _put_claim_back(run_uuid, node_id, approver, prior_started_at)
            finally:
                _disown(run_uuid, node_id)
            raise
    except ApprovalRefused as exc:
        await _audit_approval_refusal(run, node_run, approver, target_host, exc)
        raise
    return _ApprovalPlan(
        run=run,
        node_type=node_type,
        node_type_name=node_run.node_type,
        pending_inputs=pending_inputs,
        self_approval=self_approval,
        on_critical_asset=on_critical_asset,
        lock_key=lock_key,
        drift=diff or None,
        prior_started_at=prior_started_at,
        carry={k: node_data[k] for k in APPROVAL_CARRY_KEYS if node_data.get(k)} or None,
        shuffle_pin=shuffle_pin,
    )


async def _settle_stuck_approved_node(run_uuid: str, node_id: str) -> None:
    """A post-claim background failure (the action ran, but ``save``/``audit``/``resume`` raised) would leave
    the approved node ``running`` for good behind a success 200 (R12 finding). PB-10: settle it as an unknown outcome
    (``settle_stuck_node``: ``interrupted`` with ``may_have_run``, never a plain ``error`` whose failure edge would run),
    then reconcile the run (``_reconcile_after_lost_resume``): never a terminal status while a resume would still run a
    deferred block, so Resume can run it. The settle is guarded on ``status='running'``, so it no-ops when the result had
    already been saved (the audit or resume failed after the node was off 'running'). Best-effort: a failure here is
    logged only, with R18's restart sweep as the backstop."""
    try:
        await settle_stuck_node(run_uuid, node_id)
        await _reconcile_after_lost_resume(run_uuid, node_id)
    except Exception as exc:
        logger.error(
            f"could not settle a wedged approved node (run {run_uuid} node {node_id}): "
            f"{exception_chain_names(exc)} at {failure_location(exc)}",
        )


async def _reconcile_after_lost_resume(run_uuid: str, node_id: Optional[str] = None) -> None:
    """PB-10: reconcile a run whose resume after a decision was lost (it raised: a transient database error reading the
    launcher or the run). Unlike ``_refresh_run_status`` it never writes a terminal status over deferred blocks a resume
    would still run (``resweep_would_run``, RB-26's test): such a run is settled ``interrupted`` now
    (``_interrupt_unreadable``, RB-34), so the analyst sees Resume at once and the deferred downstream runs once resumed,
    never a 'completed' run frozen over a skip. Folds into an executor still sweeping the run (it re-sweeps itself). An
    unreadable graph snapshot fails closed (interrupted). ``node_id`` is the approved block whose own bookkeeping called
    this: its ownership is ignored (it is disowned only once this returns). Takes the run's ``_flight_lock``; may raise
    (the callers log it)."""
    async with _flight_lock(run_uuid):
        if run_uuid in _ACTIVE:
            _RESUME_REQUESTED.add(run_uuid)
            return
        loaded = await load_run(run_uuid, reap=False)
        if loaded is None:
            return
        run = loaded["run"]
        if not getattr(run, "dry_run", False) and getattr(run, "status", None) not in FROZEN_RUN_STATUSES:
            try:
                would = resweep_would_run(PlaybookGraph.model_validate(snapshot_graph(run)), loaded.get("nodes") or [])
            except Exception as exc:
                logger.warning(f"Response Builder run {run_uuid}: graph not read after a lost resume ({exception_chain_names(exc)})")
                would = {"<graph unreadable>"}
            if would:
                logger.warning(f"Response Builder run {run_uuid}: interrupted, {len(would)} deferred block(s) a resume would still run")
                if await _interrupt_unreadable(run_uuid, ignore_node=node_id):
                    await _relabel_lost_resume_skips(run_uuid, would)
                return
        await _finalize_from_rows(run_uuid)


async def _relabel_lost_resume_skips(run_uuid: str, node_ids: Set[str]) -> None:
    """PB-10: the deferred skips a lost resume left behind (still reading the generic first-pass text) say that Resume
    runs them (``LOST_RESUME_SKIP_SUMMARY``), which also names the cause in the run's banner (``interrupted_cause``).
    Text only: every status stays 'skipped'. Best effort, never raises."""
    try:
        await relabel_skipped_nodes(run_uuid, sorted(node_ids), LOST_RESUME_SKIP_SUMMARY, only_if_summary=GENERIC_SKIP_SUMMARY)
    except Exception as exc:
        logger.warning(f"Response Builder run {run_uuid}: deferred skips not relabelled after a lost resume ({exception_chain_names(exc)})")


async def _release_plan_lock(plan: _ApprovalPlan, node_id: str) -> None:
    """Release the per-host lock an approval holds (R15). Never raises; the lock's TTL is the backstop."""
    if not plan.lock_key:
        return
    try:
        await release_host_lock(plan.lock_key[0], plan.lock_key[1], plan.run.run_uuid, node_id)
    except Exception as exc:
        logger.warning(f"could not release a playbook host lock: {exception_chain_names(exc)} at {failure_location(exc)}")


async def _execute_approved(plan: _ApprovalPlan, node_id: str, approver: User, factory) -> NodeResult:
    """Run an approved change action **as the approver**, in its own session, save the result, audit
    ``playbook.approve``, then resume the deferred downstream (R04). This is the slow part — up to the
    Velociraptor flow timeout — so R12 runs it inline (``approve_node``) or backgrounded (``decide_approve``).
    Reads only plain columns off the detached ``plan.run`` and opens its own sessions, never the request's.

    The node is already claimed ``running`` by ``_approval_decision``, so a post-claim failure in the save,
    audit or resume below must not leave it wedged ``running`` behind the route's success 200 (R12 finding):
    on any such ``Exception`` the node is settled as an unknown outcome (``_settle_stuck_approved_node``, PB-10) and the
    error is re-raised — the inline ``approve_node`` still surfaces a 500 and the backgrounded ``decide_approve``'s
    ``_schedule`` guard still logs it. The action itself is run through ``_run_node``, which converts its own
    failures into a saved ``error`` result, so this guard covers only the persistence/resume window."""
    try:
        return await _execute_approved_owned(plan, node_id, approver, factory)
    finally:
        _disown(plan.run.run_uuid, node_id)  # R17: taken by ``_approval_decision`` before its claim


def _approved_io(run: Any, node_id: str, values: Dict[str, Any], where: str) -> Optional[Dict[str, Any]]:
    """R21: an approved action's inputs, with their sources from the run's graph snapshot (taint as the executor computed
    it when it queued the block). Never raises."""
    try:
        graph = PlaybookGraph.model_validate(snapshot_graph(run))
        taint = compute_output_taint(graph)
    except Exception as exc:
        logger.warning(f"Response Builder could not read a run's graph for a block's inputs: {exception_chain_names(exc)} [{where}]")
        return None
    return _node_io(graph, node_id, dict(values or {}), taint, where)


async def _execute_approved_owned(plan: _ApprovalPlan, node_id: str, approver: User, factory) -> NodeResult:
    """``_execute_approved``'s body, run while this process owns the claimed node (R17)."""
    run = plan.run
    where = f"run {run.run_uuid} node {node_id} (approved)"
    res: Optional[NodeResult] = None
    fold = False
    saved = False
    try:
        try:

            def approved_ctx(session) -> NodeContext:
                return NodeContext(
                    user=approver,
                    session=session,
                    customer_code=run.customer_code,
                    alert_id=run.alert_id,
                    approved_snapshot=plan.shuffle_pin,
                    node_ref=(run.run_uuid, node_id),  # SB-3: a Shuffle change records its run on this row as it starts
                )

            try:
                # No run_uuid: a run cancel never stops an approved action (R17); it still gets its time limit, and
                # one the engine stops waiting for finishes detached in its own session (its route's bookkeeping lands).
                # R18: beat while the action runs (an approved flow can take minutes), so a read never reaps the run.
                async with _heartbeat_ticker(run.run_uuid):
                    res = await _run_node(
                        plan.node_type,
                        None,
                        plan.pending_inputs,
                        node_id=node_id,
                        type_name=plan.node_type_name,
                        where=where,
                        session_factory=factory,
                        make_ctx=approved_ctx,
                        detach_key=(run.run_uuid, node_id),
                        # RB-36: within the run's stored-result budget, seeded from its rows.
                        run_budget=RunResultBudget(await _seed_result_bytes(run.run_uuid)),
                    )
            except Exception as exc:  # fail open — the run record keeps the (fixed) failure text
                res = _failure_result(node_id, plan.node_type_name, exc, None, where=where)
            res.node_id = node_id
            res.type = plan.node_type_name
            carry = plan.carry or {}
            if res.status == "interrupted":
                # R17: it may have run. Keep what it ran with, for R18 to settle or re-queue it, and (R18) the provenance
                # the approval card showed and any earlier approvals, so a re-queue still warns and still names them.
                res.data = {**(res.data if isinstance(res.data, dict) else {}), **carry, "pending_inputs": plan.pending_inputs}
            elif carry.get("requeued") is not None and (res.data is None or isinstance(res.data, dict)):
                # R18: who approved an earlier attempt that may have run stays on the row (and in the approver cap).
                res.data = {**(res.data or {}), "requeued": carry["requeued"]}
            # R21: what the approved action ran with (``pending_inputs``, exactly what ran as the approver) and where each
            # value came from, worked out from the graph the run executed. A queued change stores only its ``pending_inputs``
            # (in ``data``) until it runs; an answered prompt is not an executed block and records no inputs.
            io = _approved_io(run, node_id, plan.pending_inputs, where)
            # RB-26: saved and folded into an executor still sweeping this run in one critical section, so its finalize
            # never freezes the run over the deferred downstream this result opens.
            audit_value = _approve_audit_value(plan, node_id, res.status)
            # RB-26: the approval is audited in the save's critical section, before an executor still sweeping the run is
            # flagged, so what its result opens is never on record before the approval itself.
            _saved, fold = await _commit_and_fold(
                run.run_uuid,
                lambda: save_approved_node_result(run.run_uuid, node_id, res, approver.username, io=io),
                won=lambda _out: True,
                after=lambda: record_audit_event(
                    action="playbook.approve",
                    actor_user_id=getattr(approver, "id", None),
                    actor_username=approver.username,
                    customer_code=run.customer_code,
                    entity_type="playbook_run",
                    entity_id=run.run_uuid,
                    new_value=audit_value,
                ),
            )
            saved = True
        finally:
            # R15: the host is free again once this action settled — or raised, or was cancelled. R17: an action that
            # timed out may still be acting on the host, so its lock is kept until the TTL frees it. PB-10: so is one that
            # ran but whose result was never saved (its outcome is unknown).
            if res is not None and res.status == "interrupted":
                logger.info(f"keeping the host lock of an interrupted approved action until its TTL [{where}]")
            elif res is not None and not saved:
                logger.info(f"keeping the host lock of an approved action whose outcome is unknown until its TTL [{where}]")
            else:
                await _release_plan_lock(plan, node_id)
        # R04: the change ran — now let its deferred downstream run exactly once, as the launcher (R03). RB-26: an
        # executor still sweeping the run was flagged with the save and re-sweeps it itself.
        if not fold:
            await _resume_after_decision(run, factory)
        return res
    except Exception:
        # The action may have run; a failure persisting/resuming it would strand the node 'running'. Settle it as an
        # unknown outcome (no-op if the save already landed) and re-raise so the caller still sees the failure. PB-10: an
        # action that ran but whose result was never saved is audited with an unknown result (``record_audit_event`` never
        # raises).
        if res is not None and not saved:
            await record_audit_event(
                action="playbook.approve",
                actor_user_id=getattr(approver, "id", None),
                actor_username=approver.username,
                customer_code=run.customer_code,
                entity_type="playbook_run",
                entity_id=run.run_uuid,
                result=AuditResult.UNKNOWN,
                new_value=_approve_audit_value(plan, node_id, "unknown"),
            )
        await _settle_stuck_approved_node(run.run_uuid, node_id)
        raise


def _approve_audit_value(plan: _ApprovalPlan, node_id: str, result: str) -> Dict[str, Any]:
    """The ``playbook.approve`` audit row's value for an approved action (``result``: its status, or PB-10's
    ``unknown`` when its result could not be saved). Pure."""
    value: Dict[str, Any] = {
        "node_id": node_id,
        "node_type": plan.node_type_name,
        "result": result,
        "self_approved": plan.self_approval,
        "critical_asset": plan.on_critical_asset,
    }
    if plan.drift:
        value["drift_acknowledged"] = plan.drift
    return value


async def approve_node(
    run_uuid: str,
    node_id: str,
    approver: User,
    session_factory: Optional[Callable[[], object]] = None,
    allow_self: bool = False,
    confirm_hostname: Optional[str] = None,
    acknowledge_drift: bool = False,
    drift_fingerprint: Optional[str] = None,
):
    """Approve a pending change node and run it **as the approver** inline — every check, the guarded claim
    and the action all happen before this returns the executed ``NodeResult``. Kept for the direct-call tests
    and any inline use; the routes use ``decide_approve`` (background execution, R12). Raises ``HTTPException``
    for an unknown run/node, a node not awaiting approval, an approver without the node's role, a target host
    that is not the run's customer's alone (409), a critical asset without its re-typed hostname, a
    self-approval without ``allow_self``, or a race another approver already won; and ``ApprovalRefused`` for
    an R15 guard (target changed, already in state, unacknowledged drift, host locked, approver cap).
    """
    factory = session_factory or AsyncSessionLocal
    plan = await _approval_decision(
        run_uuid,
        node_id,
        approver,
        factory,
        allow_self,
        confirm_hostname,
        acknowledge_drift,
        drift_fingerprint,
    )
    return await _execute_approved(plan, node_id, approver, factory)


async def decide_approve(
    run_uuid: str,
    node_id: str,
    approver: User,
    session_factory: Optional[Callable[[], object]] = None,
    allow_self: bool = False,
    confirm_hostname: Optional[str] = None,
    acknowledge_drift: bool = False,
    drift_fingerprint: Optional[str] = None,
) -> Optional[asyncio.Task]:
    """R12: run every approval check and the guarded one-winner claim synchronously (so a refusal keeps its
    403/404/409 and a double-approve yields exactly one execution), then schedule the slow work — running the
    approved action as the approver and resuming the graph — in the background. The route returns at once with
    the node now 'running' (the claim set it so); a later poll shows it settle. Returns the strong-ref'd
    background task. R15's guards (drift, host lock, approver cap) refuse here, synchronously."""
    factory = session_factory or AsyncSessionLocal
    plan = await _approval_decision(
        run_uuid,
        node_id,
        approver,
        factory,
        allow_self,
        confirm_hostname,
        acknowledge_drift,
        drift_fingerprint,
    )
    try:
        # The claim set the node 'running'; the run row is still the launch finalize's stale 'awaiting_approval'
        # and the next run-level write is inside the backgrounded executor. Mark it 'running' now (R12 finding) so
        # a poll during the backgrounded action reads 'running', not 'awaiting approval' — which an approver could
        # misread as still-pending and approve again or escalate. No completed_at is stamped.
        await mark_run_running(run_uuid)
        return _schedule(_execute_approved(plan, node_id, approver, factory))
    except BaseException:
        # Nothing was scheduled: free the host and put the claim back so the action can still be decided.
        try:
            await _release_plan_lock(plan, node_id)
            await _put_claim_back(run_uuid, node_id, approver, plan.prior_started_at)
        finally:
            _disown(run_uuid, node_id)
        raise


#: Status → glyph for the collated run-summary comment.
_SUMMARY_MARK = {
    "ok": "[ok]",
    "error": "[error]",
    "empty": "[none]",
    "blocked": "[blocked]",
    "skipped": "[skipped]",
    "awaiting_approval": "[awaiting approval]",
    "denied": "[denied]",
    "awaiting_prompt": "[awaiting answer]",
    "expired": "[expired]",
    "pending": "[pending]",
    "running": "[running]",
    "cancelled": "[cancelled]",
    "interrupted": "[interrupted]",
    "dismissed": "[not re-run]",
}

#: Each summary line's result text is capped at this many characters, the whole comment at the body cap
#: (minus room for the trailer), so a run with many/long results can't post an unbounded comment.
SUMMARY_LINE_CHARS = 300
SUMMARY_BODY_CHARS = 8000
_SUMMARY_RESERVE = 160

#: Fixed wording for a block with no summary text (an error's own text stays in the SOC console: the
#: comment is customer-visible, and the reader may be the customer).
_SUMMARY_FALLBACK = {
    "error": "failed (details in the SOC console)",
    "pending": "not run yet",
    "running": "still running",
    "awaiting_approval": "waiting for approval",
    "awaiting_prompt": "waiting for an answer",
    "denied": "denied",
    "expired": "approval expired",
    "skipped": "skipped",
    "blocked": "condition not met",
    "empty": "no result",
    "ok": "done",
    "cancelled": "cancelled",
    "interrupted": "outcome not recorded",
    "dismissed": "not run again",
}

#: R18: statuses whose line is always the fixed wording, never the stored summary: what a restart or a timeout left
#: (``RESTART_SUMMARY``, "it may have run"…) is SOC detail, and the comment may be read by the customer.
_SUMMARY_FIXED_STATUSES = frozenset({"interrupted", "dismissed"})


def build_run_summary(nodes, names: Optional[Dict[str, str]] = None, simulated: bool = False) -> Tuple[str, Dict[str, Any]]:
    """The run-summary comment for a run's node rows, and stats about it. Pure.

    A node summary can carry attacker-influenced text (an intel string, an event field, a comment) and
    the comment is customer-visible, so every line is stripped, redacted, escaped, defanged and clamped
    (``render_untrusted``); labels come from the registry (never the stored type string) and a node's
    ``error`` text (exception text) is never included. Lines past the body cap are counted in a trailer.
    ``names`` (block id → name) adds each block's name after its label; a name is analyst text, escaped and
    redacted like any untrusted text. Without names the output is unchanged.

    R11: when ``simulated`` the body opens with a fixed 'SIMULATED RUN' banner and each line whose node
    actually faked an endpoint (its stored ``data['simulated'] is True``) is tagged ``[simulated]`` — a real
    containment never reads as a simulated one and vice versa. The banner and tag are constant trusted
    strings wrapped around ``render_untrusted``'s output, so the sanitizer is never bypassed. With
    ``simulated=False`` the output is byte-identical to before.
    """
    body = ("SIMULATED RUN: no endpoint was changed.\n" if simulated else "") + "Response Builder run summary:"
    lines = 0
    omitted = 0
    redactions = 0
    budget = SUMMARY_BODY_CHARS - _SUMMARY_RESERVE
    for n in nodes:
        node_type = REGISTRY.get(str(getattr(n, "node_type", "") or ""))
        label = node_type.label if node_type is not None else "unknown block"
        status = str(getattr(n, "status", "") or "")
        mark = _SUMMARY_MARK.get(status) or "[" + re.sub(r"[^a-z_]", "", status)[:30] + "]"
        stored = None if status in _SUMMARY_FIXED_STATUSES else getattr(n, "summary", None)
        summary_text = stored or _SUMMARY_FALLBACK.get(status) or "no result"
        safe = render_untrusted(summary_text, limit=SUMMARY_LINE_CHARS)
        name = (names or {}).get(str(getattr(n, "node_id", "") or ""))
        head = label
        name_redactions = 0
        if name:
            safe_name = render_untrusted(name, limit=SUMMARY_LINE_CHARS)
            head = f"{label} ({safe_name.text})"
            name_redactions = safe_name.redactions
        # Tag only a node that actually faked an endpoint (its own stored data says so) — never a denied,
        # expired or errored change node that never ran. A fixed literal, not built from node data.
        node_data = getattr(n, "data", None)
        tag = "[simulated] " if (simulated and isinstance(node_data, dict) and node_data.get("simulated") is True) else ""
        line = f"- {mark} {tag}{head}: {safe.text}"
        if omitted or len(body) + 1 + len(line) > budget:
            omitted += 1
            continue
        body += "\n" + line
        lines += 1
        redactions += safe.redactions + name_redactions
    if omitted:
        body += f"\n… {omitted} more result(s) not shown (length limit)"
    return body, {"lines": lines, "omitted": omitted, "redactions": redactions, "truncated": omitted > 0}


async def post_run_summary(run_uuid: str, user: User, session_factory: Optional[Callable[[], object]] = None) -> Dict:
    """Collate a run's per-node results into one (sanitized) comment on the alert it was launched from.

    CF-5: the comment is customer-visible, so it is posted once, for a final run only. A run still running, awaiting a
    decision or prompt, interrupted (not final until recovered), or with a block still finishing (a cancelled run's
    approved action) is refused 409 ``summary_not_final``; a run whose summary was already posted 409
    ``summary_already_posted``. The marker (who, when) is claimed in the run's ``graph_snapshot`` JSON by one guarded
    UPDATE before the comment is posted (one winner, final-status check included), and released only when the post
    raised before the comment was written; a cancellation keeps it (the comment may have landed: a "posted" that
    wasn't beats a duplicate the customer sees)."""
    factory = session_factory or AsyncSessionLocal
    loaded = await load_run(run_uuid, reap=False)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Run not found")
    run = loaded["run"]
    # R13: launcher / admin / in-tenant responder may post the summary. An admin short-circuits before the session is
    # read, but a launcher or *responder* caller reaches ``check_customer_access`` and the alert's visibility (RB-28),
    # which read ``vs`` — so such a direct call must pass a real factory, never ``_null_session``.
    async with factory() as vs:
        if not await can_view_run(user, run, vs):
            raise HTTPException(status_code=404, detail="Run not found")
    # R18: the reaper looks only once the caller may see the run.
    loaded = await reap_loaded(loaded)
    run = loaded["run"]
    if run.alert_id is None:
        raise HTTPException(status_code=400, detail="This run was not launched from an alert")
    if getattr(run, "dry_run", False):
        raise HTTPException(
            status_code=400,
            detail="A dry run executed nothing — launch the playbook for real before posting its summary",
        )
    if getattr(run, "status", None) not in TERMINAL_RUN_STATUSES or any(getattr(n, "status", None) == "running" for n in loaded["nodes"]):
        raise SummaryRefused("summary_not_final", SUMMARY_NOT_FINAL)
    prior = snapshot_summary_posted(run)
    if prior is not None:
        raise SummaryRefused("summary_already_posted", SUMMARY_ALREADY_POSTED, prior)
    body, stats = build_run_summary(loaded["nodes"], snapshot_block_names(run), simulated=getattr(run, "simulated", False))

    from app.incidents.routes.db_operations import create_comment_endpoint
    from app.incidents.schema.db_operations import CommentCreate
    from app.playbooks.services.question_guard import keep_customer_questions_open

    async with factory() as session:
        # The summary lists what the run read, and the comment is customer-visible: it may only land on an
        # alert of the run's own customer (the launch pins the run's customer to its alert's).
        owner = await comment_target_customer(session, user, "alert", run.alert_id)
        if not run.customer_code or owner != run.customer_code:
            raise HTTPException(
                status_code=400,
                detail="This run's customer doesn't match its alert's customer, so its summary can't be posted there",
            )
        # CF-5: claim the run's one summary first (guarded on a final status and no marker yet), then post.
        at = now_utc().strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        if not await claim_summary_post(run_uuid, user.username, at):
            posted = await load_summary_posted(run_uuid)
            if posted is not None:
                raise SummaryRefused("summary_already_posted", SUMMARY_ALREADY_POSTED, posted)
            raise SummaryRefused("summary_not_final", SUMMARY_NOT_FINAL)
        written = False
        try:
            # Posting the summary doesn't answer the customer's open "Ask the SOC" questions on the alert.
            async with keep_customer_questions_open(session, "alert", run.alert_id, user.username):
                await create_comment_endpoint(CommentCreate(alert_id=run.alert_id, comment=body, user_name=user.username), user, session)
                written = True
        except Exception:
            # The comment wasn't written: take the claim back so the summary can be posted again. A cancellation
            # (a BaseException) keeps it, since the comment may have landed.
            if not written:
                try:
                    await release_summary_post(run_uuid)
                except Exception as exc:  # noqa: BLE001 - the post's own error is the one to report
                    logger.warning(f"Response Builder run {run_uuid}: summary marker not released: {type(exc).__name__}")
            raise
    await record_audit_event(
        action="playbook.post_summary",
        actor_user_id=getattr(user, "id", None),
        actor_username=user.username,
        customer_code=run.customer_code,
        entity_type="playbook_run",
        entity_id=run_uuid,
        new_value={"alert_id": run.alert_id, **stats},
    )
    return {
        "alert_id": run.alert_id,
        "lines": stats["lines"],
        "redactions": stats["redactions"],
        "truncated": stats["truncated"],
        "summary_posted": {"by": user.username, "at": at},
    }


def _clean_reason(reason: Any) -> str:
    """RB-10: a Deny or Withdraw reason as stored (``domain.decision_reason``), ``""`` for none. A refused one is a 422
    with the fixed text (never the value). Pure: it reads no state, so a refused reason changes nothing. The reason is
    the decider's own words: it is stored and audited, never logged."""
    try:
        return clean_decision_reason(reason) or ""
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


async def _deny_decision(run_uuid: str, node_id: str, approver: User, reason: str):
    """``_deny_checks``, with every refusal once the caller may see the run audited as a failed ``playbook.deny`` (RB-37)."""
    return await _audited_decision("playbook.deny", approver, lambda seen: _deny_checks(run_uuid, node_id, approver, reason, seen=seen))


async def _deny_checks(run_uuid: str, node_id: str, approver: User, reason: str, *, seen: Dict[str, Any]):
    """Every deny check and the guarded one-winner deny — all synchronous (R12). A refusal keeps its
    404/409/403; the guarded ``deny_node`` is the serialization point. Returns ``(run, folded)``: RB-26, the deny is
    committed and folded into an executor still sweeping the run in one critical section (``_commit_and_fold``), and a
    folded deny starts no resume of its own. RB-10: the reason is
    cleaned again first (a direct caller can't skip the route's schema), stored as the denied block's reason and audited
    in ``new_value.reason`` (``None`` without one); never logged."""
    reason = _clean_reason(reason)
    loaded = await load_run(run_uuid, reap=False)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Run not found")
    run = loaded["run"]
    # R13: launcher / admin / in-tenant responder may decide (see ``_approval_decision``). Own
    # ``AsyncSessionLocal`` for the view check, never ``session_factory`` (there is none here anyway).
    async with AsyncSessionLocal() as vs:
        if not await can_view_run(approver, run, vs):
            raise HTTPException(status_code=404, detail="Run not found")
    loaded = await reap_loaded(loaded)  # R18: only once the caller may see the run
    seen["run"] = loaded["run"]  # RB-37: from here on, a refusal is audited
    node_run = await load_node_run(run_uuid, node_id)
    if node_run is None:
        raise DecisionRefused(404, "node_not_found", "Node not found")
    seen["node_run"] = node_run
    if node_run.status != "awaiting_approval":
        raise DecisionRefused(409, "not_awaiting", f"This action is '{node_run.status}', not awaiting approval")
    # RB-5: a row still awaiting on a finished or failed run (one an engine crash left before RB-5) is never decided.
    # After the node check, so the node-level texts are unchanged. An interrupted run stays deniable (R18).
    if loaded["run"].status in TERMINAL_RUN_STATUSES:
        raise DecisionRefused(409, "run_finished", _finished_refusal(loaded["run"].status))
    node_type = REGISTRY.get(node_run.node_type)
    if node_type is not None and not (set(node_type.required_scopes) & user_scopes(approver)):
        raise DecisionRefused(403, "role_refused", "You do not have permission to decide this action")
    # RB-26: audited in the deny's critical section, before an executor still sweeping the run is flagged, so a block
    # the deny lets run (CF-8) is never on record before the deny.
    won, fold = await _commit_and_fold(
        run_uuid,
        lambda: deny_node(run_uuid, node_id, approver.username, reason),
        after=lambda: record_audit_event(
            action="playbook.deny",
            actor_user_id=getattr(approver, "id", None),
            actor_username=approver.username,
            customer_code=loaded["run"].customer_code,
            entity_type="playbook_run",
            entity_id=run_uuid,
            new_value={"node_id": node_id, "node_type": node_run.node_type, "reason": reason or None},
        ),
    )
    if not won:
        raise DecisionRefused(409, "already_decided", "This action was already decided")
    return loaded["run"], fold


async def deny_run_node(run_uuid: str, node_id: str, approver: User, reason: str):
    """Deny a pending change node so it never runs (inline resume). Kept for the direct-call tests; the route
    uses ``decide_deny``."""
    run, fold = await _deny_decision(run_uuid, node_id, approver, reason)
    # R04: the change was denied — settle its deferred downstream 'skipped' with the reason, as the launcher. RB-26: an
    # active executor was flagged with the deny and re-sweeps it itself.
    if not fold:
        await _resume_after_decision(run)


async def decide_deny(run_uuid: str, node_id: str, approver: User, reason: str) -> Optional[asyncio.Task]:
    """R12: deny a pending change node synchronously (refusals keep their 403/404/409 and a double-deny is
    serialized by the guarded ``deny_node``), then settle its deferred downstream 'skipped' in the background.
    A deny's resume mostly skips an already-deferred downstream; CF-8: it may also run the blocks that read the denied
    change through an optional binding (with their default, as the launcher, under the R16 write budget), a Format or a
    comment write, never a change action. Returns the strong-ref'd background task, or None when the deny folded into an
    executor still sweeping the run (RB-26: it re-sweeps itself)."""
    run, fold = await _deny_decision(run_uuid, node_id, approver, reason)
    return None if fold else _schedule(_resume_after_decision(run))


async def _withdraw_decision(run_uuid: str, node_id: str, user: User, reason: str = ""):
    """``_withdraw_checks``, with every refusal once the launcher may see the run audited as a failed
    ``playbook.withdraw`` (RB-37)."""
    return await _audited_decision("playbook.withdraw", user, lambda seen: _withdraw_checks(run_uuid, node_id, user, reason, seen=seen))


async def _withdraw_checks(run_uuid: str, node_id: str, user: User, reason: str = "", *, seen: Dict[str, Any]):
    """Launcher-only withdraw check and the guarded one-winner transition (R13) — all synchronous. Only the
    analyst who launched the run may cancel a change they queued (``launcher_matches``, RB-28: by user id when the run
    carries one, and only while they may still view the run); anyone
    else, an admin included, gets 404 (an admin/responder may *decide* a change, not withdraw someone else's).
    The guarded ``withdraw_node`` (awaiting_approval → withdrawn) is the serialization point: a second
    withdraw, or a node no longer awaiting, is a 409. Audited ``playbook.withdraw``. Returns ``(run, folded)``, as
    ``_deny_decision`` (RB-26).
    RB-10: an optional reason, cleaned as a deny's (a 422 first), stored as the withdrawn block's reason and audited in
    ``new_value.reason``; never logged."""
    reason = _clean_reason(reason)
    loaded = await load_run(run_uuid, reap=False)
    if loaded is None or not launcher_matches(user, loaded["run"]):
        raise HTTPException(status_code=404, detail="Run not found")
    # RB-28: the launcher withdraws only while they may still see the run (its customer and its alert).
    async with AsyncSessionLocal() as vs:
        if not await can_view_run(user, loaded["run"], vs):
            raise HTTPException(status_code=404, detail="Run not found")
    run = (await reap_loaded(loaded))["run"]  # R18: only once the caller may see the run
    seen["run"] = run  # RB-37: from here on, a refusal is audited
    node_run = await load_node_run(run_uuid, node_id)
    if node_run is None:
        raise DecisionRefused(404, "node_not_found", "Node not found")
    seen["node_run"] = node_run
    if node_run.status != "awaiting_approval":
        raise DecisionRefused(409, "not_awaiting", f"This action is '{node_run.status}', not awaiting approval")
    # RB-5: as for a deny (an interrupted run stays withdrawable, R18).
    if run.status in TERMINAL_RUN_STATUSES:
        raise DecisionRefused(409, "run_finished", _finished_refusal(run.status, withdraw=True))
    # RB-26: audited in the withdraw's critical section, as a deny is.
    won, fold = await _commit_and_fold(
        run_uuid,
        lambda: withdraw_node(run_uuid, node_id, user.username, reason),
        after=lambda: record_audit_event(
            action="playbook.withdraw",
            actor_user_id=getattr(user, "id", None),
            actor_username=user.username,
            customer_code=run.customer_code,
            entity_type="playbook_run",
            entity_id=run_uuid,
            new_value={"node_id": node_id, "node_type": node_run.node_type, "reason": reason or None},
        ),
    )
    if not won:
        raise DecisionRefused(409, "already_decided", "This action was already decided")
    return run, fold


async def withdraw_run_node(
    run_uuid: str,
    node_id: str,
    user: User,
    session_factory: Optional[Callable[[], object]] = None,
    *,
    reason: str = "",
):
    """Withdraw a pending change node the caller launched, then settle its deferred downstream 'skipped'
    inline **as the launcher** (R04's defer/skip path — a withdrawn change closes its downstream exactly
    like a denied one; CF-8: an optional reader of it runs with its default, as after a
    deny). Kept for the direct-call tests; the route uses ``decide_withdraw``. RB-10: an optional ``reason``."""
    run, fold = await _withdraw_decision(run_uuid, node_id, user, reason)
    if not fold:  # RB-26: an active executor was flagged with the withdraw and re-sweeps it itself
        await _resume_after_decision(run, session_factory)


async def decide_withdraw(
    run_uuid: str,
    node_id: str,
    user: User,
    session_factory: Optional[Callable[[], object]] = None,
    *,
    reason: str = "",
) -> Optional[asyncio.Task]:
    """R13 route path: withdraw synchronously (a 404/409 stays synchronous and a double-withdraw is serialized
    by the guarded ``withdraw_node``), then settle the deferred downstream 'skipped' in the background, like
    ``decide_deny``. Returns the strong-ref'd background task, or None when the withdraw folded into an executor still
    sweeping the run (RB-26). RB-10: an optional ``reason`` (a 422 when refused)."""
    run, fold = await _withdraw_decision(run_uuid, node_id, user, reason)
    return None if fold else _schedule(_resume_after_decision(run, session_factory))


async def decide_cancel(run_uuid: str, user: User) -> Dict[str, Any]:
    """Cancel a run (R17): later waves never start, its in-flight blocks are stopped, and its pending, awaiting-approval
    and awaiting-prompt blocks (and the skips deferred behind an open block) settle ``cancelled``.

    Who may: ``cancel_basis`` (the launcher, an admin by ``role_id``, or a decider). A caller who may see the run gets a
    409 once it is finished or already cancelled (a decider's second click included: the gate that made them a decider
    is gone by then); anyone else gets 404, like an unknown run. The rows move in one guarded transaction
    (``cancel_run_rows``, the one-winner point), and ``playbook.cancel`` is audited right after it, before anything that
    can wait or fail. Then, under the run's ``_flight_lock`` and with no await, an active executor is flagged and the run's
    in-flight **read** block tasks are cancelled, never the executor's or a request's own task. A write or change block
    already running is never stopped: its route commits and then records its audit, SLA and notification, so it finishes
    and records its true result (``_run_node``). Every later claim or mark re-reads the run and undoes itself into
    'cancelled' (check-after-act), so nothing new starts even across a race. An approved action already executing
    finishes as its approver, and nothing runs after it (``resume_run`` returns on a cancelled run). The cancel waits at
    most ``CANCEL_SETTLE_SECONDS`` (no session held) for the executor to leave, then settles any row still 'running'
    that no one in this process owns (an executor gone with a restart): ``interrupted`` (``may_have_run``) for a write
    or change, ``cancelled`` for a read. RB-5: an engine crash settles a run the same way (``_settle_crashed_run``)."""
    loaded = await load_run(run_uuid, reap=False)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Run not found")
    run = loaded["run"]
    async with AsyncSessionLocal() as s:
        basis = await cancel_basis(user, run, loaded["nodes"], s)
        # A viewer is told the run is over (409); only someone who can't see it gets the 404. Viewers see the run
        # anyway, so the 409 leaks nothing.
        viewer = basis is not None or await can_view_run(user, run, s)
    if not viewer:
        raise HTTPException(status_code=404, detail="Run not found")
    # R18: the reaper looks only once the caller may see the run.
    loaded = await reap_loaded(loaded)
    run = loaded["run"]
    if run.status == "cancelled":
        raise HTTPException(status_code=409, detail="This run was already cancelled")
    if run.status in TERMINAL_RUN_STATUSES:
        raise HTTPException(status_code=409, detail=f"This run is '{run.status}', so there is nothing to cancel")
    if basis is None:
        raise HTTPException(status_code=404, detail="Run not found")
    try:
        graph = PlaybookGraph.model_validate(snapshot_graph(run))
        deps = _dependency_map(graph)
    except Exception:
        graph, deps = None, {}

    def _deferred(statuses: Dict[str, str]) -> Set[str]:
        return deferred_skips(graph, statuses)

    moved = await cancel_run_rows(run_uuid, user.username, deps, deferred=_deferred if graph is not None else None)
    if moved is None:
        now_status = await load_run_status(run_uuid)
        if now_status == "cancelled":
            raise HTTPException(status_code=409, detail="This run was already cancelled")
        raise HTTPException(status_code=409, detail=f"This run is '{now_status}', so there is nothing to cancel")
    # Audited before anything can wait or fail: the cancel has landed, and who did it must be on record.
    await record_audit_event(
        action="playbook.cancel",
        actor_user_id=getattr(user, "id", None),
        actor_username=user.username,
        customer_code=run.customer_code,
        entity_type="playbook_run",
        entity_id=run_uuid,
        new_value={"basis": basis, "previous_status": run.status, "cancelled": moved},
    )
    async with _flight_lock(run_uuid):
        was_active = run_uuid in _ACTIVE
        tasks: List[asyncio.Task] = []
        if was_active:
            _CANCEL_REQUESTED.add(run_uuid)
            _signal_stop(run_uuid)  # RB-8: the blocks queued for a slot leave without one
            tasks = [t for t in _NODE_TASKS.get(run_uuid, ()) if not t.done()]
            for t in tasks:
                t.cancel()
    summary: Dict[str, Any] = {"basis": basis, "previous_status": run.status, "cancelled": moved, "in_flight_blocks": len(tasks)}
    try:
        if was_active:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + CANCEL_SETTLE_SECONDS
            while run_uuid in _ACTIVE and loop.time() < deadline:
                await asyncio.sleep(0.05)
        orphans = await _settle_orphans(run_uuid, by_type={n.node_id: n.node_type for n in loaded["nodes"]})
        after = await load_run(run_uuid)
        nodes = after["nodes"] if after is not None else []
        summary.update(
            orphans_settled=orphans,
            still_running=sorted(n.node_id for n in nodes if n.status == "running" and not n.decided_by),
            approved_still_running=sorted(n.node_id for n in nodes if n.status == "running" and n.decided_by),
        )
        if orphans:
            await _refresh_run_status(run_uuid)
    except Exception as exc:  # the cancel itself landed and was audited; the follow-up is best effort
        logger.warning(f"Response Builder run {run_uuid}: cancel follow-up failed ({exception_chain_names(exc)})")
    logger.info(
        f"Response Builder run {run_uuid} cancelled by {user.username} ({basis}): {sum(moved.values())} block(s) settled, "
        f"{len(tasks)} stopped in flight, orphans settled {summary.get('orphans_settled', [])}, still running "
        f"{summary.get('still_running', [])}, approved still running {summary.get('approved_still_running', [])}",
    )
    return summary


async def _settle_orphans(
    run_uuid: str,
    by_type: Dict[str, str],
    reason: Optional[str] = None,
    finished_at: Optional[datetime] = None,
) -> List[str]:
    """Settle the run's rows still 'running' that no one in this process owns (R17; ``_OWNED_NODES``): their executor
    is gone (a restart), so nothing would ever settle them. A write or change reads ``interrupted`` (``may_have_run``),
    a read ``cancelled``. Guarded on 'running', so a block that saved its own result first is kept. Per process, like
    the rest of the engine's in-flight state. ``reason`` (RB-5, the engine-crash path, ``_settle_crashed_run``): the
    same rule, with the crash's summary and ``engine_error`` in place of the cancel's texts; without it, the cancel's
    texts and data are unchanged. ``finished_at`` (RB-5b, a failed run settled when it is read): each row is stamped with
    the later of its start and that time (when the run stopped), never the time of the read; default now."""
    loaded = await load_run(run_uuid)
    settled: List[str] = []
    for n in (loaded or {}).get("nodes", []):
        if n.status != "running" or _is_owned(run_uuid, n.node_id):
            continue
        node_type = REGISTRY.get(by_type.get(n.node_id) or n.node_type)
        if reason is not None:
            if node_type is None or _changes_something(node_type):
                result = NodeResult(
                    n.node_id,
                    n.node_type,
                    "interrupted",
                    summary=reason,
                    error=(
                        "It was running when CoPilot hit an internal error and nothing is running it now; it may have run, "
                        "so check before running it again"
                    ),
                    data={"may_have_run": True, "engine_error": True, "orphaned": True},
                )
            else:
                result = NodeResult(n.node_id, n.node_type, "cancelled", summary=reason)
        elif node_type is None or _changes_something(node_type):
            result = NodeResult(
                n.node_id,
                n.node_type,
                "interrupted",
                summary="Its run was cancelled and nothing was still running it — the outcome is unknown",
                error=(
                    "It was running when the run was cancelled and nothing is running it now; it may have run, so check "
                    "before running it again"
                ),
                data={"may_have_run": True, "cancelled": True, "orphaned": True},
            )
        else:
            result = NodeResult(n.node_id, n.node_type, "cancelled", summary="Cancelled while it ran")
        stamp: Optional[datetime] = None
        if finished_at is not None:
            started = n.started_at.replace(tzinfo=None) if isinstance(n.started_at, datetime) else None
            stamp = max(started, finished_at) if started is not None else finished_at
        if await settle_orphaned_running(run_uuid, n.node_id, result, finished_at=stamp):
            settled.append(n.node_id)
    return sorted(settled)


# --- R18: restart recovery (resume an interrupted run, settle an interrupted block) -----------------------------------


def mode_mismatch(run: Any) -> Optional[str]:
    """Why a run can't be resumed, settled, or have any change approved now (R18, R47), or None: its endpoint mode (R11's
    ``mode``, stamped at launch) differs from the switch as it is now, which a backend restart may have changed. A run
    launched simulated would make a real change under a 'SIMULATED RUN' summary, and a live one would fake its
    containment. A dry run touches no endpoint either way."""
    if getattr(run, "dry_run", False):
        return None
    launched = str(getattr(run, "mode", None) or "live")
    now = "simulated" if simulate_endpoints() else "live"
    if launched == now:
        return None
    return (
        f"This run was launched with {launched} endpoint actions, and endpoint actions are {now} now. Re-launch the "
        f"playbook to act under the current mode"
    )


async def recovery_holds(run: Any, nodes: Any) -> Tuple[Set[str], Dict[str, Optional[datetime]]]:
    """What still holds a run's interrupted blocks (R18): ``busy``, those this process is still working on (an owned or
    detached block), and ``held``, the interrupted change actions of a real run whose own per-host lock is still live
    (its action may still be acting on the host: R17 keeps the lock until its TTL), with when that lock expires — None
    when the lock store couldn't be read (fail closed: treated as held)."""
    busy = {n.node_id for n in (nodes or []) if n.status == "interrupted" and node_is_busy(run.run_uuid, n.node_id)}
    held: Dict[str, Optional[datetime]] = {}
    if getattr(run, "dry_run", False):
        return busy, held
    for n in nodes or []:
        if n.status != "interrupted" or recovery_kind(n.node_type) != "change":
            continue
        data = n.data if isinstance(n.data, dict) else {}
        pending = data.get("pending_inputs")
        if not isinstance(pending, dict):
            continue
        host = str(pending.get("hostname") or "").strip()
        if not host or not run.customer_code:
            continue
        try:
            until = await own_lock_until(run.customer_code, host, run.run_uuid, n.node_id)
        except Exception as exc:
            logger.warning(f"Response Builder run {run.run_uuid}: host lock read failed ({exception_chain_names(exc)})")
            held[n.node_id] = None
            continue
        if until is not None:
            held[n.node_id] = until
    return busy, held


#: The name the pre-review code used.
_recovery_holds = recovery_holds


def _ancestors(node_id: str, deps: Dict[str, Set[str]]) -> Set[str]:
    """Every block ``node_id`` runs after, directly or not. Pure."""
    seen: Set[str] = set()
    stack = list(deps.get(node_id) or ())
    while stack:
        nid = stack.pop()
        if nid in seen:
            continue
        seen.add(nid)
        stack.extend(deps.get(nid) or ())
    return seen


def resume_outlook(run: Any, nodes: Any, busy: Set[str], held: Set[str]) -> Dict[str, Any]:
    """What a resume of an interrupted run would do now (R18). Pure.

    ``moves``: the interrupted blocks it would run again or re-queue for approval (``resume_run_rows``'s rule).
    ``needs_settle`` (writes of a real run), ``waiting_for_lock`` (changes whose own host lock still lives) and
    ``still_finishing`` (busy in this process): the interrupted blocks it would leave as they are. ``progress``: it would
    move something, a block above or a pending block with nothing left blocked or waiting upstream of it. SB-15: a
    Shuffle write or change still waiting at a User Input step is in ``needs_settle`` and in ``waiting_input`` (a resume
    never re-queues it: ``domain.shuffle.waiting_for_input``)."""
    dry = bool(getattr(run, "dry_run", False))
    moves: List[str] = []
    needs_settle: List[str] = []
    waiting_input: List[str] = []
    waiting_for_lock: List[str] = []
    still_finishing: List[str] = []
    statuses: Dict[str, str] = {}
    for n in nodes or []:
        statuses[n.node_id] = n.status
        if n.status != "interrupted":
            continue
        kind = recovery_kind(n.node_type)
        data = n.data if isinstance(n.data, dict) else {}
        if n.node_id in busy:
            still_finishing.append(n.node_id)
        elif not dry and shuffle_rules.waiting_for_input(n.status, data):
            needs_settle.append(n.node_id)
            waiting_input.append(n.node_id)
        elif not dry and kind == "write":
            needs_settle.append(n.node_id)
        elif not dry and kind == "change" and isinstance(data.get("pending_inputs"), dict) and n.node_id in held:
            waiting_for_lock.append(n.node_id)
        else:
            moves.append(n.node_id)
    progress = bool(moves)
    if not progress:
        try:
            deps = _dependency_map(PlaybookGraph.model_validate(snapshot_graph(run)))
        except Exception:
            deps = {}
        stuck = set(needs_settle) | set(waiting_for_lock) | set(still_finishing)
        stuck |= {nid for nid, status in statuses.items() if status in ("awaiting_approval", "awaiting_prompt", "running")}
        progress = any(status == "pending" and not (_ancestors(nid, deps) & stuck) for nid, status in statuses.items())
    return {
        "progress": progress,
        "moves": sorted(moves),
        "needs_settle": sorted(needs_settle),
        "waiting_input": sorted(waiting_input),
        "waiting_for_lock": sorted(waiting_for_lock),
        "still_finishing": sorted(still_finishing),
    }


def resume_blocked(outlook: Dict[str, Any]) -> bool:
    """Whether a resume would move nothing while something waits for a person or a lock (R18): Resume is then not offered
    and refused with what to do first."""
    return not outlook["progress"] and bool(outlook["needs_settle"] or outlook["waiting_for_lock"] or outlook["still_finishing"])


def _resume_blocked_text(run: Any, outlook: Dict[str, Any], held: Dict[str, Optional[datetime]]) -> str:
    """The 409 a resume that would move nothing gets: which blocks need what, by name (else id)."""
    names = snapshot_block_names(run)

    def label(nid: str) -> str:
        return f"'{names.get(nid) or nid}'"

    parts = []
    waiting = set(outlook.get("waiting_input") or ())
    settle = [n for n in outlook["needs_settle"] if n not in waiting]
    if settle:
        parts.append("Re-run or Skip " + ", ".join(label(n) for n in settle) + " first (they may have run)")
    if waiting:
        # SB-15: fixed words around block names, as above.
        parts.append(
            ", ".join(label(n) for n in sorted(waiting))
            + " waits for someone to answer a User Input step in Shuffle: check it in Shuffle once it is answered, or skip it",
        )
    for nid in outlook["waiting_for_lock"]:
        until = held.get(nid)
        when = f"until {until.strftime('%Y-%m-%dT%H:%M:%S')}Z" if until is not None else "(the lock store didn't answer)"
        parts.append(f"{label(nid)} waits for its host's change lock {when}")
    if outlook["still_finishing"]:
        parts.append(", ".join(label(n) for n in outlook["still_finishing"]) + " is still finishing in the background")
    return "Nothing to resume yet: " + "; ".join(parts)


async def _recovery_gate(run_uuid: str, user: User) -> Tuple[Dict[str, Any], Optional[str]]:
    """The run and why ``user`` may recover it (``recovery_basis``). Someone who can't even see the run gets the 404 an
    unknown run gets (R13), before anything is written; only then does the reaper have its look (so one POST works on a
    run a restart left behind), and the basis is read from the rows as the reaper left them."""
    loaded = await load_run(run_uuid, reap=False)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Run not found")
    async with AsyncSessionLocal() as s:
        viewer = await can_view_run(user, loaded["run"], s)
        basis = await recovery_basis(user, loaded["run"], loaded["nodes"], s) if viewer else None
        if viewer:
            reaped = await reap_loaded(loaded)
            if reaped is not loaded:
                loaded = reaped
                basis = await recovery_basis(user, loaded["run"], loaded["nodes"], s)
    if not viewer:
        raise HTTPException(status_code=404, detail="Run not found")
    return loaded, basis


async def decide_resume(run_uuid: str, user: User) -> Optional[asyncio.Task]:
    """Resume an interrupted run (R18). Who may: the launcher, an admin or a decider (``recovery_basis``); a viewer gets a
    409 when there is nothing to resume, anyone else a 404.

    Synchronously: the run's endpoint mode must match the switch now (``mode_mismatch``), the launcher is read (409
    before any write when their account is gone), and a resume that would move nothing while blocks wait for a person
    or a lock is refused with what to do first (``resume_outlook``). Then the interrupted blocks are prepared in one
    guarded transaction (``resume_run_rows``, the one-winner point: a second resume is a 409) and ``playbook.resume`` is
    audited (node ids, and who approved each re-queued change's earlier attempt). Interrupted reads are put back to run
    again; an interrupted change is re-queued for a fresh approval and never executed here; an interrupted write waits
    for ``decide_settle``. A dry run re-runs everything (nothing ran for real). Then the run's remaining blocks are
    resumed in the background, **as the launcher**, through R02's single flight. Returns the strong-ref'd task."""
    loaded, basis = await _recovery_gate(run_uuid, user)
    run = loaded["run"]
    if run.status == "cancelled":
        raise HTTPException(status_code=409, detail="This run was cancelled, so it can't be resumed")
    if run.status == "failed":  # RB-5: a run the engine crashed on is never resumed
        raise HTTPException(status_code=409, detail=_FAILED_RESUME)
    if run.status != "interrupted":
        raise HTTPException(status_code=409, detail=f"This run is '{run.status}', not interrupted, so there is nothing to resume")
    if basis is None:
        raise HTTPException(status_code=404, detail="Run not found")
    mismatch = mode_mismatch(run)
    if mismatch:
        raise HTTPException(status_code=409, detail=mismatch)
    launcher = await load_launcher(run)
    busy, held = await recovery_holds(run, loaded["nodes"])
    outlook = resume_outlook(run, loaded["nodes"], busy, set(held))
    if resume_blocked(outlook):
        raise HTTPException(status_code=409, detail=_resume_blocked_text(run, outlook, held))
    prepared = await resume_run_rows(run, busy, set(held))
    if prepared is None:
        raise HTTPException(status_code=409, detail="This run was already resumed")
    await record_audit_event(
        action="playbook.resume",
        actor_user_id=getattr(user, "id", None),
        actor_username=user.username,
        customer_code=run.customer_code,
        entity_type="playbook_run",
        entity_id=run_uuid,
        new_value={"basis": basis, "via": "resume", "previous_status": "interrupted", "dry_run": bool(run.dry_run), **prepared},
    )
    return _schedule(resume_run(run_uuid, launcher))


#: R18: why a for-each write of a real run can only be skipped.
_FOREACH_RERUN_REFUSED = (
    "A for-each write starts again at its first item, so re-running it would repeat every item that already ran. Skip it, "
    "or re-launch the playbook"
)

#: R18: how many times ``decide_settle`` tries to take the run out of 'interrupted' when a finalize froze it meanwhile.
_SETTLE_RESUME_ATTEMPTS = 3


async def settle_interrupted_block(
    run_uuid: str,
    node_id: str,
    user: User,
    outcome: str,
) -> Tuple[asyncio.Task, Optional[Dict[str, Any]]]:
    """A person's decision on one interrupted block (R18): ``rerun`` (it runs once more, ``attempt`` + 1; a change action
    is re-queued for a fresh approval instead, never run here) or ``skip`` (``dismissed``: never re-run, and what reads
    it is skipped). Who may: ``recovery_basis``; anyone else 404.

    Refused (409, nothing written): a finished or cancelled run, a block that isn't ``interrupted``, one still finishing
    in this process, a ``rerun`` of a for-each write of a real run (``settle_outcomes``), a run whose endpoint mode no
    longer matches the switch (``mode_mismatch``), a launcher whose account is gone, and a ``rerun`` of a change whose own
    host lock is still live. Then the guarded settle (one winner; a cancel that lands meanwhile wins, R17). The run is
    then taken out of 'interrupted' through the guarded ``resume_run_rows`` whatever status was read at the start (a
    finalize may have frozen it since), which prepares its other interrupted blocks as Resume does, and falls back to
    ``mark_run_running`` when the run wasn't interrupted. ``playbook.settle`` is audited (with who approved a re-queued
    change's earlier attempt), and ``playbook.resume`` too (``via: settle``) when the rest of the run was resumed. The
    run resumes in the background as the launcher. Returns the strong-ref'd task and what the resume prepared (None when
    the run wasn't interrupted)."""
    loaded, basis = await _recovery_gate(run_uuid, user)
    run = loaded["run"]
    if run.status == "cancelled":
        raise HTTPException(status_code=409, detail="This run was cancelled, so its blocks can't be settled")
    if run.status in TERMINAL_RUN_STATUSES:
        raise HTTPException(status_code=409, detail=f"This run is '{run.status}', so its blocks can't be settled")
    if basis is None:
        raise HTTPException(status_code=404, detail="Run not found")
    node = next((n for n in loaded["nodes"] if n.node_id == node_id), None)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")
    if node.status != "interrupted":
        raise HTTPException(status_code=409, detail=f"This block is '{node.status}', not interrupted, so there is nothing to settle")
    if node_is_busy(run_uuid, node_id):
        raise HTTPException(status_code=409, detail="This block is still finishing in the background; settle it once it has stopped")
    if outcome == "rerun" and shuffle_rules.waiting_for_input(node.status, node.data):
        # SB-15: a second Shuffle execution would start while the first one still waits for its User Input answer.
        raise HTTPException(status_code=409, detail=shuffle_rules.RERUN_WHILE_WAITING)
    if outcome not in settle_outcomes(run, node):
        raise HTTPException(status_code=409, detail=_FOREACH_RERUN_REFUSED)
    mismatch = mode_mismatch(run)
    if mismatch:
        raise HTTPException(status_code=409, detail=mismatch)
    launcher = await load_launcher(run)
    busy, held = await recovery_holds(run, loaded["nodes"])
    if outcome == "rerun" and node_id in held:
        until = held[node_id]
        if until is None:
            raise HTTPException(status_code=409, detail="Couldn't read the host's change lock; nothing changed. Try again.")
        raise HTTPException(
            status_code=409,
            detail=(
                f"The host's change lock from the interrupted attempt is held until {until.strftime('%Y-%m-%dT%H:%M:%S')}Z; "
                f"re-run it after that, or skip it"
            ),
        )
    settled = await settle_node_row(run, node_id, outcome, user.username)
    if settled is None:
        if await load_run_status(run_uuid) == "cancelled":
            raise HTTPException(status_code=409, detail="This run was cancelled, so its blocks can't be settled")
        raise HTTPException(status_code=409, detail="This block was already settled")
    new_status, previous = settled
    # Take the run out of 'interrupted' (the guarded claim decides, never the status read above: a finalize may have
    # frozen the run since), preparing its other interrupted blocks exactly as Resume does, so a re-run write is never
    # left behind an interrupted read. A run that wasn't interrupted is just marked running again; one a finalize froze
    # in between is tried again.
    prepared: Optional[Dict[str, Any]] = None
    for _ in range(_SETTLE_RESUME_ATTEMPTS):
        prepared = await resume_run_rows(run, busy - {node_id}, set(held))
        if prepared is not None:
            break
        await mark_run_running(run_uuid)
        if await load_run_status(run_uuid) != "interrupted":
            break
    data = node.data if isinstance(node.data, dict) else {}
    await record_audit_event(
        action="playbook.settle",
        actor_user_id=getattr(user, "id", None),
        actor_username=user.username,
        customer_code=run.customer_code,
        entity_type="playbook_run",
        entity_id=run_uuid,
        new_value={
            "node_id": node_id,
            "node_type": node.node_type,
            "outcome": outcome,
            "new_status": new_status,
            "attempt": int(getattr(node, "attempt", 0) or 0) + (1 if outcome == "rerun" else 0),
            "may_have_run": bool(data.get("may_have_run")),
            "basis": basis,
            "resumed": prepared,
            "previous_decided_by": previous.get("previous_decided_by"),
            "previous_decided_at": previous.get("previous_decided_at"),
        },
    )
    if prepared is not None:
        # Settling an interrupted run resumes the rest of it too (reads run again, changes wait for a fresh approval):
        # recorded as a resume of its own, so the audit log's resumes are all there.
        await record_audit_event(
            action="playbook.resume",
            actor_user_id=getattr(user, "id", None),
            actor_username=user.username,
            customer_code=run.customer_code,
            entity_type="playbook_run",
            entity_id=run_uuid,
            new_value={
                "basis": basis,
                "via": "settle",
                "settled_node_id": node_id,
                "previous_status": "interrupted",
                "dry_run": bool(run.dry_run),
                **prepared,
            },
        )
    return _schedule(resume_run(run_uuid, launcher)), prepared


async def decide_settle(run_uuid: str, node_id: str, user: User, outcome: str) -> Optional[asyncio.Task]:
    """``settle_interrupted_block``, returning only its background task (R18)."""
    task, _prepared = await settle_interrupted_block(run_uuid, node_id, user, outcome)
    return task


def settle_message(prepared: Optional[Dict[str, Any]]) -> str:
    """What the settle route tells the person (R18): that settling an interrupted run resumed the rest of it too."""
    if prepared is None:
        return "Block settled"
    parts = ["Block settled; the rest of the run was resumed too"]
    if prepared.get("rerun"):
        parts.append(f"{len(prepared['rerun'])} interrupted read block(s) run again")
    if prepared.get("requeued"):
        parts.append(f"{len(prepared['requeued'])} interrupted change action(s) wait for a fresh approval")
    if prepared.get("needs_settle"):
        parts.append(f"{len(prepared['needs_settle'])} other interrupted write(s) still need Re-run or Skip")
    return parts[0] if len(parts) == 1 else parts[0] + ": " + "; ".join(parts[1:])


async def _after_expiry(run: Any, session_factory: Optional[Callable[[], object]] = None) -> None:
    """Settle an expired change's (PB-5: or prompt's, whose downstream is always skipped) deferred downstream (R04's skip path, as the launcher); fall back to
    reconciling the run status from its rows. CF-8: a block reading the expired change through an optional binding runs
    here with its default, as the launcher (any read or write block: never an endpoint action, ``change_ancestors``).
    RB-34: always run detached (``_schedule``); ``GET /runs/{id}`` waits for it at most ``EXPIRY_READ_WAIT_SECONDS``, an
    approval refused as expired at most ``APPROVE_EXPIRY_WAIT_SECONDS``, and a request cancelled meanwhile never cancels
    it. Never raises."""
    try:
        await _resume_after_decision(run, session_factory)
    except Exception as exc:
        logger.warning(f"resume after an approval expiry failed: {exception_chain_names(exc)} at {failure_location(exc)}")
        try:
            # PB-10: never 'completed' over a block a resume would still run (``_reconcile_after_lost_resume``).
            await _reconcile_after_lost_resume(run.run_uuid)
        except Exception as refresh_exc:
            logger.warning(f"could not reconcile a run after an approval expiry: {exception_chain_names(refresh_exc)}")


async def expire_stale_approvals(
    run_uuid: str,
    loaded: Optional[Dict[str, Any]] = None,
    session_factory: Optional[Callable[[], object]] = None,
) -> bool:
    """Settle this run's approvals past their TTL as ``expired`` when the run is read (R15), so an approval no
    one clicked still expires; its deferred downstream is skipped (R04), except a block that reads the expired change
    through an optional binding (CF-8), which runs with its default as the launcher (never an endpoint action). Works
    from ``loaded`` when given (no query when nothing is stale). Only the caller whose guarded ``expire_node`` won resumes.
    PB-5: a prompt past its answer window (``domain.prompt_expiry``) is settled ``expired`` by the same path
    (``expire_prompt_node``); what follows it is skipped and never reads a default.

    RB-34: the expiries are committed before the read answers; their downstream settles in a detached task the read waits
    on for at most ``EXPIRY_READ_WAIT_SECONDS`` (a quick write still shows in the same read, a slow one in the next poll).
    A client that leaves never cancels it: a cancelled read only stops waiting. Never raises (a cancelled request's
    ``CancelledError`` aside). Returns whether anything expired."""
    try:
        if loaded is None:
            loaded = await load_run(run_uuid)
        if not loaded:
            return False
        run = loaded["run"]
        if getattr(run, "status", None) == "failed":
            # RB-5b: nothing on a failed run is decided, so nothing on it expires either: its open approvals are closed
            # as the crash settle would have closed them (``settle_failed_run_on_read``), never 'Approval expired'.
            return False
        now_naive = now_utc().replace(tzinfo=None)
        stale = stale_awaiting_node_ids(loaded.get("nodes"), run, now_naive)
        # PB-5: a prompt nobody answered within ``PLAYBOOKS_PROMPT_TTL_HOURS`` expires here too, by the same path. Never on
        # a frozen run (finished, cancelled or interrupted: nothing on it is answered, RB-5/R18); an interrupted run's
        # prompt expires once a person resumes the run.
        hours = prompt_ttl_hours()
        frozen = getattr(run, "status", None) in FROZEN_RUN_STATUSES
        stale_prompts = [] if frozen else stale_prompt_ids(loaded.get("nodes"), run, now_naive, hours)
        if not stale and not stale_prompts:
            return False
        # RB-34: the expiries and their settle run in ONE detached task (``_schedule``), never in the request: a GET
        # ClientDisconnectMiddleware cancels (the viewer left, a poll was aborted) only stops waiting, so it can never cut
        # a resume mid-wave and strand the run 'running'. The request waits until the expiries are committed (the read
        # never shows a dead approval), then for the settle at most ``EXPIRY_READ_WAIT_SECONDS``.
        committed = asyncio.Event()
        outcome = {"expired": False}

        async def _expire_then_settle() -> None:
            # RB-26: each expiry is committed and folded into an executor still sweeping the run in one critical section
            # (the lock taken per block, never across the loop); a folded one starts no resume of its own.
            settled: List[Tuple[Any, bool]] = []
            unfolded = False
            try:
                for nid in stale:
                    settled.append(await _commit_and_fold(run_uuid, lambda nid=nid: expire_node(run_uuid, nid)))
                for nid in stale_prompts:
                    settled.append(await _commit_and_fold(run_uuid, lambda nid=nid: expire_prompt_node(run_uuid, nid, hours)))
            except Exception as exc:
                logger.warning(f"expiring stale approvals failed: {exception_chain_names(exc)} at {failure_location(exc)}")
            finally:
                outcome["expired"] = any(expired for expired, _folded in settled)
                unfolded = any(expired and not folded for expired, folded in settled)
                committed.set()
            if unfolded:
                await _after_expiry(run, session_factory)

        task = _schedule(_expire_then_settle())
        await committed.wait()
        await asyncio.wait({task}, timeout=EXPIRY_READ_WAIT_SECONDS)
        return bool(outcome["expired"])
    except Exception as exc:
        logger.warning(f"expiring stale approvals failed: {exception_chain_names(exc)} at {failure_location(exc)}")
        return False


async def _settle_expired_runs(run_uuids: List[str]) -> None:
    """Settle the downstream of runs whose approvals a listing just expired, one run after another (so a large
    backlog never bursts into concurrent resumes). Runs in the background via ``_schedule``. Never raises."""
    for run_uuid in run_uuids:
        try:
            loaded = await load_run(run_uuid)
            if loaded is not None:
                await _after_expiry(loaded["run"])
        except Exception as exc:
            logger.warning(f"settling an expired run failed: {exception_chain_names(exc)} at {failure_location(exc)}")


async def expire_stale_approvals_in(run_uuids: Any) -> Set[str]:
    """Expire the stale approvals of several runs at once (a listing, R15): one query for the runs' awaiting
    nodes, the same TTL rule. The expiry itself (a guarded UPDATE per stale node) is synchronous, so a listing
    never offers a dead approval; settling each changed run's downstream (a resume as its launcher, which runs a
    block reading the expired change through an optional binding with its default, CF-8) is scheduled in the
    background, because a listing can cover dozens of runs and awaiting each resume in turn made a GET
    wait on all of them (a lab listing over a backlog of stale runs timed out at 30 s). RB-34: the single-run read path
    (``expire_stale_approvals``) settles detached too, waiting for it only briefly. Never raises. Returns the changed
    ids."""
    changed: Set[str] = set()
    try:
        ids = [r for r in (run_uuids or []) if r]
        if not ids:
            return changed
        now_naive = now_utc().replace(tzinfo=None)
        # RB-26: an expiry on a run an executor is still sweeping folds into it (committed and flagged in one critical
        # section, the lock taken per block); only the runs nothing is sweeping get a background settle.
        to_settle: Set[str] = set()
        for run_uuid, node_id, awaiting_since, created_at in await awaiting_approval_nodes(ids):
            deadline = approval_deadline(awaiting_since, created_at)
            if deadline is None or now_naive <= deadline:
                continue
            expired, folded = await _commit_and_fold(run_uuid, lambda r=run_uuid, n=node_id: expire_node(r, n))
            if expired:
                changed.add(run_uuid)
                if not folded:
                    to_settle.add(run_uuid)
        # PB-5: the runs' prompts past their answer window, by the same rule and the same one-winner settle.
        hours = prompt_ttl_hours()
        for run_uuid, node_id, awaiting_since, started_at, created_at in await awaiting_prompt_nodes(ids):
            deadline = prompt_deadline(awaiting_since, started_at, created_at, hours)
            if deadline is None or now_naive <= deadline:
                continue
            expired, folded = await _commit_and_fold(run_uuid, lambda r=run_uuid, n=node_id: expire_prompt_node(r, n, hours))
            if expired:
                changed.add(run_uuid)
                if not folded:
                    to_settle.add(run_uuid)
        if to_settle:
            _schedule(_settle_expired_runs(sorted(to_settle)))
    except Exception as exc:
        logger.warning(f"expiring stale approvals failed: {exception_chain_names(exc)} at {failure_location(exc)}")
    return changed


async def list_decidable_runs(user: User, session, limit: int = 30) -> List[Any]:
    """Runs with a node this caller may decide and still ``awaiting_approval`` (R13 ``scope=decidable``), and (R18)
    interrupted runs with such a node or an interrupted change action, which must be resumed before it is decided: the
    first page of ``decidable_runs_page``."""
    return (await decidable_runs_page(user, session, limit=limit))[0]


async def decidable_runs_page(
    user: User,
    session,
    limit: int = 30,
    before: Optional[Tuple[datetime, int]] = None,
) -> Tuple[List[Any], Optional[Tuple[datetime, int]]]:
    """One page of ``list_decidable_runs`` (RB-18), and where the next starts. The candidate set is narrowed to the
    caller's accessible customers and to open states before the per-node ``can_decide`` scan, so it reads few rows; a
    caller who can see nothing gets ``([], None)`` (the ``scoped_customer_codes`` ``[]`` case) rather than letting an
    empty filter widen the query. At most ``limit`` (≤ 100) candidates are read after ``before`` (``(created_at, id)``),
    newest first; the next-page key is the last candidate examined (decidable or not), so nothing is scanned twice or
    skipped, and a page can be short, even empty, while another exists. None when no candidate is left."""
    codes = await scoped_customer_codes(user, None, session)
    if codes == []:
        return [], None
    cap = max(1, min(int(limit), 100))
    # R18: 'interrupted' runs are candidates too (one whose change waits for approval must be resumed first, so it is
    # listed for the deciders who may resume it). Nothing is reaped before the caller is known to see the run.
    candidates = await list_runs(
        user.username,
        limit=cap + 1,
        all_runs=True,
        statuses=("awaiting_approval", "running", "interrupted"),
        customer_codes=codes,
        reap=False,
        before=before,
    )
    more = len(candidates) > cap
    candidates = candidates[:cap]
    # RB-28: the candidates' alerts judged in one read (memoized in the session) before the per-run view checks.
    try:
        await run_access.visible_alert_ids(user, [c.alert_id for c in candidates if getattr(c, "alert_id", None) is not None], session)
    except Exception:
        pass
    # RB-28: only the candidates this caller may view count from here: nothing else is expired, reaped or listed, so a
    # caller's read never changes a run they may not view (its viewers and the reaper settle it).
    seen: Set[str] = set()
    for cand in candidates:
        try:
            if await can_view_run(user, cand, session):
                seen.add(cand.run_uuid)
        except Exception:
            continue
    # R15: approvals past their TTL settle 'expired' before the scan, so a dead approval is never offered.
    await expire_stale_approvals_in([c.run_uuid for c in candidates if c.run_uuid in seen])
    out: List[Any] = []
    tried = 0
    last = -1
    for index, cand in enumerate(candidates):
        last = index
        if cand.run_uuid not in seen:
            continue
        loaded = await load_run(cand.run_uuid, reap=False)
        if loaded is None:
            continue
        run = loaded["run"]
        try:
            viewer = await can_view_run(user, run, session)
        except Exception:
            viewer = False
        if not viewer:  # RB-28: a run the caller can't see (its alert's tags, its customer) is never listed
            continue
        # R18/R47: reaped, or finished from its rows, only once the caller is known to see it, and at most
        # ``MAX_REAPS_PER_READ`` attempts per listing (as ``list_runs``); a pure check picks the runs worth one.
        if viewer and tried < reap_budget() and read_would_settle(loaded):
            tried += 1
            loaded = await reap_loaded(loaded)
            run = loaded["run"]
        if run.status in TERMINAL_RUN_STATUSES:  # R17/RB-5: nothing on a cancelled, failed or finished run is decided
            continue
        interrupted = run.status == "interrupted"
        for n in loaded["nodes"]:
            # R18: on an interrupted run (listed so it can be resumed, ``needs_resume``), its re-queueable changes count.
            reopenable = interrupted and n.status == "interrupted" and recovery_kind(n.node_type) == "change"
            if n.status != "awaiting_approval" and not reopenable:
                continue
            data = n.data if isinstance(n.data, dict) else {}
            pending = data.get("pending_inputs") if isinstance(data.get("pending_inputs"), dict) else {}
            host = str((pending or {}).get("hostname") or "").strip()
            try:
                decidable = await can_decide_node(user, run, REGISTRY.get(n.node_type), host, session)
            except Exception:
                decidable = False
            if decidable:
                out.append(run)
                break
        if len(out) >= cap:
            break
    next_key = None
    if candidates and last >= 0 and (more or last < len(candidates) - 1):
        next_key = run_cursor_key(candidates[last])
    return out, next_key


#: Why a run can't resume: it runs as its launcher, and that account is gone or disabled.
LAUNCHER_INACTIVE = "The analyst who launched this run no longer has an active account, so its remaining blocks can't run. Re-launch it."

#: The per-node summary left on any block still genuinely ``pending`` (never reached — e.g. an engine-crash
#: orphan) when a run is abandoned because its launcher's account is gone/disabled. A normal prompt's deferred
#: downstream is already ``skipped`` by the first pass and is left as it is; this only cleans up orphans. The
#: 409 keeps the richer LAUNCHER_INACTIVE wording; this is the node summary.
LAUNCHER_SKIP_SUMMARY = "The launcher's account is no longer active"


async def load_launcher(run, session_factory: Optional[Callable[[], object]] = None) -> User:
    """The user who launched ``run``, read fresh (current role and disabled state). A run's remaining nodes
    always run as its launcher, never as whoever answered a prompt or approved an action. Raises 409 when the
    launcher's account is missing, ambiguous or disabled, or (RB-28) when the run carries its launcher's user id and
    the account now holding the username is another one (a username deleted and re-created for someone else)."""
    from sqlalchemy import select

    from app.auth.services.account_status import is_disabled

    factory = session_factory or AsyncSessionLocal
    async with factory() as session:
        users = list((await session.execute(select(User).where(User.username == run.created_by))).scalars().all())
    if len(users) != 1 or is_disabled(users[0]):
        raise HTTPException(status_code=409, detail=LAUNCHER_INACTIVE)
    stamp = snapshot_launcher_id(run)
    if stamp is not None and getattr(users[0], "id", None) != stamp:
        raise HTTPException(status_code=409, detail=LAUNCHER_INACTIVE)
    return users[0]


async def _resweep_launcher(loaded: Optional[Dict[str, Any]], current_user: User) -> Tuple[str, Optional[User]]:
    """RB-28: the launcher re-read before a folded re-sweep (a decision or an answer that landed while this executor was
    still sweeping the run). ``("active", fresh)``: the account is still active, and the re-sweep runs as ``fresh`` (its
    current role, never the launch-time object). ``("inactive", None)``: gone, disabled, or another account now holds the
    username (``LAUNCHER_INACTIVE``), so nothing more may run. ``("unreadable", None)``: the run or the account couldn't
    be read; the executor stops without running anything (fail closed, never destructive), R18's reaper settles the run
    'interrupted' if no one resumes it, and a person's resume reads the launcher again. Reads with the module's own
    session factory (never a test's per-node one). Never raises."""
    if not loaded or loaded.get("run") is None:
        return "unreadable", None
    try:
        fresh = await load_launcher(loaded["run"])
    except HTTPException as exc:
        if exc.detail == LAUNCHER_INACTIVE:
            return "inactive", None
        logger.warning(f"Response Builder: the launcher could not be re-read before a re-sweep ({exception_chain_names(exc)})")
        return "unreadable", None
    except Exception as exc:
        logger.warning(f"Response Builder: the launcher could not be re-read before a re-sweep ({exception_chain_names(exc)})")
        return "unreadable", None
    return "active", fresh


async def _launcher_between_waves(run_uuid: str, launcher_row: Dict[str, Any], current_user: User) -> Tuple[str, Optional[User]]:
    """RB-34: the launcher re-read before a wave (``_resweep_launcher``, the module global, read at call time), its run row
    read once into ``launcher_row``. A read that fails (the run or the account couldn't be read: a transient database
    error) is tried again after each of ``LAUNCHER_READ_RETRY_SECONDS``, unless a cancel, a crash or a halt lands meanwhile
    (then it stops at once; the caller checks those first). Returns the last verdict: ``active`` with the fresh account,
    ``inactive``, or ``unreadable`` once every try failed. Never raises."""
    delays = (0.0,) + tuple(LAUNCHER_READ_RETRY_SECONDS)
    verdict: str = "unreadable"
    fresh: Optional[User] = None
    for attempt, delay in enumerate(delays):
        if attempt:
            if _stopping(run_uuid) or run_uuid in _HALTS:
                break
            logger.info(f"Response Builder run {run_uuid}: its launcher could not be read between waves; trying again in {delay}s")
            if delay > 0:
                await asyncio.sleep(delay)
            if _stopping(run_uuid) or run_uuid in _HALTS:
                break
        if "run" not in launcher_row:
            try:
                loaded_row = await load_run(run_uuid, reap=False)
            except Exception as exc:
                logger.warning(f"Response Builder run {run_uuid}: run not read for its launcher ({exception_chain_names(exc)})")
                loaded_row = None
            if loaded_row is not None:
                launcher_row["run"] = loaded_row["run"]
        verdict, fresh = await _resweep_launcher({"run": launcher_row["run"]} if "run" in launcher_row else None, current_user)
        if verdict == "inactive" or (verdict == "active" and fresh is not None):
            break
    return verdict, fresh


async def _interrupt_unreadable(run_uuid: str, ignore_node: Optional[str] = None) -> bool:
    """RB-34: settle a run whose executor stopped because its launcher couldn't be read between waves (after its retries).
    Settled ``interrupted`` now (``interrupt_run``), so the analyst sees the Interrupted banner and Resume (which reads the
    launcher again) at once, never a 'running' run nothing works on, and never a terminal status over the blocks a resume
    would still run. While this process still finishes a block of the run (an approved change or an answered prompt
    owned here, or a write the engine stopped waiting for), the run is only kept 'running': that block's own resume
    follows and reads the launcher again. Called holding the run's ``_flight_lock`` and never taking it. Never raises: a write that
    fails leaves the run 'running' for R18's reaper. PB-10: ``ignore_node`` is a block whose own lost resume calls this
    (its ownership ends as it returns, and no other resume follows for it). Returns whether this call settled the run
    ``interrupted``."""
    try:
        owned = _OWNED_NODES.get(run_uuid) or Counter()
        if any(n != ignore_node for n in owned) or _DETACHED_NODES.get(run_uuid):
            await mark_run_running(run_uuid)
            return False
        if await interrupt_run(run_uuid):
            return True
        # Frozen meanwhile (a cancel, a crash, a read's settle): only its ok_count follows the rows.
        await _finalize_from_rows(run_uuid)
    except Exception as exc:
        logger.warning(f"Response Builder run {run_uuid}: not settled after an unreadable launcher ({exception_chain_names(exc)})")
    return False


async def resume_run(run_uuid: str, launcher: User, session_factory: Optional[Callable[[], object]] = None) -> None:
    """Re-run a run's pending/skipped nodes with the already-settled results seeded — used after a Prompt
    is answered, so the deferred downstream now executes with the answer available. It runs **as the
    launcher** (``load_launcher``): the person who answered is recorded only as the decider."""
    loaded = await load_run(run_uuid)
    if loaded is None:
        return
    run = loaded["run"]
    if run.status in FROZEN_RUN_STATUSES:
        # R17: nothing more runs on a cancelled run (an approved action's resume included); its ok_count still
        # counts what settled after the cancel. R18: nor on an interrupted one (a restart left it behind) until a person
        # resumes it (``decide_resume``) or settles a block (``decide_settle``): an expiry, a deny or a withdraw never
        # runs its blocks behind their back. RB-5: nor on a run the engine crashed on ('failed'), nor on a finished one
        # (SB-3 moves a completed run to 'running' before it resumes it).
        await _refresh_run_status(run_uuid)
        return
    if not launcher_matches(launcher, run):  # RB-28: by user id too, when the run carries one
        raise HTTPException(status_code=409, detail="A run resumes only as the analyst who launched it")
    # RB-6: a run resumes only under the endpoint mode it was launched in (R47's rule, as for an approval, a resume or a
    # settle). Every caller here is a background resume (a deny, a withdraw, an expiry, an approval or a prompt answer),
    # so nothing is raised: its remaining pending blocks settle 'skipped' with why, never run, and the run is reconciled
    # from its rows (never left 'running'). A dry run is exempt (``mode_mismatch``).
    # RB-34: under the run's ``_flight_lock``; while an executor still sweeps the run, it is signalled (``_halt_active``) and skips,
    # relabels and closes the run itself, so nothing labelled 'not run' is claimed behind this. Idle, the rows are settled
    # here in the same critical section (``_relabel_deferred_skips`` reads with ``load_run_light(reap=False)`` and writes with
    # ``relabel_skipped_nodes``: neither takes the lock).
    if mode_mismatch(run):
        logger.info(f"Response Builder run {run_uuid}: not resumed, its endpoint mode no longer matches the switch")
        async with _flight_lock(run_uuid):
            if not _halt_active(run_uuid, MODE_CHANGED_SKIP_SUMMARY, True):
                await skip_pending_nodes(run_uuid, MODE_CHANGED_SKIP_SUMMARY)
                await _relabel_deferred_skips(run, run_uuid, MODE_CHANGED_SKIP_SUMMARY)
                await _finalize_from_rows(run_uuid)
        return
    # Single-flight (R02): if an executor is already sweeping this run, fold into it — flag a re-sweep and
    # return, rather than starting a second executor that would re-run or regress its in-flight nodes. The
    # _ACTIVE test is under the run's flight lock, so it can't fold into an executor that is finalizing-and-leaving.
    async with _flight_lock(run_uuid):
        if run_uuid in _ACTIVE:
            _RESUME_REQUESTED.add(run_uuid)
            return
    # RB-29: the run reads 'running' (heartbeat stamped) before its blocks run, whatever started this resume (a prompt
    # answer, a deny, a withdraw, an expiry), so a resume that dies mid-way leaves a run R18's reaper settles
    # 'interrupted' for a person to resume, never one wedged 'awaiting_approval'. Best effort: ``execute_run``'s entry
    # gate stamps the heartbeat too, and its finalize writes the status from the rows.
    try:
        await mark_run_running(run_uuid)
    except Exception as exc:
        logger.warning(f"Response Builder run {run_uuid}: not marked running before its resume ({exception_chain_names(exc)})")
    graph = PlaybookGraph.model_validate(run.graph_snapshot)
    entities = dict(run.entities_snapshot or {})
    seed = {
        n.node_id: NodeResult(n.node_id, n.node_type, n.status, summary=n.summary or "", data=n.data, error=n.error)
        for n in loaded["nodes"]
    }
    # R18: a dry run resumes as a dry run (resuming one a restart cut must never run its blocks for real), and the earlier
    # attempts of a block run again after an interruption are charged to the write budget (they may have written).
    try:
        await execute_run(
            run.run_uuid,
            graph,
            entities,
            launcher,
            run.customer_code,
            dry_run=bool(getattr(run, "dry_run", False)),
            alert_id=run.alert_id,
            session_factory=session_factory,
            seed_results=seed,
            seed_attempts=_attempts_of(loaded["nodes"]),
            lookup_limit=snapshot_lookup_limit(run),
        )
    except Exception as exc:
        # RB-5: an engine crash during a resume (after an approval, a deny, a withdraw, an expiry, a prompt answer, a
        # Resume or a settle) closes the run exactly as a crash at launch does, so nothing on it stays decidable or
        # runs. Re-raised afterwards: the caller (``_schedule``, or an inline resume) sees the crash as before.
        logger.error(f"response playbook run {run_uuid} crashed on resume: {exception_chain_names(exc)} at {failure_location(exc)}")
        await _settle_crash_or_fail(run_uuid, graph)
        raise


async def _relabel_deferred_skips(run: Any, run_uuid: str, summary: str) -> None:
    """The skips deferred behind a decided block (only waiting for a resume that won't run them, CF-8's optional readers
    included) say why they never ran (``summary``) instead of the generic first-pass text; a skip the decision itself
    closed (a denied or expired change) gets the decision's reason, as R04's resume would have written it. Text only:
    every status stays 'skipped'. Best effort, never raises (RB-6's mode change; RB-28's inactive launcher)."""
    try:
        graph_now = PlaybookGraph.model_validate(run.graph_snapshot)
        after = await load_run_light(run_uuid, reap=False)  # RB-36: statuses only
        statuses = {n.node_id: str(n.status) for n in (after or {}).get("nodes", [])}
        deferred = deferred_skips(graph_now, statuses)
        if deferred:
            await relabel_skipped_nodes(run_uuid, sorted(deferred), summary)
        by_reason: Dict[str, List[str]] = {}
        for nid, reason in settled_skip_reasons(graph_now, statuses).items():
            if nid not in deferred:
                by_reason.setdefault(reason, []).append(nid)
        for reason, nids in by_reason.items():
            await relabel_skipped_nodes(run_uuid, sorted(nids), reason, only_if_summary=GENERIC_SKIP_SUMMARY)
    except Exception as exc:
        logger.warning(f"Response Builder run {run_uuid}: deferred skips not relabelled ({exception_chain_names(exc)})")


def _attempts_of(nodes: Any) -> Dict[str, int]:
    """``{node id: attempt}`` for the blocks run again after an interruption (R18)."""
    out: Dict[str, int] = {}
    for n in nodes or []:
        attempt = getattr(n, "attempt", 0)
        if isinstance(attempt, int) and not isinstance(attempt, bool) and attempt > 0:
            out[n.node_id] = attempt
    return out


async def _answer_outcome(run_uuid: str, node_id: str, option: str, username: str) -> str:
    """RB-29: what a prompt row holds after its answer's save raised and its claim wasn't put back: ``saved`` (the row is
    'ok', finished, with this answer, decided by this user: the write committed and then raised), ``released`` (it waits
    again), ``cancelled`` (a cancel settled it), ``not_saved`` (anything else: the claim still holds it, nothing was
    recorded) or ``unknown`` (the row couldn't be read). Never raises."""
    try:
        row = await load_node_run(run_uuid, node_id)
    except Exception as exc:
        logger.warning(f"Response Builder run {run_uuid}: a prompt row could not be re-read ({exception_chain_names(exc)})")
        return "unknown"
    if row is None:
        return "unknown"
    data = row.data if isinstance(row.data, dict) else {}
    if row.status == "ok" and row.finished_at is not None and data.get("answer") == option and row.decided_by == username:
        return "saved"
    if row.status == "awaiting_prompt":
        return "released"
    if row.status == "cancelled":
        return "cancelled"
    return "not_saved"


async def _audit_unsaved_answer(run: Any, run_uuid: str, node_id: str, user: User, outcome: str) -> None:
    """RB-29: audit an answer that was not recorded: a failure, or ``unknown`` when the row couldn't be read back (the
    write may have landed). Never the answer as a success. Best effort, like every audit."""
    reason = "not_saved" if outcome in ("released", "not_saved") else outcome
    try:
        await record_audit_event(
            action="playbook.respond",
            actor_user_id=getattr(user, "id", None),
            actor_username=user.username,
            customer_code=run.customer_code,
            entity_type="playbook_run",
            entity_id=run_uuid,
            result=AuditResult.UNKNOWN if outcome == "unknown" else AuditResult.FAILURE,
            details=reason,
            new_value={"node_id": node_id, "reason": reason},
        )
    except Exception as exc:  # best effort, like every audit: the refusal stands
        logger.warning(f"could not audit an unsaved prompt answer: {exception_chain_names(exc)}")


async def _answer_prompt(
    run_uuid: str,
    node_id: str,
    user: User,
    option: str,
    session_factory: Optional[Callable[[], object]],
) -> Tuple[NodeResult, User, bool]:
    """``_answer_checks``, with every refusal once the caller may see the run audited as a failed ``playbook.respond``
    (RB-37; the refusals it audits itself, RB-6's mode_changed and RB-29's unsaved answer, are not audited twice)."""
    return await _audited_decision(
        "playbook.respond",
        user,
        lambda seen: _answer_checks(run_uuid, node_id, user, option, session_factory, seen=seen),
    )


async def _answer_checks(
    run_uuid: str,
    node_id: str,
    user: User,
    option: str,
    session_factory: Optional[Callable[[], object]],
    *,
    seen: Dict[str, Any],
) -> Tuple[NodeResult, User, bool]:
    """Claim and save a Prompt's answer **synchronously** (R12), so a 404/409/400/launcher refusal stays
    synchronous and a double-answer yields exactly one winner (the guarded ``claim_node_for_prompt``). Returns
    the answer result, the launcher the resume runs as, and ``fold`` — True when an active executor will
    re-sweep (so the caller does not start a second resume)."""
    loaded = await load_run(run_uuid, reap=False)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Run not found")
    run = loaded["run"]
    # R13: launcher / admin / in-tenant responder may answer. The view check uses the prompt flow's own
    # session factory; an admin caller short-circuits before it is read, but a launcher or *responder* caller
    # reaches ``check_customer_access`` and the alert's visibility (RB-28) and reads the session — so such a direct
    # call must pass a real factory, never ``_null_session``.
    # RB-9: the approvals queue lists prompts by this same function (``can_answer_prompt``), so its ``can_answer`` is ours.
    vf = session_factory or AsyncSessionLocal
    async with vf() as vs:
        if not await can_answer_prompt(user, run, vs):
            raise HTTPException(status_code=404, detail="Run not found")
    # R18: the reaper looks only once the caller may see the run.
    loaded = await reap_loaded(loaded)
    run = loaded["run"]
    seen["run"] = run  # RB-37: from here on, a refusal is audited
    # R17/R18/RB-5: nothing on a cancelled, interrupted, failed or finished run is answered.
    refused = _finished_refusal(run.status, prompt=True)
    if refused:
        # PB-5: a run that finished because its prompt expired says so, not only that the run is over.
        finished_row = await load_node_run(run_uuid, node_id)
        if finished_row is not None and finished_row.status == "expired" and is_prompt_type(finished_row.node_type):
            seen["node_run"] = finished_row
            raise DecisionRefused(409, PROMPT_EXPIRED_CODE, PROMPT_EXPIRED_REFUSAL)
        raise DecisionRefused(409, "run_finished", refused)
    node_run = await load_node_run(run_uuid, node_id)
    if node_run is None:
        raise DecisionRefused(404, "node_not_found", "Node not found")
    seen["node_run"] = node_run
    # PB-5: a prompt nobody answered in time is never answered: a fixed 409, nothing claimed, nothing runs.
    if node_run.status == "expired" and is_prompt_type(node_run.node_type):
        raise DecisionRefused(409, PROMPT_EXPIRED_CODE, PROMPT_EXPIRED_REFUSAL)
    if node_run.status != "awaiting_prompt":
        raise DecisionRefused(409, "not_awaiting", f"This prompt is '{node_run.status}', not awaiting an answer")
    # PB-5: one past its answer window is settled 'expired' here (the one-winner guarded UPDATE, as an approval past its
    # TTL is in ``_approval_checks``), its downstream skipped by the launcher's re-sweep, and the answer refused.
    hours = prompt_ttl_hours()
    if prompt_row_is_stale(node_run, run, now_utc().replace(tzinfo=None), hours):
        won, fold = await _commit_and_fold(run_uuid, lambda: expire_prompt_node(run_uuid, node_id, hours))
        if won and not fold:
            settle = _schedule(_after_expiry(run, session_factory))
            await asyncio.wait({settle}, timeout=APPROVE_EXPIRY_WAIT_SECONDS)
        raise DecisionRefused(409, PROMPT_EXPIRED_CODE, PROMPT_EXPIRED_REFUSAL)
    data = node_run.data if isinstance(node_run.data, dict) else {}
    options = data.get("options") or []
    if option not in options:
        # RB-37: audited with the option's length only (the text the caller typed is never recorded).
        raise DecisionRefused(
            400,
            "not_an_option",
            f"'{option}' is not one of the prompt's options",
            option_length=len(option) if isinstance(option, str) else 0,
        )
    # RB-6: the answer resumes the run's downstream, which runs under the endpoint mode it was launched in or not at all
    # (R47's rule and its 409, as for an approval). Before the launcher read and the claim, so the prompt stays waiting
    # (nothing claimed, decided_by and started_at unchanged) and nothing runs. Audited like the approval path's refusals.
    # A dry run is exempt (``mode_mismatch``).
    mismatch = mode_mismatch(run)
    if mismatch:
        refusal = ApprovalRefused(409, "mode_changed", f"{mismatch}. Nothing ran. {PROMPT_CLOSE_HINT}")
        try:
            await record_audit_event(
                action="playbook.respond",
                actor_user_id=getattr(user, "id", None),
                actor_username=user.username,
                customer_code=run.customer_code,
                entity_type="playbook_run",
                entity_id=run_uuid,
                result=AuditResult.FAILURE,
                details=refusal.code,
                new_value={"node_id": node_id, "node_type": node_run.node_type, "reason": refusal.code},
            )
        except Exception as exc:  # best effort, like every audit: the refusal stands
            logger.warning(f"could not audit a refused prompt answer: {exception_chain_names(exc)}")
        raise _mark_audited(refusal)
    # Read the launcher before the claim, so a refusal leaves the prompt waiting and nothing runs: the 409 is
    # raised before the prompt is ever claimed. When the launcher's account is gone/disabled the run can never
    # resume as anyone — the deferred downstream is already 'skipped' from the first pass and stays so;
    # skip_pending_nodes only cleans up a block left genuinely 'pending' (an engine-crash orphan). Then
    # reconcile the run status and re-raise the 409 unchanged. RB-34: under the run's ``_flight_lock``, an executor still sweeping
    # the run (a sibling branch) is signalled instead (``_halt_active``) and skips and labels its own rows: this request
    # never writes a row that executor could still claim. Idle, the rows are settled here, in the same critical section.
    try:
        launcher = await load_launcher(run, session_factory)
    except HTTPException as exc:
        if exc.detail == LAUNCHER_INACTIVE:
            async with _flight_lock(run_uuid):
                if not _halt_active(run_uuid, LAUNCHER_SKIP_SUMMARY, False):
                    await skip_pending_nodes(run_uuid, LAUNCHER_SKIP_SUMMARY)
                    await _finalize_from_rows(run_uuid)
        raise
    # R17: owned from before the claim until the answer is saved, so a cancel never settles it as an orphan.
    # RB-29: the claim also marks the run 'running' (heartbeat now), in the same transaction: from then on a restart,
    # before or after the answer commits, leaves a run R18 reaps 'interrupted' for Resume to finish, never one wedged.
    prev_started = node_run.started_at
    saved = True
    fold = False
    _own(run_uuid, node_id)
    try:
        if not await claim_node_for_prompt(run_uuid, node_id):
            now_row = await load_node_run(run_uuid, node_id)
            if now_row is not None and now_row.status == "cancelled":
                raise DecisionRefused(409, "cancelled", "This prompt was cancelled with its run")
            if now_row is not None and now_row.status == "expired":  # PB-5: a reader expired it first
                raise DecisionRefused(409, PROMPT_EXPIRED_CODE, PROMPT_EXPIRED_REFUSAL)
            raise DecisionRefused(409, "already_answered", "This prompt was already answered")

        res = NodeResult(
            node_id,
            node_run.node_type,
            "ok",
            summary=f"Answered: {option}",
            data={"answer": option, "question": data.get("question"), "options": options},
        )
        # Commit the answer and decide the resume in one critical section (R02): under the run's flight lock, the active
        # executor's finalize can't read 'prompt=ok' before this resume is marked, so it never finalizes
        # 'completed' from a snapshot where the deferred downstream is still 'skipped'. If an executor is
        # sweeping, flag it to re-sweep; otherwise the caller starts one (inline or backgrounded).
        async with _flight_lock(run_uuid):
            try:
                await save_approved_node_result(run_uuid, node_id, res, user.username)
            except Exception as exc:
                saved = False
                logger.warning(f"Response Builder run {run_uuid}: a prompt answer was not saved ({exception_chain_names(exc)})")
            if saved:
                fold = run_uuid in _ACTIVE
                if fold:
                    _RESUME_REQUESTED.add(run_uuid)
        if not saved:
            # RB-29: put the claim back when nothing was written (guarded on finished_at still NULL), so the prompt waits
            # again and the run reads as before. When it isn't put back (the release raised: the database failed again,
            # or it lost its guard: the write committed and then raised, or a cancel moved the row), only the row tells
            # what happened: the answer stands only when the row holds it, never on the release's say-so.
            released = False
            try:
                released = await release_prompt_claim(run_uuid, node_id, prev_started)
            except Exception as exc:
                logger.warning(f"Response Builder run {run_uuid}: a prompt claim was not put back ({exception_chain_names(exc)})")
            outcome = "released" if released else await _answer_outcome(run_uuid, node_id, option, user.username)
            if outcome != "saved":
                if outcome in ("released", "cancelled"):
                    try:
                        await _refresh_run_status(run_uuid)
                    except Exception as exc:
                        logger.warning(f"Response Builder run {run_uuid}: status not reconciled ({exception_chain_names(exc)})")
                await _audit_unsaved_answer(run, run_uuid, node_id, user, outcome)
                if outcome == "cancelled":  # RB-37: audited just above, never again
                    raise _mark_audited(HTTPException(status_code=409, detail="This prompt was cancelled with its run"))
                # Not put back and not saved: the claim still holds the row with the run 'running' (the claim marked
                # it), so once this request lets go R18 reaps the run 'interrupted' and Resume asks the prompt again.
                raise _mark_audited(
                    HTTPException(status_code=503, detail=PROMPT_NOT_SAVED if outcome == "released" else PROMPT_MAYBE_NOT_SAVED),
                )
            async with _flight_lock(run_uuid):
                fold = run_uuid in _ACTIVE
                if fold:
                    _RESUME_REQUESTED.add(run_uuid)
    finally:
        _disown(run_uuid, node_id)
    await record_audit_event(
        action="playbook.respond",
        actor_user_id=getattr(user, "id", None),
        actor_username=user.username,
        customer_code=run.customer_code,
        entity_type="playbook_run",
        entity_id=run_uuid,
        new_value={"node_id": node_id, "answer": option},
    )
    return res, launcher, fold


async def respond_node(run_uuid: str, node_id: str, user: User, option: str, session_factory: Optional[Callable[[], object]] = None):
    """Answer a Prompt block with one of its options, then resume the deferred downstream **as the run's
    launcher** inline (an admin answering an analyst's prompt decides, but never lends the downstream their
    role). Kept for the direct-call tests; the route uses ``decide_respond`` (background resume, R12).

    Raises ``HTTPException`` for an unknown run/node, a node not awaiting a prompt, an option that is not
    one of the prompt's, a launcher whose account is gone or disabled (409, the prompt stays waiting), or a
    race another responder already won.
    """
    res, launcher, fold = await _answer_prompt(run_uuid, node_id, user, option, session_factory)
    # Resume: the deferred downstream now runs with the answer available, as the launcher. When an executor
    # was already sweeping, it was flagged above and will re-sweep itself; otherwise start a fresh one.
    if not fold:
        await resume_run(run_uuid, launcher, session_factory=session_factory)
    return res


async def decide_respond(
    run_uuid: str,
    node_id: str,
    user: User,
    option: str,
    session_factory: Optional[Callable[[], object]] = None,
) -> Optional[asyncio.Task]:
    """R12: claim and save the prompt's answer synchronously (a 404/409/400/launcher refusal stays
    synchronous and a double-answer yields one winner), then schedule the deferred downstream's resume in the
    background. The route returns at once with the downstream now 'running' (or the run reconciled); a later
    poll shows it settle. Returns the strong-ref'd background task, or None when a running executor folded the
    resume in (nothing to schedule)."""
    res, launcher, fold = await _answer_prompt(run_uuid, node_id, user, option, session_factory)
    if fold:
        return None
    # The prompt is answered ('ok') and the deferred downstream still 'skipped'/'pending', which would compute
    # to 'completed' (premature) — so set the run 'running' explicitly (R12 finding), not from the rows. The
    # backgrounded resume runs the downstream and its executor writes the terminal status. No completed_at is
    # stamped, so the later finalize still records it.
    # RB-29: the answer is committed by now, so nothing here may fail the request or skip the resume. The claim already
    # marked the run 'running' (R18 reaps it 'interrupted' if this process dies before the resume runs, and Resume
    # finishes it); this mark only refreshes the heartbeat, and ``resume_run`` marks it again before its blocks run. A
    # resume lost on an older run (still reading 'awaiting_approval') is settled 'interrupted' by R47's read once quiet.
    try:
        await mark_run_running(run_uuid)
    except Exception as exc:
        logger.warning(f"Response Builder run {run_uuid}: not marked running after an answer ({exception_chain_names(exc)})")
    return _schedule(resume_run(run_uuid, launcher, session_factory=session_factory))


def _crash_rules(graph: Optional[PlaybookGraph]) -> Tuple[Dict[str, Set[str]], Optional[Callable[[Dict[str, str]], Set[str]]]]:
    """RB-5/RB-5b: the dependency map and the deferred-skip rule a crash settle closes a run's skips by (the engine's own
    rule, ``deferred_skips``), or ``({}, None)`` when there is no graph or it can't be read (the plain dependency rule
    over nothing: no skip is taken for deferred)."""
    if graph is None:
        return {}, None
    try:
        deps = _dependency_map(graph)

        def _deferred(statuses: Dict[str, str]) -> Set[str]:
            return deferred_skips(graph, statuses)

        return deps, _deferred
    except Exception:
        return {}, None


async def _settle_crashed_run(run_uuid: str, graph: Optional[PlaybookGraph]) -> None:
    """RB-5: close a run the engine crashed on the way a cancel closes one, never re-running anything. In order: the run
    row → 'failed' with its pending, awaiting and deferred-skipped rows 'cancelled' (``fail_run_rows``: one transaction,
    the one-winner point; a run already cancelled, interrupted or completed is left exactly as it is); then, holding no
    session, at most ``CANCEL_SETTLE_SECONDS`` for the blocks this process still owns (the crashed wave's siblings save
    their own true result); then the rows still 'running' that nobody owns: a write or change ``interrupted`` (it may
    have run), a read ``cancelled``, both with ``ENGINE_FAILED_SUMMARY`` (``_settle_orphans``); then the frozen run's
    ``ok_count`` from its rows. Every later claim or mark on the run undoes itself ('cancelled', check-after-act), and
    every decision, answer and resume refuses a failed run. May raise; ``_execute_run_safe`` falls back."""
    deps, deferred_rule = _crash_rules(graph)
    moved = await fail_run_rows(run_uuid, deps, deferred=deferred_rule)
    if moved is None:
        # Already frozen (a cancel, an interrupted run, a finished one): nothing of it is changed.
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + CANCEL_SETTLE_SECONDS
    while _OWNED_NODES.get(run_uuid) and loop.time() < deadline:
        await asyncio.sleep(0.05)
    loaded = await load_run(run_uuid, reap=False)
    by_type = {n.node_id: n.node_type for n in (loaded or {}).get("nodes", [])}
    orphans = await _settle_orphans(run_uuid, by_type=by_type, reason=ENGINE_FAILED_SUMMARY)
    await _finalize_from_rows(run_uuid)
    logger.info(f"Response Builder run {run_uuid} failed: blocks closed {moved}, orphans settled {orphans}")


async def settle_failed_run_on_read(loaded: Optional[Dict[str, Any]]) -> bool:
    """RB-5b: a read of a ``failed`` run that still holds open blocks settles them exactly as RB-5's crash settle
    (``_settle_crashed_run``) would have: its pending, awaiting and deferred-skipped blocks ``cancelled`` with
    ``ENGINE_FAILED_SUMMARY`` and no decider (``settle_failed_run_rows``), and, once the run has been quiet for R18's
    window (``stale_run_minutes``), a block still ``running`` that nobody in this process owns ``interrupted`` (a write or
    change: ``may_have_run``, ``engine_error``) or ``cancelled`` (a read) (``_settle_orphans``); then the run's
    ``ok_count`` from its rows. This is a run whose crash settle never ran: the database itself failed it (only
    ``finalize_run('failed')`` landed) or it failed before RB-5. Its open blocks were already refused every claim,
    decision and resume; this only makes them read settled.

    Never executes, approves or resumes anything, and never raises (a failure is logged and the read answers as before).
    Only a ``failed`` run is ever touched: the pure check, the locked status read and the 'running' guard all require it,
    so a cancelled, interrupted or finished run keeps its rows. Never a run this process still holds (an executor, an
    owned block, a read in flight, a detached write: ``run_is_live_here``), whose crash is still being settled
    (``_CRASHED``). A read that finds another read of this process settling the run (``_READ_SETTLING``) writes nothing and
    waits for it (at most ``READ_SETTLE_WAIT_SECONDS``), then answers what it did. Two processes settling at once move each
    row once (the run row locked, per-row status guards). Rows are stamped with when the run stopped (``completed_at``),
    never the time of the read, and never before the row's own start or wait. Returns whether the run's rows changed
    (by this read, or by the read it waited for), i.e. whether the caller should read the run again."""
    if not loaded:
        return False
    run = loaded.get("run")
    run_uuid = getattr(run, "run_uuid", None)
    if not run_uuid:
        return False
    try:
        close, orphans = failed_read_settle_work(run, loaded.get("nodes"), now_utc().replace(tzinfo=None), stale_run_minutes())
    except Exception as exc:
        logger.warning(f"Response Builder failed-run settle-on-read check failed ({exception_chain_names(exc)})")
        return False
    if not (close or orphans):
        return False
    if run_is_live_here(run_uuid) or run_uuid in _CRASHED:
        return False
    other = _READ_SETTLING.get(run_uuid)
    if other is not None:
        try:
            await asyncio.wait_for(other.done.wait(), READ_SETTLE_WAIT_SECONDS)
        except (asyncio.TimeoutError, TimeoutError):
            return False
        return other.settled
    mine = _ReadSettle()
    _READ_SETTLING[run_uuid] = mine
    try:
        try:
            graph: Optional[PlaybookGraph] = PlaybookGraph.model_validate(snapshot_graph(run))
        except Exception:
            graph = None
        deps, deferred_rule = _crash_rules(graph)
        stopped = getattr(run, "completed_at", None)
        at = stopped.replace(tzinfo=None) if isinstance(stopped, datetime) else None
        moved_total = 0
        if close:
            moved = await settle_failed_run_rows(run_uuid, deps, deferred=deferred_rule, finished_at=at)
            if moved is None:
                return False  # no longer 'failed' (nothing written)
            moved_total = sum(moved.values())
        settled: List[str] = []
        if orphans and not run_is_live_here(run_uuid) and run_uuid not in _CRASHED:
            by_type = {n.node_id: n.node_type for n in (loaded.get("nodes") or [])}
            settled = await _settle_orphans(run_uuid, by_type=by_type, reason=ENGINE_FAILED_SUMMARY, finished_at=at)
        if not moved_total and not settled:
            return False
        mine.settled = True
        await _refresh_frozen_ok_count(run_uuid)
        logger.info(f"Response Builder failed run {run_uuid} settled on read: {moved_total} block(s) closed, orphans settled {settled}")
        return True
    except Exception as exc:
        logger.warning(f"Response Builder failed run {run_uuid}: settle-on-read failed ({exception_chain_names(exc)})")
        return mine.settled
    finally:
        if _READ_SETTLING.get(run_uuid) is mine:
            _READ_SETTLING.pop(run_uuid, None)
        mine.done.set()


async def settle_cancelled_run_on_read(loaded: Optional[Dict[str, Any]]) -> bool:
    """PB-12: a read of a ``cancelled`` run whose block still reads ``running`` after the run has been quiet for R18's
    window (``runs.cancelled_read_orphans``) settles it as the cancel itself would have (``_settle_orphans`` with the
    cancel's texts: a write or change ``interrupted`` with ``may_have_run``, ``cancelled`` and ``orphaned``; a read
    ``cancelled``), stamped with the run's last sign of life, then the run's ``ok_count`` from its rows. The cancel left
    that block to its owner to finish; a restart before it did left nothing to settle it, so the run polled for ever and
    its summary was refused for ever.

    Never executes, approves or resumes anything, never writes a run status, never touches a pending or awaiting row, and
    never raises. Never a run this process still holds (``run_is_live_here``) or whose crash is being settled
    (``_CRASHED``); a row this process owns is skipped by ``_settle_orphans``. Single-flight per process
    (``_READ_SETTLING``, as RB-5b). Returns whether a row changed."""
    if not loaded:
        return False
    run = loaded.get("run")
    run_uuid = getattr(run, "run_uuid", None)
    if not run_uuid:
        return False
    nodes = loaded.get("nodes") or []
    try:
        work = cancelled_read_orphans(run, nodes, now_utc().replace(tzinfo=None), stale_run_minutes())
    except Exception as exc:
        logger.warning(f"Response Builder cancelled-run settle-on-read check failed ({exception_chain_names(exc)})")
        return False
    if not work or run_is_live_here(run_uuid) or run_uuid in _CRASHED:
        return False
    other = _READ_SETTLING.get(run_uuid)
    if other is not None:
        try:
            await asyncio.wait_for(other.done.wait(), READ_SETTLE_WAIT_SECONDS)
        except (asyncio.TimeoutError, TimeoutError):
            return False
        return other.settled
    mine = _ReadSettle()
    _READ_SETTLING[run_uuid] = mine
    try:
        settled = await _settle_orphans(
            run_uuid,
            by_type={n.node_id: n.node_type for n in nodes},
            reason=None,
            finished_at=last_activity(run, nodes),
        )
        if not settled:
            return False
        mine.settled = True
        await _refresh_frozen_ok_count(run_uuid)
        logger.info(f"Response Builder cancelled run {run_uuid} settled on read: orphans settled {settled}")
        return True
    except Exception as exc:
        logger.warning(f"Response Builder cancelled run {run_uuid}: settle-on-read failed ({exception_chain_names(exc)})")
        return mine.settled
    finally:
        if _READ_SETTLING.get(run_uuid) is mine:
            _READ_SETTLING.pop(run_uuid, None)
        mine.done.set()


async def _settle_crash_or_fail(run_uuid: str, graph: Optional[PlaybookGraph]) -> None:
    """RB-5: settle a run the engine crashed on (``_settle_crashed_run``), falling back to marking the run row 'failed'
    alone when the settle itself fails (the refusals then still hold: nothing on a failed run is decided, answered,
    resumed or claimed). Clears the run's crash mark (``_CRASHED``) once done. Never raises."""
    try:
        await _settle_crashed_run(run_uuid, graph)
    except Exception as settle_exc:
        logger.warning(f"response playbook run {run_uuid}: settling the crash failed ({exception_chain_names(settle_exc)})")
        try:
            await finalize_run(run_uuid, "failed", 0)
        except Exception:
            pass
    finally:
        _CRASHED.discard(run_uuid)


async def _execute_run_safe(run_uuid, graph, entities, user, customer_code, dry_run, alert_id, lookup_limit=None) -> None:
    try:
        await execute_run(run_uuid, graph, entities, user, customer_code, dry_run, alert_id=alert_id, lookup_limit=lookup_limit)
    except Exception as exc:  # a crash in the engine itself (not a node) marks the whole run failed
        logger.error(f"response playbook run {run_uuid} crashed: {exception_chain_names(exc)} at {failure_location(exc)}")
        # RB-5: its open rows are settled the way a cancel settles them, so nothing on it stays decidable or runs.
        await _settle_crash_or_fail(run_uuid, graph)


async def launch_run(
    graph: PlaybookGraph,
    entities: Dict[str, str],
    user: User,
    customer_code: Optional[str],
    dry_run: bool = False,
    alert_id: Optional[int] = None,
    audit_extra: Optional[Dict[str, Any]] = None,
    playbook_id: Optional[str] = None,
    playbook_name: Optional[str] = None,
    layout: Optional[Dict[str, Dict[str, float]]] = None,
) -> str:
    """Persist a run, schedule it in the background, and return its run id for polling. ``layout`` (R19) is the
    canvas positions the run was launched from: display only, stored with the run, never handed to the engine."""
    run_uuid = new_run_uuid()
    # R11: ``mode`` records the endpoint-simulation switch; ``simulated`` is only true when a change action was
    # actually faked (switch on *and* the graph has a change node), so the 'no endpoint was changed' banner is
    # honest and a simulated containment is never read as a real one.
    simulate = simulate_endpoints()
    mode = "simulated" if simulate else "live"
    # R11: a dry run fakes nothing — its change nodes short-circuit to 'would execute' before any endpoint is
    # touched, so it must never be stamped ``simulated`` (that reads as 'an endpoint was faked', the opposite).
    simulated = simulate and not dry_run and count_change_nodes(graph) > 0
    # RB-7: the run's indicator-lookup limit is read once here and stored with the run, so every pass (a resume after an
    # approval or a prompt included) and the launch audit apply the same one, whatever the environment says later.
    lookup_limit = max_indicator_lookups()
    await create_run(
        run_uuid,
        graph,
        entities,
        customer_code,
        user.username,
        dry_run,
        alert_id=alert_id,
        mode=mode,
        simulated=simulated,
        playbook_id=playbook_id,
        playbook_name=playbook_name,
        layout=layout,
        lookup_limit=lookup_limit,
        # RB-28: the launcher's user id, so a re-created username never claims the run.
        launcher_id=getattr(user, "id", None),
    )
    await record_audit_event(
        action="playbook.run",
        actor_user_id=getattr(user, "id", None),
        actor_username=user.username,
        customer_code=customer_code,
        entity_type="playbook_run",
        entity_id=run_uuid,
        new_value={
            "node_count": len(graph.nodes),
            "dry_run": dry_run,
            "alert_id": alert_id,
            "mode": mode,
            "simulated": simulated,
            "write_blocks_by_type": write_blocks_by_type(graph),
            "write_limit": MAX_WRITE_ACTIONS_PER_RUN,
            # RB-7: the run's indicator-lookup blocks and its lookup budget.
            "lookup_blocks_by_type": lookup_blocks_by_type(graph, REGISTRY),
            "lookup_limit": lookup_limit,
            **(audit_extra or {}),
        },
    )
    task = asyncio.create_task(
        _execute_run_safe(run_uuid, graph, entities, user, customer_code, dry_run, alert_id, lookup_limit=lookup_limit),
    )
    _RUNNING_TASKS.add(task)
    task.add_done_callback(_RUNNING_TASKS.discard)
    return run_uuid
