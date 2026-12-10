"""Exact approvals for Shuffle change blocks (SH3).

A Shuffle change block (``shuffle_action_change`` / ``shuffle_workflow_change``) has no host, so R15's host snapshot
says nothing about it. Instead, when the block is queued for approval, what it would run is read from the run's
customer's Shuffle org and stored as the node's ``target_snapshot`` (``capture_snapshot``): for an action its app,
version, title, risk and the four hints, a digest of its inputs, its credential and the runner; for a workflow its
name, a digest of its definition and its steps with their risks (``domain.shuffle.action_snapshot`` /
``workflow_snapshot``). Nothing secret is stored: no key, no Shuffle org id (``org_ref`` is a digest), no argument or
parameter value.

At approval (``judge_approval``, called by the executor's approval decision before the claim) the same is read again,
with the run's customer's org:

- gone, no longer offered, its credential or named runner gone, another org, or now riskier than the block's type:
  ``target_changed`` (never acknowledgeable; nothing runs);
- anything else that differs: the diff, which the approver acknowledges like R15's host drift, except that the
  fingerprint is required (``acknowledge_drift`` + ``drift_fingerprint``: the executor refuses an acknowledgement
  without it, so what was reviewed is what runs); a snapshot that couldn't be taken at queue time (``{kind,
  unavailable: true}``, or R15's ``{unavailable: true}`` on a row queued before SH3) is the ``baseline`` diff, which also
  names every field of what will run now (``domain.shuffle.snapshot_baseline_values``), so the fingerprint binds to it;
- Shuffle can't be read (or not within ``JUDGE_SECONDS``), or no Shuffle org is mapped to the run's customer any more:
  ``shuffle_check_failed`` (409, a fixed text; retryable, never acknowledgeable). Never approved blind.
- SB-1: the run's customer's org is shared with another customer now (``shuffle_client.resolve_target``), or the block is
  a workflow on a shared org CoPilot may use for apps only: ``shuffle_org_shared`` (409, a fixed text; the block keeps
  waiting, so it can be denied or withdrawn, and approving again works once the org is no longer shared). A row queued
  with a NULL snapshot is checked for this too.
- SB-4: the org's app runs are known used up (``shuffle_catalogue.runs_known_blocked``: Shuffle refused a run for its
  app-run limit lately, or a cached getinfo verdict says so; memory only): ``shuffle_runs_blocked`` (409, a fixed text),
  checked after the shared check and before Shuffle is read, so nothing is claimed or spent and the block keeps waiting
  (Deny and Withdraw still work; approving again works once Shuffle accepts runs). A NULL snapshot is checked too.
- SB-14: an org with sub-organizations is shared (``shuffle_client.check_org_family``, ``strict``, in ``_target``):
  ``shuffle_org_shared`` as above. When Shuffle can't say whether it has any (and no verdict of the last
  ``FAMILY_TTL_SECONDS`` does): ``shuffle_check_failed`` with ``ORG_FAMILY_UNKNOWN`` (409, retryable), a NULL
  snapshot included: nothing is approved while the org is unconfirmed.

The executor runs this only for an approver who may decide: after the mode, cap, expiry and role checks, the
self-approval check and the approver's access to the run's customer (403 otherwise, before Shuffle is asked).

What the approver approved is handed to the runner (``NodeContext.approved_snapshot``): it reads the action from Shuffle
again and refuses to send it unless it is exactly the approved snapshot (org, app, action, version, hints, inputs,
credential, runner), or a workflow unless its org, id and definition are the approved ones (``shuffle_blocks``). A row
whose ``target_snapshot`` is NULL (queued before R11 wrote one) skips this, like R15's NULL rule; the runner still
checks the risk itself.

SB-5: a Shuffle datastore delete (``shuffle_datastore_delete``) is judged the same way, against the entry it would delete:
its org (``org_ref``), key and category (identity: another is ``target_changed``) and a digest of its value (drift the
approver acknowledges, the scrubbed preview shown; ``domain.shuffle.datastore_snapshot``), read by
``shuffle_datastore.datastore_now``. A shared org is ``shuffle_org_shared``; SB-4's run-limit check doesn't apply (the
datastore uses no app run).
"""
from __future__ import annotations

