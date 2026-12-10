"""Persistence for response-playbook runs: create, update per node, finalize, and load for polling.

The async engine executes nodes concurrently, so each write here opens its own short session — a run's
node completions must never share one ``AsyncSession``.

R18 (restart recovery): the engine runs in-process, so a backend restart leaves its runs ``running`` for ever. A run
whose heartbeat is older than ``PLAYBOOKS_STALE_RUN_MINUTES`` and that no executor of this process holds is settled
``interrupted`` when it is read (``reap_if_stale``, called from ``load_run`` and ``list_runs``: a few guarded UPDATEs,
never an execution). Its in-flight blocks read ``interrupted`` too, a write or change one with ``may_have_run``; a
person then resumes the run or settles each block (``resume_run_rows``, ``settle_node_row``), so a side effect is never
repeated silently.

R47: a run still reading ``awaiting_approval`` whose every block has settled (its approvals expired before anything
finalized it) is finished from its rows by the same read (``finish_settled_awaiting``), once it has been quiet for the
same window, through the existing finalize rule; nothing is executed.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from datetime import timedelta
from types import SimpleNamespace
from typing import AbstractSet
from typing import Any
from typing import Callable
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from loguru import logger
from sqlalchemy import Text
from sqlalchemy import and_
from sqlalchemy import cast
from sqlalchemy import delete
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import OperationalError

from app.db.db_session import AsyncSessionLocal
from app.playbooks.domain import shuffle as shuffle_rules
from app.playbooks.domain.block_names import names_by_id
from app.playbooks.domain.block_names import untrusted_sources
from app.playbooks.domain.budgets import MAX_INDICATOR_LOOKUPS_CEILING
from app.playbooks.domain.nodes import REGISTRY
from app.playbooks.domain.nodes import NodeResult
from app.playbooks.domain.prompt_expiry import expired_summary
from app.playbooks.domain.result_bounds import RESULT_BLOCK_BYTES
from app.playbooks.domain.result_bounds import RESULT_SLACK_BYTES
from app.playbooks.domain.result_bounds import bound_data
from app.playbooks.domain.result_bounds import bound_text
from app.playbooks.domain.result_bounds import fit
from app.playbooks.domain.result_bounds import json_text
from app.playbooks.domain.result_bounds import jsonable
from app.playbooks.domain.run_layout import RUN_LAYOUT_KEY
from app.playbooks.domain.run_layout import clean_layout
from app.playbooks.domain.taint import compute_output_taint
from app.playbooks.domain.taint import untrusted_input_sources
from app.playbooks.models.runs import ResponsePlaybookHostLock
from app.playbooks.models.runs import ResponsePlaybookNodeRun
from app.playbooks.models.runs import ResponsePlaybookRun
from app.playbooks.schema.playbooks import PlaybookGraph
from app.time_utils import now_utc


def new_run_uuid() -> str:
    return uuid.uuid4().hex


#: A run in one of these is frozen (R02, R17): no finalize or ``mark_run_running`` changes it again.
TERMINAL_RUN_STATUSES = ("completed", "failed", "cancelled")
#: R18: the statuses no finalize, ``mark_run_running`` or heartbeat changes. An ``interrupted`` run is not terminal (a
#: person resumes it, settles its blocks or cancels it), but nothing else moves it: only the guarded resume/settle claim
#: (``resume_run_rows``) and a cancel take it out of ``interrupted``.
FROZEN_RUN_STATUSES = TERMINAL_RUN_STATUSES + ("interrupted",)
#: R18: a ``running`` run whose heartbeat is older than this many minutes, and that no executor of this process holds, is
#: settled ``interrupted`` when it is read (env ``PLAYBOOKS_STALE_RUN_MINUTES``, read on each read).
STALE_RUN_ENV = "PLAYBOOKS_STALE_RUN_MINUTES"
DEFAULT_STALE_RUN_MINUTES = 10
#: R18: the most runs one listing reaps (each is a short transaction), so a backlog of orphans never slows a GET down.
MAX_REAPS_PER_READ = 20
#: R18: what a block the reaper settled reads.
RESTART_SUMMARY = "Outcome unknown: the backend restarted while this ran"
RESTART_ERROR = "It was running when the backend restarted; it may have run, so check before running it again"
#: PB-10: an approved change whose action ran but whose result could not be saved (its outcome is unknown).
UNRECORDED_SUMMARY = "Outcome unknown: the approved action's result could not be recorded"
UNRECORDED_ERROR = "It ran as approved but its result could not be saved; it may have run, so check before running it again"
#: PB-10: a skip a lost resume (after a decision) left behind; the run is settled ``interrupted`` and Resume runs it.
LOST_RESUME_SKIP_SUMMARY = "Not run yet: the run was interrupted before it reached this block; Resume runs it"
#: R18: a change action re-queued after an interruption.
REQUEUED_SUMMARY = "Awaiting a fresh approval: an earlier attempt was interrupted and may have run"
#: R18: an interrupted block a person chose not to run again: one that may have had its effect, and one that can't have
#: (a read, a dry run's block, a change no approver had claimed).
DISMISSED_SUMMARY = "Not re-run after an interruption; it may have run"
DISMISSED_SAFE_SUMMARY = "Not re-run after an interruption"
#: R18: the earlier approvals a re-queued change keeps (``data.requeued.previous_approvals``), so a later approval never
#: erases who approved an attempt that may have run, and the approver's hourly cap (R15) still counts it.
MAX_KEPT_APPROVALS = 20
#: R18: the data keys an interruption added, dropped when a change action is re-queued for approval.
#: SB-3: a re-queued change starts a new Shuffle run, so the old run's record and any outcome read for it are dropped too
#: (the old execution id is kept in ``requeued.previous_execution_id``).
_TRANSIENT_KEYS = (
    "may_have_run",
    "unrecorded",
    "timed_out",
    "timeout_seconds",
    "restarted",
    "orphaned",
    "cancelled",
    "dry_run",
    "settled",
    shuffle_rules.SHUFFLE_RUN_KEY,
    shuffle_rules.SHUFFLE_OUTCOME_KEY,
    shuffle_rules.SHUFFLE_CHECKED_KEY,
    shuffle_rules.SHUFFLE_ITEM_RUNS_KEY,
    shuffle_rules.SHUFFLE_WAITING_KEY,
)


def _assume_active(_run_uuid: str) -> bool:
    """The activity probe until the executor installs its own: never reap without knowing what this process runs."""
    return True


#: R18: whether this process still holds a run (an executor, an owned block, a detached write); set by the executor.
_activity_probe: Callable[[str], bool] = _assume_active


def set_activity_probe(probe: Callable[[str], bool]) -> None:
    """Install the executor's liveness test (R18). The reaper never reaps a run it says is live."""
    global _activity_probe
    _activity_probe = probe


def stale_run_minutes() -> int:
    """How old a run's heartbeat may be before a read settles it (R18): ``PLAYBOOKS_STALE_RUN_MINUTES`` when it is a
    positive integer, else 10."""
    raw = os.environ.get(STALE_RUN_ENV)
    if raw is None or not str(raw).strip():
        return DEFAULT_STALE_RUN_MINUTES
    try:
        value = int(str(raw).strip())
    except ValueError:
        value = 0
    if value <= 0:
        logger.warning(f"{STALE_RUN_ENV} is not a positive integer; using {DEFAULT_STALE_RUN_MINUTES}")
        return DEFAULT_STALE_RUN_MINUTES
    return value


def run_is_stale(run: Any, now_naive: datetime, minutes: int) -> bool:
    """A ``running`` run whose last sign of life (its heartbeat, else its creation) is older than ``minutes``. Pure."""
    if getattr(run, "status", None) != "running":
        return False
    seen = _naive(getattr(run, "heartbeat_at", None)) or _naive(getattr(run, "created_at", None))
    return seen is not None and seen < now_naive - timedelta(minutes=minutes)


def recovery_kind(type_name: Any) -> str:
    """How an interrupted block is recovered (R18): ``change`` (re-queued for a fresh approval), ``write`` (a person
    settles it) or ``read`` (re-runs). An unknown type is a write: fail closed, never re-run silently."""
    node_type = REGISTRY.get(str(type_name or ""))
    if node_type is None:
        return "write"
    if node_type.risk == "change":
        return "change"
    if node_type.risk == "write":
        return "write"
    return "read"


def foreach_node_ids(run: Any) -> Set[str]:
    """The ids of a run's for-each blocks, from its graph snapshot."""
    nodes = (snapshot_graph(run) or {}).get("nodes") or []
    return {str(n.get("id")) for n in nodes if isinstance(n, dict) and n.get("foreach")}


def restart_may_have_run(run: Any, row: Any) -> bool:
    """Whether a block a restart cut may have had its side effect (R18). Never in a dry run (nothing ran for real), never
    for a read; always for a write; for a change only once an approver claimed it (``decided_by``) or it carries what it
    was approved to run (``pending_inputs``): a change the executor had only claimed to queue it never runs inline."""
    if getattr(run, "dry_run", False):
        return False
    kind = recovery_kind(getattr(row, "node_type", None))
    if kind == "write":
        return True
    if kind == "change":
        data = row.data if isinstance(getattr(row, "data", None), dict) else {}
        return bool(getattr(row, "decided_by", None)) or isinstance(data.get("pending_inputs"), dict)
    return False


def block_may_have_run(data: Any) -> bool:
    """Whether an interrupted (or then dismissed) block's side effect may have happened, from its stored data (R18): only
    a block a restart cut and that can't have run (``restart_may_have_run`` False: a read, a dry run's block, a change no
    approver had claimed) is known not to have. R17's timeouts and cancels, and a for-each with an interrupted item, may
    have. Pure."""
    if not isinstance(data, dict):
        return True
    return bool(data.get("may_have_run")) or not data.get("restarted")


def interrupted_cause(run: Any, nodes: Any) -> Optional[str]:
    """What made an ``interrupted`` run interrupted (R18), for the UI's banner: ``restart`` (a read settled it after a
    backend restart: its blocks carry ``data.restarted``, or it has none interrupted), ``timeout`` (R17: a write or
    change stopped at its time limit, or another in-run interruption), ``both``, ``unrecorded`` (PB-10: an approved
    change ran but its result could not be saved: ``data.unrecorded``) or ``other`` (PB-10: a resume after a decision was
    lost, its deferred skips relabelled ``LOST_RESUME_SKIP_SUMMARY``; never worded as a restart). None for any other
    run. Pure."""
    if getattr(run, "status", None) != "interrupted":
        return None
    restarted = timed_out = unrecorded = lost = False
    for n in nodes or []:
        status = getattr(n, "status", None)
        if status == "skipped" and (getattr(n, "summary", None) or "") == LOST_RESUME_SKIP_SUMMARY:
            lost = True
            continue
        if status != "interrupted":
            continue
        data = n.data if isinstance(getattr(n, "data", None), dict) else {}
        if data.get("unrecorded"):
            unrecorded = True
        elif data.get("restarted"):
            restarted = True
        else:
            timed_out = True
    if restarted and timed_out:
        return "both"
    if unrecorded:
        return "unrecorded"
    if lost:
        return "other"
    return "timeout" if timed_out else "restart"


def settle_outcomes(run: Any, row: Any) -> List[str]:
    """What a person may do with an interrupted block (R18): ``rerun`` and ``skip``, nothing once the run is finished,
    and only ``skip`` for a for-each write of a real run, which would start again at its first item and repeat every
    item that already ran. SB-15: only ``skip`` too for a Shuffle write or change whose run still waits at a User Input
    step (``domain.shuffle.waiting_for_input``): a re-run would start a second execution while the first one waits for its
    answer; SB-3's check in Shuffle settles it once someone answers there."""
    if getattr(row, "status", None) != "interrupted" or getattr(run, "status", None) in TERMINAL_RUN_STATUSES:
        return []
    if shuffle_rules.waiting_for_input(row.status, getattr(row, "data", None)):
        return ["skip"]
    if not getattr(run, "dry_run", False) and recovery_kind(row.node_type) == "write" and row.node_id in foreach_node_ids(run):
        return ["skip"]
    return ["rerun", "skip"]


#: R17: the summary of a block a cancel settled (it never ran, or it was waiting on a human).
CANCELLED_SUMMARY = "Cancelled with the run"
#: RB-5: the summary of a block an engine crash settled (``fail_run_rows``, the crash handler's orphan settle, and a
#: claim or mark that landed on a run the crash had already failed).
ENGINE_FAILED_SUMMARY = "The run stopped: CoPilot hit an internal error"
#: R17: the node states a cancel settles as ``cancelled``. ``running`` (in flight) and settled rows are never touched.
CANCELLABLE_NODE_STATUSES = ("pending", "awaiting_approval", "awaiting_prompt")
#: RB-5b: the block states that make a ``failed`` run read open: the ones RB-5's crash settle closes (pending and awaiting
#: rows ``cancelled``, a running block ``interrupted`` or ``cancelled``). ``interrupted`` is not one of them: it is what
#: RB-5 itself leaves (a write that may have run), already settled, so a crashed run read again is never settled again.
FAILED_READ_SETTLE_STATUSES = CANCELLABLE_NODE_STATUSES + ("running",)


def compute_run_status(statuses: Iterable[str]) -> str:
    """The run's status derived purely from its node rows (R02): the single definition finalize uses.

    'running' while any node is still pending, running or waiting (an orphaned 'running' left by a restart —
    R18 — correctly keeps the run 'running'); else 'cancelled' when a cancel settled any node (R17); else
    'awaiting_approval' while any node waits on a human (awaiting_approval / awaiting_prompt); else 'interrupted'
    when a node is (R17: a write or change that timed out and may have run, so the run's outcome is unknown, never
    'completed'; not in ``TERMINAL_RUN_STATUSES``, so R18 can still settle it); else 'completed'. Pure — never raises,
    even on an orphaned 'running'.
    """
    seen = set(statuses)
    if seen & {"pending", "running", "waiting"}:
        return "running"
    if "cancelled" in seen:
        return "cancelled"
    if seen & {"awaiting_approval", "awaiting_prompt"}:
        return "awaiting_approval"
    if "interrupted" in seen:
        return "interrupted"
    return "completed"


async def load_run_status(run_uuid: str) -> Optional[str]:
    """The run row's status alone (R17: the cancelled-run checks), or None for an unknown run."""
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(ResponsePlaybookRun.status).where(ResponsePlaybookRun.run_uuid == run_uuid))).scalars().first()


async def _undo_if_run_cancelled(
    s: Any,
    run_uuid: str,
    node_id: str,
    *guard: Any,
    clear_decision: bool = False,
    clear_start: bool = False,
) -> bool:
    """R17 check-after-act: a claim or mark that just committed is moved to ``cancelled`` when its run was cancelled.

    Called in the SAME session right after the caller's commit, so it is a new transaction with a fresh snapshot.
    The cancel transaction can't reach a node claimed a moment before it, so this closes the gap: either the cancel
    committed first and this read sees it, or the claim won and the node is in flight, which the executor's cancel
    flag handles. The run row is read with a plain consistent read (no lock), which keeps the single-transaction
    cancel (run row, then node rows) deadlock-free. Never replace this with a NOT EXISTS / IN subquery on
    ``response_playbook_run`` inside the node UPDATEs: InnoDB takes shared locks on subquery rows. The undo is
    guarded (``guard``), so it never overwrites a settled node. It never records a decider: the node was not awaiting a
    human when the cancel committed (``cancel_run_rows`` records the canceller only on those, so both paths agree).
    ``clear_start`` (R48): the claim being undone stamped ``started_at`` and nothing ran, so it is cleared again.
    RB-5: a run an engine crash failed (``fail_run_rows``) is treated the same way, with ``ENGINE_FAILED_SUMMARY``: a
    claim or mark that lands after the crash never starts anything there. Never on 'completed' or 'interrupted': SB-3
    and R18 take those runs out (to 'running') before any claim. Returns whether the node was moved."""
    status = (await s.execute(select(ResponsePlaybookRun.status).where(ResponsePlaybookRun.run_uuid == run_uuid))).scalars().first()
    if status not in ("cancelled", "failed"):
        return False
    now = now_utc()
    summary = ENGINE_FAILED_SUMMARY if status == "failed" else CANCELLED_SUMMARY
    values: Dict[str, Any] = {"status": "cancelled", "summary": summary, "finished_at": now}
    if clear_decision:
        values.update(decided_by=None, decided_at=None)
    if clear_start:
        values["started_at"] = None
    await s.execute(
        update(ResponsePlaybookNodeRun)
        .where(ResponsePlaybookNodeRun.run_uuid == run_uuid, ResponsePlaybookNodeRun.node_id == node_id, *guard)
        .values(**values),
    )
    await s.commit()
    return True


#: A value JSON can't encode: a date/datetime as ISO 8601, anything else as its text (``result_bounds.json_text``).
_json_default = json_text


