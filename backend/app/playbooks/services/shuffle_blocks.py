"""What a Shuffle block does when it runs (SH1): an app action through CoPilot's one-step helper workflow, or one of
the customer's own workflows.

Order, for both: the run's customer (never one a request names) and the caller's access to it; that customer's Shuffle
org; the action or workflow looked up in the catalogue and **read again from Shuffle now** (the app's hints; the
workflow and its apps' hints, since a workflow is editable in Shuffle), **refused when Shuffle marks it riskier than the
block's type** (the browser's choice of type is never trusted); the arguments checked; then the run. A change block is
only ever run here by its approver (the engine queues it); under ``PLAYBOOKS_SIMULATE_ENDPOINTS`` it is simulated and
nothing reaches Shuffle's run. A dry run never reaches this module.

Time: everything before the run is sent (the checks, the helper, a run slot) must fit in ``SHUFFLE_SETUP_SECONDS``,
else nothing is sent (``NOT_SENT_TIMEOUT`` / ``BUSY``). Then execute, and read ``/streams/results`` every
``POLL_SECONDS`` until the run ends or ``SHUFFLE_RUN_TIMEOUT`` passes (Shuffle's own state can hang). The engine's limit
(``SHUFFLE_BLOCK_TIMEOUT``) covers all of it, so the block always settles itself. A write or change whose start or end
CoPilot couldn't see is ``interrupted`` with ``may_have_run`` (R17/R18 settle it); a read is an error. Shuffle's
app-run limit is ``HARD_LIMIT``, never retried; SB-4: any other 429 on execute is ``RATE_LIMITED``, an error (not sent,
never ``interrupted``). Every error is a fixed text (``domain.shuffle``); after a run started,
its error carries the execution id and the steps. The output (``result``) is Shuffle's, scrubbed of anything
secret-looking and (SB-13, ``domain.shuffle.scrub_secrets``) of the key, the org id, the run's authorization, the
whole argument CoPilot sent and any of its values under a secret-named key (never the analyst's own inputs, which later
blocks read), its steps' labels and apps too, inline, per item of a for-each and once approved alike; and always
untrusted.

CF-B1: a run Shuffle calls finished, with every step a success, can still be a refusal: Shuffle's OpenAPI-generated apps
(IRIS, TheHive, Microsoft Teams, Outlook, OpenCTI) return a vendor's 4xx/5xx as a SUCCESS step whose result is
``{"success": false, "status": 404, ...}``. Such a step (``domain.shuffle.refused_steps``) makes the block an error with
a fixed text naming the app and the plain-integer HTTP code (``vendor_refused_text``; never the vendor's wording), with
the execution id, the steps (the refusing ones marked ``refused`` and reading ``APP ERROR``, Shuffle's word kept as
``shuffle_status``), ``refused_steps`` and the first refusing step's scrubbed result. A helper action's refusal never
carries ``may_have_run`` (its one step is the action, and the app said no); a write or change workflow's does, as a
failed step's does, since its other steps ran. Branching on failure (CF item 7) is what will let a
Decision react to it; until then the run's later blocks see an errored block.

SB-2: a read or write workflow (run inline, with no approval) is refused before anything is sent when an argument
fetched data fills reaches a destination in its steps (an http ``url``, a mail's ``to``: ``WORKFLOW_DEST_UNTRUSTED``),
when its whole argument or another step's output reaches one and any argument is fetched data
(``WORKFLOW_ALL_ARGS_TO_DEST``; both ``domain.shuffle.destination_refusal``), or when a fetched value holding a quote or
backslash sits inside a JSON parameter (``WORKFLOW_JSON_UNSAFE_VALUE``, ``json_breakout_refusal``), judged on the
workflow as read from Shuffle now. The refusal's data names the input (``arg.<key>``, ``execution_argument``), never a
value. No value is logged.

SB-1: a customer whose Shuffle org is shared with another customer gets nothing run (``_tenant``: ``SHARED_ORG``, before
any Shuffle call; SB-14: also one with sub-organizations, once Shuffle's ``getinfo`` says so). Under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` an action runs on the org's Shuffle Cloud runner unless
the block names one (``resolve_environment`` → ``environment_for``), and a workflow never runs (``SHARED_ORG_WORKFLOWS``).

SB-3: the moment Shuffle confirms a run started, its start record (``domain.shuffle.start_record``: the execution and
workflow ids, the org as ``org_ref``, the block's kind and risk, the action or workflow, when; never the run's
authorization) goes onto the block's row (``runs.record_shuffle_start``, through ``NodeContext.node_ref``) and into the
data of every result after that start that isn't a success, so a block a restart, a timeout or a failure left as "may
have run" can be settled later from Shuffle's own record of the run (``read_recorded_outcome`` then ``outcome_result``,
``services.shuffle_outcome``). A read block's run that times out or is cancelled is stopped in Shuffle too (``_abort``,
once, detached); a write or change never is.

SB-7: a Shuffle read block run once per item of a for-each runs each item through all of the above (the engine sends the
items one after another), and records each item's run on the block's row under the item's index
(``NodeContext.item_index``, ``runs.record_shuffle_start(item=...)``); an item's read that times out or is cancelled is
stopped in Shuffle like a single read's.

SB-12: the block's DB session is closed by ``_tenant`` as soon as the customer, the caller's access and the org are
resolved, for the action, workflow and datastore runners alike (inline, per for-each item, and an approved change),
before anything is asked of Shuffle and before any wait.

SB-15: a run Shuffle parks at a User Input step (the execution's own status ``WAITING``, ``domain.shuffle.WAITING_STATUS``;
a step reading ``WAITING`` under an executing run keeps polling) ends the polling at once, with no deadline wait, and the
run slot is released. A write or change is ``interrupted`` with ``RUN_WAITING_INPUT``, the execution id, the steps seen,
``may_have_run`` (the steps before the input ran; the rest runs once someone answers in Shuffle) and ``shuffle_waiting``;
it is never aborted. Its downstream waits (deferred, as behind any interrupted block, never CF-7's "may have run" skip),
its run is ``interrupted``, SB-3's check in Shuffle settles it once the run is answered and final (and resumes the run),
and R18 offers only Skip (``domain.shuffle.waiting_for_input``): a Re-run or a resume never starts a second execution
while the first still waits. A read is an ``error`` with ``RUN_WAITING_INPUT_READ`` and ``shuffle_stopped_at_input``
(not waiting: Shuffle is asked once to stop it, ``abort_requested``, as for a read that timed out).

SB-16: a workflow block whose run ended well also carries ``step_results``: each step's own result, under a key made
from its label in the definition read before the run (``domain.shuffle.step_key_map``; the approved one for a change),
parsed and scrubbed exactly as ``result`` is, cut at ``STEP_RESULT_BYTES`` a step and bounded per block
(``STEP_RESULTS_BYTES``, ``STEP_RESULTS_ITEM_BYTES`` per for-each item), with ``step_results_truncated`` when anything was
cut or left out; never a step's parameters or the run's authorization, and untrusted like the rest of the output. It is
computed off the event loop after the run slot is released. An action block, a simulated change, a waiting, failed or
refused run and a block settled from Shuffle's record carry none.
"""
from __future__ import annotations

