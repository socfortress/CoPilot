"""The Shuffle datastore blocks (SB-5): read, write and delete one key of the run's customer's Shuffle organization's
datastore, straight through Shuffle's cache API (``shuffle_client.datastore_*``): no app run, no helper workflow.

Order, for each: the key, category and value checked first (``domain.shuffle``: a key and category of plain characters, a
write or delete only in ``copilot`` / ``copilot_<name>``, a bounded value with no control characters, template syntax
or secret); then the run's customer (never one a request names) and the caller's access to it, that customer's org
(``resolve_target``; SB-1: a shared org is refused before anything is sent); then Shuffle. Nothing is sent when a check
refuses. A dry run never reaches this module.

- **Read**: in its ``mode``, one key (``found``, its value, ``value_json`` for a JSON object that fits, when it was
  edited), or a category's keys (one page of ``DATASTORE_LIST_TOP``, never followed; ``total`` and ``more``). A key that
  resolves to nothing (an alert entity the alert lacks, an item without the field) is an error, never a listing. Never
  ``protected`` or Shuffle's own categories. Entries of another org (a key shared down from a parent) or another category
  are dropped; every string is scrubbed like a run's result; the output takes at most ``DATASTORE_READ_BUDGET`` bytes of
  JSON. The output is untrusted (a workflow, or anyone with the org's key, may have written it).
- **Write**: the key holds no ``_`` (``DATASTORE_WRITE_KEY``) and is read first; a different key or category Shuffle
  keeps under the same id (``datastore_existing``) is refused (``DATASTORE_KEY_CONFLICT``), never overwritten. A get
  Shuffle refuses (401/403) or fails (5xx) writes nothing. A write whose answer was lost is ``interrupted`` with
  ``may_have_run``. Counted in the run's write budget by the engine (risk ``write``).
- **Delete**: a change, so the engine queues it and only its approver runs it, with the approved snapshot
  (``NodeContext.approved_snapshot``: org, key, category, value digest). The entry is read again and nothing is deleted
  unless it is exactly the approved one (``CHANGED_SINCE_APPROVAL_DATASTORE``); simulated under
  ``PLAYBOOKS_SIMULATE_ENDPOINTS``. Shuffle has no conditional delete: a value changed between that read and the delete
  is still deleted (a small window).

SB-9, in a for-each (the engine's loop, ``services.executor``): a read or write runs over at most
``MAX_DATASTORE_FOREACH_ITEMS`` items, one after another; a read in list mode never runs in one
(``DATASTORE_LIST_NOT_IN_FOREACH``); and a 429, a shared org, a rejected key, no access, a timeout or an unreachable
Shuffle stops the rest as not sent (``DATASTORE_FOREACH_STOP_ERRORS``). The items make no Shuffle app run.

SB-10: a write never stores under a key or category named like a secret (``DATASTORE_SECRET_NAME``, before anything is
sent); a read's value, a category's item or a delete snapshot's preview under one is hidden (``REDACTED``, with its size
and ``value_redacted``), and a delete's drift is still judged by the value's digest. A delete of such a key stays allowed,
so an entry written elsewhere can still be cleaned up through approval.

SB-13: a read, a listing and a delete's preview are scrubbed of the key and the org id
(``domain.shuffle.target_secrets``); SB-10's hiding is unchanged. A write's value check still refuses only the key.

SB-12: the block's DB session is closed once ``_target_for`` has resolved the org (``shuffle_blocks._tenant``), before the
read, write or delete is sent.

Every error is a fixed text. No key, value or category is logged.
"""
from __future__ import annotations

from typing import Any
from typing import Dict
from typing import Optional

from app.playbooks.domain import shuffle as S
from app.playbooks.domain.nodes import NodeContext
from app.playbooks.domain.nodes import NodeResult
from app.playbooks.domain.nodes import simulate_endpoints
from app.playbooks.services.shuffle_blocks import _error
from app.playbooks.services.shuffle_blocks import _maybe_ran
from app.playbooks.services.shuffle_blocks import _tenant
from app.playbooks.services.shuffle_client import ShuffleClient
from app.playbooks.services.shuffle_client import ShuffleError
from app.playbooks.services.shuffle_client import ShuffleTarget
from app.playbooks.services.shuffle_client import require_unshared
from app.time_utils import now_utc

#: A write or delete whose answer these errors lost may still have happened.
_UNCONFIRMED_KINDS = frozenset({"timeout", "unreachable", "bad_answer"})


def _secrets(target: ShuffleTarget) -> tuple:
    # The write check's refusal rule (the key only), unchanged; what is shown uses ``S.target_secrets`` (SB-13).
    return (target.api_key,)