def _json_data(data: Any) -> Optional[Dict[str, Any]]:
    """Node result data for the JSON column: a dict, None as NULL, anything else wrapped. A real node can
    return values the column can't store (an alert's ``alert_creation_time`` is a datetime), which would
    crash the whole run on save, so the data is passed through JSON first (dates become ISO strings).

    RB-29 backstop for every writer: the engine bounds a block's result before it is saved (``executor._bound_result``),
    and anything else that reaches here still can't fail the save for its content or its size. NaN and infinities (which
    the JSON column refuses), keys that aren't text and nesting past ``JSON_DEPTH_MAX`` are written as JSON can carry them
    (``result_bounds.jsonable``, nothing cut); a value heavier than ``RESULT_BLOCK_BYTES`` plus ``RESULT_SLACK_BYTES``
    is then cut to the cap by ``bound_data`` (its ``truncated`` note restamped and ``result_cut`` added, never a silent
    cut), logged without its content."""
    if data is None:
        return None
    if not isinstance(data, dict):
        data = {"value": data}
    try:
        text = json.dumps(data, default=_json_default, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        # Made JSON-safe without cutting anything: a cut, if one is needed, is ``bound_data``'s below, with its marker.
        data = jsonable(data)
        text = json.dumps(data, default=_json_default, allow_nan=False)
    if len(text) > RESULT_BLOCK_BYTES + RESULT_SLACK_BYTES:
        bounded, _cut = bound_data(data, RESULT_BLOCK_BYTES)
        try:
            text = json.dumps(bounded, default=_json_default, allow_nan=False)
        except (ValueError, TypeError, RecursionError):
            text = json.dumps(fit(bounded, RESULT_BLOCK_BYTES), default=_json_default, allow_nan=False)
        logger.warning("Response Builder cut a block result to its size limit as it was saved")
    return json.loads(text)


#: RB-7: the key in ``graph_snapshot`` that holds the run's indicator-lookup limit as launched. Like R19's layout it rides
#: beside the graph, never inside it (``PlaybookGraph.model_validate`` ignores it, ``snapshot_graph`` strips it).
RUN_LOOKUP_LIMIT_KEY = "lookup_limit"


def clean_lookup_limit(value: Any) -> Optional[int]:
    """RB-7: a stored lookup limit, when it is a whole number from 1 to the ceiling (never a bool), else ``None``. Pure."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= MAX_INDICATOR_LOOKUPS_CEILING:
        return value
    return None


def snapshot_lookup_limit(run: Any) -> Optional[int]:
    """RB-7: the indicator-lookup limit a run was launched with, or ``None`` (a run from before RB-7, or an unusable
    value: the engine then reads the environment). Pure."""
    graph = getattr(run, "graph_snapshot", None)
    return clean_lookup_limit(graph.get(RUN_LOOKUP_LIMIT_KEY)) if isinstance(graph, dict) else None


#: RB-28: the key in ``graph_snapshot`` that holds the launcher's user id as launched. Like the lookup limit it rides
#: beside the graph (no schema change, ``snapshot_graph`` strips it). A username can be deleted and re-created for another
#: person; an id is never reused, so a run stamped with one is never claimed by a namesake (``run_access.launcher_matches``,
#: ``executor.load_launcher``). Runs launched before RB-28 carry none and fall back to the username.
RUN_LAUNCHER_ID_KEY = "launcher_id"


def clean_launcher_id(value: Any) -> Optional[int]:
    """RB-28: a launcher id, when it is a positive whole number (never a bool), else ``None``. Pure."""
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def snapshot_launcher_id(run: Any) -> Optional[int]:
    """RB-28: the user id ``run`` was launched by, or ``None`` (a run from before RB-28, or an unusable value). Pure,
    never raises."""
    try:
        graph = getattr(run, "graph_snapshot", None)
        return clean_launcher_id(graph.get(RUN_LAUNCHER_ID_KEY)) if isinstance(graph, dict) else None
    except Exception:
        return None


async def create_run(
    run_uuid: str,
    graph: PlaybookGraph,
    entities: Dict[str, str],
    customer_code: Optional[str],
    created_by: str,
    dry_run: bool,
    alert_id: Optional[int] = None,
    mode: str = "live",
    simulated: bool = False,
    playbook_id: Optional[str] = None,
    playbook_name: Optional[str] = None,
    layout: Optional[Dict[str, Any]] = None,
    lookup_limit: Optional[int] = None,
    launcher_id: Optional[int] = None,
) -> None:
    # R19: the one writer of ``graph_snapshot``. The canvas positions ride beside the graph (never inside it, so
    # ``PlaybookGraph.model_validate`` and the engine never see them), bounded here as well as in the route so a
    # NaN never reaches the MySQL JSON column; a run launched without positions stores exactly what it did before.
    snapshot = graph.model_dump(mode="json")
    kept = clean_layout(layout, [n.id for n in graph.nodes])
    if kept:
        snapshot[RUN_LAYOUT_KEY] = kept
    # RB-7: the run's indicator-lookup limit as launched rides beside the graph the same way (no schema change), so a
    # resume applies the limit the launch audit names, never one the environment says later.
    pinned = clean_lookup_limit(lookup_limit)
    if pinned is not None:
        snapshot[RUN_LOOKUP_LIMIT_KEY] = pinned
    # RB-28: the launcher's user id rides beside the graph too, so a re-created username never inherits the run.
    stamp = clean_launcher_id(launcher_id)
    if stamp is not None:
        snapshot[RUN_LAUNCHER_ID_KEY] = stamp
    async with AsyncSessionLocal() as s:
        s.add(
            ResponsePlaybookRun(
                run_uuid=run_uuid,
                customer_code=customer_code,
                status="running",
                dry_run=dry_run,
                alert_id=alert_id,
                mode=mode,
                simulated=simulated,
                # Clamp defensively to the column widths — the builder sends these, and an overlong value
                # would otherwise be a silent DB truncation (the schema's 422 is the first line of defence).
                playbook_id=(str(playbook_id)[:80] if playbook_id else None),
                playbook_name=(str(playbook_name)[:255] if playbook_name else None),
                created_by=created_by,
                # R18: a run's first sign of life, so a read never takes a run that has just begun for an orphan.
                heartbeat_at=now_utc(),
                node_count=len(graph.nodes),
                graph_snapshot=snapshot,
                entities_snapshot=dict(entities or {}),
            ),
        )
        for node in graph.nodes:
            s.add(ResponsePlaybookNodeRun(run_uuid=run_uuid, node_id=node.id, node_type=node.type, status="pending", summary=""))
        await s.commit()


async def claim_node_for_execution(run_uuid: str, node_id: str) -> bool:
    """Guarded transition pending/skipped → running (R02): a node is executed only after it is claimed, so a
    concurrent resume can never run it twice (single-flight). Returns whether this caller won the claim; a
    loser reads the persisted row instead of executing. The approver/prompter claims (awaiting_* → running)
    cover the other half-step. A node skipped earlier and now run (a resume) starts over: its old
    ``finished_at`` is cleared, so nothing reads it as already settled (R15: an approval claim put back is
    guarded on ``finished_at`` being NULL). R17: a claim on a cancelled run lands ``cancelled`` and loses."""
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status.in_(("pending", "skipped")),
            )
            .values(status="running", started_at=now_utc(), finished_at=None),
        )
        await s.commit()
        if (res.rowcount or 0) == 0:
            return False
        if await _undo_if_run_cancelled(
            s,
            run_uuid,
            node_id,
            ResponsePlaybookNodeRun.status == "running",
            ResponsePlaybookNodeRun.finished_at.is_(None),
            clear_start=True,
        ):
            return False
        return True


def _io_columns(io: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """R21: the two node-run columns a block's inputs go into (``domain.node_io`` already redacted and capped them)."""
    if not isinstance(io, dict):
        return {}
    return {"resolved_inputs": io.get("resolved_inputs"), "input_sources": io.get("input_sources")}


async def _save_with_io(write: Callable[[Dict[str, Any]], Any], values: Dict[str, Any], io: Optional[Dict[str, Any]]) -> None:
    """Run a result ``write`` with the block's inputs (R21); if that write fails, log by class name and write the result
    alone (a fresh session, the same guard), so storing what a block ran with never fails the block."""
    extra = _io_columns(io)
    if extra:
        try:
            await write({**values, **extra})
            return
        except Exception as exc:
            logger.warning(f"Response Builder could not store a block's inputs, saving its result without them: {type(exc).__name__}")
    await write(values)


async def record_shuffle_start(run_uuid: str, node_id: str, record: Dict[str, Any], item: Optional[int] = None) -> bool:
    """SB-3: write a Shuffle block's start record (``domain.shuffle.start_record``) into its node row's ``data`` the
    moment Shuffle confirms the run started, so a restart, an engine timeout or a cancel still leaves the execution to
    look up. Only while the row is a Shuffle block still ``running`` (``finished_at`` NULL): a row that settled first is
    never touched. Merged (``pending_inputs`` and the rest kept), in a session of its own. Never raises: a failure is
    logged by class only and the block runs on without it. Returns whether it was written.

    SB-7: ``item`` (a for-each item's index) files the record under ``SHUFFLE_ITEM_RUNS_KEY`` instead, with that index,
    replacing an earlier one of the same index (``merge_item_start_records``); an index outside the for-each's bound is
    refused (``False``)."""
    if item is not None and shuffle_rules.item_index(item) is None:
        return False
    try:
        async with AsyncSessionLocal() as s:
            row = (
                await s.execute(
                    select(ResponsePlaybookNodeRun.id, ResponsePlaybookNodeRun.node_type, ResponsePlaybookNodeRun.data).where(
                        ResponsePlaybookNodeRun.run_uuid == run_uuid,
                        ResponsePlaybookNodeRun.node_id == node_id,
                        ResponsePlaybookNodeRun.status == "running",
                        ResponsePlaybookNodeRun.finished_at.is_(None),
                    ),
                )
            ).first()
            if row is None or row[1] not in shuffle_rules.SHUFFLE_TYPES:
                await s.rollback()
                return False
            row_id, _node_type, data = row
            merged: Dict[str, Any] = dict(data) if isinstance(data, dict) else {}
            if item is None:
                merged[shuffle_rules.SHUFFLE_RUN_KEY] = dict(record)
            else:
                merged[shuffle_rules.SHUFFLE_ITEM_RUNS_KEY] = shuffle_rules.merge_item_start_records(
                    merged.get(shuffle_rules.SHUFFLE_ITEM_RUNS_KEY),
                    [{**dict(record), "item": item}],
                )
            res = await s.execute(
                update(ResponsePlaybookNodeRun)
                .where(
                    ResponsePlaybookNodeRun.id == row_id,
                    ResponsePlaybookNodeRun.status == "running",
                    ResponsePlaybookNodeRun.finished_at.is_(None),
                )
                .values(data=_json_data(merged)),
            )
            await s.commit()
            return (res.rowcount or 0) > 0
    except Exception as exc:
        logger.warning(f"Response Builder could not record a Shuffle run's start: {type(exc).__name__}")
        return False


async def _stored_data(s: Any, run_uuid: str, node_id: str) -> Any:
    return (
        (
            await s.execute(
                select(ResponsePlaybookNodeRun.data).where(
                    ResponsePlaybookNodeRun.run_uuid == run_uuid,
                    ResponsePlaybookNodeRun.node_id == node_id,
                ),
            )
        )
        .scalars()
        .first()
    )


async def _carry_shuffle_run(
    s: Any,
    run_uuid: str,
    node_id: str,
    values: Dict[str, Any],
    node_type: Optional[str] = None,
) -> Dict[str, Any]:
    """SB-3: a result whose outcome is open (``interrupted``, or an ``error`` that may have run: the engine's timeout or
    cancel, or a change that raised after its run started) replaces the row's data, so the Shuffle start record
    ``record_shuffle_start`` wrote is copied into it, read in the write's own session. Anything else unchanged.

    SB-7: a result of a block that may run once per item (``node_type`` one of ``SHUFFLE_FOREACH_TYPES``, or data that
    carries ``SHUFFLE_ITEM_RUNS_KEY``), whatever its status, keeps every item start record the row already holds (one per
    item index, the result's own winning), so an item the engine stopped before it returned (a timeout, a cancel, an
    orphan settled with no data) still names its Shuffle run; and the records of the block's earlier attempts
    (``SHUFFLE_PREVIOUS_ITEM_RUNS_KEY``, kept when a person ran it again) are carried too."""
    data = values.get("data")
    has_items = isinstance(data, dict) and shuffle_rules.SHUFFLE_ITEM_RUNS_KEY in data
    stored: Any = None
    read = False
    if has_items or node_type in shuffle_rules.SHUFFLE_FOREACH_TYPES:
        stored = await _stored_data(s, run_uuid, node_id)
        read = True
        stored_items = shuffle_rules.parse_item_start_records(stored)
        previous = shuffle_rules.parse_previous_item_runs(stored)
        if has_items or stored_items or previous:
            base: Dict[str, Any] = dict(data) if isinstance(data, dict) else {}
            if has_items or stored_items:
                base[shuffle_rules.SHUFFLE_ITEM_RUNS_KEY] = shuffle_rules.merge_item_start_records(
                    stored.get(shuffle_rules.SHUFFLE_ITEM_RUNS_KEY) if isinstance(stored, dict) else None,
                    base.get(shuffle_rules.SHUFFLE_ITEM_RUNS_KEY),
                )
            if previous and not shuffle_rules.parse_previous_item_runs(base):
                base[shuffle_rules.SHUFFLE_PREVIOUS_ITEM_RUNS_KEY] = previous
            data = base
            values = {**values, "data": data}
    if values.get("status") != "interrupted" and not shuffle_rules.outcome_open(values.get("status"), data):
        return values
    if isinstance(data, dict) and data.get(shuffle_rules.SHUFFLE_RUN_KEY) is not None:
        return values
    if not read:
        stored = await _stored_data(s, run_uuid, node_id)
    record = shuffle_rules.parse_start_record(stored)
    if record is None:
        return values
    return {**values, "data": {**(data if isinstance(data, dict) else {}), shuffle_rules.SHUFFLE_RUN_KEY: record}}


def shuffle_outcome_checkable(run: Any, row: Any) -> bool:
    """SB-3: whether a block may be checked in Shuffle (``POST .../shuffle_outcome``): a Shuffle block of a real run that
    is neither cancelled nor failed, whose outcome is still open (``domain.shuffle.outcome_open``) and that recorded its
    run's start. Pure."""
    if getattr(run, "status", None) in ("cancelled", "failed") or getattr(run, "dry_run", False):
        return False
    if getattr(row, "node_type", None) not in shuffle_rules.SHUFFLE_TYPES:
        return False
    data = row.data if isinstance(getattr(row, "data", None), dict) else {}
    if shuffle_rules.SHUFFLE_ITEM_RUNS_KEY in data or ("results" in data and "count" in data):
        return False  # SB-7: a for-each Shuffle block only reads, so there is nothing to settle (``FOREACH_NOT_CHECKABLE``)
    if shuffle_rules.final_partial(getattr(row, "error", None), data):
        return False  # final and only partly done: Shuffle's record can never settle it
    return shuffle_rules.outcome_open(getattr(row, "status", None), data) and shuffle_rules.parse_start_record(data) is not None


def _same_error(expected_error: Optional[str]) -> Any:
    """The guard that a node row still carries the error a check read (a settled failure carries ``RECORDED_FAILED``)."""
    if expected_error is None:
        return ResponsePlaybookNodeRun.error.is_(None)
    return ResponsePlaybookNodeRun.error == expected_error


async def note_shuffle_check(
    row_id: int,
    expected_status: str,
    expected_attempt: int,
    expected_error: Optional[str],
    note: Dict[str, Any],
) -> bool:
    """SB-3: note on a block that a check found Shuffle's record final and only partly done (``SHUFFLE_CHECKED_KEY``),
    so it is no longer offered for a check. Its status, summary and error are unchanged; the note is merged into its data
    only while the row is as the check read it (status, attempt, error) and no outcome was settled. Returns whether it
    was written."""
    async with AsyncSessionLocal() as s:
        row = (
            await s.execute(
                select(ResponsePlaybookNodeRun.data).where(
                    ResponsePlaybookNodeRun.id == row_id,
                    ResponsePlaybookNodeRun.status == expected_status,
                    ResponsePlaybookNodeRun.attempt == expected_attempt,
                    _same_error(expected_error),
                ),
            )
        ).first()
        if row is None:
            await s.rollback()
            return False
        data: Dict[str, Any] = dict(row[0]) if isinstance(row[0], dict) else {}
        if not shuffle_rules.outcome_open(expected_status, data):
            await s.rollback()
            return False
        data[shuffle_rules.SHUFFLE_CHECKED_KEY] = dict(note)
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.id == row_id,
                ResponsePlaybookNodeRun.status == expected_status,
                ResponsePlaybookNodeRun.attempt == expected_attempt,
                _same_error(expected_error),
            )
            .values(data=_json_data(data)),
        )
        await s.commit()
        return (res.rowcount or 0) > 0


async def settle_shuffle_outcome_row(
    run: Any,
    row_id: int,
    expected_status: str,
    expected_attempt: int,
    values: Dict[str, Any],
    expected_error: Optional[str],
) -> Optional[str]:
    """SB-3: settle one Shuffle block from Shuffle's record, in ONE transaction, run row first (R17's lock order). A
    ``completed`` run is taken back to ``running`` (guarded: still ``completed``), so the finalize its resume makes lands;
    a cancelled or failed run is never touched. Then the block, by primary key, still ``expected_status`` at
    ``expected_attempt``, still carrying ``expected_error`` (the error the check read: a failure already settled from
    Shuffle's record carries ``RECORDED_FAILED`` and keeps the status ``error``, so two checks can't both write):
    ``status``, ``summary``, ``error`` and ``data`` from ``values`` (its ``finished_at`` and decision kept). Returns the
    run's status before, or None when either guard lost (nothing written)."""
    async with AsyncSessionLocal() as s:
        status = (await s.execute(select(ResponsePlaybookRun.status).where(ResponsePlaybookRun.run_uuid == run.run_uuid))).scalars().first()
        if status is None or status in ("cancelled", "failed"):
            await s.rollback()
            return None
        if status == "completed":
            won = await s.execute(
                update(ResponsePlaybookRun)
                .where(ResponsePlaybookRun.run_uuid == run.run_uuid, ResponsePlaybookRun.status == "completed")
                .values(status="running", completed_at=None, heartbeat_at=now_utc()),
            )
            if (won.rowcount or 0) == 0:
                await s.rollback()
                return None
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.id == row_id,
                ResponsePlaybookNodeRun.status == expected_status,
                ResponsePlaybookNodeRun.attempt == expected_attempt,
                _same_error(expected_error),
                or_(ResponsePlaybookNodeRun.error.is_(None), ResponsePlaybookNodeRun.error != shuffle_rules.RECORDED_FAILED),
            )
            .values(
                status=values["status"],
                summary=bound_text(values.get("summary") or ""),
                error=bound_text(values.get("error")),
                data=_json_data(values.get("data")),
            ),
        )
        if (res.rowcount or 0) == 0:
            await s.rollback()
            return None
        await s.commit()
        return str(status)