import asyncio
import copy
import time
import weakref
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple
from typing import Union

from loguru import logger

from app.playbooks.domain import shuffle as S
from app.playbooks.domain.errors import exception_chain_names
from app.playbooks.domain.nodes import NodeContext
from app.playbooks.domain.nodes import NodeResult
from app.playbooks.domain.nodes import simulate_endpoints
from app.playbooks.services import shuffle_catalogue as C
from app.playbooks.services.shuffle_client import SHARED_KINDS
from app.playbooks.services.shuffle_client import ReadSlotBusy
from app.playbooks.services.shuffle_client import ShuffleClient
from app.playbooks.services.shuffle_client import ShuffleError
from app.playbooks.services.shuffle_client import ShuffleTarget
from app.playbooks.services.shuffle_client import check_org_family
from app.playbooks.services.shuffle_client import holding_read_slot
from app.playbooks.services.shuffle_client import read_cap
from app.playbooks.services.shuffle_client import read_slot
from app.playbooks.services.shuffle_client import require_unshared
from app.playbooks.services.shuffle_client import resolve_target
from app.playbooks.services.shuffle_client import run_slot
from app.playbooks.services.shuffle_client import shared_kind
from app.time_utils import now_utc

#: How many results reads in a row may fail before the run is judged lost.
MAX_POLL_FAILURES = 5

#: Held weakly: a lock lives as long as someone holds or waits for it, so it is never dropped under a holder (two runs
#: of one action could otherwise both create its helper).
_HELPER_LOCKS: "weakref.WeakValueDictionary[Tuple[str, str, int], asyncio.Lock]" = weakref.WeakValueDictionary()


class _Tampered(Exception):
    """A helper that isn't what CoPilot made."""


def _error(text: str, data: Optional[Dict[str, Any]] = None) -> NodeResult:
    return NodeResult("", "", "error", error=text, data=data)


def _maybe_ran(text: str, extra: Dict[str, Any]) -> NodeResult:
    """A write or change whose outcome CoPilot couldn't see: it may have run (R17/R18 settle it)."""
    return NodeResult(
        "",
        "",
        "interrupted",
        summary="The Shuffle run's outcome is unknown",
        error=text,
        data={"may_have_run": True, **extra},
    )


def _waiting(execution_id: str, steps: list) -> NodeResult:
    """SB-15: a write or change whose Shuffle run is parked at a User Input step nobody answered: ``interrupted`` (its
    earlier steps ran, the rest runs once someone answers in Shuffle), flagged ``SHUFFLE_WAITING_KEY``."""
    return NodeResult(
        "",
        "",
        "interrupted",
        summary=S.WAITING_INPUT_SUMMARY,
        error=S.RUN_WAITING_INPUT,
        data={"may_have_run": True, "execution_id": execution_id, "steps": list(steps or []), S.SHUFFLE_WAITING_KEY: True},
    )


def _changes(risk: str) -> bool:
    return risk in ("write", "change")


def _left(deadline: float) -> float:
    return max(0.0, deadline - time.monotonic())


async def _tenant(ctx: NodeContext) -> Tuple[Optional[ShuffleTarget], Optional[NodeResult]]:
    """The run's customer's Shuffle target, once the caller's access to that customer is checked.

    SB-12: these two calls are a Shuffle block's only reads of ``ctx.session``. Once the target (plain values) is
    resolved the session is closed, so its pooled connection is never held through the run-slot wait, the setup, the
    execute and the poll (up to ``SHUFFLE_SETUP_SECONDS`` plus the run timeout). The block's later writes (its SB-3 start
    record, the helper's audit row) and the engine's saves use sessions of their own; the engine's ``async with``
    closing it again is harmless. A close that fails here is logged and ignored (nothing has been sent yet). A runner that
    needs the database after this must open a short session of its own, as ``runs.record_shuffle_start`` does.

    SB-14: once the session is closed, whether the org has sub-organizations is checked (``check_org_family``,
    ``strict``: a verdict at most ``FAMILY_TTL_SECONDS`` old, else Shuffle is asked). One with them gets nothing run
    (``SHARED_ORG``; ``shared`` under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``), and one Shuffle can't tell about is
    refused with ``ORG_FAMILY_UNKNOWN`` before anything is sent, for every Shuffle block (actions, workflows, the
    datastore, recent runs)."""
    from app.middleware.customer_access import customer_access_handler

    if not ctx.customer_code:
        return None, _error(S.NEEDS_CUSTOMER)
    if not await customer_access_handler.check_customer_access(ctx.user, ctx.customer_code, ctx.session):
        return None, _error(S.NO_ACCESS)
    try:
        target = await resolve_target(ctx.session, ctx.customer_code)
    except ShuffleError as exc:
        return None, _error(str(exc))
    if ctx.session is not None:
        try:
            await ctx.session.close()
        except Exception as exc:
            # Nothing has been sent to Shuffle yet, and the engine's own ``async with`` closes the session again (and
            # counts a failure there as before): a failed early close must never fail the block, nor read as "may have
            # run" on a change that was never sent.
            logger.warning(f"Response Builder could not close a Shuffle block's session early ({exception_chain_names(exc)})")
    try:
        target = await check_org_family(target, "strict")
    except ShuffleError as exc:
        return None, _error(str(exc))
    return target, None


def _arg_inputs(inputs: Dict[str, Any]) -> Dict[str, Any]:
    return {k[len(S.ARG_PREFIX) :]: v for k, v in inputs.items() if isinstance(k, str) and k.startswith(S.ARG_PREFIX)}


def _helper_lock(org_id: str, digest: str) -> asyncio.Lock:
    key = (org_id, digest, id(asyncio.get_running_loop()))
    lock = _HELPER_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _HELPER_LOCKS[key] = lock
    return lock