import asyncio
from typing import Any
from typing import Callable
from typing import Dict
from typing import Optional
from typing import Tuple

from loguru import logger

from app.playbooks.domain import shuffle as S
from app.playbooks.services import shuffle_catalogue as C
from app.playbooks.services import shuffle_client
from app.playbooks.services.shuffle_client import ShuffleTarget
from app.time_utils import now_utc

#: The most a queue-time snapshot may take (seconds); past it the snapshot is recorded as unavailable.
CAPTURE_SECONDS = 30.0
#: The most an approval's Shuffle check may take (seconds; under nginx's 60 s); past it the approval is refused.
JUDGE_SECONDS = 40.0
#: The refusal code when Shuffle can't be read at approval (retryable; never acknowledgeable).
CHECK_FAILED_CODE = "shuffle_check_failed"
#: SB-1: the refusal code when the run's customer's Shuffle org is shared with another customer (409; the block keeps
#: waiting, so Deny and Withdraw still work, and the same approval goes through once the org is no longer shared).
SHARED_CODE = S.SHARED_ORG_CODE
#: SB-4: the refusal code while the org's app runs are known used up (409; retryable, the block keeps waiting).
RUNS_BLOCKED_CODE = S.RUNS_BLOCKED_CODE


class _RunsBlocked(Exception):
    """SB-4: raised by ``_now`` when the org's app runs are known used up (``judge_approval`` turns it into a 409)."""


class _SharedCategory(Exception):
    """SB-22: raised by ``_now`` for an action block resolved from ``category:`` on an org that is shared now (under
    ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``): its per-category choice is never read, and nothing in Shuffle changed, so
    ``judge_approval`` refuses it as SB-1's shared refusal (the block keeps waiting), never as ``target_changed``."""


def _refuse_shared_category(target: ShuffleTarget, node_type: Any, pending: Any) -> None:
    """SB-22: before Shuffle is read, an action block holding a ``category_ref`` on a shared org: ``_SharedCategory``, or
    ``ShuffleError("family_unknown")`` when the org is shared only because Shuffle couldn't say whether it has
    sub-organizations (retryable). A no-op for any other block or org."""
    if not getattr(target, "shared", False) or snapshot_kind(node_type) != S.SNAPSHOT_KIND_ACTION:
        return
    if not isinstance(pending, dict) or pending.get(S.CATEGORY_REF_INPUT) is None:
        return
    if shuffle_client.shared_kind(target) == "family_unknown":
        raise shuffle_client.ShuffleError("family_unknown")
    raise _SharedCategory()


def snapshot_kind(node_type: Any) -> str:
    if node_type in S.SHUFFLE_DATASTORE_TYPES:
        return S.SNAPSHOT_KIND_DATASTORE
    return S.SNAPSHOT_KIND_WORKFLOW if node_type in S.SHUFFLE_WORKFLOW_TYPES else S.SNAPSHOT_KIND_ACTION


def _now_iso() -> str:
    return now_utc().isoformat()


async def _target(customer_code: Optional[str], factory: Callable[[], Any]) -> ShuffleTarget:
    """The run's customer's Shuffle target. The session is closed before Shuffle is asked (tests replace this). SB-14:
    then whether its org has sub-organizations (``check_org_family``, ``strict``)."""
    async with factory() as session:
        target = await shuffle_client.resolve_target(session, customer_code)
    return await shuffle_client.check_org_family(target, "strict")