async def save_node_result(
    run_uuid: str,
    node_id: str,
    result: NodeResult,
    io: Optional[Dict[str, Any]] = None,
    started: bool = True,
) -> None:
    """Persist a node's result — guarded on ``status='running'`` (R02), so it never overwrites a status an
    approver, denier or expirer already decided while the node was in flight. ``io`` (R21) is what the block ran
    with and where each value came from (``resolved_inputs`` / ``input_sources``). ``started=False`` (R48): the block
    was claimed but never executed (a closed or deferred branch, a cancel before it began, an unresolvable
    dependency), so the ``started_at`` its claim stamped is cleared: a block that never ran carries no start."""
    values: Dict[str, Any] = {
        "status": result.status,
        "summary": bound_text(result.summary or ""),
        "data": _json_data(result.data),
        "error": bound_text(result.error),
        "finished_at": now_utc(),
    }
    if not started:
        values["started_at"] = None

    async def write(values: Dict[str, Any]) -> None:
        async with AsyncSessionLocal() as s:
            values = await _carry_shuffle_run(s, run_uuid, node_id, values, node_type=result.type)
            await s.execute(
                update(ResponsePlaybookNodeRun)
                .where(
                    ResponsePlaybookNodeRun.run_uuid == run_uuid,
                    ResponsePlaybookNodeRun.node_id == node_id,
                    ResponsePlaybookNodeRun.status == "running",
                )
                .values(**values),
            )
            await s.commit()

    await _save_with_io(write, values, io)


async def mark_node_awaiting(
    run_uuid: str,
    node_id: str,
    resolved: Dict[str, str],
    untrusted_inputs: Optional[Dict[str, str]] = None,
    untrusted_sources: Optional[Dict[str, Dict[str, Any]]] = None,
    target_snapshot: Optional[Dict[str, Any]] = None,
) -> bool:
    """A change node is recorded awaiting approval (its resolved inputs kept so the approver can run it).
    ``untrusted_inputs`` maps each input that carries fetched/untrusted data to its source node, for the
    approval card's provenance highlight (§1.1); ``untrusted_sources`` names that block (id, name, type)
    when the graph carries names. ``target_snapshot`` (R15) is the target host's agents row as it was when the
    action was queued (identity, OS, quarantine and critical flags), which approval compares against the row as
    it is then. Guarded on ``status='running'`` (R02): a concurrent resume can't reopen a node an approver has
    already claimed. Returns whether it transitioned (the claim already set ``started_at``, so this write must
    not). A node queued during a resume (after a Prompt, or after another change action) was saved 'skipped'
    first: its ``finished_at`` and any decision are cleared here, so it is a fresh approval (R15). R21: a queued change
    has not run, so its ``resolved_inputs`` / ``input_sources`` stay unset; they are written when it runs as the
    approver (``save_approved_node_result``)."""
    data: Dict[str, Any] = {"pending_inputs": resolved}
    if untrusted_inputs:
        data["untrusted_inputs"] = untrusted_inputs
    if untrusted_sources:
        data["untrusted_sources"] = untrusted_sources
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "running",
            )
            .values(
                status="awaiting_approval",
                summary="Awaiting approval to run a change action",
                data=data,
                awaiting_since=now_utc(),
                target_snapshot=target_snapshot,
                finished_at=None,
                decided_by=None,
                decided_at=None,
            ),
        )
        await s.commit()
        if (res.rowcount or 0) == 0:
            return False
        # R17: a run cancelled while this node was being queued never leaves an awaiting node behind.
        if await _undo_if_run_cancelled(s, run_uuid, node_id, ResponsePlaybookNodeRun.status == "awaiting_approval"):
            return False
        return True


async def mark_node_prompting(run_uuid: str, node_id: str, question: str, options: List[str]) -> bool:
    """A Prompt block is recorded awaiting the analyst's answer (its question + options kept). Guarded on
    ``status='running'`` (R02); returns whether it transitioned (R17: False, the node ``cancelled``, when its run
    was cancelled meanwhile). PB-5: ``awaiting_since`` is stamped now, so the prompt's answer window
    (``domain.prompt_expiry``) is measured from when it began waiting; asked again on a resume, it is stamped again."""
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "running",
            )
            .values(
                status="awaiting_prompt",
                summary=bound_text(f"Waiting for an answer: {question}"),
                data={"question": question, "options": list(options)},
                awaiting_since=now_utc(),
            ),
        )
        await s.commit()
        if (res.rowcount or 0) == 0:
            return False
        if await _undo_if_run_cancelled(s, run_uuid, node_id, ResponsePlaybookNodeRun.status == "awaiting_prompt"):
            return False
        return True


async def claim_node_for_prompt(run_uuid: str, node_id: str) -> bool:
    """Guarded transition awaiting_prompt → running: exactly one responder wins (the rest get 409). R17: a claim on a
    cancelled run lands ``cancelled`` and loses.

    RB-29: the same transaction marks the run ``running`` with a fresh heartbeat (guarded on a status that isn't frozen;
    run row before node row, R17's lock order), rolled back with the claim when the claim loses. From then on a restart
    before the answer is saved, or after it and before its resume runs, leaves a ``running`` run that R18 reaps
    ``interrupted`` once its heartbeat is stale, and Resume finishes it: a committed answer is seeded 'ok' and never asked
    or run again; an answer that never committed leaves the prompt ``running``, reaped ``interrupted`` and asked again."""
    async with AsyncSessionLocal() as s:
        await s.execute(
            update(ResponsePlaybookRun)
            .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status.notin_(FROZEN_RUN_STATUSES))
            .values(status="running", heartbeat_at=now_utc()),
        )
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "awaiting_prompt",
            )
            .values(status="running", started_at=now_utc()),
        )
        if (res.rowcount or 0) == 0:
            await s.rollback()
            return False
        await s.commit()
        if await _undo_if_run_cancelled(
            s,
            run_uuid,
            node_id,
            ResponsePlaybookNodeRun.status == "running",
            ResponsePlaybookNodeRun.finished_at.is_(None),
        ):
            return False
        return True


async def release_prompt_claim(run_uuid: str, node_id: str, started_at: Any) -> bool:
    """RB-29: put a prompt claim back (running → awaiting_prompt) when its answer could not be saved, so the prompt waits
    again and can be answered. Guarded on the claim and on nothing having been recorded (``finished_at`` NULL: only a
    saved answer sets it), so it never reopens a prompt whose answer was written. ``started_at`` is restored to the value
    read before the claim and the decision cleared. Returns whether it was put back. R17: on a run cancelled meanwhile it
    lands ``cancelled``, never reopened."""
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "running",
                ResponsePlaybookNodeRun.finished_at.is_(None),
            )
            .values(status="awaiting_prompt", started_at=started_at, decided_by=None, decided_at=None),
        )
        await s.commit()
        if (res.rowcount or 0) == 0:
            return False
        await _undo_if_run_cancelled(s, run_uuid, node_id, ResponsePlaybookNodeRun.status == "awaiting_prompt")
        return True


async def load_node_run(run_uuid: str, node_id: str) -> Optional[ResponsePlaybookNodeRun]:
    async with AsyncSessionLocal() as s:
        return (
            (
                await s.execute(
                    select(ResponsePlaybookNodeRun).where(
                        ResponsePlaybookNodeRun.run_uuid == run_uuid,
                        ResponsePlaybookNodeRun.node_id == node_id,
                    ),
                )
            )
            .scalars()
            .first()
        )


async def claim_node_for_approval(run_uuid: str, node_id: str, decided_by: Optional[str] = None) -> bool:
    """Guarded transition awaiting_approval → running: exactly one approver wins (the rest get 409).

    With ``decided_by`` (R15) the claim also records the approver and the decision time, so an approval whose
    action is still running in the background already counts toward that approver's hourly cap. ``finished_at``
    is cleared too (a row queued before that was reset), so a claim put back (``release_approval_claim``) always
    finds it. R17: a claim on a cancelled run lands ``cancelled`` (the decision cleared: nothing was decided) and
    loses."""
    values: Dict[str, Any] = {"status": "running", "started_at": now_utc(), "finished_at": None}
    if decided_by:
        values.update(decided_by=decided_by, decided_at=now_utc())
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "awaiting_approval",
            )
            .values(**values),
        )
        await s.commit()
        if (res.rowcount or 0) == 0:
            return False
        guard = [ResponsePlaybookNodeRun.status == "running", ResponsePlaybookNodeRun.finished_at.is_(None)]
        if decided_by:
            guard.append(ResponsePlaybookNodeRun.decided_by == decided_by)
        if await _undo_if_run_cancelled(s, run_uuid, node_id, *guard, clear_decision=True):
            return False
        return True


#: ``release_approval_claim``: leave ``started_at`` as the claim set it.
_KEEP_STARTED_AT = object()


async def release_approval_claim(run_uuid: str, node_id: str, decided_by: str, started_at: Any = _KEEP_STARTED_AT) -> bool:
    """Put an approval claim back (running → awaiting_approval) when a check after the claim refuses (R15: the
    host lock is held, the approver's hourly cap was reached by a concurrent approval). Guarded on the claim
    this approver made and on nothing having been recorded yet (``finished_at`` NULL: the claim clears it and
    only a saved result sets it), so it never reopens a node whose action ran. ``awaiting_since`` is kept, so
    the approval TTL keeps running; ``started_at`` is restored to the value the caller read before the claim,
    since nothing ran. Returns whether a row was put back; the caller logs a False. R17: on a run cancelled
    meanwhile the claim is still taken back (True), but it lands ``cancelled``, never reopened."""
    values: Dict[str, Any] = {"status": "awaiting_approval", "decided_by": None, "decided_at": None}
    if started_at is not _KEEP_STARTED_AT:
        values["started_at"] = started_at
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "running",
                ResponsePlaybookNodeRun.decided_by == decided_by,
                ResponsePlaybookNodeRun.finished_at.is_(None),
            )
            .values(**values),
        )
        await s.commit()
        if (res.rowcount or 0) == 0:
            return False
        await _undo_if_run_cancelled(s, run_uuid, node_id, ResponsePlaybookNodeRun.status == "awaiting_approval")
        return True


async def save_approved_node_result(
    run_uuid: str,
    node_id: str,
    result: NodeResult,
    approver: str,
    io: Optional[Dict[str, Any]] = None,
) -> None:
    """Record an approved action's (or an answered prompt's) result. ``decided_at`` keeps the time the claim
    stamped (R15: an approval's decision time is its claim), else now. ``io`` (R21): what the approved action ran with
    and where each value came from (an answered prompt records none)."""

    async def write(values: Dict[str, Any]) -> None:
        async with AsyncSessionLocal() as s:
            values = await _carry_shuffle_run(s, run_uuid, node_id, values)
            await s.execute(
                update(ResponsePlaybookNodeRun)
                .where(ResponsePlaybookNodeRun.run_uuid == run_uuid, ResponsePlaybookNodeRun.node_id == node_id)
                .values(**values),
            )
            await s.commit()

    await _save_with_io(
        write,
        {
            "status": result.status,
            "summary": bound_text(result.summary or ""),
            "data": _json_data(result.data),
            "error": bound_text(result.error),
            "finished_at": now_utc(),
            "decided_by": approver,
            "decided_at": func.coalesce(ResponsePlaybookNodeRun.decided_at, now_utc().replace(tzinfo=None)),
        },
        io,
    )


#: Decisions that never count toward an approver's hourly cap (R15): nothing ran.
CAP_EXCLUDED_STATUSES = ("denied", "expired", "withdrawn", "cancelled")


def _naive(value: Optional[datetime]) -> Optional[datetime]:
    """A datetime as naive UTC (the columns are naive ``DATETIME``)."""
    if value is None:
        return None
    return value.replace(tzinfo=None) if value.tzinfo is not None else value


def _naive_now() -> datetime:
    return now_utc().replace(tzinfo=None)


async def count_recent_approvals(approver: str, since: datetime, change_types: Iterable[str]) -> Tuple[int, Optional[datetime]]:
    """How many change actions ``approver`` approved since ``since``, and the oldest of those decision times
    (R15 hourly cap). Counted from the node rows — never the audit log, whose writes are best-effort — over
    change node types only, excluding decisions where nothing ran (denied, expired, withdrawn). A claim in
    flight counts: the claim stamps ``decided_by`` / ``decided_at``."""
    types = tuple(change_types)
    if not types:
        return 0, None
    async with AsyncSessionLocal() as s:
        row = (
            await s.execute(
                select(func.count(), func.min(ResponsePlaybookNodeRun.decided_at)).where(
                    ResponsePlaybookNodeRun.decided_by == approver,
                    ResponsePlaybookNodeRun.decided_at >= _naive(since),
                    ResponsePlaybookNodeRun.node_type.in_(types),
                    ResponsePlaybookNodeRun.status.notin_(CAP_EXCLUDED_STATUSES),
                ),
            )
        ).first()
        earlier = await _earlier_approvals(s, approver, since, types)
    count = int(row[0] or 0) if row is not None else 0
    oldest = _naive(row[1]) if row is not None else None
    times = [t for t, _id in earlier] + ([oldest] if oldest is not None else [])
    return count + len(earlier), (min(times) if times else None)


async def _earlier_approvals(s: Any, approver: str, since: datetime, types: Tuple[str, ...]) -> List[Tuple[datetime, int]]:
    """``(decided_at, row id)`` of ``approver``'s approvals since ``since`` that a re-queue took off their rows (R18): a
    change block a restart or a timeout cut may have run, so its approval still counts toward the hourly cap (R15) after
    a resume or a settle put the block back to awaiting a fresh approval. Read from ``data.requeued.previous_approvals``
    of the rows that were re-run (``attempt`` > 0, few)."""
    rows = (
        await s.execute(
            select(ResponsePlaybookNodeRun.id, ResponsePlaybookNodeRun.data).where(
                ResponsePlaybookNodeRun.attempt > 0,
                ResponsePlaybookNodeRun.node_type.in_(types),
            ),
        )
    ).all()
    floor = _naive(since)
    out: List[Tuple[datetime, int]] = []
    for row_id, data in rows:
        requeued = data.get("requeued") if isinstance(data, dict) else None
        approvals = requeued.get("previous_approvals") if isinstance(requeued, dict) else None
        for entry in approvals if isinstance(approvals, list) else []:
            if not isinstance(entry, dict) or entry.get("by") != approver or not isinstance(entry.get("at"), str):
                continue
            try:
                at = _naive(datetime.fromisoformat(entry["at"]))
            except ValueError:
                continue
            if at is not None and floor is not None and at >= floor:
                out.append((at, int(row_id)))
    return out


async def approval_rank(
    approver: str,
    since: datetime,
    change_types: Iterable[str],
    run_uuid: str,
    node_id: str,
) -> Tuple[int, Optional[datetime], Optional[int]]:
    """The approver's counted approvals since ``since`` (as ``count_recent_approvals``), the oldest decision time,
    and this node's 1-based rank among them by ``(decided_at, id)`` — None when its row is not counted (R15: the
    recount after a claim, so concurrent claims at the cap settle on the earliest ones rather than all refusing)."""
    types = tuple(change_types)
    if not types:
        return 0, None, None
    async with AsyncSessionLocal() as s:
        rows = (
            await s.execute(
                select(
                    ResponsePlaybookNodeRun.run_uuid,
                    ResponsePlaybookNodeRun.node_id,
                    ResponsePlaybookNodeRun.decided_at,
                    ResponsePlaybookNodeRun.id,
                )
                .where(
                    ResponsePlaybookNodeRun.decided_by == approver,
                    ResponsePlaybookNodeRun.decided_at >= _naive(since),
                    ResponsePlaybookNodeRun.node_type.in_(types),
                    ResponsePlaybookNodeRun.status.notin_(CAP_EXCLUDED_STATUSES),
                )
                .order_by(ResponsePlaybookNodeRun.decided_at, ResponsePlaybookNodeRun.id),
            )
        ).all()
        earlier = await _earlier_approvals(s, approver, since, types)
    # R18: an earlier attempt's approval (taken off its row by a re-queue) ranks by its own time, never as this node.
    entries = [(_naive(r[2]), int(r[3]), r[0], r[1]) for r in rows] + [(at, row_id, None, None) for at, row_id in earlier]
    entries.sort(key=lambda e: (e[0] or datetime.min, e[1]))
    rank = next((i for i, e in enumerate(entries, start=1) if e[2] == run_uuid and e[3] == node_id), None)
    return len(entries), (entries[0][0] if entries else None), rank


def host_lock_key(hostname: str) -> str:
    """The per-host lock key: the hostname case-folded (hosts resolve case-insensitively), clamped to the column."""
    return str(hostname or "").strip().lower()[:255]


