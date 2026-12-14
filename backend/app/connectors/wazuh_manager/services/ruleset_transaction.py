"""
One change to the Wazuh manager's ruleset, made so that it either takes effect on every node or is undone (#1447).

Used by the SOCFortress rule pack deploy (several files, a logtest gate, the log read after the restart) and by Sysmon
health's rules install (one file). In order:

1. **Snapshot**: every file the change touches is read (an unreadable one stops everything) and compared with what the
   caller reviewed (``expected_sha256``), the caller keeps the copies (``keep_before``: MinIO for a deploy), and
   analysisd's start time is read on every node.
2. **Write** the files, then delete what is to go, and read every one back.
3. **Sync**: a cluster's workers receive the master's files.
4. **Validate**: every daemon's ``-t`` on every node.
5. **Gate** (the caller's, optional): for a deploy, a logtest session's load messages.
6. **Restart** (the whole cluster when there is one) and **confirm** that analysisd's start time changed on every node.
7. **Check** (the caller's, optional): for a deploy, analysisd's warnings since the restart.

Any failure undoes the change: before the restart the files are put back and read back, and nothing restarts; after it
they are put back, validated, and the manager is restarted again and confirmed. A rollback that can't be verified says
which files aren't as they were.

The caller holds ``ruleset_lock`` for the whole transaction: one ruleset change at a time across CoPilot's replicas
(a MySQL named lock, ``copilot.wazuh_ruleset:``) and in this process (an asyncio lock). Every CoPilot path that writes
rule files or restarts the manager for them takes it (the rule editor's save and restart, the rule disable and its
re-enable job, Sysmon health's install) and answers 409, or skips its run, while another change holds it.
"""

import asyncio
import hashlib
import time
from contextlib import AsyncExitStack
from contextlib import asynccontextmanager
from dataclasses import dataclass
from dataclasses import field
from typing import AsyncIterator
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from fastapi import HTTPException
from loguru import logger

from app.connectors.wazuh_manager.services.ruleset_api import RawRead
from app.db import named_lock

NAMED_LOCK_PREFIX = "copilot.wazuh_ruleset:"
UNCHECKED = "<unchecked>"  # a FileChange whose current content isn't compared with a reviewed one

SYNC_WAIT_SECONDS = 120
RESTART_WAIT_SECONDS = 240
POLL_SECONDS = 10
# The API lists a file created moments ago up to 10 s late (its RBAC cache), so a new file may read as missing at first
READ_BACK_SECONDS = 14
READ_BACK_POLL_SECONDS = 2

SNAPSHOT, WRITE, SYNC, VALIDATE, GATE, RESTART, CONFIRM, CHECK = (
    "snapshot",
    "write",
    "sync",
    "validate",
    "gate",
    "restart",
    "confirm",
    "check",
)
STEPS = (SNAPSHOT, WRITE, SYNC, VALIDATE, GATE, RESTART, CONFIRM, CHECK)

RULESET_LOCK = asyncio.Lock()
_holder: Dict[str, object] = {}


class RulesetBusy(Exception):
    """Another change to the Wazuh ruleset holds the lock (in this process, or another replica's)."""

    def __init__(self, holder: Optional[str] = None):
        self.holder = holder
        super().__init__(busy_message(holder))


def busy_message(holder: Optional[str] = None) -> str:
    what = f": {holder}" if holder else ""
    return f"Another change to the Wazuh ruleset is under way{what}. Try again when it has finished."


def ruleset_busy() -> Optional[str]:
    """What holds the ruleset lock in this process (its label), or None. Another replica's change isn't seen here: the
    named lock refuses it when it is taken."""
    return str(_holder.get("label") or "another ruleset change") if RULESET_LOCK.locked() else None


async def ruleset_in_use() -> Optional[str]:
    """What holds the ruleset now: this process's change (its label), another replica's, or None. For a route that must
    refuse before it starts anything (taking the lock is what decides)."""
    local = ruleset_busy()
    if local:
        return local
    if await named_lock.lock_in_use(NAMED_LOCK_PREFIX):
        return "a change on another CoPilot replica"
    return None


