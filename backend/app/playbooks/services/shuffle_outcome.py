"""SB-3: settle a Shuffle block that "may have run" from Shuffle's own record of its run (``POST
/runs/{id}/nodes/{node}/shuffle_outcome``).

A Shuffle write or change whose outcome CoPilot couldn't see (a backend restart, an engine timeout, a run Shuffle reported
as failed after it started) is ``interrupted`` or an ``error`` with ``may_have_run``: CF-7 then takes neither of its
paths. Every such block recorded its run the moment it started (``runs.record_shuffle_start``), so a person can ask
CoPilot to read Shuffle's record of that one execution (a GET; never the stream's authorization, never a re-run):

- ``FINISHED`` with every step a success or skipped, and no app refusal inside a success (CF-B1): the block becomes
  ``ok`` with the recorded, scrubbed result, and its normal path runs.
- ``ABORTED`` or ``FAILED`` with no step a success: an ``error`` WITHOUT ``may_have_run``, and its failure path runs.
- Any other final run whose steps were listed (a failed or refused step, other steps than the helper's one, a failed run
  with a step done): nothing changes, but it can never be settled from Shuffle's record, so the block is noted
  (``SHUFFLE_CHECKED_KEY``) and no longer offered (``RECORD_FINAL_PARTIAL``). A block whose own data already shows that
  (``domain.shuffle.final_partial``) is refused before Shuffle is asked.
- Anything else (still executing, steps not listed, not found, Shuffle unreadable): nothing changes, "Shuffle can't tell
  yet" (or that the run wasn't found).
- SB-15: ``WAITING`` (still parked at a User Input step nobody answered in Shuffle; the block is ``interrupted`` and
  flagged ``shuffle_waiting``): nothing changes, and the check says so (``OUTCOME_STILL_WAITING``). Shuffle marks an
  answered input step ``SUCCESS``, so a later ``FINISHED`` reads ``ok``, and a ``FAILED``/``ABORTED`` record settles as
  above; either way the run is resumed.

Bounded: one check of a block per ``CHECK_COOLDOWN_SECONDS`` (a fixed 409, nothing asked, nothing audited), one read of
Shuffle's records at a time per organization (``shuffle_blocks.RECORD_READS_AT_ONCE``) and at most
``shuffle_blocks.RECORD_READS_IN_PROCESS`` in the process (SB-23: one customer's slow Shuffle never makes another's
check busy), each listing page at most 4 MB and every page together at most ``shuffle_client.RECORD_TOTAL_CAP``.

Who may: ``run_access.recovery_basis`` (the launcher, an admin, a decider), and only with access to the run's customer
now. Every refusal comes before Shuffle is asked and is a fixed text (``domain.shuffle``); none is audited. A settle is
one guarded transaction (``runs.settle_shuffle_outcome_row``; a ``completed`` run is taken back to ``running``), then
an interrupted run is taken out of ``interrupted`` as Settle does, ``playbook.shuffle_outcome`` is audited (never a
result, an argument or a token), and the run's downstream is judged again as its launcher (R18's resume: CF-7's paths and
CF-8's optional defaults). Nothing is ever executed, approved or aborted here. ``executor`` never imports this module.
"""
from __future__ import annotations

import time
from typing import Any
from typing import Dict
from typing import Optional
from typing import Set
from typing import Tuple

from fastapi import HTTPException
from loguru import logger

from app.audit.services.audit import record_audit_event
from app.auth.models.users import User
from app.playbooks.domain import shuffle as S
from app.playbooks.schema.playbooks import FAILURE_BRANCH
from app.playbooks.services import runs
from app.playbooks.services import shuffle_approval
from app.playbooks.services import shuffle_blocks
from app.playbooks.services.executor import _SETTLE_RESUME_ATTEMPTS
from app.playbooks.services.executor import _recovery_gate
from app.playbooks.services.executor import _resume_after_decision
from app.playbooks.services.executor import _schedule
from app.playbooks.services.executor import load_launcher
from app.playbooks.services.executor import mode_mismatch
from app.playbooks.services.executor import node_is_busy
from app.playbooks.services.executor import recovery_holds
from app.playbooks.services.shuffle_client import SETUP_KINDS
from app.playbooks.services.shuffle_client import ShuffleError
from app.time_utils import now_utc

#: The (run, block) pairs being checked in Shuffle right now in this process: a second check of one is refused.
_IN_FLIGHT: Set[Tuple[str, str]] = set()