async def _lock_holder(customer_code: str, hostname_key: str) -> Optional[ResponsePlaybookHostLock]:
    async with AsyncSessionLocal() as s:
        return (
            (
                await s.execute(
                    select(ResponsePlaybookHostLock).where(
                        ResponsePlaybookHostLock.customer_code == customer_code,
                        ResponsePlaybookHostLock.hostname_key == hostname_key,
                    ),
                )
            )
            .scalars()
            .first()
        )


async def acquire_host_lock(
    customer_code: str,
    hostname_key: str,
    run_uuid: str,
    node_id: str,
    acquired_by: str,
    ttl: timedelta,
) -> Optional[str]:
    """Take the per-host change lock (R15): at most one change action runs on a (customer, host) at a time,
    across runs. Returns None when this caller now holds it, else the holder's run id ('' when unreadable).

    One session: a plain SELECT of the key's row; a live row held by another run/node is reported without
    writing; an expired row (a crashed holder) or this same run and node's own row is deleted **by primary
    key**; then the INSERT on the unique (customer_code, hostname_key) key, committed. Reading first and
    deleting by primary key never takes MySQL gap locks — an UPDATE/DELETE by the unique key on a missing row
    does, and concurrent INSERTs after it deadlock (CLAUDE.md, the Talon alert cap). A concurrent winner shows
    as an ``IntegrityError`` on the unique key (or a deadlock/lock wait on MySQL, or SQLite's lock): the
    holder is then read again and reported. Any other failure propagates, so the caller fails closed."""
    now = _naive_now()
    async with AsyncSessionLocal() as s:
        try:
            row = (
                (
                    await s.execute(
                        select(ResponsePlaybookHostLock).where(
                            ResponsePlaybookHostLock.customer_code == customer_code,
                            ResponsePlaybookHostLock.hostname_key == hostname_key,
                        ),
                    )
                )
                .scalars()
                .first()
            )
            if row is not None:
                own = row.run_uuid == run_uuid and row.node_id == str(node_id)[:64]
                if _naive(row.expires_at) > now and not own:
                    return row.run_uuid or ""
                await s.execute(delete(ResponsePlaybookHostLock).where(ResponsePlaybookHostLock.id == row.id))
            s.add(
                ResponsePlaybookHostLock(
                    customer_code=customer_code,
                    hostname_key=hostname_key,
                    run_uuid=run_uuid,
                    node_id=str(node_id)[:64],
                    acquired_by=str(acquired_by or "")[:255],
                    acquired_at=now,
                    expires_at=now + ttl,
                ),
            )
            await s.commit()
            return None
        except (IntegrityError, OperationalError) as exc:
            await s.rollback()
            failure: BaseException = exc
            contended = isinstance(exc, IntegrityError)
    try:
        holder = await _lock_holder(customer_code, hostname_key)
    except Exception:
        holder = None
    if holder is not None and not (holder.run_uuid == run_uuid and holder.node_id == str(node_id)[:64]):
        return holder.run_uuid or ""
    if contended:
        return ""  # the unique key refused us, but the winner is gone again: report it held, never a silent pass
    raise failure


async def release_host_lock(customer_code: str, hostname_key: str, run_uuid: str, node_id: str) -> bool:
    """Release the per-host lock this run and node hold (R15). Guarded on all four columns, so it can never free
    another holder's lock. Never raises (a failure is logged; the lock's expiry is the backstop). Returns
    whether a row was deleted."""
    try:
        async with AsyncSessionLocal() as s:
            res = await s.execute(
                delete(ResponsePlaybookHostLock).where(
                    ResponsePlaybookHostLock.customer_code == customer_code,
                    ResponsePlaybookHostLock.hostname_key == hostname_key,
                    ResponsePlaybookHostLock.run_uuid == run_uuid,
                    ResponsePlaybookHostLock.node_id == str(node_id)[:64],
                ),
            )
            await s.commit()
            return (res.rowcount or 0) > 0
    except Exception as exc:
        logger.warning(f"could not release a playbook host lock (run {run_uuid} node {node_id}): {type(exc).__name__}")
        return False


async def awaiting_approval_nodes(run_uuids: Iterable[str]) -> List[Tuple[str, str, Optional[datetime], Optional[datetime]]]:
    """``(run_uuid, node_id, awaiting_since, run created_at)`` for every node of these runs still awaiting
    approval — one query per 100 runs, for expiry on read (R15). Empty input → ``[]`` with no query."""
    ids = list(dict.fromkeys(str(r) for r in run_uuids if r))
    out: List[Tuple[str, str, Optional[datetime], Optional[datetime]]] = []
    for start in range(0, len(ids), 100):
        chunk = ids[start : start + 100]
        async with AsyncSessionLocal() as s:
            rows = (
                await s.execute(
                    select(
                        ResponsePlaybookNodeRun.run_uuid,
                        ResponsePlaybookNodeRun.node_id,
                        ResponsePlaybookNodeRun.awaiting_since,
                        ResponsePlaybookRun.created_at,
                    )
                    .join(ResponsePlaybookRun, ResponsePlaybookRun.run_uuid == ResponsePlaybookNodeRun.run_uuid)
                    .where(
                        ResponsePlaybookNodeRun.status == "awaiting_approval",
                        ResponsePlaybookNodeRun.run_uuid.in_(chunk),
                    ),
                )
            ).all()
        out.extend((r[0], r[1], r[2], r[3]) for r in rows)
    return out


async def list_awaiting_approvals(
    *,
    customer_codes: Optional[Iterable[str]] = None,
    created_by: Optional[str] = None,
    node_types: Optional[Iterable[str]] = None,
    exclude_run_statuses: Iterable[str] = (),
    limit: int = 400,
    before: Optional[Tuple[datetime, int]] = None,
) -> List[Tuple[ResponsePlaybookNodeRun, ResponsePlaybookRun]]:
    """Every block still ``awaiting_approval`` with its run (R22's approvals queue), newest first by when it began
    awaiting (else the run's launch), then by row id: one query, narrowed to ``customer_codes``, a launcher
    (``created_by``), the ``node_types`` and away from ``exclude_run_statuses``. An empty ``customer_codes`` or
    ``node_types`` returns ``[]`` with no query (an empty filter never widens a read). At most ``limit`` rows (never more
    than 1000). ``before`` (``awaiting_key`` of the last row of the previous page) continues after that row (keyset
    paging: a row settled meanwhile never shifts the next page)."""
    codes = None if customer_codes is None else tuple(customer_codes)
    wanted_types = None if node_types is None else tuple(node_types)
    if codes == () or wanted_types == ():
        return []
    awaited = func.coalesce(ResponsePlaybookNodeRun.awaiting_since, ResponsePlaybookRun.created_at)
    stmt = (
        select(ResponsePlaybookNodeRun, ResponsePlaybookRun)
        .join(ResponsePlaybookRun, ResponsePlaybookRun.run_uuid == ResponsePlaybookNodeRun.run_uuid)
        .where(ResponsePlaybookNodeRun.status == "awaiting_approval")
    )
    if codes is not None:
        stmt = stmt.where(ResponsePlaybookRun.customer_code.in_(codes))
    if created_by is not None:
        stmt = stmt.where(ResponsePlaybookRun.created_by == created_by)
    if wanted_types is not None:
        stmt = stmt.where(ResponsePlaybookNodeRun.node_type.in_(wanted_types))
    excluded = tuple(exclude_run_statuses or ())
    if excluded:
        stmt = stmt.where(ResponsePlaybookRun.status.notin_(excluded))
    if before is not None:
        at, row_id = before
        stmt = stmt.where(or_(awaited < at, and_(awaited == at, ResponsePlaybookNodeRun.id < row_id)))
    stmt = stmt.order_by(awaited.desc(), ResponsePlaybookNodeRun.id.desc()).limit(max(1, min(int(limit), 1000)))
    async with AsyncSessionLocal() as s:
        rows = (await s.execute(stmt)).all()
    return [(r[0], r[1]) for r in rows]


def awaiting_key(node: Any, run: Any) -> Tuple[datetime, int]:
    """Where a row of ``list_awaiting_approvals`` sits in its order (when it began awaiting, else the run's launch, and
    its id): pass it as ``before`` to read the next page."""
    return (getattr(node, "awaiting_since", None) or getattr(run, "created_at", None), int(getattr(node, "id", 0) or 0))


async def list_awaiting_prompts(
    *,
    created_by: Optional[str] = None,
    or_customer_codes: Optional[Iterable[str]] = None,
    exclude_run_statuses: Iterable[str] = (),
    limit: int = 400,
    before: Optional[Tuple[datetime, int]] = None,
) -> List[Tuple[ResponsePlaybookNodeRun, ResponsePlaybookRun]]:
    """Every block still ``awaiting_prompt`` with its run (RB-9's prompt items in the approvals queue), newest first by
    when it began waiting (its ``awaiting_since``, else when it was claimed, else the run's launch), then by row id: one
    query, the same shape as ``list_awaiting_approvals``. Narrowed to a launcher (``created_by``) and, with
    ``or_customer_codes``, to that launcher's runs *or* runs of those customers (an empty list adds nothing: an empty
    filter never widens a read); nothing given is every prompt (an admin). Away from ``exclude_run_statuses``. At most
    ``limit`` rows (never more than 1000); ``before`` (``prompt_key`` of the last row) continues after that row."""
    waited = func.coalesce(ResponsePlaybookNodeRun.awaiting_since, ResponsePlaybookNodeRun.started_at, ResponsePlaybookRun.created_at)
    stmt = (
        select(ResponsePlaybookNodeRun, ResponsePlaybookRun)
        .join(ResponsePlaybookRun, ResponsePlaybookRun.run_uuid == ResponsePlaybookNodeRun.run_uuid)
        .where(ResponsePlaybookNodeRun.status == "awaiting_prompt")
    )
    codes = None if or_customer_codes is None else tuple(or_customer_codes)
    if created_by is not None:
        if codes:
            stmt = stmt.where(or_(ResponsePlaybookRun.created_by == created_by, ResponsePlaybookRun.customer_code.in_(codes)))
        else:
            stmt = stmt.where(ResponsePlaybookRun.created_by == created_by)
    excluded = tuple(exclude_run_statuses or ())
    if excluded:
        stmt = stmt.where(ResponsePlaybookRun.status.notin_(excluded))
    if before is not None:
        at, row_id = _naive(before[0]), int(before[1])
        stmt = stmt.where(or_(waited < at, and_(waited == at, ResponsePlaybookNodeRun.id < row_id)))
    stmt = stmt.order_by(waited.desc(), ResponsePlaybookNodeRun.id.desc()).limit(max(1, min(int(limit), 1000)))
    async with AsyncSessionLocal() as s:
        rows = (await s.execute(stmt)).all()
    return [(r[0], r[1]) for r in rows]


def prompt_key(node: Any, run: Any) -> Tuple[datetime, int]:
    """Where a row of ``list_awaiting_prompts`` sits in its order: pass it as ``before`` to read the next page."""
    at = getattr(node, "awaiting_since", None) or getattr(node, "started_at", None) or getattr(run, "created_at", None)
    return (_naive(at), int(getattr(node, "id", 0) or 0))


def run_is_frozen(run: Any, now_naive: datetime, minutes: int) -> bool:
    """Whether nothing on ``run`` can be decided now (R22): it is ``interrupted`` or finished, or it is a ``running`` run
    a restart left behind (its heartbeat older than ``minutes`` and no executor of this process holds it), which the next
    read of the run settles ``interrupted``. The approvals queue never reaps, so it asks this instead."""
    if getattr(run, "status", None) in FROZEN_RUN_STATUSES:
        return True
    return run_is_stale(run, now_naive, minutes) and not _activity_probe(run.run_uuid)


async def deny_node(run_uuid: str, node_id: str, approver: str, reason: str) -> bool:
    """Guarded transition awaiting_approval → denied; one decider wins."""
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "awaiting_approval",
            )
            .values(
                status="denied",
                summary="Denied",
                error=reason or None,
                finished_at=now_utc(),
                decided_by=approver,
                decided_at=now_utc(),
            ),
        )
        await s.commit()
        return (res.rowcount or 0) > 0


async def expire_node(run_uuid: str, node_id: str) -> bool:
    """Settle a change node that waited too long for approval as ``expired`` (guarded on
    awaiting_approval). The host state may have changed since launch, so it must not run — re-launch
    the playbook to act on the current state. Returns whether a row was settled."""
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "awaiting_approval",
            )
            .values(status="expired", summary="Approval expired", finished_at=now_utc()),
        )
        await s.commit()
        return (res.rowcount or 0) > 0


async def expire_prompt_node(run_uuid: str, node_id: str, hours: int) -> bool:
    """PB-5: settle a prompt nobody answered within ``hours`` as ``expired`` (``domain.prompt_expiry``). One guarded
    UPDATE, the one-winner point: guarded on ``awaiting_prompt`` (an answer's claim, a cancel or another reader that won
    leaves nothing to settle) and on the prompt still being past its window, measured in SQL from the same reference
    (``awaiting_since``, else ``started_at``, else the run's launch), so a prompt asked again since it was read is never
    expired off a stale read. Its question and options stay in ``data`` (the run page still reads it as a prompt); no
    answer is recorded and no decider. Returns whether a row was settled."""
    cutoff = _naive_now() - timedelta(hours=int(hours))
    launched = select(ResponsePlaybookRun.created_at).where(ResponsePlaybookRun.run_uuid == run_uuid).scalar_subquery()
    waited = func.coalesce(ResponsePlaybookNodeRun.awaiting_since, ResponsePlaybookNodeRun.started_at, launched)
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "awaiting_prompt",
                waited < cutoff,
            )
            .values(status="expired", summary=expired_summary(hours), finished_at=now_utc()),
        )
        await s.commit()
        return (res.rowcount or 0) > 0


async def awaiting_prompt_nodes(
    run_uuids: Iterable[str],
) -> List[Tuple[str, str, Optional[datetime], Optional[datetime], Optional[datetime]]]:
    """PB-5: ``(run_uuid, node_id, awaiting_since, started_at, run created_at)`` for every prompt of these runs still
    awaiting an answer, on a run that isn't frozen (finished, cancelled or interrupted: nothing on it is answered; a failed
    run's prompts are closed by its settle): one query per 100 runs, for expiry on read. Empty input → ``[]``, no query."""
    ids = list(dict.fromkeys(str(r) for r in run_uuids if r))
    out: List[Tuple[str, str, Optional[datetime], Optional[datetime], Optional[datetime]]] = []
    for start in range(0, len(ids), 100):
        chunk = ids[start : start + 100]
        async with AsyncSessionLocal() as s:
            rows = (
                await s.execute(
                    select(
                        ResponsePlaybookNodeRun.run_uuid,
                        ResponsePlaybookNodeRun.node_id,
                        ResponsePlaybookNodeRun.awaiting_since,
                        ResponsePlaybookNodeRun.started_at,
                        ResponsePlaybookRun.created_at,
                    )
                    .join(ResponsePlaybookRun, ResponsePlaybookRun.run_uuid == ResponsePlaybookNodeRun.run_uuid)
                    .where(
                        ResponsePlaybookNodeRun.status == "awaiting_prompt",
                        ResponsePlaybookNodeRun.run_uuid.in_(chunk),
                        ResponsePlaybookRun.status.notin_(FROZEN_RUN_STATUSES),
                    ),
                )
            ).all()
        out.extend((r[0], r[1], r[2], r[3], r[4]) for r in rows)
    return out


async def withdraw_node(run_uuid: str, node_id: str, launcher: str, reason: str = "") -> bool:
    """Guarded transition awaiting_approval → withdrawn; one winner (R13). The launcher withdraws a change
    they queued so it never runs; a second withdraw, or a withdraw of a node no longer awaiting, loses the
    guard and returns False (the route then answers 409). Mirrors ``deny_node``, with the launcher recorded
    as the decider and (RB-10) their optional reason, already cleaned (``domain.decision_reason``), stored as the
    row's ``error`` (``None`` without one)."""
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "awaiting_approval",
            )
            .values(
                status="withdrawn",
                summary="Withdrawn by the launcher",
                error=reason or None,
                finished_at=now_utc(),
                decided_by=launcher,
                decided_at=now_utc(),
            ),
        )
        await s.commit()
        return (res.rowcount or 0) > 0


async def skip_pending_nodes(run_uuid: str, summary: str) -> int:
    """Settle a run's still-``pending`` node rows as ``skipped`` when the run is abandoned because its
    launcher's account is gone or disabled (R03): a run executes as its launcher, so with no launcher its
    blocks must never run. Guarded on ``status='pending'`` only (like ``claim_node_for_execution`` /
    ``expire_node``), so it never touches a node another worker left ``running``, a human-owned
    ``awaiting_*`` node, a node already ``skipped`` by the first pass, or an already-terminal one. In a normal
    prompt-gated run the deferred downstream is already ``skipped`` before this is reached, so it relabels
    nothing there; this is the cleanup for a block left genuinely ``pending`` (an engine-crash orphan). The
    abandoned run's safety ("nothing runs") comes from the 409 refusing the resume before any node is claimed,
    not from this call. Returns how many rows it settled."""
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.status == "pending",
            )
            .values(status="skipped", summary=summary, finished_at=now_utc()),
        )
        await s.commit()
        return res.rowcount or 0


async def skip_queued_node(run_uuid: str, node_id: str, from_status: str, summary: str) -> bool:
    """RB-34: settle a block an executor had just queued for a human (``from_status``: ``awaiting_approval`` or
    ``awaiting_prompt``) as ``skipped`` with ``summary``, when a halt reached that executor while it wrote the queue
    (its launcher's account went inactive, or the run's endpoint mode changed). The block never ran: no start, no
    finish of a run, no pending inputs, no queue-time snapshot. Guarded on ``from_status`` with no decider, so an
    approver or a responder who already claimed it (``running``) or decided it keeps it. Returns whether it settled."""
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == from_status,
                ResponsePlaybookNodeRun.decided_by.is_(None),
            )
            .values(
                status="skipped",
                summary=bound_text(summary),
                data=None,
                error=None,
                started_at=None,
                finished_at=now_utc(),
                awaiting_since=None,
                target_snapshot=None,
            ),
        )
        await s.commit()
        return (res.rowcount or 0) > 0


