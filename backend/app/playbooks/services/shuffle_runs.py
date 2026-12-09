"""The "Recent runs of a Shuffle workflow" block (SB-6): the last executions of one of the run's customer's Shuffle
workflows, newest first, read from Shuffle's own executions listing (``shuffle_client.recent_executions``, a GET). The
analyst-initiated way to see what a workflow did: nothing is run, aborted or changed in Shuffle, and nothing starts on
its own (a Shuffle trigger is not this).

Order: the inputs (a workflow id in Shuffle's form, a limit 1..10), then the run's customer (never one a request names)
and the caller's access to it, that customer's org (``resolve_target``; SB-1: a shared org is refused from the database
before any Shuffle call, and under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` its workflows are still never read:
``SHARED_ORG_WORKFLOWS``), then the workflow looked up in the customer's listing (``load_workflows``: CoPilot's helpers
are never listed, so a helper's id is ``UNKNOWN_WORKFLOW`` exactly as when running it; its risk doesn't matter, since
nothing runs), then the listing. Nothing is sent to Shuffle while a check refuses.

Decisions:

- **Not an app run.** A listing starts no execution, so it never counts toward ``MAX_SHUFFLE_BLOCKS_PER_RUN`` and is never
  blocked by SB-4's "app runs used up" memory (it doesn't touch it either); the run's own cap is
  ``MAX_RUNS_BLOCKS_PER_RUN`` (the launch check). No SB-3 start record: there is no run to settle.
- **One listing at a time per organization, at most ``RUNS_READS_IN_PROCESS`` in the process, in slots of their own**
  (SB-23: ``_runs_slot(target)``, ``RUNS_READS_AT_ONCE``, and ``_runs_cap()``; ``shuffle_client.holding_read_slot``,
  the org's slot taken first): each page is parsed on the event loop, so listings queue, waiting at most
  ``RUNS_SLOT_WAIT_SECONDS`` for both (else ``RUNS_READS_BUSY``, nothing asked). One customer's slow Shuffle never
  makes another customer's listing busy unless the process cap is full. Never SB-3's record slots: a "Check in
  Shuffle" (any analyst, any customer) never waits behind a playbook's listing. Two listings per run
  (``MAX_RUNS_BLOCKS_PER_RUN``) fit in that wait while fewer than ``RUNS_READS_IN_PROCESS`` orgs list at once.
- **No DB connection held while Shuffle is asked**: the block's session is closed by ``_tenant`` (SB-12) once the
  customer and its org are resolved (plain values by then), before the workflow list, the slot wait and the listing. An engine wave runs its
  blocks together, so a session kept open would park a pooled connection per queued listing.
- **Never in a for-each**: both inputs are choices, so an item could never change what is read (``RUNS_NOT_IN_FOREACH`` in
  the engine, ``shuffle_runs_in_foreach`` at validate).
- **A 429 is "not sent"** (``RUNS_RATE_LIMITED``), a plain error, so a failure path runs; never retried. That holds for
  the customer's workflow list read first (a cold cache) as well as for the listing.
- **Too large**: a first page (or v1's whole list) over its cap is ``RUNS_TOO_LARGE``, not "could not read the answer".

The output (``runs``, each row ``domain.shuffle.recent_run_row``) is untrusted: a workflow's results are whatever its apps
returned. No id, name or value is logged.
"""
from __future__ import annotations

import asyncio
from typing import Any
from typing import Dict

from app.playbooks.domain import shuffle as S
from app.playbooks.domain.nodes import NodeContext
from app.playbooks.domain.nodes import NodeResult
from app.playbooks.services import shuffle_catalogue as C
from app.playbooks.services.shuffle_blocks import _error
from app.playbooks.services.shuffle_blocks import _tenant
from app.playbooks.services.shuffle_client import ReadSlotBusy
from app.playbooks.services.shuffle_client import ShuffleClient
from app.playbooks.services.shuffle_client import ShuffleError
from app.playbooks.services.shuffle_client import ShuffleTarget
from app.playbooks.services.shuffle_client import holding_read_slot
from app.playbooks.services.shuffle_client import read_cap
from app.playbooks.services.shuffle_client import read_slot