async def _audit_helper(ctx: NodeContext, workflow_id: str, app: str, action: str) -> None:
    try:
        from app.audit.services.audit import record_audit_event

        await record_audit_event(
            action="playbook.shuffle_helper_create",
            actor_user_id=getattr(ctx.user, "id", None),
            actor_username=getattr(ctx.user, "username", None),
            customer_code=ctx.customer_code,
            entity_type="shuffle_workflow",
            entity_id=workflow_id,
            new_value={"app": app, "action": action},
        )
    except Exception as exc:  # best effort: the helper exists either way
        logger.warning(f"Response Builder could not audit a Shuffle helper's creation ({type(exc).__name__})")


async def _save_helper(client: ShuffleClient, workflow_id: str, base: Dict[str, Any], name: str, step: Dict[str, Any]) -> None:
    workflow = copy.deepcopy(base)
    workflow.update(
        {"name": name, "description": S.HELPER_DESCRIPTION, "actions": [step], "start": step["id"], "triggers": [], "branches": []},
    )
    await client.save_workflow(workflow_id, workflow)


async def ensure_helper(
    target: ShuffleTarget,
    app: "C.AppInfo",
    info: "C.ActionInfo",
    credential_id: str,
    environment: str,
) -> Tuple[str, bool]:
    """``(workflow id, created)`` of this action's helper workflow in the customer's org, created once and found again
    by its name (which carries ``environment``, the runner CoPilot chose: the block's own, else ``environment_for``).
    One edited in Shuffle raises ``_Tampered`` (the block reads ``TAMPERED``): never run, changed or deleted by CoPilot.
    One left empty by a save that failed after its create is saved again. A save that fails right after the create
    deletes what was created (best effort)."""
    digest = S.helper_digest(target.org_id, app.app_id, app.version, info.name, credential_id, info.params, environment)
    name = S.helper_name(app.name, info.name, digest)

    def step() -> Dict[str, Any]:
        return S.build_helper_action(
            info.template,
            app_id=app.app_id,
            app_name=app.name,
            app_version=app.version,
            action=info.name,
            credential_id=credential_id,
            exposed=info.params,
            environment=environment,
        )

    lock = _helper_lock(target.org_id, digest)
    async with lock:
        async with ShuffleClient(target) as client:
            existing = [w for w in await client.list_workflows() if w.get("name") == name]
            if existing:
                wid = existing[0].get("id")
                if len(existing) != 1 or not isinstance(wid, str):
                    raise _Tampered()
                full = await client.get_workflow(wid)
                if S.helper_unfinished(full):
                    await _save_helper(client, wid, full, name, step())
                    return wid, True
                if not S.helper_matches(
                    full,
                    app_id=app.app_id,
                    action=info.name,
                    credential_id=credential_id,
                    exposed=info.params,
                    template=info.template,
                    environment=environment,
                ):
                    raise _Tampered()
                return wid, False
            created = await client.create_workflow(name, S.HELPER_DESCRIPTION)
            wid = created["id"]
            try:
                await _save_helper(client, wid, created, name, step())
            except ShuffleError:
                try:
                    await client.delete_helper(wid)
                except ShuffleError:
                    logger.warning("Response Builder could not delete a Shuffle helper whose save failed; the next run saves it again")
                raise
    return wid, True


def _after_start(risk: str, execution_id: str, steps: Optional[list] = None) -> Dict[str, Any]:
    """What a block's error carries once its run started: the execution id and the steps seen (and, for a write or
    change, that it may have run)."""
    out: Dict[str, Any] = {"execution_id": execution_id, "steps": list(steps or [])}
    if _changes(risk):
        out["may_have_run"] = True
    return out


#: SB-3: the detached "stop this run" calls a read block sends Shuffle (strong references: asyncio keeps only weak ones).
_ABORT_TASKS: Set[asyncio.Task] = set()
#: SB-3: how long the abort call may take.
ABORT_SECONDS = 10.0
#: SB-3: how long recording a run's start may hold the block.
RECORD_SECONDS = 5.0
#: SB-3: how long reading Shuffle's record of a run may take.
RECORD_READ_SECONDS = 30.0


async def _abort(target: ShuffleTarget, workflow_id: str, execution_id: str) -> None:
    """Ask Shuffle to stop a read block's run (best effort; a failure is logged by its kind or class only)."""
    try:
        async with asyncio.timeout(ABORT_SECONDS):
            async with ShuffleClient(target) as client:
                await client.abort_execution(workflow_id, execution_id)
    except ShuffleError as exc:
        logger.warning(f"Response Builder could not ask Shuffle to stop a read block's run ({exc.kind})")
    except Exception as exc:
        logger.warning(f"Response Builder could not ask Shuffle to stop a read block's run ({type(exc).__name__})")


def _spawn_abort(target: ShuffleTarget, workflow_id: str, execution_id: str) -> None:
    task = asyncio.get_running_loop().create_task(_abort(target, workflow_id, execution_id))
    _ABORT_TASKS.add(task)
    task.add_done_callback(_ABORT_TASKS.discard)


async def _record_start(node_ref: Tuple[str, str], record: Dict[str, Any], item: Optional[int] = None) -> None:
    """Write the run's start record on the block's row (``runs.record_shuffle_start``; SB-7: under its for-each item's
    index when ``item`` is one), within ``RECORD_SECONDS``; a failure is logged by class only and never fails the
    block."""
    from app.playbooks.services import runs

    try:
        async with asyncio.timeout(RECORD_SECONDS):
            await runs.record_shuffle_start(node_ref[0], node_ref[1], record, item=item)
    except Exception as exc:
        logger.warning(f"Response Builder could not record a Shuffle run's start ({type(exc).__name__})")


async def _execute_and_wait(
    target: ShuffleTarget,
    workflow_id: str,
    argument: str,
    risk: str,
    expected_step: Optional[Tuple[str, str]],
    send_by: float,
    *,
    node_ref: Optional[Tuple[str, str]] = None,
    kind: str = "action",
    base: Optional[Dict[str, Any]] = None,
    item: Optional[int] = None,
    step_keys: Optional[Dict[str, Tuple[str, bool]]] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[NodeResult]]:
    """``_run_and_poll``, then SB-3: a block whose run started and that did not end well carries the run's start record
    (``SHUFFLE_RUN_KEY``) in its data, whatever made it fail, so it can be checked in Shuffle later. A block refused
    before anything was sent carries none, and a run that ended well is returned exactly as before. SB-16:
    ``step_keys`` (a workflow block's, ``domain.shuffle.step_key_map``) adds each step's own result to a run that ended
    well."""
    started: Dict[str, Any] = {}
    output, failed = await _run_and_poll(
        target,
        workflow_id,
        argument,
        risk,
        expected_step,
        send_by,
        started=started,
        node_ref=node_ref,
        kind=kind,
        base=base or {},
        item=item,
        step_keys=step_keys,
    )
    record = started.get("record")
    if failed is not None and record is not None:
        failed.data = {**(failed.data if isinstance(failed.data, dict) else {}), S.SHUFFLE_RUN_KEY: dict(record)}
    return output, failed