async def interrupt_run(run_uuid: str) -> bool:
    """RB-34: settle a run ``interrupted`` now, for an executor that stops between waves because its launcher couldn't
    be read (after its retries): what R18's reaper would do once the heartbeat went stale, without the analyst watching a
    'running' run nothing works on until then. Guarded on a status that isn't frozen (``FROZEN_RUN_STATUSES``, one
    winner, as the reaper's), ``completed_at`` now and ``ok_count`` counted from the rows. Node rows are untouched: the
    pending and deferred blocks stay as they are, for a person's Resume (which reads the launcher again) to run. Never
    resumes or executes anything. Returns whether this call settled the run."""
    async with AsyncSessionLocal() as s:
        won = await s.execute(
            update(ResponsePlaybookRun)
            .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status.notin_(FROZEN_RUN_STATUSES))
            .values(status="interrupted", completed_at=now_utc()),
        )
        if (won.rowcount or 0) == 0:
            await s.rollback()
            return False
        ok = (
            await s.execute(
                select(func.count()).where(ResponsePlaybookNodeRun.run_uuid == run_uuid, ResponsePlaybookNodeRun.status == "ok"),
            )
        ).scalar()
        await s.execute(
            update(ResponsePlaybookRun)
            .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status == "interrupted")
            .values(ok_count=int(ok or 0)),
        )
        await s.commit()
    logger.info(f"Response Builder run {run_uuid} settled 'interrupted': its launcher could not be read between waves")
    return True


async def relabel_skipped_nodes(run_uuid: str, node_ids: List[str], summary: str, only_if_summary: Optional[str] = None) -> int:
    """RB-6: give ``node_ids``' still-``skipped`` rows ``summary`` (a resume that ran nothing because the run's endpoint
    mode changed says so on the skips that were only waiting for it). Guarded on ``status='skipped'`` (and, with
    ``only_if_summary``, on the row still carrying that summary): the status, and every other row, are untouched.
    Returns how many rows it relabelled."""
    if not node_ids:
        return 0
    conditions = [
        ResponsePlaybookNodeRun.run_uuid == run_uuid,
        ResponsePlaybookNodeRun.node_id.in_(list(node_ids)),
        ResponsePlaybookNodeRun.status == "skipped",
    ]
    if only_if_summary is not None:
        conditions.append(ResponsePlaybookNodeRun.summary == only_if_summary)
    async with AsyncSessionLocal() as s:
        res = await s.execute(update(ResponsePlaybookNodeRun).where(*conditions).values(summary=summary))
        await s.commit()
        return res.rowcount or 0


async def finalize_run(run_uuid: str, status: str, ok_count: int) -> None:
    """Write the run's status — guarded on a non-terminal current status (R02), so a terminal
    ``completed``/``failed``/``cancelled`` (``TERMINAL_RUN_STATUSES``, R17) is frozen: exactly one terminal write
    lands, and no late or stale pass can regress it. An intermediate ``running``/``awaiting_approval`` is still
    overwritable. R18: an ``interrupted`` run is frozen too (``FROZEN_RUN_STATUSES``) until a resume, a settle or a
    cancel takes it out, so no late pass reads it as finished or running again."""
    async with AsyncSessionLocal() as s:
        await s.execute(
            update(ResponsePlaybookRun)
            .where(
                ResponsePlaybookRun.run_uuid == run_uuid,
                ResponsePlaybookRun.status.notin_(FROZEN_RUN_STATUSES),
            )
            .values(status=status, ok_count=ok_count, completed_at=now_utc()),
        )
        await s.commit()


async def stamp_heartbeat(run_uuid: str) -> Optional[str]:
    """Record that this process is still working on a run (R18): its ``heartbeat_at`` set to now, in a session of its
    own, guarded on a status that isn't frozen. Returns None when it was stamped (or the run is unknown), else the run's
    status (``interrupted``: a read settled it meanwhile, ``cancelled``…). May raise; the executor's caller swallows it."""
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookRun)
            .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status.notin_(FROZEN_RUN_STATUSES))
            .values(heartbeat_at=now_utc()),
        )
        await s.commit()
        if (res.rowcount or 0) > 0:
            return None
        status = (await s.execute(select(ResponsePlaybookRun.status).where(ResponsePlaybookRun.run_uuid == run_uuid))).scalars().first()
        return str(status) if status is not None else None


async def mark_run_running(run_uuid: str) -> None:
    """Mark a run ``running`` **without** stamping ``completed_at`` — used when a decision (R12 approve /
    respond) claims a node and schedules its slow work in the background, so a poll during that window reads
    'running' instead of the stale 'awaiting_approval' the launch finalize left on the row (the run-level
    write only happens inside the backgrounded executor's later ``finalize_run``). Guarded on a non-terminal
    current status (never regresses a frozen ``completed``/``failed``/``cancelled``, nor an ``interrupted`` run, R18,
    which only a resume, a settle or a cancel moves); plain, so that later ``finalize_run`` still writes the terminal
    status and its ``completed_at``. It stamps the heartbeat too (R18): the decision's work starts now."""
    async with AsyncSessionLocal() as s:
        await s.execute(
            update(ResponsePlaybookRun)
            .where(
                ResponsePlaybookRun.run_uuid == run_uuid,
                ResponsePlaybookRun.status.notin_(FROZEN_RUN_STATUSES),
            )
            .values(status="running", heartbeat_at=now_utc()),
        )
        await s.commit()


#: R17: node states a ``skipped`` node may be deferred behind (its upstream never settled for good).
_OPEN_NODE_STATUSES = frozenset({"pending", "running", "awaiting_approval", "awaiting_prompt", "interrupted"})


def deferred_skipped_ids(deps: Dict[str, Set[str]], statuses: Dict[str, str]) -> Set[str]:
    """The ``skipped`` nodes that are only deferred (R17): behind a node still open (pending, running, awaiting a
    human, or interrupted), directly or through other deferred skips. A cancel settles them ``cancelled``; a skip
    behind a settled upstream (a false Decision, a denied change) is final and kept. Unknown ids are ignored. Pure."""
    open_ids = {nid for nid, status in statuses.items() if status in _OPEN_NODE_STATUSES}
    deferred: Set[str] = set()
    changed = True
    while changed:
        changed = False
        for nid, status in statuses.items():
            if status != "skipped" or nid in deferred:
                continue
            if set(deps.get(nid) or ()) & (open_ids | deferred):
                deferred.add(nid)
                changed = True
    return deferred


#: R17: the node states a human was deciding: a cancel closes these gates, so it records the canceller as their decider.
#: Every other row it cancels (pending, a deferred skip, a claim undone by ``_undo_if_run_cancelled``) was decided by
#: nobody and keeps ``decided_by`` NULL; the canceller of the run is in its ``playbook.cancel`` audit row.
CANCEL_DECIDED_STATUSES = ("awaiting_approval", "awaiting_prompt")


async def _close_run_rows(
    run_uuid: str,
    *,
    new_status: str,
    frozen: Iterable[str],
    summary: str,
    decider: Optional[str],
    deps: Optional[Dict[str, Set[str]]] = None,
    deferred: Optional[Callable[[Dict[str, str]], Set[str]]] = None,
    reclose: bool = False,
    finished_at: Optional[datetime] = None,
) -> Optional[Dict[str, int]]:
    """Close a run in ONE transaction (R17 cancel, RB-5 engine crash): the run row not in ``frozen`` → ``new_status``
    (the one-winner point), then, by primary key, its pending, awaiting-approval and awaiting-prompt nodes and the
    ``skipped`` nodes that were only deferred → ``cancelled`` with ``summary``, and the run's ``ok_count`` from its rows.
    Which skips are deferred: ``deferred`` (the engine's rule, given ``{node_id: status}``) when passed, else
    ``deferred_skipped_ids`` over ``deps``. Only the awaiting rows (``CANCEL_DECIDED_STATUSES``) record ``decider``, and
    only when one is given (an engine crash decides nothing). Updating by primary key takes no gap locks on the
    ``run_uuid`` range (R15's lesson). ``running`` rows (in flight) and settled rows are never touched: the caller
    settles orphans afterwards. Returns the moved rows by prior status, or None when the run was already frozen.

    ``reclose`` (RB-5b): close the open rows of a run that is ALREADY ``new_status`` (a failed run whose crash settle
    never ran). The run row is not written (its status, ``completed_at`` and ``ok_count`` are kept; the caller refreshes
    ``ok_count`` when something moved); it is only read under a lock (``SELECT … FOR UPDATE``, run row before block rows:
    R17's order), which serializes two re-closers, and None is returned when the run is not ``new_status``. Each block row
    is still updated only from the status it was read with, so a second re-closer moves nothing (all-zero counts).
    ``finished_at`` stamps the closed rows (default now); with ``reclose`` each row is stamped no earlier than its own
    ``started_at`` and ``awaiting_since`` (a block that started or began waiting after the run was marked failed never
    reads as finishing before it began)."""
    now = now_utc()
    stamp = finished_at or now
    async with AsyncSessionLocal() as s:
        if reclose:
            held = (
                await s.execute(
                    select(ResponsePlaybookRun.id)
                    .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status == new_status)
                    .with_for_update(),
                )
            ).first()
            if held is None:
                await s.rollback()
                return None
        else:
            won = await s.execute(
                update(ResponsePlaybookRun)
                .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status.notin_(tuple(frozen)))
                .values(status=new_status, completed_at=now),
            )
            if (won.rowcount or 0) == 0:
                await s.rollback()
                return None
        rows = (
            await s.execute(
                select(
                    ResponsePlaybookNodeRun.id,
                    ResponsePlaybookNodeRun.node_id,
                    ResponsePlaybookNodeRun.status,
                    ResponsePlaybookNodeRun.started_at,
                    ResponsePlaybookNodeRun.awaiting_since,
                ).where(
                    ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ),
            )
        ).all()
        statuses = {r[1]: str(r[2]) for r in rows}
        # RB-5b: a re-close stamps each row no earlier than its own start or wait (naive UTC, as the columns are).
        floors: Dict[int, datetime] = {}
        if reclose:
            base = stamp.replace(tzinfo=None)
            for r in rows:
                times = [t.replace(tzinfo=None) for t in (r[3], r[4]) if isinstance(t, datetime)]
                floors[r[0]] = max([base, *times])
        by_status: Dict[str, List[int]] = {}
        for row_id, _node_id, status, *_times in rows:
            by_status.setdefault(str(status), []).append(row_id)
        try:
            deferred_ids = set(deferred(dict(statuses))) if deferred is not None else deferred_skipped_ids(deps or {}, statuses)
        except Exception as exc:  # the graph's rule failed: fall back to the plain one (never leave a gate open)
            logger.warning(f"closing run {run_uuid}: deferred-skip rule failed ({type(exc).__name__}); using the dependency map")
            deferred_ids = deferred_skipped_ids(deps or {}, statuses)
        targets: Dict[str, List[int]] = {status: by_status.get(status, []) for status in CANCELLABLE_NODE_STATUSES}
        targets["skipped"] = [r[0] for r in rows if r[1] in deferred_ids and str(r[2]) == "skipped"]
        moved: Dict[str, int] = {}
        for status, ids in targets.items():
            if not ids:
                moved[status] = 0
                continue
            values: Dict[str, Any] = {"status": "cancelled", "summary": summary, "finished_at": stamp}
            if status in CANCEL_DECIDED_STATUSES and decider is not None:
                values.update(decided_by=decider, decided_at=now)
            if reclose:
                # One UPDATE per stamp (rows sharing their floor together), each still guarded on the status it was read with.
                by_stamp: Dict[datetime, List[int]] = {}
                for row_id in ids:
                    by_stamp.setdefault(floors.get(row_id, stamp.replace(tzinfo=None)), []).append(row_id)
                count = 0
                for at, group in by_stamp.items():
                    res = await s.execute(
                        update(ResponsePlaybookNodeRun)
                        .where(ResponsePlaybookNodeRun.id.in_(group), ResponsePlaybookNodeRun.status == status)
                        .values(**{**values, "finished_at": at}),
                    )
                    count += res.rowcount or 0
                moved[status] = count
                continue
            res = await s.execute(
                update(ResponsePlaybookNodeRun)
                .where(ResponsePlaybookNodeRun.id.in_(ids), ResponsePlaybookNodeRun.status == status)
                .values(**values),
            )
            moved[status] = res.rowcount or 0
        if not reclose:
            # The run's ok_count from its rows as they are now (the run row is frozen, so no finalize refreshes it later
            # but ``refresh_cancelled_ok_count``).
            ok = sum(1 for status in statuses.values() if status == "ok")
            await s.execute(
                update(ResponsePlaybookRun)
                .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status == new_status)
                .values(ok_count=ok),
            )
        await s.commit()
        return moved


async def cancel_run_rows(
    run_uuid: str,
    cancelled_by: str,
    deps: Optional[Dict[str, Set[str]]] = None,
    deferred: Optional[Callable[[Dict[str, str]], Set[str]]] = None,
) -> Optional[Dict[str, int]]:
    """Cancel a run in ONE transaction (R17): the run row non-terminal → ``cancelled`` (the one-winner point), then,
    by primary key, its pending, awaiting-approval and awaiting-prompt nodes and the ``skipped`` nodes that were only
    deferred → ``cancelled``, and the run's ``ok_count`` from its rows. Which skips are deferred: ``deferred`` (the
    engine's rule, given ``{node_id: status}``) when passed, else ``deferred_skipped_ids`` over ``deps``. Only the
    awaiting rows (``CANCEL_DECIDED_STATUSES``) record the canceller as their decider. Updating by primary key takes no
    gap locks on the ``run_uuid`` range (R15's lesson). ``running`` rows (in flight) and settled rows are never
    touched. Returns the moved rows by prior status, or None when the run was already terminal (nothing changed).
    A cancel may take an ``interrupted`` run (only ``TERMINAL_RUN_STATUSES`` guard it). Shares ``_close_run_rows`` with
    ``fail_run_rows`` (RB-5)."""
    return await _close_run_rows(
        run_uuid,
        new_status="cancelled",
        frozen=TERMINAL_RUN_STATUSES,
        summary=CANCELLED_SUMMARY,
        decider=str(cancelled_by or "")[:255],
        deps=deps,
        deferred=deferred,
    )


async def fail_run_rows(
    run_uuid: str,
    deps: Optional[Dict[str, Set[str]]] = None,
    deferred: Optional[Callable[[Dict[str, str]], Set[str]]] = None,
) -> Optional[Dict[str, int]]:
    """RB-5: close a run the engine crashed on exactly the way a cancel does, in ONE transaction: the run row → ``failed``
    (guarded on ``FROZEN_RUN_STATUSES``, so a cancelled, interrupted or completed run is never overwritten, as
    ``finalize_run``'s guard did before), its pending, awaiting and deferred-skipped rows → ``cancelled`` with
    ``ENGINE_FAILED_SUMMARY`` and no decider (nobody decided them). ``running`` rows are left to the caller's orphan
    settle (a block still owned in this process saves its own result). Nothing is ever re-run. Returns the moved rows by
    prior status, or None when the run was already frozen (a second call included)."""
    return await _close_run_rows(
        run_uuid,
        new_status="failed",
        frozen=FROZEN_RUN_STATUSES,
        summary=ENGINE_FAILED_SUMMARY,
        decider=None,
        deps=deps,
        deferred=deferred,
    )


async def settle_failed_run_rows(
    run_uuid: str,
    deps: Optional[Dict[str, Set[str]]] = None,
    deferred: Optional[Callable[[Dict[str, str]], Set[str]]] = None,
    finished_at: Optional[datetime] = None,
) -> Optional[Dict[str, int]]:
    """RB-5b: close the open rows of a run that is already ``failed`` exactly as ``fail_run_rows`` closes a crashed run's
    (pending, awaiting and deferred-skipped rows → ``cancelled`` with ``ENGINE_FAILED_SUMMARY``, no decider), for a run
    whose crash settle never ran (the database itself failed it, so only ``finalize_run('failed')`` landed) or that failed
    before RB-5. The run row is never written (``_close_run_rows(reclose=True)``); each row moves only from the status it
    was read with, so of two readers settling at once only one moves it (the other gets all-zero counts). ``running``
    rows are left to the caller's orphan settle. Nothing is ever re-run. Returns the moved rows by prior status, or None
    when the run is not ``failed``."""
    return await _close_run_rows(
        run_uuid,
        new_status="failed",
        frozen=FROZEN_RUN_STATUSES,
        summary=ENGINE_FAILED_SUMMARY,
        decider=None,
        deps=deps,
        deferred=deferred,
        reclose=True,
        finished_at=finished_at,
    )


async def refresh_cancelled_ok_count(run_uuid: str, ok_count: int, status: str = "cancelled") -> None:
    """A cancelled run's ``ok_count`` follows its rows (R17): a block that settles after the cancel (an approved action
    finishing as its approver, a write that was already running) is counted. Guarded on ``status`` (``cancelled`` by
    default; R18 passes ``interrupted`` for a frozen interrupted run), so it never touches another run status, and
    writes nothing else (the run keeps its status, ``completed_at`` kept)."""
    async with AsyncSessionLocal() as s:
        await s.execute(
            update(ResponsePlaybookRun)
            .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status == status)
            .values(ok_count=ok_count),
        )
        await s.commit()