#: How long after a check reached Shuffle the same block may be checked again (``CHECKED_MOMENTS_AGO`` before).
CHECK_COOLDOWN_SECONDS = 30.0
#: When each (run, block) last reached Shuffle (``time.monotonic``), at most ``_MAX_REMEMBERED`` of them.
_LAST_CHECK: Dict[Tuple[str, str], float] = {}
_MAX_REMEMBERED = 2000

#: What the route answers for each decision Shuffle's record leaves unchanged.
UNCHANGED_MESSAGES: Dict[str, str] = {
    "unknown": S.CANT_TELL_YET,
    "not_found": S.RECORD_NOT_FOUND,
    "partial": S.RECORD_FINAL_PARTIAL,
    "waiting": S.OUTCOME_STILL_WAITING,
}


def _cooling(key: Tuple[str, str]) -> bool:
    last = _LAST_CHECK.get(key)
    return last is not None and time.monotonic() - last < CHECK_COOLDOWN_SECONDS


def _remember(key: Tuple[str, str]) -> None:
    now = time.monotonic()
    if key not in _LAST_CHECK and len(_LAST_CHECK) >= _MAX_REMEMBERED:
        for old_key, at in list(_LAST_CHECK.items()):
            if now - at >= CHECK_COOLDOWN_SECONDS:
                del _LAST_CHECK[old_key]
        while len(_LAST_CHECK) >= _MAX_REMEMBERED:
            del _LAST_CHECK[min(_LAST_CHECK, key=_LAST_CHECK.__getitem__)]
    _LAST_CHECK[key] = now


def failed_text(run: Any, node_id: str) -> str:
    """What a settled failure says of the block's failure path, read from the run's saved graph: it has one, it has
    none, or CoPilot can't place the block there (a sub-playbook's, inlined at launch). Pure."""
    graph = getattr(run, "graph_snapshot", None)
    graph = graph if isinstance(graph, dict) else {}
    edges = graph.get("edges") if isinstance(graph.get("edges"), list) else []
    nodes = graph.get("nodes") if isinstance(graph.get("nodes"), list) else []
    if any(isinstance(e, dict) and e.get("source") == node_id and e.get("branch") == FAILURE_BRANCH for e in edges):
        return S.OUTCOME_SETTLED_FAILED
    if any(isinstance(n, dict) and n.get("id") == node_id for n in nodes):
        return S.OUTCOME_SETTLED_FAILED_NO_PATH
    return S.OUTCOME_SETTLED_FAILED_JUDGED


def with_resume(text: str, prepared: Optional[Dict[str, Any]]) -> str:
    """A settled check's text, plus what resuming an interrupted run did (as Settle tells it, R18). Pure."""
    if prepared is None:
        return text
    parts = []
    if prepared.get("rerun"):
        parts.append(f"{len(prepared['rerun'])} interrupted read block(s) run again")
    if prepared.get("requeued"):
        parts.append(f"{len(prepared['requeued'])} interrupted change action(s) wait for a fresh approval")
    if prepared.get("needs_settle"):
        parts.append(f"{len(prepared['needs_settle'])} other interrupted write(s) still need Re-run or Skip")
    resumed = f"{text}. The rest of the run was resumed too"
    return resumed + (": " + "; ".join(parts) if parts else "")


def _refuse(status: int, text: str) -> HTTPException:
    return HTTPException(status_code=status, detail=text)


async def _customer_access(user: User, customer_code: Optional[str]) -> bool:
    from app.middleware.customer_access import customer_access_handler

    if not customer_code:
        return False
    async with runs.AsyncSessionLocal() as session:
        return bool(await customer_access_handler.check_customer_access(user, customer_code, session))


async def _audit(user: User, run: Any, value: Dict[str, Any], action: str = "playbook.shuffle_outcome") -> None:
    await record_audit_event(
        action=action,
        actor_user_id=getattr(user, "id", None),
        actor_username=user.username,
        customer_code=run.customer_code,
        entity_type="playbook_run",
        entity_id=run.run_uuid,
        new_value=value,
    )