async def _run_and_poll(
    target: ShuffleTarget,
    workflow_id: str,
    argument: str,
    risk: str,
    expected_step: Optional[Tuple[str, str]],
    send_by: float,
    *,
    started: Dict[str, Any],
    node_ref: Optional[Tuple[str, str]],
    kind: str,
    base: Dict[str, Any],
    item: Optional[int] = None,
    step_keys: Optional[Dict[str, Tuple[str, bool]]] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[NodeResult]]:
    """Take one of the org's run slots (by ``send_by``, else ``BUSY``: nothing sent), execute and poll. ``(output,
    None)`` when the run ended well, else ``(None, the block's result)``. ``expected_step`` ``(app name, action)``: the
    run must have run exactly that one step (a helper).

    SB-3: once Shuffle confirms the run started, its start record goes into ``started['record']`` and, with
    ``node_ref``, onto the block's row at once (``runs.record_shuffle_start``; SB-7: under ``item``, a for-each item's
    index). A **read** block whose run times out, or
    whose task is cancelled (a run cancel, the engine's time limit) while it runs, asks Shuffle once to stop that
    execution (detached, best effort); a write or change never does: its run may have to be judged by a person.

    SB-15: an execution whose status reads ``WAITING`` (a User Input step) ends the polling at once: a write or change
    is ``interrupted`` with ``RUN_WAITING_INPUT`` and ``SHUFFLE_WAITING_KEY`` (``may_have_run``, never aborted), a read an
    ``error`` with ``RUN_WAITING_INPUT_READ`` and ``SHUFFLE_STOPPED_AT_INPUT_KEY`` (aborted once); both carry the
    execution id and the steps seen, scrubbed like every other result.

    SB-16: with ``step_keys`` (a workflow block), a run that ended well also carries ``step_results``: each step's own
    result under its key, scrubbed like ``result`` and bounded (``STEP_RESULTS_ITEM_BYTES`` for a for-each item, else
    ``STEP_RESULTS_BYTES``), worked out off the event loop once the run slot is released."""
    slot = run_slot(target.org_id)
    if slot.locked():
        try:
            async with asyncio.timeout(_left(send_by)):
                await slot.acquire()
        except TimeoutError:
            return None, _error(S.BUSY)
    else:
        await slot.acquire()
    try:
        async with ShuffleClient(target) as client:
            try:
                execution_id, authorization = await client.execute(workflow_id, argument)
            except ShuffleError as exc:
                # Definite refusals, never sent: SB-4's ``rate_limited`` (a 429) too, so a write or change fails plainly.
                if exc.kind in ("limit", "rate_limited", "refused", "key_rejected", "not_found"):
                    return None, _error(str(exc))
                if _changes(risk):
                    return None, _maybe_ran(S.SEND_UNCONFIRMED, {})
                return None, _error(str(exc))
            # SH3: a run that started: the org's runs aren't refused now (the client cleared its own memory of a refused
            # run; this drops a getinfo verdict that said they were).
            C.forget_usage(target)
            # SB-13: every result of this run is scrubbed of the key, the org id, its authorization, its whole argument
            # and any argument value under a secret-named key; never of the analyst's own inputs (an IP, a hash, a host),
            # which later blocks read and the block's inputs already show (``every_value=False``).
            secrets = S.scrub_secrets(S.target_secrets(target), authorization, argument, every_value=False)
            # SB-3: the run is recorded the moment it is known to have started (the authorization is never part of it).
            record = S.start_record(execution_id, workflow_id, target.org_id, kind, risk, base, now_utc().isoformat())
            started["record"] = record
            aborted = False

            def abort_once() -> bool:
                nonlocal aborted
                if risk != "read" or aborted:
                    return False
                aborted = True
                _spawn_abort(target, workflow_id, execution_id)
                return True

            # The run's deadline starts with the run, before its start is recorded: recording never eats into the margin
            # ``SHUFFLE_BLOCK_TIMEOUT`` keeps for the final read.
            deadline = time.monotonic() + float(S.SHUFFLE_RUN_TIMEOUT)
            try:
                if node_ref is not None:
                    await (_record_start(node_ref, record) if item is None else _record_start(node_ref, record, item))
                failures = 0
                stream: Optional[Dict[str, Any]] = None
                while True:
                    try:
                        stream = await client.results(execution_id, authorization)
                        failures = 0
                    except ShuffleError:
                        failures += 1
                        stream = None
                        if failures >= MAX_POLL_FAILURES:
                            if _changes(risk):
                                return None, _maybe_ran(S.RUN_TIMEOUT_MAY_HAVE_RUN, {"execution_id": execution_id, "steps": []})
                            return None, _error(S.UNREACHABLE, _after_start(risk, execution_id))
                    polled = str(stream.get("status") or "").upper() if stream is not None else ""
                    if polled == S.WAITING_STATUS:
                        # SB-15: parked at a User Input step nobody answered: stop waiting now (no deadline wait). A read
                        # is asked to stop in Shuffle; a write or change never is (a person answers it there), and waits
                        # interrupted for SB-3's check or R18's Skip.
                        steps = S.parse_result(stream, secrets)[1]
                        if risk == "read":
                            data = {**_after_start(risk, execution_id, steps), S.SHUFFLE_STOPPED_AT_INPUT_KEY: True}
                            if abort_once():
                                data["abort_requested"] = True
                            return None, _error(S.RUN_WAITING_INPUT_READ, data)
                        return None, _waiting(execution_id, steps)
                    if polled in S.POLL_STOP_STATUSES:
                        break
                    if time.monotonic() >= deadline:
                        steps = S.parse_result(stream, secrets)[1] if stream is not None else []
                        if _changes(risk):
                            seen = {"execution_id": execution_id, "steps": steps, "timed_out": True}
                            return None, _maybe_ran(S.RUN_TIMEOUT_MAY_HAVE_RUN, seen)
                        data = {**_after_start(risk, execution_id, steps), "timed_out": True}
                        if abort_once():
                            data["abort_requested"] = True  # SB-3: Shuffle was asked to stop it (a read only)
                        return None, _error(S.RUN_TIMEOUT, data)
                    await asyncio.sleep(max(0.0, float(S.POLL_SECONDS)))
            except asyncio.CancelledError:
                # SB-3: a run cancel or the engine's time limit stopped a read block mid-run: Shuffle is asked to stop it
                # too, so it stops spending app runs. Never a write or change (``abort_once``).
                abort_once()
                raise
    finally:
        slot.release()
    status, steps, result, truncated = S.parse_result(stream, secrets)
    if status != "FINISHED":
        return None, _error(S.RUN_FAILED, _after_start(risk, execution_id, steps))
    rows = S.step_rows(stream)
    if expected_step is not None:
        _app_name, action = expected_step
        if len(rows) != 1 or rows[0]["name"] != action or rows[0]["label"] != S.HELPER_STEP_LABEL:
            return None, _error(S.UNEXPECTED_STEPS, _after_start(risk, execution_id, steps))
    # A helper's one step must succeed; a workflow's steps may be skipped (a branch not taken), never fail.
    if any(r["status"] not in ("SUCCESS", "SKIPPED") for r in rows) or (expected_step is not None and rows[0]["status"] != "SUCCESS"):
        return None, _error(S.STEP_FAILED, _after_start(risk, execution_id, steps))
    # CF-B1: a step Shuffle calls a success whose result says the app refused (an OpenAPI app's vendor 4xx/5xx comes
    # back as ``{"success": false, "status": 404}``): the block errors with a fixed text naming the app and the code,
    # and keeps the run's id, its steps (each refusing one marked) and the first refusing step's result for the analyst.
    # A refusing step reads ``APP ERROR`` (with its code), Shuffle's own word kept as ``shuffle_status``, so the step
    # list never shows a success beside the error. A helper action's one step is the action: the app said no, nothing
    # ran, never "may have run". A write or change workflow's other steps did run (an alert raised, a message sent
    # before the refused step): it may have run, as when one of its steps fails.
    refused = S.refused_steps(stream, secrets)
    if refused:
        first = refused[0]
        app_name = expected_step[0] if expected_step is not None else first["app"]
        marked = [dict(step) for step in steps]
        for refusal in refused:
            if refusal["index"] < len(marked):
                code = refusal["http_status"]
                marked[refusal["index"]].update(
                    {
                        "status": S.APP_ERROR_STATUS + (f" (HTTP {code})" if code is not None else ""),
                        "shuffle_status": marked[refusal["index"]].get("status", ""),
                        "refused": True,
                        "http_status": code,
                    },
                )
        res_obj, cut = S.result_object(first["raw"], secrets)
        data: Dict[str, Any] = (
            _after_start(risk, execution_id, marked) if expected_step is None else {"execution_id": execution_id, "steps": marked}
        )
        data.update(
            {
                "refused_steps": [{k: r[k] for k in ("index", "label", "app", "http_status")} for r in refused],
                "result": res_obj,
                "vendor_refused": True,
            },
        )
        if cut:
            data["result_truncated"] = True
        return None, _error(S.vendor_refused_text(app_name, first["http_status"], workflow=expected_step is None), data)
    output: Dict[str, Any] = {"status": status, "execution_id": execution_id, "result": result, "steps": steps}
    if truncated:
        output["result_truncated"] = True
    if step_keys is not None:
        # SB-16: each step's own result (pure Python, after the run slot was released), bounded per block.
        budget = S.STEP_RESULTS_ITEM_BYTES if item is not None else S.STEP_RESULTS_BYTES
        by_key, cut = await asyncio.to_thread(S.step_results, stream, secrets, step_keys, budget, S.target_secrets(target))
        output["step_results"] = by_key
        if cut:
            output["step_results_truncated"] = True
    return output, None