@asynccontextmanager
async def ruleset_lock(label: str) -> AsyncIterator[None]:
    """Hold the Wazuh ruleset for LABEL, or raise RulesetBusy at once: nothing waits for another change."""
    if RULESET_LOCK.locked():
        raise RulesetBusy(ruleset_busy())
    async with RULESET_LOCK:
        async with named_lock.mysql_named_lock(NAMED_LOCK_PREFIX, f"Wazuh ruleset ({label})") as held:
            if not held:
                raise RulesetBusy(None)
            _holder.update(label=label, since=time.time())
            try:
                yield
            finally:
                _holder.clear()


@asynccontextmanager
async def ruleset_lock_or_409(label: str) -> AsyncIterator[None]:
    """``ruleset_lock`` for a route: busy is a 409 with the busy message, and nothing was done."""
    held = AsyncExitStack()
    try:
        await held.enter_async_context(ruleset_lock(label))
    except RulesetBusy as e:
        raise HTTPException(status_code=409, detail=str(e))
    async with held:
        yield


def sha256(content: Optional[bytes]) -> Optional[str]:
    return hashlib.sha256(content).hexdigest() if content is not None else None


@dataclass(frozen=True)
class FileChange:
    dir: str  # "etc/rules" or "etc/decoders"
    name: str
    content: Optional[bytes]  # None: delete the file
    # The SHA-256 of what the file must hold now (None: absent). UNCHECKED: whatever it holds.
    expected_sha256: Optional[str] = UNCHECKED

    @property
    def path(self) -> str:
        return f"{self.dir}/{self.name}"


@dataclass
class FileBefore:
    dir: str
    name: str
    content: Optional[bytes]  # None: the file wasn't there

    @property
    def path(self) -> str:
        return f"{self.dir}/{self.name}"


@dataclass
class OnDisk:
    path: str
    sha256: Optional[str]  # None: absent; "unreadable": couldn't be read
    as_it_was: bool


@dataclass
class RollbackReport:
    ok: bool
    detail: str
    restarted: bool = False
    on_disk: List[OnDisk] = field(default_factory=list)


@dataclass
class TransactionResult:
    ok: bool = False
    step: Optional[str] = None  # the step that failed
    why: str = ""
    validation: Optional[str] = None  # "invalid" or "unchecked" when the validation failed
    before: List[FileBefore] = field(default_factory=list)
    nodes: List[str] = field(default_factory=list)
    clustered: bool = False
    starts_before: Optional[Dict[str, str]] = None
    starts_after: Optional[Dict[str, str]] = None
    restarted: bool = False  # a restart was asked for (and, when ok, confirmed)
    rollback: Optional[RollbackReport] = None


StepReporter = Callable[[str, str, str], Awaitable[None]]


async def _no_report(name: str, status: str, detail: str) -> None:
    return None


async def _read_back(api, path_dir: str, name: str, expected: Optional[bytes], sleep) -> Tuple[bool, Optional[str]]:
    """Whether the file holds EXPECTED (None: is absent), and the SHA-256 it holds ("unreadable" when it couldn't be
    read). A file written moments ago may read as missing while the API's listing catches up: read again."""
    waited = 0
    while True:
        read: RawRead = await api.read(path_dir, name)
        if read.state == "error":
            return False, "unreadable"
        if read.state == "ok":
            return expected is not None and read.content == expected, sha256(read.content)
        if expected is None:
            return True, None
        if waited >= READ_BACK_SECONDS:
            return False, None
        await sleep(READ_BACK_POLL_SECONDS)
        waited += READ_BACK_POLL_SECONDS


async def _wait_synced(api, sleep) -> bool:
    waited = 0
    while waited <= SYNC_WAIT_SECONDS:
        if await api.ruleset_synced():
            return True
        await sleep(POLL_SECONDS)
        waited += POLL_SECONDS
    return False


async def _wait_restarted(api, before: Dict[str, str], sleep) -> Tuple[Optional[Dict[str, str]], Optional[Dict[str, str]]]:
    """(starts, None) once analysisd started again on every node of BEFORE; (None, last read) if it didn't in time."""
    waited = 0
    after: Optional[Dict[str, str]] = None
    while waited <= RESTART_WAIT_SECONDS:
        await sleep(POLL_SECONDS)
        waited += POLL_SECONDS
        after = await api.analysisd_starts()
        if after and set(after) == set(before) and all(after[node] != before[node] for node in before):
            return after, None
    return None, after