async def settle_orphaned_running(run_uuid: str, node_id: str, result: NodeResult, finished_at: Optional[datetime] = None) -> bool:
    """Settle a node a cancel found ``running`` with no owner in this process (R17: an executor that is gone, a restart)
    as ``result`` (``interrupted`` for a write or change, ``cancelled`` for a read). Guarded on ``status='running'``, so
    a block that saved its own result first is kept. SB-3/SB-7: the Shuffle start records the row holds (a single
    block's, a for-each read's per item and its earlier attempts') are kept (``_carry_shuffle_run``), so the executions
    the block started can still be found in Shuffle. ``finished_at`` (RB-5b: when the run actually stopped) stamps the row,
    default now. Returns whether a row was settled."""
    async with AsyncSessionLocal() as s:
        values = await _carry_shuffle_run(
            s,
            run_uuid,
            node_id,
            {
                "status": result.status,
                "summary": bound_text(result.summary or ""),
                "data": _json_data(result.data),
                "error": bound_text(result.error),
                "finished_at": finished_at or now_utc(),
            },
            node_type=result.type,
        )
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "running",
            )
            .values(**values),
        )
        await s.commit()
        return (res.rowcount or 0) > 0


async def settle_stuck_node(run_uuid: str, node_id: str, error: str = UNRECORDED_ERROR) -> bool:
    """Settle an approved change left ``running`` as an unknown outcome, guarded on ``status='running'`` so it no-ops
    when the result was already saved (R02). Recovers a change node whose approved action's post-claim persistence
    failed (R12): the action may have run, but the save raised, which would otherwise leave the node ``running`` forever
    behind a success 200.

    PB-10: never a plain ``error``. The row is settled ``interrupted`` with ``data`` ``{**existing, may_have_run: True,
    unrecorded: True}``, as the engine settles any change whose outcome is unknown: CF-7 then takes neither its success
    nor its failure edge (a failure target never runs for an action that ran), and R18 lets a person Re-run it (re-queued
    for a fresh approval from the kept ``pending_inputs``) or Skip it. ``pending_inputs``, the untrusted provenance and
    ``decided_by``/``decided_at`` stay as the claim left them. Returns whether a row was settled."""
    async with AsyncSessionLocal() as s:
        current = (
            await s.execute(
                select(ResponsePlaybookNodeRun.data).where(
                    ResponsePlaybookNodeRun.run_uuid == run_uuid,
                    ResponsePlaybookNodeRun.node_id == node_id,
                    ResponsePlaybookNodeRun.status == "running",
                ),
            )
        ).first()
        if current is None:
            await s.rollback()
            return False
        existing = current[0] if isinstance(current[0], dict) else {}
        merged = {**existing, "may_have_run": True, "unrecorded": True}
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(
                ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ResponsePlaybookNodeRun.node_id == node_id,
                ResponsePlaybookNodeRun.status == "running",
            )
            .values(
                status="interrupted",
                summary=UNRECORDED_SUMMARY,
                error=bound_text(error),
                data=_json_data(merged),
                finished_at=now_utc(),
            ),
        )
        await s.commit()
        return (res.rowcount or 0) > 0


# --- R18: recovering an interrupted run (resume, settle) -------------------------------------------------------------


async def own_lock_until(customer_code: Optional[str], hostname: Any, run_uuid: str, node_id: str) -> Optional[datetime]:
    """When this run and block's own per-host change lock expires (naive UTC), or None when it holds none that is still
    live (R18: an interrupted approved change may still be acting on the host while its lock lives, R17). A plain SELECT
    by the unique key. May raise; the callers fail closed."""
    name = str(hostname or "").strip()
    if not customer_code or not name:
        return None
    row = await _lock_holder(customer_code, host_lock_key(name))
    if row is None or row.run_uuid != run_uuid or row.node_id != str(node_id)[:64]:
        return None
    expires = _naive(row.expires_at)
    return expires if expires is not None and expires > _naive_now() else None


def _iso_naive(value: Optional[datetime]) -> Optional[str]:
    value = _naive(value)
    return value.isoformat() if value is not None else None


def _previous_approvals(row: Any, data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every approval of this change block's earlier attempts, oldest first (R18): those its data already keeps, plus the
    row's own decision when it has one. Pure."""
    earlier = (data.get("requeued") or {}).get("previous_approvals") if isinstance(data.get("requeued"), dict) else None
    out: List[Dict[str, Any]] = [dict(a) for a in (earlier or []) if isinstance(a, dict) and a.get("by")]
    decided_by = getattr(row, "decided_by", None)
    if decided_by:
        out.append({"by": str(decided_by), "at": _iso_naive(getattr(row, "decided_at", None))})
    return out[-MAX_KEPT_APPROVALS:]


def _provenance_from_snapshot(run: Any, node_id: str) -> Dict[str, Any]:
    """Which of a change block's inputs carry fetched (untrusted) data, worked out from the run's graph snapshot as the
    executor does when it queues the block (R18). Empty when there is none or the snapshot can't be read."""
    try:
        graph = PlaybookGraph.model_validate(snapshot_graph(run))
        provenance = untrusted_input_sources(graph, node_id, compute_output_taint(graph))
        if not provenance:
            return {}
        out: Dict[str, Any] = {"untrusted_inputs": provenance}
        names = names_by_id(graph.nodes)
        if names:
            sources = untrusted_sources(provenance, {n.id: n for n in graph.nodes}, names)
            if sources:
                out["untrusted_sources"] = sources
        return out
    except Exception as exc:
        logger.warning(f"could not work out a re-queued change's input provenance: {type(exc).__name__}")
        return {}


def requeued_approval_info(row: Any) -> Dict[str, Any]:
    """What an audit row records about a change block a resume or settle re-queued (R18): who approved the attempt that
    may have run, and when."""
    data = row.data if isinstance(getattr(row, "data", None), dict) else {}
    return {
        "node_id": row.node_id,
        "previous_decided_by": getattr(row, "decided_by", None),
        "previous_decided_at": _iso_naive(getattr(row, "decided_at", None)),
        "may_have_run": bool(data.get("may_have_run")),
    }


def _recovery_values(run: Any, row: Any, outcome: str, by: Optional[str], now: datetime) -> Tuple[str, Dict[str, Any]]:
    """The new status of an interrupted block and the columns to write (R18). Pure.

    ``skip`` → ``dismissed`` (never re-run; its downstream is skipped, and the settler is in ``data.settled``, never
    ``decided_by``, which would count a change that never ran toward the settler's approval cap). ``rerun`` of a change
    of a real run that carries its ``pending_inputs`` → ``awaiting_approval`` again, with a fresh ``awaiting_since``, no
    decision, ``attempt`` + 1 and the earlier attempt noted in ``data.requeued`` (its ``target_snapshot`` is kept, so the
    approval-time drift checks still apply). Any other ``rerun`` → ``pending`` with ``attempt`` + 1 and its result
    cleared, for the executor to claim (a change re-queues itself there: it is never executed inline)."""
    data: Dict[str, Any] = dict(row.data) if isinstance(getattr(row, "data", None), dict) else {}
    if outcome == "skip":
        data["settled"] = {"outcome": "skip", "by": by, "at": _iso_naive(now)}
        summary = DISMISSED_SUMMARY if block_may_have_run(data) else DISMISSED_SAFE_SUMMARY
        return "dismissed", {
            "status": "dismissed",
            "summary": summary,
            "error": None,
            "finished_at": now,
            "data": _json_data(data),
        }
    if not getattr(run, "dry_run", False) and recovery_kind(row.node_type) == "change" and isinstance(data.get("pending_inputs"), dict):
        kept = {k: v for k, v in data.items() if k not in _TRANSIENT_KEYS}
        if not kept.get("untrusted_inputs"):
            # An R17 timeout overwrote the row's data and lost what the approval card warns about: worked out again from
            # the run's graph, so the next approver is still told which inputs came from fetched data.
            kept.update(_provenance_from_snapshot(run, row.node_id))
        kept["requeued"] = {
            "attempt": int(getattr(row, "attempt", 0) or 0) + 1,
            "may_have_run": True,
            "previous_decided_by": getattr(row, "decided_by", None),
            "previous_decided_at": _iso_naive(getattr(row, "decided_at", None)),
            "previous_approvals": _previous_approvals(row, data),
        }
        started = shuffle_rules.parse_start_record(data)
        if started is not None:
            # SB-3: the interrupted attempt's Shuffle run, still named for the approver (its own record is dropped).
            kept["requeued"]["previous_execution_id"] = started["execution_id"]
        return "awaiting_approval", {
            "status": "awaiting_approval",
            "summary": REQUEUED_SUMMARY,
            "error": None,
            "data": _json_data(kept),
            "awaiting_since": now,
            "decided_by": None,
            "decided_at": None,
            "finished_at": None,
            "attempt": ResponsePlaybookNodeRun.attempt + 1,
            "resolved_inputs": None,
            "input_sources": None,
        }
    # SB-7: a for-each Shuffle read run again keeps the item runs its earlier attempts started (the executor's
    # ``_WriteBudget`` charges those attempts), so an analyst can still find each one in Shuffle; nothing else is kept.
    previous = (
        shuffle_rules.carry_previous_item_runs(data, getattr(row, "attempt", 0) or 0)
        if getattr(row, "node_type", None) in shuffle_rules.SHUFFLE_FOREACH_TYPES
        else []
    )
    return "pending", {
        "status": "pending",
        "summary": "",
        "error": None,
        "data": _json_data({shuffle_rules.SHUFFLE_PREVIOUS_ITEM_RUNS_KEY: previous}) if previous else None,
        "finished_at": None,
        "decided_by": None,
        "decided_at": None,
        "attempt": ResponsePlaybookNodeRun.attempt + 1,
        "resolved_inputs": None,
        "input_sources": None,
    }


async def resume_run_rows(run: Any, busy: AbstractSet[str], held: AbstractSet[str]) -> Optional[Dict[str, List[str]]]:
    """Take an ``interrupted`` run back to ``running`` and prepare its interrupted blocks, in ONE transaction (R18).

    The run row ``interrupted`` → ``running`` (heartbeat now, ``completed_at`` cleared) is the one-winner point: a second
    resume, or a resume racing a settle, gets None and changes nothing. Then each interrupted row, by primary key and
    still ``interrupted``: one still finishing in this process (``busy``) is left for later; a write of a real run waits
    for a person (``settle_node_row``); a change of a real run whose own host lock is still live (``held``) waits for it to
    expire; anything else is re-run (a read → ``pending``) or re-queued for a fresh approval (a change). SB-15: a Shuffle
    write or change still waiting at a User Input step (``domain.shuffle.waiting_for_input``) is never re-queued: it
    waits for a person (SB-3's check in Shuffle, or Skip), as a write does. Nothing here executes a block. Returns the
    node ids by what happened to them."""
    run_uuid = run.run_uuid
    dry = bool(getattr(run, "dry_run", False))
    now = now_utc()
    out: Dict[str, List[Any]] = {
        "rerun": [],
        "requeued": [],
        "needs_settle": [],
        "waiting_for_lock": [],
        "still_finishing": [],
        "requeued_approvals": [],
    }
    async with AsyncSessionLocal() as s:
        won = await s.execute(
            update(ResponsePlaybookRun)
            .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status == "interrupted")
            .values(status="running", heartbeat_at=now, completed_at=None),
        )
        if (won.rowcount or 0) == 0:
            await s.rollback()
            return None
        rows = list(
            (
                await s.execute(
                    select(ResponsePlaybookNodeRun)
                    .where(ResponsePlaybookNodeRun.run_uuid == run_uuid, ResponsePlaybookNodeRun.status == "interrupted")
                    .order_by(ResponsePlaybookNodeRun.node_id),
                )
            )
            .scalars()
            .all(),
        )
        for row in rows:
            kind = recovery_kind(row.node_type)
            data = row.data if isinstance(row.data, dict) else {}
            if row.node_id in busy:
                out["still_finishing"].append(row.node_id)
                continue
            if not dry and (kind == "write" or shuffle_rules.waiting_for_input(row.status, data)):
                out["needs_settle"].append(row.node_id)
                continue
            if not dry and kind == "change" and isinstance(data.get("pending_inputs"), dict) and row.node_id in held:
                out["waiting_for_lock"].append(row.node_id)
                continue
            status, values = _recovery_values(run, row, "rerun", None, now)
            info = requeued_approval_info(row)  # read before the UPDATE, which may refresh the loaded row
            res = await s.execute(
                update(ResponsePlaybookNodeRun)
                .where(ResponsePlaybookNodeRun.id == row.id, ResponsePlaybookNodeRun.status == "interrupted")
                .values(**values),
            )
            if (res.rowcount or 0) > 0:
                out["requeued" if status == "awaiting_approval" else "rerun"].append(row.node_id)
                if status == "awaiting_approval":
                    out["requeued_approvals"].append(info)
        await s.commit()
    return out


async def settle_node_row(run: Any, node_id: str, outcome: str, by: Optional[str]) -> Optional[Tuple[str, Dict[str, Any]]]:
    """A person's decision on one ``interrupted`` block (R18): ``rerun`` (``attempt`` + 1; a change is re-queued for a
    fresh approval, never run here) or ``skip`` (``dismissed``). One guarded UPDATE by primary key, still
    ``interrupted``. Returns the block's new status and what it was before (``requeued_approval_info``), or None when it
    isn't interrupted (any more) or its run was cancelled meanwhile (R17's check-after-act: a block re-opened on a
    cancelled run lands ``cancelled``, so a cancel never leaves an open gate behind)."""
    now = now_utc()
    async with AsyncSessionLocal() as s:
        row = (
            (
                await s.execute(
                    select(ResponsePlaybookNodeRun).where(
                        ResponsePlaybookNodeRun.run_uuid == run.run_uuid,
                        ResponsePlaybookNodeRun.node_id == node_id,
                    ),
                )
            )
            .scalars()
            .first()
        )
        if row is None or row.status != "interrupted":
            return None
        status, values = _recovery_values(run, row, outcome, by, now)
        info = requeued_approval_info(row)  # read before the UPDATE, which may refresh the loaded row
        res = await s.execute(
            update(ResponsePlaybookNodeRun)
            .where(ResponsePlaybookNodeRun.id == row.id, ResponsePlaybookNodeRun.status == "interrupted")
            .values(**values),
        )
        if (res.rowcount or 0) == 0:
            await s.rollback()
            return None
        await s.commit()
        if status in ("pending", "awaiting_approval") and await _undo_if_run_cancelled(
            s,
            run.run_uuid,
            node_id,
            ResponsePlaybookNodeRun.status == status,
        ):
            return None
        return status, info


#: RB-18: the most runs one history page lists (``list_runs`` reads one more, for the caller's has-more peek).
MAX_RUNS_PAGE = 100


async def list_runs(
    created_by: str,
    limit: int = 30,
    all_runs: bool = False,
    statuses: Optional[Iterable[str]] = None,
    customer_codes: Optional[Iterable[str]] = None,
    reap: bool = True,
    before: Optional[Tuple[datetime, int]] = None,
) -> List[ResponsePlaybookRun]:
    """Recent runs for the history view — the caller's own, or all of them for an admin — newest first by launch time,
    then row id (RB-18). ``before`` (``(created_at, id)`` of the last row of the previous page) continues after that row:
    keyset paging, so a run launched meanwhile never shifts the next page. At most ``MAX_RUNS_PAGE + 1`` rows, so a caller
    can read one past its page to know whether another exists. ``response_playbook_run`` has no ``created_at`` index:
    the order is a top-N sort (an index on ``(created_at, id)`` and ``(created_by, created_at, id)`` needs the owner's
    migration). ``statuses`` and
    ``customer_codes`` (R13) narrow the candidate set for the decidable-runs scan: only runs in those states
    and customers, so the in-Python ``can_decide`` scan reads far fewer rows. With ``reap`` (R18) the listed runs a
    restart left ``running`` are settled ``interrupted`` first, and (R47) the listed ``awaiting_approval`` runs whose
    every block has settled are finished from their rows (``finish_settled_awaiting``), and (RB-5b) the listed ``failed``
    runs still holding open blocks have them settled as RB-5's crash settle would (``settle_failed_run_on_read``): at most
    ``MAX_REAPS_PER_READ`` of all three together per listing, each a few guarded UPDATEs, never an execution. The listing
    is read again when one was."""
    stmt = (
        select(ResponsePlaybookRun)
        .order_by(ResponsePlaybookRun.created_at.desc(), ResponsePlaybookRun.id.desc())
        .limit(max(1, min(int(limit), MAX_RUNS_PAGE + 1)))
    )
    if before is not None:
        at, row_id = _naive(before[0]), int(before[1])
        stmt = stmt.where(
            or_(
                ResponsePlaybookRun.created_at < at,
                and_(ResponsePlaybookRun.created_at == at, ResponsePlaybookRun.id < row_id),
            ),
        )
    if not all_runs:
        stmt = stmt.where(ResponsePlaybookRun.created_by == created_by)
    if statuses is not None:
        stmt = stmt.where(ResponsePlaybookRun.status.in_(tuple(statuses)))
    if customer_codes is not None:
        stmt = stmt.where(ResponsePlaybookRun.customer_code.in_(tuple(customer_codes)))
    async with AsyncSessionLocal() as s:
        runs = list((await s.execute(stmt)).scalars().all())
    if not reap:
        return runs
    if await reap_listed_runs(runs):
        async with AsyncSessionLocal() as s:
            runs = list((await s.execute(stmt)).scalars().all())
    return runs