def _ok(summary: str, base: Dict[str, Any], output: Dict[str, Any]) -> NodeResult:
    return NodeResult(
        "",
        "",
        "ok",
        summary=S.clean(summary, 300),
        data={
            "status": output["status"],
            "execution_id": output["execution_id"],
            **base,
            "result": output["result"],
            **({"result_truncated": True} if output.get("result_truncated") else {}),
            "steps": output["steps"],
            **({"step_results": output["step_results"]} if "step_results" in output else {}),
            **({"step_results_truncated": True} if output.get("step_results_truncated") else {}),
        },
    )


def _simulated(summary: str, base: Dict[str, Any]) -> NodeResult:
    return NodeResult(
        "",
        "",
        "ok",
        summary=summary,
        data={"status": "SIMULATED", "execution_id": "", **base, "result": {}, "steps": [], "simulated": True},
    )


_Prepared = Tuple["C.AppInfo", "C.ActionInfo", str, str, str]


async def resolve_environment(target: ShuffleTarget, app_id: str, named: Any) -> Tuple[Optional[str], Optional[str]]:
    """SH3: ``(runner, None)`` an action runs on, or ``(None, fixed error)``: a named runner must be one of the org's,
    not archived (read now); with none named, ``environment_for`` (the runner the org's workflows use most for the app,
    else its default, else ``Cloud``)."""
    name = str(named or "").strip() if isinstance(named, str) else ""
    if named is not None and not isinstance(named, str):
        return None, S.ENVIRONMENT_UNKNOWN
    try:
        if name:
            if name not in {e.get("name") for e in await C.load_environments(target, refresh=True)}:
                return None, S.ENVIRONMENT_UNKNOWN
            return name, None
        return await C.environment_for(target, app_id), None
    except ShuffleError as exc:
        return None, str(exc)