async def _action_now(target: ShuffleTarget, pending: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The action's snapshot as Shuffle has it now; ``None`` when it is gone (the app or action, its credential, or a
    named runner). Raises ``ShuffleError`` when Shuffle can't be read."""
    app_id = str(pending.get("app_id") or "").strip()
    action = str(pending.get("action") or "").strip()
    if not app_id or not action:
        return None
    # SH7b: a block resolved from ``category:`` + ``label:`` is resolved again now; a different app or action is gone.
    ref = pending.get(S.CATEGORY_REF_INPUT)
    category_ref = ref if isinstance(ref, str) else None
    if ref is not None and category_ref is None:
        return None
    split = S.split_category_ref(category_ref) if category_ref is not None else None
    if category_ref is not None and split is None:
        return None
    state = await C.read_action_state(target, app_id, action, category_ref=category_ref)
    if state is None:
        return None
    app, info = state
    credential_id, problem = C.credential_for(app, pending.get("credential_id"), shared=target.shared)
    if problem is not None or credential_id is None:
        return None
    named = pending.get("environment")
    if named is not None and not isinstance(named, str):
        return None
    name = (named or "").strip()
    if name:
        if name not in {e.get("name") for e in await C.load_environments(target, refresh=True)}:
            return None
        environment, chosen = name, True
    else:
        environment, chosen = await C.environment_for(target, app.app_id), False
    return S.action_snapshot(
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
        environment_chosen=chosen,
        now_iso=_now_iso(),
        category=S.category_display(*split) if split is not None else None,
    )