async def check_shuffle_outcome(run_uuid: str, node_id: str, user: User) -> Tuple[str, str]:
    """Check one block's Shuffle run in Shuffle and settle it when Shuffle's record can (module docstring): ``(decision,
    message)``, ``decision`` one of ``ok``, ``failed``, ``unchanged``.

    Refused, in order, before Shuffle is asked: someone who can't see the run (404), a cancelled or failed run (409), no
    recovery basis (404), an unknown block (404), not a Shuffle block (409), one still running or finishing here (409),
    one whose outcome is settled (409), one that never recorded its run's start or a dry run's (409), one whose own data
    shows a final, partly done run (409 ``RECORD_FINAL_PARTIAL``), another endpoint mode than the run's (409), no access
    to the run's customer now (404), a launcher whose account is gone (409), a check of the same block already under way
    (409) or one that reached Shuffle under ``CHECK_COOLDOWN_SECONDS`` ago (409 ``CHECKED_MOMENTS_AGO``), the block
    settled meanwhile (409, read again once the check is claimed), then the customer's Shuffle (not set up, shared with
    another customer: its ``ShuffleError`` is raised for the route to answer; mapped to another org since the run: 409),
    and another check's read still holding the process's slot (409 ``OUTCOME_READS_BUSY``). The message of a settled
    check says what the block's failure path does and, for an interrupted run, what resuming the rest of it did.

    SB-7: a for-each Shuffle block (a read run once per item) is refused right after the Shuffle-block check (409
    ``FOREACH_NOT_CHECKABLE``): a read never "may have run", so there is nothing to settle; its items' runs are recorded
    only so an analyst can find them in Shuffle, and the block is run again rather than settled."""
    loaded, basis = await _recovery_gate(run_uuid, user)
    run = loaded["run"]
    if run.status == "cancelled":
        raise _refuse(409, S.OUTCOME_RUN_CANCELLED)
    if run.status == "failed":
        raise _refuse(409, S.OUTCOME_RUN_FAILED)
    if basis is None:
        raise _refuse(404, "Run not found")
    node = next((n for n in loaded["nodes"] if n.node_id == node_id), None)
    if node is None:
        raise _refuse(404, "Node not found")
    if node.node_type not in S.SHUFFLE_TYPES:
        raise _refuse(409, S.NOT_A_SHUFFLE_BLOCK)
    early = node.data if isinstance(node.data, dict) else {}
    if S.SHUFFLE_ITEM_RUNS_KEY in early or ("results" in early and "count" in early):
        # SB-7: a for-each Shuffle block only reads: settled for the whole block, never per item, and never from here.
        raise _refuse(409, S.FOREACH_NOT_CHECKABLE)
    if node.status == "running" or node_is_busy(run_uuid, node_id):
        raise _refuse(409, S.OUTCOME_STILL_FINISHING)
    data = node.data if isinstance(node.data, dict) else {}
    if not S.outcome_open(node.status, data):
        raise _refuse(409, S.OUTCOME_ALREADY_SETTLED)
    record = S.parse_start_record(data)
    if getattr(run, "dry_run", False) or record is None:
        raise _refuse(409, S.NO_EXECUTION_RECORDED)
    if S.final_partial(node.error, data):
        raise _refuse(409, S.RECORD_FINAL_PARTIAL)
    mismatch = mode_mismatch(run)
    if mismatch:
        raise _refuse(409, mismatch)
    if not await _customer_access(user, run.customer_code):
        raise _refuse(404, "Run not found")
    await load_launcher(run)  # 409 LAUNCHER_INACTIVE: nobody could resume what this would reopen
    key = (run_uuid, node_id)
    if key in _IN_FLIGHT:
        raise _refuse(409, S.OUTCOME_BUSY)
    if _cooling(key):
        raise _refuse(409, S.CHECKED_MOMENTS_AGO)
    _IN_FLIGHT.add(key)
    try:
        # Read the block again now the check is claimed: another check (in another process too) may have settled it
        # between the first read and the claim.
        fresh = await runs.load_node_run(run_uuid, node_id)
        if fresh is None or (fresh.status, int(fresh.attempt or 0), fresh.error) != (node.status, int(node.attempt or 0), node.error):
            raise _refuse(409, S.OUTCOME_ALREADY_SETTLED)
        fresh_data = fresh.data if isinstance(fresh.data, dict) else {}
        if not S.outcome_open(fresh.status, fresh_data):
            raise _refuse(409, S.OUTCOME_ALREADY_SETTLED)
        if S.final_partial(fresh.error, fresh_data):
            raise _refuse(409, S.RECORD_FINAL_PARTIAL)
        return await _check(run, loaded["nodes"], fresh, record, basis, user, key)
    finally:
        _IN_FLIGHT.discard(key)