async def _prepare_action(
    target: ShuffleTarget,
    inputs: Dict[str, Any],
    declared_risk: str,
    pin: Optional[Dict[str, Any]] = None,
) -> Union[NodeResult, _Prepared]:
    """The action's checks (its catalogue entry, its arguments and credential, then its risk read from Shuffle now, then
    its runner): ``(app, action, execution argument, credential id, environment)`` or the block's refusal.

    SH3: an approved change block (``pin``, what its approver approved) runs from the action as Shuffle has it now, not
    the catalogue cache (``read_action_state``: its app version, inputs, hints and the org's credentials), and only when
    that is exactly what was approved: the same organization, app, action, version, title, risk, hints, inputs, credential
    and label, and runner (``domain.shuffle.snapshot_diff`` against a snapshot built now). Anything else is
    ``CHANGED_SINCE_APPROVAL`` and nothing is created or sent."""
    app_id = str(inputs.get("app_id") or "").strip()
    action = str(inputs.get("action") or "").strip()
    if target.shared and inputs.get(S.CATEGORY_REF_INPUT) is not None:
        # SB-22: a block resolved from ``category:`` on an org that is (now) shared: its per-category choice is never read.
        # Shared only because Shuffle couldn't say whether it has sub-organizations: SB-14's retryable text instead.
        return _error(S.ORG_FAMILY_UNKNOWN if shared_kind(target) == "family_unknown" else S.SHARED_ORG_CATEGORY)
    try:
        catalogue = await C.load_catalogue(target)
    except ShuffleError as exc:
        return _error(str(exc))
    app = catalogue.apps.get(app_id)
    if app is not None and app.actions_error:
        return _error(S.CATALOGUE_UNREAD)
    # SB-25: the app is listed but its actions weren't read (the catalogue may be re-read between launch and run). An
    # approved block (``pin``) reads the app and action from Shuffle now anyway, so only an unapproved one is refused.
    unread = app is not None and app.actions_unread
    if unread and pin is None:
        return _error(S.CATALOGUE_ACTIONS_UNREAD)
    info = None if unread else catalogue.action(app_id, action)
    if app is None or (info is None and not unread):
        return _error(S.UNKNOWN_ACTION)
    if info is not None and S.weaker(declared_risk, info.risk):
        return _error(S.risk_refusal(info.risk))
    listed_risk = info.risk if info is not None else None
    if pin is not None:
        # SH7b: a block resolved from ``category:`` + ``label:`` runs only while that still resolves to this app and action.
        ref = inputs.get(S.CATEGORY_REF_INPUT)
        if ref is not None and not isinstance(ref, str):
            return _error(S.CHANGED_SINCE_APPROVAL)
        try:
            state = await C.read_action_state(target, app.app_id, info.name if info is not None else action, category_ref=ref)
        except ShuffleError as exc:
            return _error(str(exc))
        if state is None:
            return _error(S.CHANGED_SINCE_APPROVAL_CATEGORY if ref is not None else S.CHANGED_SINCE_APPROVAL)
        app, info = state
        if listed_risk is None:
            listed_risk = info.risk  # SB-25: an unread app's action: its risk as Shuffle has it now
    json_args, ok = S.parse_json_object(inputs.get("arguments"))
    if not ok:
        return _error(S.ARGS_NOT_OBJECT)
    argument, problem = S.build_execution_argument(json_args, _arg_inputs(inputs), info.params, info.required, info.defaults)
    if problem is not None:
        return _error(problem)
    credential_id, problem = C.credential_for(app, inputs.get("credential_id"), shared=target.shared)
    if problem is not None or credential_id is None:
        return _error(problem or S.CREDENTIAL_INVALID)
    if pin is not None:
        now: Optional[str] = info.risk  # read from Shuffle just now
    else:
        try:
            now = await C.fresh_action_risk(target, app.app_id, info.name)
        except ShuffleError as exc:
            return _error(str(exc))
    if now is None:
        return _error(S.UNKNOWN_ACTION)
    required = S.worst([listed_risk, now])
    if S.weaker(declared_risk, required):
        return _error(S.risk_refusal(required))
    environment, problem = await resolve_environment(target, app.app_id, inputs.get("environment"))
    if problem is not None or environment is None:
        return _error(problem or S.ENVIRONMENT_UNKNOWN)
    if pin is not None and not _matches_pin(pin, target, app, info, credential_id, environment, inputs.get("environment")):
        # SH3: not what was approved (another org, version, inputs, hints, credential or runner): nothing is sent.
        return _error(S.CHANGED_SINCE_APPROVAL)
    return app, info, argument or "", credential_id, environment


def _matches_pin(
    pin: Dict[str, Any],
    target: ShuffleTarget,
    app: "C.AppInfo",
    info: "C.ActionInfo",
    credential_id: str,
    environment: str,
    named: Any,
) -> bool:
    """Whether the action as it would run now is exactly the approved snapshot ``pin`` (nothing compared is dropped)."""
    now = S.action_snapshot(
        org_id=target.org_id,
        app_id=app.app_id,
        app_name=app.name,
        app_version=app.version,
        action=info.name,
        action_title=info.title,
        risk=info.risk,
        hints=info.hints,
        input_schema=info.input_schema,
        required=info.required,
        credential_id=credential_id,
        credential_label=C.credential_label(app, credential_id),
        environment=environment,
        environment_chosen=bool(str(named or "").strip()) if isinstance(named, str) else False,
        now_iso="",
    )
    code, diff = S.snapshot_diff(pin, now)
    return code is None and not diff


def _pin_of(ctx: NodeContext, kind: str) -> Optional[Dict[str, Any]]:
    """SH3: what an approved change block was approved against (``None`` outside an approval, or a row queued before)."""
    pin = getattr(ctx, "approved_snapshot", None)
    return pin if isinstance(pin, dict) and pin.get("kind") == kind and not pin.get("unavailable") else None


async def run_action(ctx: NodeContext, inputs: Dict[str, Any], declared_risk: str) -> NodeResult:
    """Run a Shuffle app action (``shuffle_action_<risk>``)."""
    send_by = time.monotonic() + float(S.SHUFFLE_SETUP_SECONDS)
    if not str(inputs.get("app_id") or "").strip() or not str(inputs.get("action") or "").strip():
        return _error(S.NO_APP_OR_ACTION)
    target, refusal = await _tenant(ctx)
    if refusal is not None:
        return refusal
    try:
        async with asyncio.timeout(_left(send_by)):
            prepared = await _prepare_action(target, inputs, declared_risk, _pin_of(ctx, S.SNAPSHOT_KIND_ACTION))
    except TimeoutError:
        return _error(S.NOT_SENT_TIMEOUT)
    if isinstance(prepared, NodeResult):
        return prepared
    app, info, argument, credential_id, environment = prepared
    base = {"app_id": app.app_id, "app": app.name, "action": info.name}
    if declared_risk == "change" and simulate_endpoints():
        return _simulated(f"{info.name} on {app.name} via Shuffle (SIMULATED)", base)
    try:
        async with asyncio.timeout(_left(send_by)):
            workflow_id, created = await ensure_helper(target, app, info, credential_id, environment)
    except TimeoutError:
        return _error(S.NOT_SENT_TIMEOUT)
    except _Tampered:
        return _error(S.TAMPERED)
    except ShuffleError as exc:
        return _error(str(exc))
    if created:
        await _audit_helper(ctx, workflow_id, app.name, info.name)
    output, failed = await _execute_and_wait(
        target,
        workflow_id,
        argument,
        declared_risk,
        (app.name, info.name),
        send_by,
        node_ref=getattr(ctx, "node_ref", None),
        kind="action",
        base=base,
        item=getattr(ctx, "item_index", None),
    )
    if failed is not None:
        return failed
    return _ok(f"{info.name} on {app.name} via Shuffle: {output['status']}", base, output)