async def reap_listed_runs(runs: List[Any]) -> int:
    """``list_runs``'s settle-on-read pass (R18/R47/RB-5b) over rows already read: stale ``running`` runs reaped,
    settled ``awaiting_approval`` runs finished, ``failed`` runs' open blocks settled, at most ``MAX_REAPS_PER_READ``
    attempts together, never an execution. Returns how many changed (the caller reads the listing again when any did).
    RB-28: a caller that filters its listing by what the reader may view passes only those rows, so a read never settles
    a run its reader may not view."""
    now = _naive_now()
    minutes = stale_run_minutes()
    tried = 0
    reaped = 0
    for run in runs:
        if tried >= MAX_REAPS_PER_READ:
            break
        if not run_is_stale(run, now, minutes) or _activity_probe(run.run_uuid):
            continue
        tried += 1
        if await reap_if_stale(run, False):
            reaped += 1
    # R47: listed 'awaiting_approval' runs whose every block has settled are finished from their rows (one SELECT for
    # their block marks; the finishes share the reaper's per-read budget). The query above already limits a caller to
    # their own runs (an admin to all), so nothing is finished for a caller who can't list it.
    awaiting = [r for r in runs if r.status == "awaiting_approval" and not _activity_probe(r.run_uuid)]
    if awaiting and tried < MAX_REAPS_PER_READ:
        try:
            marks = await _activity_marks([r.run_uuid for r in awaiting])
        except Exception as exc:
            logger.warning(f"Response Builder run finish-on-read lookup failed: {type(exc).__name__}")
            marks = {}
        for run in awaiting:
            if tried >= MAX_REAPS_PER_READ:
                break
            if settled_awaiting_status(run, marks.get(run.run_uuid) or [], now, minutes) is None:
                continue
            tried += 1
            if await finish_settled_awaiting(run, marks[run.run_uuid]):
                reaped += 1
    # RB-5b: listed 'failed' runs still holding open blocks (their crash settle never ran) are settled the way RB-5's
    # crash settle would have: pending and awaiting blocks at once, a running one once the run is quiet. Same per-read
    # budget, never an execution, never a run this process still holds.
    failed = [r for r in runs if r.status == "failed" and not _activity_probe(r.run_uuid)]
    if failed and tried < MAX_REAPS_PER_READ:
        try:
            failed_marks = await _activity_marks([r.run_uuid for r in failed])
        except Exception as exc:
            logger.warning(f"Response Builder failed-run settle-on-read lookup failed: {type(exc).__name__}")
            failed_marks = {}
        for run in failed:
            if tried >= MAX_REAPS_PER_READ:
                break
            close, orphans = failed_read_settle_work(run, failed_marks.get(run.run_uuid) or [], now, minutes)
            if not (close or orphans):
                continue
            tried += 1
            from app.playbooks.services.executor import settle_failed_run_on_read

            if await settle_failed_run_on_read(await load_run(run.run_uuid, reap=False)):
                reaped += 1
    # PB-12: listed 'cancelled' runs still holding a 'running' block whose owner is gone (a restart after the cancel)
    # have it settled as the cancel would have (``settle_cancelled_run_on_read``). Same budget, never an execution.
    cancelled = [r for r in runs if r.status == "cancelled" and not _activity_probe(r.run_uuid)]
    if cancelled and tried < MAX_REAPS_PER_READ:
        try:
            cancelled_marks = await _activity_marks([r.run_uuid for r in cancelled])
        except Exception as exc:
            logger.warning(f"Response Builder cancelled-run settle-on-read lookup failed: {type(exc).__name__}")
            cancelled_marks = {}
        for run in cancelled:
            if tried >= MAX_REAPS_PER_READ:
                break
            if not cancelled_read_orphans(run, cancelled_marks.get(run.run_uuid) or [], now, minutes):
                continue
            tried += 1
            from app.playbooks.services.executor import settle_cancelled_run_on_read

            if await settle_cancelled_run_on_read(await load_run(run.run_uuid, reap=False)):
                reaped += 1
    return reaped


async def reap_if_stale(run: Any, active: bool) -> bool:
    """Settle a run a restart left behind (R18): ``running``, its heartbeat (else its creation) older than
    ``PLAYBOOKS_STALE_RUN_MINUTES``, and not held by this process (``active`` False). Pure check first, so a healthy run
    costs no query. Then ONE transaction, run row before node rows (R17's lock order): the run → ``interrupted`` (the
    guarded one-winner point: a heartbeat that landed meanwhile makes it lose), its ``running`` rows read, the process
    asked again whether it holds the run (rolled back if it does), then each of those rows, by primary key and still
    ``running``, → ``interrupted`` with ``RESTART_SUMMARY`` (``may_have_run`` and ``RESTART_ERROR`` for a write or change
    that may have had its effect; ``restart_may_have_run``). Pending and awaiting rows are never touched, nor host locks
    (their TTL frees them, as R17 does for an interrupted change). The run's ``completed_at`` and each cut block's
    ``finished_at`` are its last sign of life (its heartbeat, else its creation), never the time of the read, and its
    ``ok_count`` is counted from its rows. Never resumes or executes anything, never raises. Returns whether this call
    settled the run."""
    try:
        minutes = stale_run_minutes()
        now_naive = _naive_now()
        if active or not run_is_stale(run, now_naive, minutes):
            return False
        run_uuid = run.run_uuid
        cutoff = now_naive - timedelta(minutes=minutes)
        # The run's last sign of life is when its work stopped, not when someone next read it: the finish time of the
        # run and of each block it cut, so a reaped block never reads as having run for the whole outage.
        last_seen = _naive(getattr(run, "heartbeat_at", None)) or _naive(getattr(run, "created_at", None)) or now_naive
        async with AsyncSessionLocal() as s:
            won = await s.execute(
                update(ResponsePlaybookRun)
                .where(
                    ResponsePlaybookRun.run_uuid == run_uuid,
                    ResponsePlaybookRun.status == "running",
                    or_(
                        ResponsePlaybookRun.heartbeat_at < cutoff,
                        and_(ResponsePlaybookRun.heartbeat_at.is_(None), ResponsePlaybookRun.created_at < cutoff),
                    ),
                )
                .values(status="interrupted", completed_at=last_seen),
            )
            if (won.rowcount or 0) == 0:
                await s.rollback()
                return False
            rows = (
                await s.execute(
                    select(
                        ResponsePlaybookNodeRun.id,
                        ResponsePlaybookNodeRun.node_id,
                        ResponsePlaybookNodeRun.node_type,
                        ResponsePlaybookNodeRun.data,
                        ResponsePlaybookNodeRun.decided_by,
                        ResponsePlaybookNodeRun.started_at,
                    ).where(ResponsePlaybookNodeRun.run_uuid == run_uuid, ResponsePlaybookNodeRun.status == "running"),
                )
            ).all()
            if _activity_probe(run_uuid):
                await s.rollback()
                return False
            reaped: List[str] = []
            for row_id, node_id, node_type, data, decided_by, started_at in rows:
                started = _naive(started_at)
                finished = max(started, last_seen) if started is not None else last_seen
                row = SimpleNamespace(node_id=node_id, node_type=node_type, data=data, decided_by=decided_by)
                may = restart_may_have_run(run, row)
                merged: Dict[str, Any] = dict(data) if isinstance(data, dict) else {}
                merged["restarted"] = True
                if may:
                    merged["may_have_run"] = True
                if getattr(run, "dry_run", False):
                    merged["dry_run"] = True
                res = await s.execute(
                    update(ResponsePlaybookNodeRun)
                    .where(ResponsePlaybookNodeRun.id == row_id, ResponsePlaybookNodeRun.status == "running")
                    .values(
                        status="interrupted",
                        summary=RESTART_SUMMARY,
                        error=RESTART_ERROR if may else None,
                        data=_json_data(merged),
                        finished_at=finished,
                    ),
                )
                if (res.rowcount or 0) > 0:
                    reaped.append(str(node_id))
            # The run's ok_count from its rows (a reaped run is frozen, so no finalize refreshes it), as a cancel does.
            ok = (
                await s.execute(
                    select(func.count()).where(ResponsePlaybookNodeRun.run_uuid == run_uuid, ResponsePlaybookNodeRun.status == "ok"),
                )
            ).scalar()
            await s.execute(
                update(ResponsePlaybookRun)
                .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status == "interrupted")
                .values(ok_count=int(ok or 0)),
            )
            await s.commit()
        logger.info(f"Response Builder run {run_uuid} settled 'interrupted' on read (stale heartbeat); blocks interrupted {sorted(reaped)}")
        return True
    except Exception as exc:
        logger.warning(f"Response Builder run reaper failed: {type(exc).__name__}")
        return False


#: The skipped block's summary when a branch closed for an ordinary reason (the executor's ``_DEFAULT_SKIP``), and the
#: one summary R47's finish-on-read replaces with a decided change's reason (``_skip_relabels``).
GENERIC_SKIP_SUMMARY = "Skipped — an upstream condition was not met"
#: R47: the block states that keep a run open (``compute_run_status``'s open set). Documentation only: the check itself
#: goes through ``compute_run_status``, the one finalize rule.
_UNSETTLED_NODE_STATUSES = ("pending", "running", "waiting", "awaiting_approval", "awaiting_prompt")
#: R47: the block times that count as a sign of life.
_MARK_TIME_COLUMNS = ("started_at", "awaiting_since", "decided_at", "finished_at")


def last_activity(run: Any, nodes: Any) -> Optional[datetime]:
    """A run's last sign of life (R47): the latest of its heartbeat, creation and completion, and of every block's
    start, queue, decision and finish times, as naive UTC; None when nothing is known. Pure."""
    seen: List[datetime] = []
    for value in (getattr(run, "heartbeat_at", None), getattr(run, "created_at", None), getattr(run, "completed_at", None)):
        if isinstance(value, datetime):
            seen.append(_naive(value))
    for n in nodes or []:
        for col in _MARK_TIME_COLUMNS:
            value = getattr(n, col, None)
            if isinstance(value, datetime):
                seen.append(_naive(value))
    return max(seen) if seen else None


def settled_awaiting_status(run: Any, nodes: Any, now_naive: datetime, minutes: int) -> Optional[str]:
    """The status a run left reading ``awaiting_approval`` should finish with (R47), or None to leave it alone. Pure.

    Only a run that reads ``awaiting_approval``, has at least one block row, none of them open (no block pending,
    running, waiting, awaiting an approval or an answer: an open prompt never expires, so it keeps its run open), and
    that has been quiet for ``minutes`` (its ``last_activity`` older than that). The target is the existing finalize
    rule (``compute_run_status``), so it is ``completed`` (or ``interrupted`` / ``cancelled`` when a block says so), as
    ``_finalize_from_rows`` would have written. The quiet window is R18's staleness rule: a deny, withdraw or expiry
    stamps ``finished_at`` / ``decided_at`` just before its own resume finalizes the run, possibly in another process,
    so a read never races it.

    RB-29: a run with a ``skipped`` block a resume would still run (``deferred_skip_state`` 'resumable': a prompt answered,
    or a deny/withdraw/expiry with an optional reader, whose resume was lost) used to be left alone for ever, waiting for
    a resume nothing would start. Quiet past the window, it now reads ``interrupted`` (None when the target is
    ``cancelled``: a cancel settled it), so Resume runs that branch; ``finish_settled_awaiting`` confirms it from the full
    rows (``executor.resweep_would_run``) and finishes it by the finalize rule when no block would run after all. Fail
    closed (None) when there is a skip and the graph snapshot can't be read or a row has no block id ('unknown')."""
    if getattr(run, "status", None) != "awaiting_approval":
        return None
    rows = list(nodes or [])
    if not rows:
        return None
    target = compute_run_status(str(getattr(n, "status", "") or "") for n in rows)
    if target in ("running", "awaiting_approval"):
        return None
    seen = last_activity(run, rows)
    if seen is None or not seen < now_naive - timedelta(minutes=minutes):
        return None
    state = deferred_skip_state(run, rows)
    if state == "unknown":
        return None
    if state == "resumable":
        return None if target == "cancelled" else "interrupted"
    return target


def failed_read_settle_work(run: Any, nodes: Any, now_naive: datetime, minutes: int) -> Tuple[bool, bool]:
    """What a read of a ``failed`` run still has to settle (RB-5b), as ``(close, orphans)``. Pure.

    ``close``: a block is pending or awaiting an approval or an answer (``CANCELLABLE_NODE_STATUSES``); these are closed
    at once, since nothing can run them on a failed run (every claim, decision and resume refuses it). ``orphans``: a block
    still reads ``running`` and the run has been quiet for ``minutes`` (``last_activity``, R18's window): a block in another
    process may still be finishing it, and a failed run's heartbeat is never stamped, so the quiet window is the only sign
    it has stopped. Both False for any run that is not ``failed`` (a cancelled, interrupted or finished run is never
    touched). Works on full rows and on ``_activity_marks`` marks alike."""
    if getattr(run, "status", None) != "failed":
        return False, False
    rows = list(nodes or [])
    statuses = {str(getattr(n, "status", "") or "") for n in rows} & set(FAILED_READ_SETTLE_STATUSES)
    close = bool(statuses & set(CANCELLABLE_NODE_STATUSES))
    orphans = False
    if "running" in statuses:
        seen = last_activity(run, rows)
        orphans = seen is not None and seen < now_naive - timedelta(minutes=minutes)
    return close, orphans


def cancelled_read_orphans(run: Any, nodes: Any, now_naive: datetime, minutes: int) -> bool:
    """PB-12: whether a read of a ``cancelled`` run must settle a block still reading ``running``. Pure.

    A cancel leaves a write or change this process is running alone, to finish and record its own result; a restart
    before it did leaves the row ``running`` for ever (nothing else settles a cancelled run). So: the run is
    ``cancelled``, a block reads ``running``, and the run has been quiet for ``minutes`` (``last_activity``, R18's
    window). False for any other run. Works on full rows and on ``_activity_marks`` marks alike."""
    if getattr(run, "status", None) != "cancelled":
        return False
    rows = list(nodes or [])
    if not any(str(getattr(n, "status", "") or "") == "running" for n in rows):
        return False
    seen = last_activity(run, rows)
    return seen is not None and seen < now_naive - timedelta(minutes=minutes)


def deferred_skip_state(run: Any, nodes: Any) -> str:
    """Would a resume still run one of this run's ``skipped`` blocks (R47, RB-29)? ``resumable`` when one is only deferred:
    its upstream has settled since in its favour (a prompt answered 'ok' whose resume was lost before it ran), so
    ``executor.deferred_skips`` over the rows as they are now names it, and finishing the run would freeze a branch the
    analyst chose. ``unknown`` when there is a skip and the run's graph snapshot can't be read or a row has no block id
    (fail closed: the caller changes nothing). ``none`` otherwise, and without reading the graph when nothing is
    skipped. Statuses only: ``finish_settled_awaiting`` confirms a 'resumable' run from its full rows. Pure."""
    rows = list(nodes or [])
    if not any(str(getattr(n, "status", "") or "") == "skipped" for n in rows):
        return "none"
    try:
        from app.playbooks.services.executor import deferred_skips

        statuses: Dict[str, str] = {}
        for n in rows:
            node_id = getattr(n, "node_id", None)
            if not node_id:
                return "unknown"
            statuses[str(node_id)] = str(getattr(n, "status", "") or "")
        graph = PlaybookGraph.model_validate(snapshot_graph(run))
        return "resumable" if deferred_skips(graph, statuses) else "none"
    except Exception:
        return "unknown"


def _leaves_a_deferred_skip(run: Any, nodes: Any) -> bool:
    """Whether a resume might still run one of this run's ``skipped`` blocks (``deferred_skip_state`` not 'none'). Pure."""
    return deferred_skip_state(run, nodes) != "none"


def _skip_relabels(run: Any, nodes: Any) -> Dict[str, str]:
    """R47: the ``skipped`` blocks of a settled run still carrying the generic skip summary a first pass writes behind a
    change awaiting approval, with the reason R04's resume would have written now that the change was decided
    (``executor.settled_skip_reasons``: 'Skipped: the change action was expired', …). {} when the graph snapshot can't be
    read. Pure."""
    try:
        from app.playbooks.services.executor import settled_skip_reasons

        rows = list(nodes or [])
        generic = {str(n.node_id) for n in rows if n.status == "skipped" and n.node_id and (n.summary or "") == GENERIC_SKIP_SUMMARY}
        if not generic:
            return {}
        graph = PlaybookGraph.model_validate(snapshot_graph(run))
        reasons = settled_skip_reasons(graph, {str(n.node_id): str(n.status or "") for n in rows if n.node_id})
        return {nid: reason for nid, reason in reasons.items() if nid in generic}
    except Exception:
        return {}


def reap_budget() -> int:
    """R18/R47: how many settle attempts one listing may make (``MAX_REAPS_PER_READ``, read at call time)."""
    return MAX_REAPS_PER_READ


def read_would_settle(loaded: Optional[Dict[str, Any]]) -> bool:
    """Would ``reap_loaded`` try a guarded UPDATE on this run (R18 stale ``running``, or R47 settled ``awaiting_approval``)?
    The pure checks only (and whether this process holds the run), so a listing can count its attempts against
    ``reap_budget`` without a query for a healthy run."""
    if not loaded:
        return False
    run = loaded.get("run")
    run_uuid = getattr(run, "run_uuid", None)
    if not run_uuid or _activity_probe(run_uuid):
        return False
    now_naive = _naive_now()
    minutes = stale_run_minutes()
    if run_is_stale(run, now_naive, minutes):
        return True
    return settled_awaiting_status(run, loaded.get("nodes"), now_naive, minutes) is not None