def not_restarted(before: Optional[Dict[str, str]], after: Optional[Dict[str, str]]) -> str:
    return f"analysisd did not report a new start time on every node within {RESTART_WAIT_SECONDS}s " f"(before {before}, after {after})"


async def _restore(api, befores: List[FileBefore], clustered: bool, sleep) -> RollbackReport:
    """Put every file back as it was (or delete it when it wasn't there), then read each back."""
    refused = []
    for before in reversed(befores):
        if before.content is None:
            await api.delete(before.dir, before.name)  # the read below decides: deleting a file never written fails
        else:
            why = await api.write(before.dir, before.name, before.content)
            if why is not None:
                refused.append(f"{before.path} ({why})")
    on_disk: List[OnDisk] = []
    for before in befores:
        same, actual = await _read_back(api, before.dir, before.name, before.content, sleep)
        on_disk.append(OnDisk(path=before.path, sha256=actual, as_it_was=same))
    wrong = [d.path for d in on_disk if not d.as_it_was]
    if wrong:
        return RollbackReport(
            ok=False,
            detail=(
                f"The rollback could not be verified: {', '.join(wrong)} "
                f"{'is' if len(wrong) == 1 else 'are'} not as before"
                + (f" (the manager refused {'; '.join(refused)})" if refused else "")
                + ". Don't restart the manager until they are put right by hand."
            ),
            on_disk=on_disk,
        )
    if clustered and not await _wait_synced(api, sleep):
        return RollbackReport(
            ok=True,
            detail=f"Every file was put back as it was on the master; the workers hadn't received them within {SYNC_WAIT_SECONDS}s.",
            on_disk=on_disk,
        )
    return RollbackReport(ok=True, detail="Every file was put back as it was.", on_disk=on_disk)


async def _restore_and_restart(api, result: TransactionResult, sleep) -> RollbackReport:
    """After a restart: put the files back, validate, restart again and confirm."""
    report = await _restore(api, result.before, result.clustered, sleep)
    if not report.ok:
        return report
    valid, why = await api.validate()
    if not valid:
        report.ok = False
        report.detail += f" The restored ruleset {'did not validate' if valid is False else 'could not be validated'} ({why}), so the manager wasn't restarted again."
        return report
    starts = await api.analysisd_starts()
    restarted, message = await api.restart()
    if not restarted or starts is None:
        report.ok = False
        report.detail += (
            f" The manager couldn't be restarted onto them ({message if not restarted else 'analysisd start time unreadable'})."
        )
        return report
    report.restarted = True
    after, last = await _wait_restarted(api, starts, sleep)
    if after is None:
        report.ok = False
        report.detail += f" The manager was restarted onto them, but {not_restarted(starts, last)}."
        return report
    report.detail = report.detail.rstrip(".") + f", and analysisd restarted on them ({', '.join(sorted(after))})."
    return report