async def _prepare_workflow(
    target: ShuffleTarget,
    workflow_id: str,
    inputs: Dict[str, Any],
    declared_risk: str,
    pin: Optional[Dict[str, Any]] = None,
    *,
    untrusted: Optional[FrozenSet[str]] = None,
) -> Union[NodeResult, Tuple["C.WorkflowInfo", str, Dict[str, Tuple[str, bool]]]]:
    """The workflow's checks (listed for this customer, its argument, then the workflow and its apps' hints read from
    Shuffle now; an approved one must still be the definition it was approved as, ``pin``): ``(workflow, execution
    argument, step keys)`` or the block's refusal. SB-2: ``untrusted`` (the block's input names bound to fetched data;
    ``None``: unknown, read as all) may not reach a destination of a read or write workflow (``_destination_refusal``).
    SB-16: the step keys (``domain.shuffle.step_key_map``) come from the definition just read, once every check passed
    (for an approved change, the approved definition)."""
    try:
        listed = await C.load_workflows(target)
    except ShuffleError as exc:
        return _error(str(exc))
    info = listed.workflows.get(workflow_id)
    if info is None:
        return _error(S.UNKNOWN_WORKFLOW)
    if info.unchecked:
        return _error(S.CATALOGUE_UNREAD)
    if S.weaker(declared_risk, info.risk):
        return _error(S.risk_refusal(info.risk))
    # The argument: the JSON object (written, or bound to another block's output) with every ``arg.<key>`` on top; what
    # is sent is CoPilot's own JSON of exactly that checked object.
    parsed, ok = S.parse_json_object(inputs.get("execution_argument"))
    if not ok or parsed is None:
        return _error(S.ARGS_NOT_OBJECT)
    merged = {**parsed, **_arg_inputs(inputs)}
    argument, problem = S.build_workflow_argument(merged)
    if problem is not None:
        return _error(problem)
    try:
        catalogue = await C.load_catalogue(target)
        state = await C.read_workflow_state(target, info.id, catalogue)
    except ShuffleError as exc:
        return _error(str(exc))
    if state is None:
        return _error(S.UNKNOWN_WORKFLOW)
    required = S.worst([info.risk, state["risk"]])
    if S.weaker(declared_risk, required):
        return _error(S.risk_refusal(required))
    if pin is not None and (
        pin.get("org_ref") != S.org_ref(target.org_id)
        or pin.get("workflow_id") != info.id
        or pin.get("workflow_definition") != state["digest"]
    ):
        # SH3: another organization, or edited in Shuffle after it was approved: nothing is sent.
        return _error(S.CHANGED_SINCE_APPROVAL)
    if declared_risk in ("read", "write"):
        refused = _destination_refusal(state, inputs, merged, untrusted)
        if refused is not None:
            text, input_name = refused
            return _error(text, {"input": input_name} if input_name else None)
    return info, argument or "", S.step_key_map(state["workflow"], S.target_secrets(target))


def _destination_refusal(
    state: Dict[str, Any],
    inputs: Dict[str, Any],
    merged: Dict[str, Any],
    untrusted: Optional[FrozenSet[str]],
) -> Optional[Tuple[str, Optional[str]]]:
    """SB-2: ``(fixed text, input name)`` when fetched data would choose where a read or write workflow sends data: an
    untrusted ``arg.<key>`` (or the whole untrusted argument) that its steps put into a destination, any untrusted
    argument when the whole argument or another step's output reaches one, or an untrusted value holding a quote that
    they put inside a JSON parameter; else ``None``. The input is a block input's name (``arg.<key>`` as the graph names
    it, ``execution_argument``), ``None`` for the block itself: never a value, nor a key read from a bound argument. A
    change block never reaches here (its approval refused every fetched argument)."""
    flow = state.get("dataflow")
    if not isinstance(flow, S.WorkflowDataflow):
        flow = S.workflow_dataflow(state.get("workflow"))
    if untrusted is None:
        keys: Optional[List[str]] = None
        whole = True
    else:
        keys = S.untrusted_arg_keys(untrusted)
        whole = "execution_argument" in untrusted
    refusal = S.destination_refusal(flow, keys, whole)
    if refusal is not None:
        return refusal.text, refusal.input
    by_arg = _arg_inputs(inputs)
    tainted = {
        key: value
        for key, value in merged.items()
        if untrusted is None or (f"{S.ARG_PREFIX}{key}" in untrusted if key in by_arg else whole)
    }
    hit = S.json_breakout_refusal(flow, tainted)
    if hit is None:
        return None
    key = hit[len(S.ARG_PREFIX) :]
    named = hit if key in by_arg and S.ARG_INPUT.fullmatch(hit) else "execution_argument"
    return S.WORKFLOW_JSON_UNSAFE_VALUE, named


async def run_workflow(ctx: NodeContext, inputs: Dict[str, Any], declared_risk: str) -> NodeResult:
    """Run one of the customer's Shuffle workflows (``shuffle_workflow_<risk>``)."""
    send_by = time.monotonic() + float(S.SHUFFLE_SETUP_SECONDS)
    workflow_id = str(inputs.get("workflow_id") or "").strip()
    if not workflow_id:
        return _error(S.NO_WORKFLOW)
    target, refusal = await _tenant(ctx)
    if refusal is not None:
        return refusal
    if target.shared:
        # SB-1: a shared org (only under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``): its workflows are never run.
        return _error(S.SHARED_ORG_WORKFLOWS)
    try:
        async with asyncio.timeout(_left(send_by)):
            prepared = await _prepare_workflow(
                target,
                workflow_id,
                inputs,
                declared_risk,
                _pin_of(ctx, S.SNAPSHOT_KIND_WORKFLOW),
                untrusted=ctx.untrusted_inputs,
            )
    except TimeoutError:
        return _error(S.NOT_SENT_TIMEOUT)
    if isinstance(prepared, NodeResult):
        return prepared
    info, argument, step_keys = prepared
    base = {"workflow_id": info.id, "workflow_name": info.name}
    if declared_risk == "change" and simulate_endpoints():
        return _simulated(f"Shuffle workflow {info.name} (SIMULATED)", base)
    output, failed = await _execute_and_wait(
        target,
        info.id,
        argument,
        declared_risk,
        None,
        send_by,
        node_ref=getattr(ctx, "node_ref", None),
        kind="workflow",
        base=base,
        item=getattr(ctx, "item_index", None),
        step_keys=step_keys,
    )
    if failed is not None:
        return failed
    return _ok(f"Shuffle workflow {info.name}: {output['status']}", base, output)