async def _workflow_now(target: ShuffleTarget, pending: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The workflow's snapshot as Shuffle has it now; ``None`` when it is no longer one of the customer's. Raises
    ``ShuffleError`` when Shuffle can't be read."""
    workflow_id = str(pending.get("workflow_id") or "").strip()
    if not workflow_id:
        return None
    state = await C.read_workflow_state(target, workflow_id, await C.load_catalogue(target))
    if state is None:
        return None
    return S.workflow_snapshot(
        org_id=target.org_id,
        workflow_id=workflow_id,
        workflow=state["workflow"],
        risk=state["risk"],
        steps=state["steps"],
        definition=state["digest"],
        now_iso=_now_iso(),
        dataflow=state.get("dataflow"),
    )


async def _now(
    customer_code: Optional[str],
    node_type: str,
    pending: Dict[str, Any],
    factory: Callable[[], Any],
    *,
    refuse_runs_blocked: bool = False,
) -> Optional[Dict[str, Any]]:
    target = await _target(customer_code, factory)
    if snapshot_kind(node_type) == S.SNAPSHOT_KIND_DATASTORE:
        # SB-5: the entry a delete would remove (SB-1's shared refusal inside; no app run, so no SB-4 check).
        from app.playbooks.services import shuffle_datastore

        return await shuffle_datastore.datastore_now(target, pending)
    is_workflow = snapshot_kind(node_type) == S.SNAPSHOT_KIND_WORKFLOW
    if is_workflow:
        shuffle_client.require_unshared(target, "workflows")  # SB-1: never read on a shared org
    _refuse_shared_category(target, node_type, pending)  # SB-22: before anything of Shuffle is read
    if refuse_runs_blocked and C.runs_known_blocked(target):
        raise _RunsBlocked()  # SB-4: after the shared check, before Shuffle is read
    if is_workflow:
        return await _workflow_now(target, pending)
    return await _action_now(target, pending)


def _datastore_refusal(exc: BaseException) -> Optional[str]:
    """SB-5: the fixed reason in a ``shuffle_datastore.DatastoreRefused``, else ``None``."""
    from app.playbooks.services import shuffle_datastore

    return exc.text if isinstance(exc, shuffle_datastore.DatastoreRefused) else None


async def capture_snapshot(
    customer_code: Optional[str],
    node_type: str,
    pending: Any,
    factory: Callable[[], Any],
) -> Dict[str, Any]:
    """The block's snapshot as it is queued (the node's ``target_snapshot``). Never raises: Shuffle unreadable, too
    slow (``CAPTURE_SECONDS``) or the target already gone is ``{kind, unavailable: true}`` (approval then asks the
    approver to acknowledge the missing baseline, or refuses a target that is gone)."""
    kind = snapshot_kind(node_type)
    try:
        async with asyncio.timeout(CAPTURE_SECONDS):
            now = await _now(customer_code, node_type, dict(pending or {}), factory)
    except Exception as exc:
        refused = _datastore_refusal(exc)
        if refused is not None:
            # SB-5: a delete CoPilot would never run (its key, category or Shuffle id): the engine refuses it, unqueued.
            return {"kind": kind, "unavailable": True, "refused": refused}
        logger.warning(f"Response Builder could not record a Shuffle block's state as it was queued ({type(exc).__name__})")
        return {"kind": kind, "unavailable": True}
    if now is None:
        return {"kind": kind, "unavailable": True}
    return now


async def judge_approval(
    customer_code: Optional[str],
    node_type: str,
    pending: Any,
    raw_snapshot: Optional[Dict[str, Any]],
    factory: Callable[[], Any],
    *,
    refuse_runs_blocked: bool = True,
) -> Tuple[Dict[str, Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Read the block's target from Shuffle now and compare it with its queue-time snapshot: ``(diff, now)``, the
    drift the approver must acknowledge (empty: none) and what is approved (the runner's pin). Raises the executor's
    ``ApprovalRefused``: ``target_changed`` (gone, another org, riskier than the block) or ``shuffle_check_failed``
    (409: Shuffle couldn't be read in ``JUDGE_SECONDS``, or the customer has no Shuffle org now); SB-1's
    ``shuffle_org_shared`` (SB-22: with ``SHARED_ORG_CATEGORY`` for a ``category:`` block on an org shared now) and SB-4's
    ``shuffle_runs_blocked`` (409, the block keeps waiting). A NULL
    ``raw_snapshot`` is ``({}, None)``: not judged. A snapshot recorded as unavailable is the ``baseline`` diff plus
    every field as read now. ``refuse_runs_blocked=False`` skips SB-4's check: the executor passes it for a run under
    simulated endpoint actions, whose Shuffle change block never sends a run (``shuffle_blocks``' ``_simulated``)."""
    from app.playbooks.services.executor import BASELINE_FIELD
    from app.playbooks.services.executor import CLOSE_HINT
    from app.playbooks.services.executor import ApprovalRefused

    if raw_snapshot is None:
        # SB-1: not judged, but never approved for a shared org (any other failure to tell keeps the R11 NULL rule).
        try:
            async with asyncio.timeout(JUDGE_SECONDS):
                target = await _target(customer_code, factory)
            null_kind = snapshot_kind(node_type)
            if null_kind == S.SNAPSHOT_KIND_WORKFLOW:
                shuffle_client.require_unshared(target, "workflows")
            elif null_kind == S.SNAPSHOT_KIND_DATASTORE:
                shuffle_client.require_unshared(target, "data")  # SB-5
            _refuse_shared_category(target, node_type, pending)  # SB-22
            # SB-4: memory only; a datastore delete uses no app run.
            blocked = refuse_runs_blocked and null_kind != S.SNAPSHOT_KIND_DATASTORE and C.runs_known_blocked(target)
        except _SharedCategory:
            raise ApprovalRefused(409, SHARED_CODE, f"{S.SHARED_ORG_CATEGORY}. {CLOSE_HINT}") from None
        except shuffle_client.ShuffleError as exc:
            if exc.kind in shuffle_client.SHARED_KINDS:
                raise ApprovalRefused(409, SHARED_CODE, f"{exc}. {CLOSE_HINT}") from None
            if exc.kind == "family_unknown":
                # SB-14: never approved while the org's sub-organizations are unconfirmed (retryable).
                raise ApprovalRefused(409, CHECK_FAILED_CODE, S.ORG_FAMILY_UNKNOWN) from None
            blocked = False
        except Exception as exc:
            logger.warning(f"Response Builder could not resolve a Shuffle block's org for its approval ({type(exc).__name__})")
            blocked = False
        if blocked:
            raise ApprovalRefused(409, RUNS_BLOCKED_CODE, S.RUNS_BLOCKED_NOT_APPROVED)
        return {}, None
    kind = snapshot_kind(node_type)
    failed = {S.SNAPSHOT_KIND_WORKFLOW: S.CHECK_FAILED_WORKFLOW, S.SNAPSHOT_KIND_DATASTORE: S.CHECK_FAILED_DATASTORE}.get(
        kind,
        S.CHECK_FAILED_ACTION,
    )
    gone = {S.SNAPSHOT_KIND_WORKFLOW: S.TARGET_GONE_WORKFLOW, S.SNAPSHOT_KIND_DATASTORE: S.TARGET_GONE_DATASTORE}.get(
        kind,
        S.TARGET_GONE_ACTION,
    )
    if kind == S.SNAPSHOT_KIND_ACTION and isinstance(pending, dict) and S.CATEGORY_REF_INPUT in pending:
        gone = S.TARGET_GONE_CATEGORY  # SH7b: the category's chosen tool, or its action for the label, may be what moved
    try:
        async with asyncio.timeout(JUDGE_SECONDS):
            now = await _now(customer_code, node_type, dict(pending or {}), factory, refuse_runs_blocked=refuse_runs_blocked)
    except _RunsBlocked:
        # SB-4: the org's app runs are known used up: nothing is approved or spent; the block keeps waiting.
        raise ApprovalRefused(409, RUNS_BLOCKED_CODE, S.RUNS_BLOCKED_NOT_APPROVED) from None
    except _SharedCategory:
        # SB-22: the org is shared now and the block names a category: its per-category choice is never read. Nothing
        # changed in Shuffle, so this is SB-1's shared refusal (the block keeps waiting), not ``target_changed``.
        raise ApprovalRefused(409, SHARED_CODE, f"{S.SHARED_ORG_CATEGORY}. {CLOSE_HINT}") from None
    except shuffle_client.ShuffleError as exc:
        if exc.kind in shuffle_client.SHARED_KINDS:
            # SB-1: the org is shared with another customer now (or this is a workflow on one CoPilot may use for apps
            # only): nothing is approved; the block keeps waiting.
            raise ApprovalRefused(409, SHARED_CODE, f"{exc}. {CLOSE_HINT}") from None
        if exc.kind == "family_unknown":
            # SB-14: Shuffle couldn't say whether the org has sub-organizations: nothing is approved (retryable).
            raise ApprovalRefused(409, CHECK_FAILED_CODE, S.ORG_FAMILY_UNKNOWN) from None
        logger.warning(f"Response Builder could not read a Shuffle block's target for its approval ({exc.kind})")
        raise ApprovalRefused(409, CHECK_FAILED_CODE, failed) from None
    except Exception as exc:
        refused = _datastore_refusal(exc)
        if refused is not None:
            # SB-5: a delete whose key or category CoPilot never deletes (queued before the engine refused them).
            raise ApprovalRefused(409, "target_changed", f"{refused}. {CLOSE_HINT}") from None
        logger.warning(f"Response Builder could not read a Shuffle block's target for its approval ({type(exc).__name__})")
        raise ApprovalRefused(409, CHECK_FAILED_CODE, failed) from None
    if now is None or S.weaker(S.risk_of_block_type(node_type), now.get("risk")):
        raise ApprovalRefused(409, "target_changed", f"{gone} {CLOSE_HINT}")
    if not isinstance(raw_snapshot, dict) or raw_snapshot.get("unavailable") is True or raw_snapshot.get("kind") not in S.SNAPSHOT_KINDS:
        return {BASELINE_FIELD: {"queued": "not recorded", "now": "recorded at approval"}, **S.snapshot_baseline_values(now)}, now
    code, diff = S.snapshot_diff(raw_snapshot, now)
    if code == "target_changed":
        raise ApprovalRefused(409, "target_changed", f"{gone} {CLOSE_HINT}", diff=diff)
    return diff, now