async def run_transaction(
    changes: List[FileChange],
    *,
    api,
    on_step: Optional[StepReporter] = None,
    keep_before: Optional[Callable[[List[FileBefore]], Awaitable[None]]] = None,
    gate: Optional[Callable[[], Awaitable[Optional[str]]]] = None,
    after_restart: Optional[Callable[[Dict[str, str], bool], Awaitable[Optional[str]]]] = None,
    sleep=asyncio.sleep,
) -> TransactionResult:
    """
    CHANGES applied as one change to the ruleset (see the module docstring). The caller holds ``ruleset_lock``.
    ON_STEP(step, status, detail) reports progress: status is "running", "done", "failed" or "skipped".
    """
    report = on_step or _no_report
    result = TransactionResult()

    async def fail(step: str, why: str, *, written: bool, restarted: bool = False, validation: Optional[str] = None) -> TransactionResult:
        result.step, result.why, result.validation = step, why, validation
        if validation:
            why = f"the new ruleset {'did not validate' if validation == 'invalid' else 'could not be validated'} ({why})"
        await report(step, "failed", why)
        if written:
            await report("rollback", "running", "")
            if restarted:
                result.rollback = await _restore_and_restart(api, result, sleep)
            else:
                result.rollback = await _restore(api, result.before, result.clustered, sleep)
            await report("rollback", "done" if result.rollback.ok else "failed", result.rollback.detail)
        logger.warning(f"Wazuh ruleset change failed at {step}: {why}")
        return result

    # 1. Snapshot
    await report(SNAPSHOT, "running", "")
    for change in changes:
        read = await api.read(change.dir, change.name)
        if read.state == "error":
            return await fail(SNAPSHOT, f"{change.path} couldn't be read ({read.detail}); nothing was changed", written=False)
        content = read.content if read.state == "ok" else None
        if change.expected_sha256 != UNCHECKED and sha256(content) != change.expected_sha256:
            return await fail(SNAPSHOT, f"{change.path} changed on the manager since the review; nothing was changed", written=False)
        result.before.append(FileBefore(change.dir, change.name, content))
    if keep_before is not None:
        try:
            await keep_before(result.before)
        except Exception as e:  # noqa: BLE001 - without the copies there is nothing to roll back to
            return await fail(
                SNAPSHOT,
                f"the files' current content couldn't be kept ({type(e).__name__}); nothing was changed",
                written=False,
            )
    clustered = await api.cluster_enabled()
    starts = await api.analysisd_starts()
    if clustered is None or starts is None:
        return await fail(
            SNAPSHOT,
            "analysisd's start time couldn't be read on every node, to confirm a restart later; nothing was changed",
            written=False,
        )
    result.clustered, result.starts_before, result.nodes = clustered, starts, sorted(starts)
    await report(SNAPSHOT, "done", f"{len(changes)} file{'s' if len(changes) != 1 else ''} read and kept")

    # 2. Write, then delete, then read every file back
    await report(WRITE, "running", "")
    for change in [c for c in changes if c.content is not None] + [c for c in changes if c.content is None]:
        if change.content is not None:
            why = await api.write(change.dir, change.name, change.content)
            if why is not None:
                return await fail(WRITE, f"the manager refused {change.path}: {why}", written=True)
        else:
            await api.delete(change.dir, change.name)
    for change in changes:
        same, _ = await _read_back(api, change.dir, change.name, change.content, sleep)
        if not same:
            wanted = "deleted" if change.content is None else "written"
            return await fail(WRITE, f"{change.path} doesn't read back as {wanted}", written=True)
    written = len([c for c in changes if c.content is not None])
    await report(WRITE, "done", f"{written} written, {len(changes) - written} deleted")

    # 3. Sync
    if clustered:
        await report(SYNC, "running", "")
        if not await _wait_synced(api, sleep):
            return await fail(SYNC, f"the workers didn't receive the files within {SYNC_WAIT_SECONDS}s", written=True)
        await report(SYNC, "done", f"every node holds the files ({', '.join(result.nodes)})")
    else:
        await report(SYNC, "skipped", "not a cluster")

    # 4. Validate
    await report(VALIDATE, "running", "")
    valid, why = await api.validate()
    if not valid:
        return await fail(VALIDATE, why, written=True, validation="invalid" if valid is False else "unchecked")
    await report(VALIDATE, "done", "every daemon accepts the configuration and ruleset")

    # 5. Gate
    if gate is not None:
        await report(GATE, "running", "")
        why = await gate()
        if why:
            return await fail(GATE, why, written=True)
        await report(GATE, "done", "")

    # 6. Restart
    await report(RESTART, "running", "")
    restarted, message = await api.restart()
    if not restarted:
        # A refused request may still have restarted a node onto the new files: then they are put back and restarted on
        now = await api.analysisd_starts()
        moved = now is None or any(now.get(node) != started for node, started in starts.items())
        return await fail(RESTART, f"the restart request failed ({message})", written=True, restarted=moved)
    result.restarted = True
    await report(RESTART, "done", f"restart requested on {', '.join(result.nodes)}")

    # 7. Confirm
    await report(CONFIRM, "running", "")
    after, last = await _wait_restarted(api, starts, sleep)
    if after is None:
        result.starts_after = last
        return await fail(CONFIRM, not_restarted(starts, last), written=True, restarted=True)
    result.starts_after = after
    await report(CONFIRM, "done", f"analysisd restarted on {', '.join(sorted(after))}")

    # 8. Check
    if after_restart is not None:
        await report(CHECK, "running", "")
        why = await after_restart(after, clustered)
        if why:
            return await fail(CHECK, why, written=True, restarted=True)
        await report(CHECK, "done", "")

    result.ok = True
    return result