def _mark_columns() -> Tuple[Any, ...]:
    """The columns ``_activity_marks`` and ``finish_settled_awaiting`` read: a block's id, status and summary (the
    deferred-skip check and the skip relabel) and its sign-of-life times."""
    return (
        ResponsePlaybookNodeRun.run_uuid,
        ResponsePlaybookNodeRun.status,
        ResponsePlaybookNodeRun.started_at,
        ResponsePlaybookNodeRun.awaiting_since,
        ResponsePlaybookNodeRun.decided_at,
        ResponsePlaybookNodeRun.finished_at,
        ResponsePlaybookNodeRun.node_id,
        ResponsePlaybookNodeRun.summary,
    )


def _mark_row(row: Any) -> SimpleNamespace:
    return SimpleNamespace(
        status=row[1],
        started_at=row[2],
        awaiting_since=row[3],
        decided_at=row[4],
        finished_at=row[5],
        node_id=row[6],
        summary=row[7],
    )


async def _activity_marks(run_uuids: Iterable[str]) -> Dict[str, List[SimpleNamespace]]:
    """``{run_uuid: [block marks]}`` (status and the ``_MARK_TIME_COLUMNS``) for these runs (R47): one query per 100
    runs. Empty input → ``{}`` with no query."""
    ids = list(dict.fromkeys(str(r) for r in run_uuids if r))
    out: Dict[str, List[SimpleNamespace]] = {}
    for start in range(0, len(ids), 100):
        chunk = ids[start : start + 100]
        async with AsyncSessionLocal() as s:
            rows = (await s.execute(select(*_mark_columns()).where(ResponsePlaybookNodeRun.run_uuid.in_(chunk)))).all()
        for row in rows:
            out.setdefault(str(row[0]), []).append(_mark_row(row))
    return out


async def _confirm_interrupted(s: Any, run: Any, run_uuid: str) -> str:
    """RB-29: the status a run R47 would settle ``interrupted`` (a deferred skip, status-only) finishes with, judged from
    its full rows in the caller's transaction: ``interrupted`` when a re-sweep would still run a skipped block
    (``executor.resweep_would_run``) or the graph can't be read (fail closed: Resume stays offered), else the finalize
    rule (``compute_run_status``)."""
    rows = (
        await s.execute(
            select(
                ResponsePlaybookNodeRun.node_id,
                ResponsePlaybookNodeRun.node_type,
                ResponsePlaybookNodeRun.status,
                ResponsePlaybookNodeRun.summary,
                ResponsePlaybookNodeRun.data,
                ResponsePlaybookNodeRun.error,
            ).where(ResponsePlaybookNodeRun.run_uuid == run_uuid),
        )
    ).all()
    full = [SimpleNamespace(node_id=r[0], node_type=r[1], status=r[2], summary=r[3], data=r[4], error=r[5]) for r in rows]
    try:
        from app.playbooks.services.executor import resweep_would_run

        graph = PlaybookGraph.model_validate(snapshot_graph(run))
        if resweep_would_run(graph, full):
            return "interrupted"
    except Exception:
        return "interrupted"
    return compute_run_status(str(r.status or "") for r in full)


async def finish_settled_awaiting(run: Any, nodes: Any) -> bool:
    """Finish a run left reading ``awaiting_approval`` once every block of it has settled (R47): its approvals expired
    (or were decided) before anything finalized it, so no decision path ever will. Pure check first
    (``settled_awaiting_status``), so a healthy run costs no query, then this process is asked whether it holds the run
    (never one an executor, an owned block or a detached write of this process holds). Then ONE transaction, run row
    before block rows (R17's lock order, as ``reap_if_stale``): the run → the target, guarded on ``awaiting_approval``
    and a heartbeat NULL or older than the window (the one-winner point), its block rows read again in the same
    transaction and judged again (rolled back if a block reopened or the process now holds the run), then its
    ``ok_count`` from those rows and ``completed_at`` set to when it actually stopped (``last_activity``), never the time
    of the read, and the generic summary of a block skipped behind a decided change replaced by the decision's reason
    (``_skip_relabels``). Frozen, cancelled, interrupted and running runs are never touched (the status guard). Never
    resumes, executes or raises. Returns whether this call finished the run."""
    try:
        minutes = stale_run_minutes()
        now_naive = _naive_now()
        run_uuid = getattr(run, "run_uuid", None)
        if not run_uuid:
            return False
        target = settled_awaiting_status(run, nodes, now_naive, minutes)
        if target is None or _activity_probe(run_uuid):
            return False
        cutoff = now_naive - timedelta(minutes=minutes)
        async with AsyncSessionLocal() as s:
            won = await s.execute(
                update(ResponsePlaybookRun)
                .where(
                    ResponsePlaybookRun.run_uuid == run_uuid,
                    ResponsePlaybookRun.status == "awaiting_approval",
                    or_(ResponsePlaybookRun.heartbeat_at.is_(None), ResponsePlaybookRun.heartbeat_at < cutoff),
                )
                .values(status=target),
            )
            if (won.rowcount or 0) == 0:
                await s.rollback()
                return False
            rows = (await s.execute(select(*_mark_columns()).where(ResponsePlaybookNodeRun.run_uuid == run_uuid))).all()
            marks = [_mark_row(r) for r in rows]
            if settled_awaiting_status(run, marks, now_naive, minutes) != target or _activity_probe(run_uuid):
                await s.rollback()
                return False
            stopped = last_activity(run, marks) or now_naive
            relabel = True
            if target == "interrupted":
                # RB-29: confirm from the full rows, as a re-sweep would seed them (data too: a CF-7 source that errored
                # with may_have_run closes its paths, which the status-only view can't tell). A block a resume would run:
                # the run stays 'interrupted' for Resume, its skips untouched. None: it finishes by the finalize rule.
                final = await _confirm_interrupted(s, run, run_uuid)
                if final != "interrupted":
                    await s.execute(
                        update(ResponsePlaybookRun)
                        .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status == "interrupted")
                        .values(status=final),
                    )
                    target = final
                else:
                    relabel = False
            await s.execute(
                update(ResponsePlaybookRun)
                .where(ResponsePlaybookRun.run_uuid == run_uuid, ResponsePlaybookRun.status == target)
                .values(ok_count=sum(1 for m in marks if m.status == "ok"), completed_at=stopped),
            )
            # A block skipped behind a change that was awaiting approval reads the generic first-pass summary; the run
            # is finished, so no resume will name the decision: written here, as R04's resume would have (text only).
            for node_id, reason in (_skip_relabels(run, marks) if relabel else {}).items():
                await s.execute(
                    update(ResponsePlaybookNodeRun)
                    .where(
                        ResponsePlaybookNodeRun.run_uuid == run_uuid,
                        ResponsePlaybookNodeRun.node_id == node_id,
                        ResponsePlaybookNodeRun.status == "skipped",
                        ResponsePlaybookNodeRun.summary == GENERIC_SKIP_SUMMARY,
                    )
                    .values(summary=reason),
                )
            await s.commit()
        logger.info(f"Response Builder run {run_uuid} finished '{target}' on read: every block settled, still 'awaiting_approval'")
        return True
    except Exception as exc:
        logger.warning(f"Response Builder run finish-on-read failed: {type(exc).__name__}")
        return False


async def reap_loaded(loaded: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """``loaded`` (a ``load_run`` result) after the reaper had its look at its run (R18), and (R47) a run left reading
    ``awaiting_approval`` with every block settled was finished from its rows: read again when either changed it. Every
    caller runs it only once the caller is known to see the run."""
    if not loaded:
        return loaded
    run = loaded["run"]
    if not getattr(run, "run_uuid", None):
        return loaded
    if await reap_if_stale(run, _activity_probe(run.run_uuid)):
        return (await _read_run(run.run_uuid)) or loaded
    if await finish_settled_awaiting(run, loaded.get("nodes")):
        return (await _read_run(run.run_uuid)) or loaded
    return loaded


async def load_run(run_uuid: str, *, reap: bool = True) -> Optional[Dict[str, Any]]:
    """The run and its node rows, or None if unknown. With ``reap`` (R18) a run a restart left ``running`` is settled
    ``interrupted`` first (``reap_if_stale``: a pure check, then a few guarded UPDATEs only when it is stale), and (R47)
    a run left ``awaiting_approval`` with every block settled is finished from its rows (``finish_settled_awaiting``)."""
    loaded = await _read_run(run_uuid)
    if reap and loaded is not None:
        loaded = await reap_loaded(loaded)
    return loaded


async def _read_run(run_uuid: str) -> Optional[Dict[str, Any]]:
    """The run and its node rows as stored, or None if unknown."""
    async with AsyncSessionLocal() as s:
        run = (await s.execute(select(ResponsePlaybookRun).where(ResponsePlaybookRun.run_uuid == run_uuid))).scalars().first()
        if run is None:
            return None
        nodes: List[ResponsePlaybookNodeRun] = list(
            (await s.execute(select(ResponsePlaybookNodeRun).where(ResponsePlaybookNodeRun.run_uuid == run_uuid))).scalars().all(),
        )
        return {"run": run, "nodes": nodes}


async def _read_run_light(run_uuid: str) -> Optional[Dict[str, Any]]:
    """RB-36: the run row and its blocks' marks (``_mark_columns``: id, status, summary, sign-of-life times, plus the
    block type), never a block's data or inputs, or None if unknown."""
    async with AsyncSessionLocal() as s:
        run = (await s.execute(select(ResponsePlaybookRun).where(ResponsePlaybookRun.run_uuid == run_uuid))).scalars().first()
        if run is None:
            return None
        rows = (
            await s.execute(
                select(*_mark_columns(), ResponsePlaybookNodeRun.node_type).where(ResponsePlaybookNodeRun.run_uuid == run_uuid),
            )
        ).all()
    nodes: List[SimpleNamespace] = []
    for row in rows:
        mark = _mark_row(row)
        mark.node_type = row[8]
        nodes.append(mark)
    return {"run": run, "nodes": nodes}


async def load_run_light(run_uuid: str, *, reap: bool = True) -> Optional[Dict[str, Any]]:
    """RB-36: ``load_run`` without any block's data (``_read_run_light``): what a finalize or an ``ok_count`` refresh
    reads, so it never loads every block's stored result. With ``reap``, the reaper and R47's finish have their look
    first, exactly as ``reap_loaded`` (both read only these columns), and the marks are read again when either acted."""
    loaded = await _read_run_light(run_uuid)
    if reap and loaded is not None:
        run = loaded["run"]
        if await reap_if_stale(run, _activity_probe(run_uuid)):
            return (await _read_run_light(run_uuid)) or loaded
        if await finish_settled_awaiting(run, loaded["nodes"]):
            return (await _read_run_light(run_uuid)) or loaded
    return loaded


async def run_stored_bytes(run_uuid: str) -> int:
    """RB-36: about how much a run's blocks have stored as results (the database's length of each ``data`` text,
    summed), in one aggregate query: no data is read back. 0 for an unknown run. Raises on a database failure."""
    async with AsyncSessionLocal() as s:
        total = (
            await s.execute(
                select(func.coalesce(func.sum(func.length(cast(ResponsePlaybookNodeRun.data, Text))), 0)).where(
                    ResponsePlaybookNodeRun.run_uuid == run_uuid,
                ),
            )
        ).scalar()
    return int(total or 0)


# --- Reading a run's snapshot (pure: the run row's attributes only, read through getattr) ---------------


#: CF-5: the key in ``graph_snapshot`` that records who posted the run's summary comment and when,
#: ``{"by": username, "at": ISO UTC}``. Like R19's layout it rides beside the graph, never inside it: no schema
#: change, ``PlaybookGraph.model_validate`` ignores it (pydantic's default ``extra='ignore'``) and ``snapshot_graph``
#: strips it, so neither the engine nor a run's returned ``graph`` ever sees it.
SUMMARY_POSTED_KEY = "summary_posted"
#: The keys stored beside the graph in ``graph_snapshot`` (never part of the graph a run executed).
_SNAPSHOT_SIDE_KEYS = (RUN_LAYOUT_KEY, SUMMARY_POSTED_KEY, RUN_LOOKUP_LIMIT_KEY, RUN_LAUNCHER_ID_KEY)


def snapshot_graph(run: Any) -> Optional[Dict[str, Any]]:
    """The graph a run executed (sub-playbooks expanded as run), or None when the stored value is unusable.
    R19: without the canvas layout stored beside it, CF-5: nor the summary-posted marker, RB-7: nor the lookup limit,
    RB-28: nor the launcher id (a run with none of them returns the stored dict itself)."""
    graph = getattr(run, "graph_snapshot", None)
    if isinstance(graph, dict) and isinstance(graph.get("nodes"), list):
        if any(k in graph for k in _SNAPSHOT_SIDE_KEYS):
            return {k: v for k, v in graph.items() if k not in _SNAPSHOT_SIDE_KEYS}
        return graph
    return None


def snapshot_summary_posted(run: Any) -> Optional[Dict[str, Optional[str]]]:
    """CF-5: who posted the run's summary comment and when (``{"by", "at"}``), or None when it wasn't posted.
    Bounded on read; a marker that is present but malformed still reads as posted (the claim's guard refuses a
    second post whatever the marker holds), with an empty ``by`` and no ``at``."""
    graph = getattr(run, "graph_snapshot", None)
    if not isinstance(graph, dict) or SUMMARY_POSTED_KEY not in graph:
        return None
    marker = graph.get(SUMMARY_POSTED_KEY)
    if marker is None:
        return None
    marker = marker if isinstance(marker, dict) else {}
    by = marker.get("by")
    at = marker.get("at")
    return {
        "by": by if isinstance(by, str) and len(by) <= 255 else "",
        "at": at if isinstance(at, str) and len(at) <= 40 else None,
    }


async def claim_summary_post(run_uuid: str, username: str, at_iso: str) -> bool:
    """CF-5: record, before the comment is posted, that ``username`` posts the run's summary — one guarded UPDATE
    that writes the ``summary_posted`` side key into the run's existing ``graph_snapshot`` JSON (no schema change).
    Lands only while the run is final (``TERMINAL_RUN_STATUSES``) and no marker is there yet, so two clicks can never
    both post and the final-status check is atomic with the claim. True when this call won."""
    path = "$." + SUMMARY_POSTED_KEY
    async with AsyncSessionLocal() as s:
        res = await s.execute(
            update(ResponsePlaybookRun)
            .where(
                ResponsePlaybookRun.run_uuid == run_uuid,
                ResponsePlaybookRun.status.in_(TERMINAL_RUN_STATUSES),
                ResponsePlaybookRun.graph_snapshot.isnot(None),
                func.json_extract(ResponsePlaybookRun.graph_snapshot, path).is_(None),
            )
            .values(
                graph_snapshot=func.json_set(
                    ResponsePlaybookRun.graph_snapshot,
                    path,
                    func.json_object("by", (username or "")[:255], "at", at_iso),
                ),
            ),
        )
        await s.commit()
        return (res.rowcount or 0) == 1


async def release_summary_post(run_uuid: str) -> None:
    """CF-5: take the ``summary_posted`` marker back off a run whose summary comment failed to post. Only the claimer
    reaches this: while the marker is there nobody else can claim, so no token is needed."""
    path = "$." + SUMMARY_POSTED_KEY
    async with AsyncSessionLocal() as s:
        await s.execute(
            update(ResponsePlaybookRun)
            .where(
                ResponsePlaybookRun.run_uuid == run_uuid,
                func.json_extract(ResponsePlaybookRun.graph_snapshot, path).isnot(None),
            )
            .values(graph_snapshot=func.json_remove(ResponsePlaybookRun.graph_snapshot, path)),
        )
        await s.commit()


async def load_summary_posted(run_uuid: str) -> Optional[Dict[str, Optional[str]]]:
    """CF-5: the run's summary-posted marker as stored now (``snapshot_summary_posted``), or None."""
    async with AsyncSessionLocal() as s:
        run = (await s.execute(select(ResponsePlaybookRun).where(ResponsePlaybookRun.run_uuid == run_uuid))).scalars().first()
        return snapshot_summary_posted(run) if run is not None else None


def snapshot_layout(run: Any) -> Dict[str, Dict[str, float]]:
    """R19: the canvas positions a run was launched from, ``{block id: {"x", "y"}}`` ({} when none), bounded
    again on read so a hand-edited row can never return a non-finite number or an id the run doesn't have."""
    graph = getattr(run, "graph_snapshot", None)
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
        return {}
    ids = [n.get("id") for n in graph["nodes"] if isinstance(n, dict)]
    return clean_layout(graph.get(RUN_LAYOUT_KEY), ids)


def snapshot_entities(run: Any) -> Dict[str, str]:
    """The entity values a run resolved its bindings from (text pairs only)."""
    entities = getattr(run, "entities_snapshot", None)
    if not isinstance(entities, dict):
        return {}
    return {k: v for k, v in entities.items() if isinstance(k, str) and isinstance(v, str)}


def snapshot_block_names(run: Any) -> Dict[str, str]:
    """``{block id: name}`` from a run's graph snapshot (valid names only)."""
    return names_by_id((snapshot_graph(run) or {}).get("nodes"))


def snapshot_playbook_name(run: Any) -> Optional[str]:
    """The saved playbook's name a run was launched from: a ``playbook_name`` column when the run row has one,
    else the graph's ``meta.playbook_name``; None when neither is text."""
    column = getattr(run, "playbook_name", None)
    if isinstance(column, str) and column.strip():
        return column.strip()[:255]
    graph = snapshot_graph(run) or {}
    meta = graph.get("meta")
    name = meta.get("playbook_name") if isinstance(meta, dict) else None
    if isinstance(name, str):
        return name.strip()[:255] or None
    return None