def _ok(summary: str, data: Dict[str, Any], status: str = "ok") -> NodeResult:
    return NodeResult("", "", status, summary=S.clean(summary, 300), data=data)


class DatastoreRefused(Exception):
    """A delete's key, category or Shuffle id CoPilot won't delete: ``text`` is the fixed reason."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text


async def _target_for(ctx: NodeContext) -> tuple:
    """``(target, None)`` or ``(None, refusal)``: the run's customer's org, refused when shared (SB-1)."""
    target, refusal = await _tenant(ctx)
    if refusal is not None:
        return None, refusal
    try:
        require_unshared(target, "data")
    except ShuffleError as exc:
        return None, _error(str(exc))
    return target, None


def _list_mode(inputs: Dict[str, Any]) -> bool:
    return S.datastore_list_mode(inputs.get("mode"))


async def run_read(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Read one key of the datastore, or list a category's keys (``mode``)."""
    by_key = not _list_mode(inputs)
    # SB-17: a listing also refuses a category OpenSearch's word match could widen to a restricted one.
    category, problem = (
        S.datastore_category(inputs.get("category"), write=False) if by_key else S.datastore_list_category(inputs.get("category"))
    )
    if problem is not None:
        return _error(problem)
    key: Optional[str] = None
    if by_key:
        key_raw = inputs.get("key")
        if S.datastore_blank(key_raw):
            # A bound key that resolved to nothing never becomes a listing (a Decision on ``found`` would then judge the
            # wrong subject); listing is its own mode.
            return _error(S.DATASTORE_KEY_EMPTY)
        key, problem = S.datastore_key(key_raw, category)
        if problem is not None:
            return _error(problem)
    target, refusal = await _target_for(ctx)
    if refusal is not None:
        return refusal
    secrets = S.target_secrets(target)
    try:
        async with ShuffleClient(target) as client:
            if by_key:
                raw = await client.datastore_get(key, category)
            else:
                entries, more = await client.datastore_list(category)
    except ShuffleError as exc:
        return _error(str(exc))
    if by_key:
        entry = None
        if raw is not None and S.datastore_existing(raw, target.org_id, key, category) == "same":
            entry = S.project_datastore_entry(raw, target.org_id, secrets)
        if entry is None:
            return _ok(f"No key {key} in the Shuffle datastore ({category})", {"found": False, "key": key, "category": category}, "empty")
        data = {"found": True, **entry, "key": key, "category": category}
        return _ok(f"Read {key} from the Shuffle datastore ({category})", data)
    items, total = S.project_datastore_list(entries, category, target.org_id, secrets)
    data = {
        "found": bool(items),
        "category": category,
        "items": items,
        "count": len(items),
        "total": total,
        "more": bool(more) or total > len(items),
    }
    if more:
        # Shuffle named a next page (never followed): how many keys the category holds isn't known.
        summary = f"{len(items)} key(s) of more than {total} in the Shuffle datastore ({category})"
    elif total > len(items):
        summary = f"{len(items)} of {total} key(s) in the Shuffle datastore ({category})"
    else:
        summary = f"{len(items)} key(s) in the Shuffle datastore ({category})"
    return _ok(summary, data, "ok" if items else "empty")


def _write_target(inputs: Dict[str, Any], *, store: bool = False) -> tuple:
    """``(key, category, None)`` or ``(None, None, fixed problem)`` for a write (``store``: never under a key or category
    named like a secret, SB-10) or a delete."""
    category, problem = S.datastore_category(inputs.get("category"), write=True, store=store)
    if problem is not None:
        return None, None, problem
    key, problem = S.datastore_key(inputs.get("key"), category, write=True, store=store)
    if problem is not None:
        return None, None, problem
    return key, category, None


def queue_problem(inputs: Any) -> Optional[str]:
    """The fixed reason a delete with these resolved inputs can never be approved (its key or category is not one CoPilot
    deletes), or ``None``. The engine refuses it before it is queued, as the runner would. Pure."""
    return _write_target(inputs if isinstance(inputs, dict) else {})[2]