async def _check(
    run: Any,
    nodes: Any,
    node: Any,
    record: Dict[str, Any],
    basis: str,
    user: User,
    key: Tuple[str, str],
) -> Tuple[str, str]:
    target = await shuffle_approval._target(run.customer_code, runs.AsyncSessionLocal)  # its session closed before Shuffle
    try:
        decision, rec = await shuffle_blocks.read_recorded_outcome(target, record)
    except shuffle_blocks.OrgChanged:
        raise _refuse(409, S.OUTCOME_ORG_CHANGED) from None
    except shuffle_blocks.ReadsBusy:
        raise _refuse(409, S.OUTCOME_READS_BUSY) from None
    except ShuffleError as exc:
        if exc.kind in SETUP_KINDS:
            raise
        decision, rec = "unknown", None
    # Shuffle was asked: the next check of this block waits CHECK_COOLDOWN_SECONDS. A refusal above asked nothing.
    _remember(key)
    audit_value: Dict[str, Any] = {
        "node_id": node.node_id,
        "node_type": node.node_type,
        "execution_id": record["execution_id"],
        "shuffle_status": rec.status if rec is not None else None,
        "steps": len(rec.steps) if rec is not None else 0,
        "previous_status": node.status,
        "basis": basis,
    }
    if decision not in ("ok", "failed") or rec is None:
        final = decision == "partial" and rec is not None
        if final:
            # Final and only partly done: no later check can settle it, so it is noted and no longer offered.
            note = {"final": True, "shuffle_status": rec.status, "checked_by": user.username, "checked_at": now_utc().isoformat()}
            await runs.note_shuffle_check(node.id, node.status, int(node.attempt or 0), node.error, note)
        # SB-15: a record still WAITING at a User Input step says so (it is ``unknown`` to the outcome rules).
        waiting = decision == "unknown" and rec is not None and rec.status == S.WAITING_STATUS
        unchanged = {"decision": "unchanged", "final": final, "previous_run_status": run.status, "reopened": False, "waiting": waiting}
        await _audit(user, run, {**audit_value, **unchanged})
        return "unchanged", UNCHANGED_MESSAGES["waiting"] if waiting else UNCHANGED_MESSAGES.get(decision, S.CANT_TELL_YET)
    result = shuffle_blocks.outcome_result(decision, record, rec, user.username, now_utc().isoformat(), node.status, node.data)
    values = {"status": result.status, "summary": result.summary or "", "error": result.error, "data": result.data}
    previous_run_status = await runs.settle_shuffle_outcome_row(run, node.id, node.status, int(node.attempt or 0), values, node.error)
    if previous_run_status is None:
        raise _refuse(409, S.OUTCOME_ALREADY_SETTLED)
    prepared: Optional[Dict[str, Any]] = None
    if previous_run_status == "interrupted":
        # As Settle does: the run leaves 'interrupted' through the guarded claim, its other interrupted blocks prepared
        # exactly as Resume prepares them (reads run again, changes re-queued, writes still wait for a person).
        busy, held = await recovery_holds(run, nodes)
        for _ in range(_SETTLE_RESUME_ATTEMPTS):
            prepared = await runs.resume_run_rows(run, busy - {node.node_id}, set(held))
            if prepared is not None:
                break
            await runs.mark_run_running(run.run_uuid)
            if await runs.load_run_status(run.run_uuid) != "interrupted":
                break
    await _audit(
        user,
        run,
        {
            **audit_value,
            "decision": decision,
            "previous_run_status": previous_run_status,
            "reopened": previous_run_status == "completed",
            "resumed": prepared,
        },
    )
    if prepared is not None:
        await _audit(
            user,
            run,
            {
                "basis": basis,
                "via": "shuffle_outcome",
                "settled_node_id": node.node_id,
                "previous_status": "interrupted",
                "dry_run": bool(run.dry_run),
                **prepared,
            },
            action="playbook.resume",
        )
    logger.info(f"Response Builder run {run.run_uuid} block {node.node_id} settled '{decision}' from Shuffle's record")
    # The downstream is judged again as the launcher (single flight): CF-7's paths, CF-8's defaults; changes only queue.
    _schedule(_resume_after_decision(run))
    text = S.OUTCOME_SETTLED_OK if decision == "ok" else failed_text(run, node.node_id)
    return decision, with_resume(text, prepared)