# --- SB-3: settling a block that may have run from Shuffle's own record of its run ----------------------------------


class OrgChanged(Exception):
    """The run's customer is mapped to another Shuffle org than the one the run started in: CoPilot won't read it."""


#: SB-3: reads of Shuffle's records allowed at once per organization per event loop (each parses up to
#: ``RECORD_TOTAL_CAP`` of JSON on the loop); SB-23: at most ``RECORD_READS_IN_PROCESS`` across every org, so one
#: customer's slow Shuffle never makes another's check busy. Held weakly, as ``run_slot``'s are.
RECORD_READS_AT_ONCE = 1
RECORD_READS_IN_PROCESS = 4
#: SB-3: how long a check waits for another check's read before it is refused (``OUTCOME_READS_BUSY``).
RECORD_SLOT_WAIT_SECONDS = 10.0
#: SB-23: the record reads' kind of read slot (``shuffle_client.read_slot``), never SB-6's listing slots.
_RECORD_KIND = "record"


class ReadsBusy(Exception):
    """Another check held the org's (or the process's) Shuffle record reads for ``RECORD_SLOT_WAIT_SECONDS``: nothing
    was asked."""


def _record_slot(target: ShuffleTarget) -> asyncio.Semaphore:
    """The record-read slot of ``target``'s org on this event loop (``RECORD_READS_AT_ONCE``), held weakly."""
    return read_slot(_RECORD_KIND, target, RECORD_READS_AT_ONCE)


def _record_cap() -> asyncio.Semaphore:
    """The process's cap on record reads on this event loop (``RECORD_READS_IN_PROCESS``), held weakly."""
    return read_cap(_RECORD_KIND, RECORD_READS_IN_PROCESS)


async def read_recorded_outcome(target: ShuffleTarget, record: Dict[str, Any]) -> Tuple[str, Optional[S.ExecutionRecord]]:
    """How Shuffle's record of a block's run settles it: ``(ok | failed | partial | unknown | not_found, the record
    read)`` (``domain.shuffle.recorded_outcome``; ``not_found``: no such execution of this org and workflow in the pages
    read). SB-1: a shared org raises ``ShuffleError`` (``require_unshared('data')``), and an org other than the run's
    (``org_ref``) raises ``OrgChanged``, both before Shuffle is asked. One read at a time per org (``RECORD_READS_AT_ONCE``)
    and at most ``RECORD_READS_IN_PROCESS`` in the process (SB-23; ``ReadsBusy`` after ``RECORD_SLOT_WAIT_SECONDS``,
    nothing asked). Any other failure to read
    it (Shuffle's errors, ``RECORD_READ_SECONDS``) is ``unknown``: nothing changes. A GET only: nothing is executed,
    aborted or changed in Shuffle."""
    require_unshared(target, "data")
    if S.org_ref(target.org_id) != record.get("org_ref"):
        raise OrgChanged()
    try:
        async with holding_read_slot(
            _RECORD_KIND,
            target,
            per_org=RECORD_READS_AT_ONCE,
            in_process=RECORD_READS_IN_PROCESS,
            wait=RECORD_SLOT_WAIT_SECONDS,
        ):
            try:
                async with asyncio.timeout(RECORD_READ_SECONDS):
                    async with ShuffleClient(target) as client:
                        rec = await client.execution_record(record["workflow_id"], record["execution_id"])
            except ShuffleError as exc:
                if exc.kind in SHARED_KINDS:
                    raise
                return "unknown", None
            except TimeoutError:
                logger.warning("Response Builder could not read a Shuffle run's record in time")
                return "unknown", None
    except ReadSlotBusy:
        raise ReadsBusy() from None
    if rec is None:
        return "not_found", None
    expected = record.get("action") if record.get("kind") == "action" else None
    return S.recorded_outcome(rec, expected), rec


def outcome_result(
    decision: str,
    record: Dict[str, Any],
    rec: S.ExecutionRecord,
    by: str,
    now_iso: str,
    previous_status: str,
    prior_data: Any,
) -> NodeResult:
    """The block's result once Shuffle's record settled it (``decision``: ``ok`` or ``failed``). ``ok`` reads as a
    finished run does (``_ok``: its status, scrubbed result and steps, the summary marked as read from Shuffle's record);
    ``failed`` is an ``error`` (``RECORDED_FAILED``) WITHOUT ``may_have_run``, so CF-7's failure path runs. Both keep the
    start record, an earlier attempt's ``requeued`` note, and ``SHUFFLE_OUTCOME_KEY``: who checked, when, what Shuffle
    said and the block's status before. Pure."""
    prior = prior_data if isinstance(prior_data, dict) else {}
    outcome = {"checked_by": by, "checked_at": now_iso, "shuffle_status": rec.status, "previous_status": previous_status}
    extra: Dict[str, Any] = {S.SHUFFLE_RUN_KEY: dict(record), S.SHUFFLE_OUTCOME_KEY: outcome}
    if isinstance(prior.get("requeued"), dict):
        extra["requeued"] = prior["requeued"]
    if decision == "ok":
        if record.get("kind") == "action":
            base = {"app_id": record.get("app_id", ""), "app": record.get("app", ""), "action": record.get("action", "")}
            summary = f"{base['action']} on {base['app']} via Shuffle: {rec.status}"
        else:
            base = {"workflow_id": record["workflow_id"], "workflow_name": record.get("workflow_name", "")}
            summary = f"Shuffle workflow {base['workflow_name']}: {rec.status}"
        summary = S.clean(summary, 300 - len(S.OUTCOME_OK_SUFFIX)) + S.OUTCOME_OK_SUFFIX
        output: Dict[str, Any] = {"status": rec.status, "execution_id": record["execution_id"], "result": rec.result, "steps": rec.steps}
        if rec.truncated:
            output["result_truncated"] = True
        res = _ok(summary, base, output)
        res.data = {**(res.data or {}), **extra}
        return res
    data = {"execution_id": record["execution_id"], "steps": list(rec.steps), **extra}
    return NodeResult("", "", "error", summary="", error=S.RECORDED_FAILED, data=data)