async def run_write(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Store a value under a key of a ``copilot`` category."""
    key, category, problem = _write_target(inputs, store=True)
    if problem is not None:
        return _error(problem)
    text, problem = S.datastore_value(inputs.get("value"))
    if problem is not None:
        return _error(problem)
    target, refusal = await _target_for(ctx)
    if refusal is not None:
        return refusal
    _, problem = S.datastore_value(text, _secrets(target))
    if problem is not None:
        return _error(problem)
    if not S.datastore_id_fits(target.org_id, key, category):
        return _error(S.DATASTORE_ID_TOO_LONG)
    base = {"key": key, "category": category}
    try:
        async with ShuffleClient(target) as client:
            try:
                existing = await client.datastore_get(key, category)
            except ShuffleError as exc:
                return _error(str(exc))
            replaced = False
            if existing is not None:
                verdict = S.datastore_existing(existing, target.org_id, key, category)
                if verdict == "conflict":
                    return _error(S.DATASTORE_KEY_CONFLICT)
                replaced = verdict == "same"
            try:
                await client.datastore_set(key, text, category)
            except ShuffleError as exc:
                if exc.kind in _UNCONFIRMED_KINDS:
                    return _maybe_ran(S.DATASTORE_WRITE_UNCONFIRMED, base)
                return _error(str(exc))
    except ShuffleError as exc:
        return _error(str(exc))
    data = {**base, "value_bytes": len(text.encode("utf-8")), "replaced": replaced}
    return _ok(f"Stored {key} in the Shuffle datastore ({category})", data)


def _pin(ctx: NodeContext) -> Optional[Dict[str, Any]]:
    pin = getattr(ctx, "approved_snapshot", None)
    if isinstance(pin, dict) and pin.get("kind") == S.SNAPSHOT_KIND_DATASTORE and not pin.get("unavailable"):
        return pin
    return None


async def run_delete(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Delete one key of a ``copilot`` category, exactly as its approver approved it."""
    pin = _pin(ctx)
    if pin is None:
        return _error(S.DATASTORE_DELETE_NEEDS_APPROVAL)
    key, category, problem = _write_target(inputs)
    if problem is not None:
        return _error(problem)
    target, refusal = await _target_for(ctx)
    if refusal is not None:
        return refusal
    if not S.datastore_id_fits(target.org_id, key, category):
        return _error(S.DATASTORE_ID_TOO_LONG)
    base = {"key": key, "category": category}
    try:
        async with ShuffleClient(target) as client:
            try:
                raw = await client.datastore_get(key, category)
            except ShuffleError as exc:
                return _error(str(exc))
            if raw is None:
                return _error(S.DATASTORE_GONE)
            if S.datastore_existing(raw, target.org_id, key, category) != "same":
                return _error(S.CHANGED_SINCE_APPROVAL_DATASTORE)
            now = S.datastore_snapshot(
                org_id=target.org_id,
                key=key,
                category=category,
                value_text=raw.get("value"),
                edited=raw.get("edited"),
                now_iso=now_utc().isoformat(),
                secrets=S.target_secrets(target),
            )
            if not S.datastore_pin_matches(pin, now):
                return _error(S.CHANGED_SINCE_APPROVAL_DATASTORE)
            if simulate_endpoints():
                return _ok(
                    f"Would delete {key} from the Shuffle datastore ({category}) (SIMULATED)",
                    {**base, "deleted": False, "simulated": True},
                )
            try:
                deleted = await client.datastore_delete(key, category)
            except ShuffleError as exc:
                if exc.kind in _UNCONFIRMED_KINDS:
                    return _maybe_ran(S.DATASTORE_DELETE_UNCONFIRMED, base)
                return _error(str(exc))
    except ShuffleError as exc:
        return _error(str(exc))
    if not deleted:
        return _error(S.DATASTORE_GONE)
    return _ok(f"Deleted {key} from the Shuffle datastore ({category})", {**base, "deleted": True})


async def datastore_now(target: ShuffleTarget, pending: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A delete's entry as Shuffle has it now (``services.shuffle_approval``): its snapshot, or ``None`` when the entry is
    gone or another key's. Raises ``DatastoreRefused`` when the key, its category or its id is not one CoPilot deletes,
    ``ShuffleError`` when Shuffle can't be read, or the org is shared (SB-1)."""
    require_unshared(target, "data")
    key, category, problem = _write_target(pending if isinstance(pending, dict) else {})
    if problem is not None:
        raise DatastoreRefused(problem)
    if not S.datastore_id_fits(target.org_id, key, category):
        raise DatastoreRefused(S.DATASTORE_ID_TOO_LONG)
    async with ShuffleClient(target) as client:
        raw = await client.datastore_get(key, category)
    if raw is None or S.datastore_existing(raw, target.org_id, key, category) != "same":
        return None
    return S.datastore_snapshot(
        org_id=target.org_id,
        key=key,
        category=category,
        value_text=raw.get("value"),
        edited=raw.get("edited"),
        now_iso=now_utc().isoformat(),
        secrets=S.target_secrets(target),
    )