#: SB-23: the listings' kind of read slot (``shuffle_client.read_slot``), never SB-3's record slots.
_RUNS_KIND = "runs"


def _runs_slot(target: ShuffleTarget) -> asyncio.Semaphore:
    """The listing slot of ``target``'s org on this event loop (``RUNS_READS_AT_ONCE``), held weakly."""
    return read_slot(_RUNS_KIND, target, S.RUNS_READS_AT_ONCE)


def _runs_cap() -> asyncio.Semaphore:
    """The process's cap on listings on this event loop (``RUNS_READS_IN_PROCESS``), held weakly."""
    return read_cap(_RUNS_KIND, S.RUNS_READS_IN_PROCESS)


def _failure_text(exc: ShuffleError) -> str:
    """A Shuffle failure as the block's fixed text: a 429 (the workflow list's included) is "not sent"."""
    if exc.kind == "runs_rate_limited" or exc.status == 429:
        return S.RUNS_RATE_LIMITED
    return str(exc)


async def run_recent(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """List the recent runs of one of the customer's Shuffle workflows (``shuffle_workflow_runs``)."""
    workflow_id = str(inputs.get("workflow_id") or "").strip()
    if not workflow_id:
        return _error(S.NO_WORKFLOW)
    if not S.SHUFFLE_ID.fullmatch(workflow_id):
        # An unresolved ``name:`` reference (or anything not an id) is never sent.
        return _error(S.UNKNOWN_WORKFLOW)
    limit, problem = S.runs_limit(inputs.get("limit"))
    if problem is not None or limit is None:
        return _error(problem or S.RUNS_LIMIT_INVALID)
    target, refusal = await _tenant(ctx)
    if refusal is not None:
        return refusal
    if target.shared:
        # SB-1, ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``: a shared org's workflows are never listed or read.
        return _error(S.SHARED_ORG_WORKFLOWS)
    try:
        listed = await C.load_workflows(target)
    except ShuffleError as exc:
        return _error(_failure_text(exc))
    info = listed.workflows.get(workflow_id)
    if info is None:
        return _error(S.UNKNOWN_WORKFLOW)
    try:
        async with holding_read_slot(
            _RUNS_KIND,
            target,
            per_org=S.RUNS_READS_AT_ONCE,
            in_process=S.RUNS_READS_IN_PROCESS,
            wait=S.RUNS_SLOT_WAIT_SECONDS,
        ):
            try:
                async with asyncio.timeout(S.RUNS_READ_SECONDS):
                    async with ShuffleClient(target) as client:
                        entries, more, cut = await client.recent_executions(info.id, limit)
            except ShuffleError as exc:
                return _error(_failure_text(exc))
            except TimeoutError:
                return _error(S.TIMEOUT)
    except ReadSlotBusy:
        return _error(S.RUNS_READS_BUSY)
    rows, dropped, kept = S.project_recent_runs(entries, info.id, target.org_id, S.target_secrets(target), limit)
    name = S.clean(info.name, S.NAME_MAX) or info.id
    data: Dict[str, Any] = {
        "workflow_id": info.id,
        "workflow_name": name,
        "runs": rows,
        "count": len(rows),
        "limit": limit,
        # Shuffle named a page that wasn't read, or this org and workflow had more runs in what was read.
        "more": bool(more) or kept > len(rows),
    }
    if dropped:
        data["dropped"] = dropped
    if cut:
        data["listing_truncated"] = True
    if rows:
        summary = f"{len(rows)} recent run(s) of Shuffle workflow {name}"
    else:
        summary = f"Shuffle has no recent runs of workflow {name}"
    if data["more"]:
        summary += " (more in Shuffle)"
    if cut:
        summary += " (listing cut)"
    return NodeResult("", "", "ok" if rows else "empty", summary=S.clean(summary, 300), data=data)
