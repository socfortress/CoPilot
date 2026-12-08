"""Level 2's single files for talon-analyst's automatic investigations (talon-analyst plan AP-6f,
SPEC D107): where a path came from, what is sent with each collection, the finisher and retention.

An investigation may collect **one file the alert itself named**, on the alert's own host, into
CoPilot's MinIO. talon-analyst offers the model candidate numbers only; CoPilot checks the path
again on the start route (``talon_collections``, ``talon_automation``) and here. A file its card asks for
(talon-analyst plan AP-6b, ``talon_job_cards``) meets the same checks when the card arrives and when a
person approves it, and from then on the same finisher and retention:

**Where the path came from** (D107 a, ``check_provenance``): the canonical path must equal (by
``talon_file_paths.comparison_key``) a value of one of ``CONTEXT_FIELDS`` (or a ``file:_`` entry of
Defender's ``DEFENDER_FIELD``) in the stored context (``incident_management_alertcontext``) of one of
the alert's assets on the target host, of the alert's customer, skipping a context whose event names
another computer (``COMPUTER_FIELD``: a forwarded event's agent is the collector); or a value of one of
``LEVEL_1_COLUMNS`` in the results of a level-1 flow CoPilot started for the same alert and client in
the per-alert window (``talon_automation_start``: level 1, ``auto``, ``started``); for a card, which
may be approved hours later, the window that began with its job (``as_of``). Otherwise 403
``FILE_NOT_A_CANDIDATE``.

**What is sent** (D107 d): ``Generic.Collectors.File`` with the spec and root built literally from the
canonical path, the accessor for the host's OS (``FILE_ACCESSORS``: on Windows the raw NTFS reader,
which follows no link), ``FILE_PINS`` and nothing else settable, under ``file_limits``. The
deployment's approval pins the artifact's definitions (``definition_violation`` checks their shape
first).

**The finisher** (``finish``): a start that started is ``pending``. A background task, then the
scheduled job ``invoke_talon_file_collections`` every 2 minutes (a restart, a flow still running),
claims it (``finishing``, guarded by ``file_checked_at``; taken over after ``STALE_FINISH``) and polls
the flow (``flows()``, never ``watch_monitoring``, which misses a flow that ended before the watch).
Once it has finished, exactly one ``Uploads`` row whose ``SourceFile`` is the request
(``talon_file_paths.source_matches``), with a size and SHA-256, and exactly one stored upload of that
size (``upload_matches``: a link's target, or a file that changed while it was read, is stored with
another size than the one listed) are read **before anything is fetched**; otherwise nothing is
fetched, the flow is deleted on the Velociraptor server and the start is ``mismatch``
(``FILE_PATH_MISMATCH``, ``FILE_SIZE_MISMATCH``) or ``failed``. No row is ``not_found``, or
``too_large`` when the flow's log says a file at the request was skipped for its size
(``skipped_for_size``). Then the flow's zip, encrypted with the
password ``infected``, goes to MinIO (refused over ``MAX_ZIP_BYTES``) with an ``agent_datastore`` row
(``uploaded_by`` the service user, or the card's approver) and the start is ``collected`` with the
file's size and SHA-256. The export Velociraptor made for the download is deleted from its server at
once.
A flow that hasn't finished after ``GIVE_UP`` is cancelled and deleted (``FILE_TIMED_OUT``).

**Turned off** (talon-analyst plan AP-10, SPEC D108): a file is kept only if CoPilot would still let it be
collected. Before each poll of the flow, and again right before the fetch, the finisher asks
``_refusal``: "Talon v2" and what a file's card is held to when a person approves it
(``talon_automation.check_card_file``: the switch, files on ``propose`` or ``auto``, the approval, the
path rules and the customer's globs), with the settings and the policy as they are then. Refused, the
flow is cancelled (unless it has ended) and deleted with everything it left on the Velociraptor server,
and the start is ``failed`` (``FILE_STOPPED``). That matters most for an offline host, whose collection
waits in Velociraptor until the host is back. It takes seconds while the background task polls, and
about 4 minutes at most after that (the scheduled job; up to ``STALE_FINISH`` more when CoPilot was
restarted during the background task, and nothing is kept meanwhile). A step that fails, the settings'
read included, leaves the start ``pending`` for the next tick. Going from ``auto`` to ``propose``, as
the agreement gate does by itself, stops nothing, and neither does a switch turned off once the zip is
stored.

**Retention** (D107 c, ``run_retention``): ``RETENTION`` after a file start, CoPilot deletes its zip
from MinIO, its ``agent_datastore`` rows and its Velociraptor flow with everything the flow left on the
server (a failed flow's partial upload, its exports), marks it ``deleted`` and audits
``datastore.file_delete``. A step that fails is tried again on the next tick; nothing is marked
deleted until every step has succeeded.

Nothing here logs a path: they are the endpoint's (and so an attacker's) text.
"""
import asyncio
import re
import time
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

from fastapi import HTTPException
from loguru import logger
from sqlalchemy import and_
from sqlalchemy import delete
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.services.agent_rows import file_owner
from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.connectors.talon.models.talon_v2 import TalonAutomationStart
from app.connectors.talon.services import talon_action_sync as sync
from app.connectors.talon.services import talon_automation as automation
from app.connectors.talon.services import talon_file_paths as paths
from app.connectors.talon.services import talon_triggers
from app.connectors.talon.services.talon_service_account import settings_row
from app.connectors.velociraptor.services import artifacts as velociraptor
from app.connectors.velociraptor.services.artifacts import FlowLimits
from app.db.universal_models import AgentDataStore
from app.db.universal_models import Agents
from app.incidents.models import AlertContext
from app.incidents.models import Asset

FILE_ARTIFACT = automation.FILE_ARTIFACT
#: The largest file collected (``MaxFileSize``): 50 MiB (D85 h).
MAX_FILE_BYTES = 52428800
#: The ``Accessor`` a single-file collection uses on each OS (D107 d). Windows reads the raw NTFS,
#: which follows no link. On the lab's Velociraptor 0.76.3 (2026-12-04), a file symbolic link gave
#: its own empty data with ``ntfs`` but its target's bytes with ``auto``, and neither accessor
#: reached a file through a junction or a directory symbolic link. The raw reader reads NTFS volumes
#: only, so a file on a FAT, exFAT or ReFS volume (a USB stick, say) isn't collected. Linux has no
#: such reader and keeps ``auto`` (the OS's API); ``upload_matches`` catches a link there listed at
#: another size than its target's.
FILE_ACCESSORS: Dict[str, str] = {"windows": "ntfs", "linux": "auto"}
#: What every single-file collection is sent with besides its spec, root and accessor.
FILE_PINS: Dict[str, str] = {"MaxFileSize": str(MAX_FILE_BYTES), "UPLOAD_IS_RESUMABLE": "N"}
#: ``Generic.Collectors.File``'s parameters and sources the pins and the finisher rely on: an
#: approval is refused unless its definition has them (``definition_violation``).
REQUIRED_PARAMETERS = frozenset({"collectionSpec", "Root", "Accessor", "MaxFileSize", "UPLOAD_IS_RESUMABLE"})
REQUIRED_SOURCES = frozenset({"All Matches Metadata", "Uploads"})
UPLOADS = f"{FILE_ARTIFACT}/Uploads"
#: The flow's rows (two sources, one file) and uploaded bytes (the file and some headroom).
FILE_FLOW_ROWS = 100
FILE_FLOW_BYTES = MAX_FILE_BYTES + 1024 * 1024
#: The password of the stored zip: the malware-sample convention, so a downloaded sample isn't opened
#: or quarantined by accident. Not a secret.
ZIP_PASSWORD = "infected"
#: The largest download pack CoPilot stores: the file, the flow's rows and logs, the zip's overhead.
MAX_ZIP_BYTES = MAX_FILE_BYTES + 16 * 1024 * 1024
RETENTION = timedelta(days=30)
#: A claim left ``finishing`` this long is taken over (a stopped CoPilot).
STALE_FINISH = timedelta(minutes=15)
#: A ``pending`` start the background task should have; the scheduled job leaves it alone until then.
DUE_AFTER = timedelta(seconds=90)
#: A flow that hasn't finished by then is cancelled and deleted.
GIVE_UP = timedelta(hours=24)
#: The background task's wait for the flow (its timeout is at most 300 s), and its poll.
FLOW_WAIT_SECONDS = 330
FLOW_POLL_SECONDS = 5
#: Rows a scheduled tick looks at, and how long it may spend.
BATCH = 20
TICK_SECONDS = 90
#: What CoPilot reads of a flow: one ``Uploads`` row is expected (more are a mismatch), its log lines,
#: and a level-1 flow's column (``LEVEL_1_COLUMNS``) at most this many rows.
UPLOAD_ROWS = 10
LOG_LINES = 200
LEVEL_1_ROWS = 10000
SHA256 = re.compile(r"[0-9a-f]{64}")
ROOT_ORG = "root"

#: The alert context fields a path may come from, per OS (D107 a): Sysmon's images and target file,
#: FIM's path, and auditd's executable. talon-analyst offers candidates from the same fields.
CONTEXT_FIELDS: Dict[str, Tuple[str, ...]] = {
    "windows": (
        "data_win_eventdata_image",
        "data_win_eventdata_parentImage",
        "data_win_eventdata_targetFilename",
        "data_win_eventdata_imageLoaded",
        "data_win_eventdata_sourceImage",
        "data_win_eventdata_targetImage",
        "syscheck_path",
    ),
    "linux": ("data_audit_exe", "syscheck_path"),
}
#: Defender's threat path: ``;``-separated entries, of which only ``file:_<path>`` is a file.
DEFENDER_FIELD = "data_win_eventdata_path"
DEFENDER_FILE = "file:_"
#: The computer a Windows event names: a context naming another one is skipped.
COMPUTER_FIELD = "data_win_system_computer"
#: The level-1 results a path may come from, per OS: (artifact, source to read, column).
LEVEL_1_COLUMNS: Dict[str, Tuple[Tuple[str, str, str], ...]] = {
    "windows": (
        ("Windows.System.Services", "Windows.System.Services", "AbsoluteExePath"),
        ("Windows.Sys.StartupItems", "Windows.Sys.StartupItems", "OSPath"),
        ("Windows.System.TaskScheduler", "Windows.System.TaskScheduler/Analysis", "Command"),
        ("Windows.System.Pslist", "Windows.System.Pslist", "Exe"),
    ),
    "linux": (("Linux.Sys.Pslist", "Linux.Sys.Pslist", "Exe"),),
}
#: Linux names a running program whose file was deleted ``<path> (deleted)``: never a candidate.
DELETED_SUFFIX = " (deleted)"
#: ``Generic.Collectors.File``'s log line for a file over ``MaxFileSize`` (it leaves no row):
#: ``"Skipping file " + SourceFile + " Due to MaxFileSize"``, after ``"Found " + SourceFile``.
SKIPPED_PREFIX = "Skipping file "
SKIPPED_SUFFIX = " Due to MaxFileSize"

NOT_A_CANDIDATE = (
    "not started: the file path is neither one the alert named for this host nor one a level-1 collection CoPilot started for "
    "the alert found there"
)
CANDIDATES_UNREADABLE = "not started: CoPilot could not read the level-1 collection results it checks the file path against"
automation.register_codes([("FILE_NOT_A_CANDIDATE", NOT_A_CANDIDATE), ("FILE_CANDIDATES_UNREADABLE", CANDIDATES_UNREADABLE)])

#: Where a started file collection ends up (``talon_automation_start.file_state``) and its ``code``.
FILE_PATH_MISMATCH = "FILE_PATH_MISMATCH"
FILE_SIZE_MISMATCH = "FILE_SIZE_MISMATCH"
FILE_NOT_FOUND = "FILE_NOT_FOUND"
FILE_TOO_LARGE = "FILE_TOO_LARGE"
FILE_TIMED_OUT = "FILE_TIMED_OUT"
FILE_FLOW_FAILED = "FILE_FLOW_FAILED"
FILE_RESULT_INVALID = "FILE_RESULT_INVALID"
FILE_FETCH_FAILED = "FILE_FETCH_FAILED"
FILE_STOPPED = "FILE_STOPPED"
FINAL_STATES = ("collected", "not_found", "too_large", "mismatch", "failed")
RETENTION_ACTOR = "Talon file retention"


def utcnow() -> datetime:
    return talon_triggers.utcnow()


def _tick() -> datetime:
    """Now to the second: a claim's token, compared for equality, so it must survive ``DATETIME``'s rounding."""
    return utcnow().replace(microsecond=0)


def file_limits(limits: FlowLimits) -> FlowLimits:
    """The start route's timeout and CPU limit, with a single file's rows and bytes."""
    return FlowLimits(timeout=limits.timeout, cpu_limit=limits.cpu_limit, max_rows=FILE_FLOW_ROWS, max_bytes=FILE_FLOW_BYTES)


def file_pins(os_name: str) -> Dict[str, str]:
    """What a collection on a host of ``os_name`` (``talon_file_paths.OS_NAMES``) is sent with: its
    accessor (``FILE_ACCESSORS``) and ``FILE_PINS``."""
    return {"Accessor": FILE_ACCESSORS[os_name], **FILE_PINS}


# ── the host ──────────────────────────────────────────────────────────────────

_LINUX_NAMES = ("linux", "ubuntu", "debian", "centos", "fedora", "suse", "sles")


def file_os(os_name: Any) -> Optional[str]:
    """The file rules' OS (``talon_file_paths.OS_NAMES``) for an ``agents.os`` (Wazuh's OS name), or
    None: macOS and anything unrecognised get no files."""
    if not isinstance(os_name, str):
        return None
    name = os_name.casefold()
    if "windows" in name:
        return "windows"
    if "mac" in name or "darwin" in name:
        return None
    return "linux" if any(word in name for word in _LINUX_NAMES) else None


async def host_os(session: AsyncSession, hostname: str) -> Optional[str]:
    """The file rules' OS of the host's ``agents`` rows, when they agree on one (the start route
    checks it again on the row it locks)."""
    names = (await session.execute(select(Agents.os).where(Agents.hostname == hostname))).scalars().all()
    found = {file_os(name) for name in names}
    return found.pop() if len(found) == 1 else None


# ── the approval ──────────────────────────────────────────────────────────────


def definition_violation(definitions: List[dict]) -> Optional[str]:
    """Why ``Generic.Collectors.File``'s definition isn't the shape the pins and the finisher rely
    on (``REQUIRED_PARAMETERS``, ``REQUIRED_SOURCES``, ``collectionSpec`` a CSV), or None."""
    definition = next((d for d in definitions if isinstance(d, dict) and d.get("name") == FILE_ARTIFACT), None)
    if definition is None:
        return "its definition was not found"
    parameters = {str(p.get("name")): p for p in definition.get("parameters") or [] if isinstance(p, dict)}
    missing = sorted(REQUIRED_PARAMETERS - set(parameters))
    if missing:
        return f"its definition has no parameter {missing[0]}"
    if str(parameters["collectionSpec"].get("type") or "").lower() != "csv":
        return "its collectionSpec parameter isn't a CSV"
    sources = {str(s.get("name")) for s in definition.get("sources") or [] if isinstance(s, dict)}
    missing = sorted(REQUIRED_SOURCES - sources)
    if missing:
        return f"its definition has no source {missing[0]}"
    return None


# ── where the path came from (D107 a) ─────────────────────────────────────────


def _first_label(name: str) -> str:
    return name.strip().split(".", 1)[0].casefold()


def defender_paths(value: str) -> List[str]:
    """The ``file:_`` entries of Defender's threat path (``containerfile:_``, ``webfile:_`` and the
    rest are no file)."""
    out = []
    for entry in value.split(";"):
        entry = entry.strip()
        if entry[: len(DEFENDER_FILE)].casefold() == DEFENDER_FILE:
            out.append(entry[len(DEFENDER_FILE) :])
    return out


def context_values(context: Any, os_name: str, hostname: str) -> List[str]:
    """The values of one stored alert context a path may come from (module docstring)."""
    if not isinstance(context, dict):
        return []
    computer = context.get(COMPUTER_FIELD)
    if isinstance(computer, str) and computer.strip() and _first_label(computer) != _first_label(hostname):
        return []
    values = [context.get(field) for field in CONTEXT_FIELDS.get(os_name, ())]
    out = [value for value in values if isinstance(value, str)]
    defender = context.get(DEFENDER_FIELD) if os_name == "windows" else None
    if isinstance(defender, str):
        out += defender_paths(defender)
    return out


def same_path(os_name: str, value: Any, canonical: str) -> bool:
    """Whether a candidate value is the canonical path, once canonical itself."""
    if not isinstance(value, str) or (os_name == "linux" and value.endswith(DELETED_SUFFIX)):
        return False
    try:
        found = paths.canonical_path(os_name, value)
    except paths.PathRefused:
        return False
    return paths.comparison_key(os_name, found) == paths.comparison_key(os_name, canonical)


async def _from_context(session: AsyncSession, alert_id: int, customer_code: str, hostname: str, os_name: str, canonical: str) -> bool:
    rows = (
        await session.execute(
            select(Asset.asset_name, AlertContext.context)
            .join(AlertContext, AlertContext.id == Asset.alert_context_id)
            .where(Asset.alert_linked == alert_id, Asset.customer_code == customer_code),
        )
    ).all()
    for asset_name, context in rows:
        # As the trigger binding matches the host to the alert's assets (``talon_triggers``).
        if not isinstance(asset_name, str) or asset_name.lower() != hostname.lower():
            continue
        if any(same_path(os_name, value, canonical) for value in context_values(context, os_name, hostname)):
            return True
    return False


async def _from_level_1(
    session: AsyncSession,
    alert_id: int,
    client: str,
    os_name: str,
    canonical: str,
    as_of: Optional[datetime] = None,
) -> bool:
    t = TalonAutomationStart
    if as_of is None:
        started = (t.created_at >= utcnow() - talon_triggers.WINDOW,)
    else:
        started = (t.created_at >= as_of, t.created_at <= as_of + talon_triggers.WINDOW)
    flows = (
        await session.execute(
            select(t.flow_id, t.artifact)
            .where(
                t.alert_id == alert_id,
                t.velociraptor_id == client,
                t.level == 1,
                t.mode == "auto",
                t.verdict == "started",
                t.flow_id.is_not(None),
                *started,
            )
            .order_by(t.id.desc()),
        )
    ).all()
    columns = {artifact: (source, column) for artifact, source, column in LEVEL_1_COLUMNS.get(os_name, ())}
    for flow_id, artifact in flows:
        if artifact not in columns:
            continue
        source, column = columns[artifact]
        try:
            values = await velociraptor.flow_column(client, flow_id, source, column, LEVEL_1_ROWS, ROOT_ORG)
        except Exception as e:  # noqa: BLE001 - unread is not "not a candidate": a fixed 502
            logger.error(f"Talon file start: the results of level-1 flow {flow_id} could not be read: {type(e).__name__}")
            raise HTTPException(status_code=502, detail=CANDIDATES_UNREADABLE) from None
        if any(same_path(os_name, value, canonical) for value in values):
            return True
    return False


async def check_provenance(
    session: AsyncSession,
    *,
    alert_id: int,
    customer_code: str,
    hostname: str,
    client: str,
    os_name: str,
    canonical: str,
    as_of: Optional[datetime] = None,
) -> str:
    """Where the path came from (D107 a, module docstring): ``"context"`` or ``"level_1"``; a fixed 403
    ``FILE_NOT_A_CANDIDATE`` otherwise (502 when a level-1 flow's results can't be read). ``as_of``: an
    investigation's card, whose job began then: the level-1 flows started within the window from there."""
    if await _from_context(session, alert_id, customer_code, hostname, os_name, canonical):
        return "context"
    if await _from_level_1(session, alert_id, client, os_name, canonical, as_of):
        return "level_1"
    logger.warning(f"Refused a file start for alert {alert_id} on {client}: the path is no candidate of the alert's")
    raise HTTPException(status_code=403, detail=NOT_A_CANDIDATE)


# ── the finisher ──────────────────────────────────────────────────────────────


def finish_later(record_id: int) -> None:
    """Hand a started file collection to the finisher, detached from the request."""
    sync.spawn(_finish_detached(record_id))


async def _finish_detached(record_id: int) -> None:
    try:
        await finish(record_id, wait=True)
    except Exception as e:  # noqa: BLE001 - a detached task: logged; the scheduled job tries again
        logger.error(f"Talon file collection {record_id}: the finisher failed: {type(e).__name__}")


async def _claim(record_id: int) -> Optional[datetime]:
    """Take the start (``pending``, or ``finishing`` left stale): the claim's token, or None."""
    t, now = TalonAutomationStart, _tick()
    async with talon_triggers.new_session() as session:
        result = await session.execute(
            update(t)
            .where(
                t.id == record_id,
                or_(t.file_state == "pending", and_(t.file_state == "finishing", t.file_checked_at < now - STALE_FINISH)),
            )
            .values(file_state="finishing", file_checked_at=now),
        )
        await session.commit()
        return now if result.rowcount == 1 else None


async def _move(record_id: int, token: datetime, **values: Any) -> Optional[datetime]:
    """Change the claimed start (only while this finisher holds it): its new token, or None."""
    t, now = TalonAutomationStart, _tick()
    async with talon_triggers.new_session() as session:
        result = await session.execute(
            update(t)
            .where(t.id == record_id, t.file_state == "finishing", t.file_checked_at == token)
            .values(file_checked_at=now, **values),
        )
        await session.commit()
        return now if result.rowcount == 1 else None


async def _row(record_id: int) -> Optional[TalonAutomationStart]:
    async with talon_triggers.new_session() as session:
        return await session.get(TalonAutomationStart, record_id)


async def _agent(row: TalonAutomationStart) -> Optional[Agents]:
    """The start's host's ``agents`` row (its client and customer), for the MinIO key and its OS."""
    from app.connectors.talon.services.talon_action_execution import claimed_client_id

    async with talon_triggers.new_session() as session:
        agents = (await session.execute(select(Agents).where(Agents.hostname == row.hostname))).scalars().all()
    matching = [a for a in agents if claimed_client_id(a.velociraptor_id) == row.velociraptor_id and a.customer_code == row.customer_code]
    return matching[0] if len(matching) == 1 else None


def _ended(state: Any) -> bool:
    return state in velociraptor.FLOW_FINISHED or state in velociraptor.FLOW_ERROR


async def _refusal(row: TalonAutomationStart, os_name: str) -> Optional[str]:
    """The code CoPilot would refuse this file with now, or None (module docstring, "Turned off"). A file
    whose zip is already stored isn't refused: a finisher that stopped right after storing it is
    followed by one that says so. A read that fails raises: it is no refusal."""
    async with talon_triggers.new_session() as session:
        settings = await settings_row(session)
        policy = await automation.policy_row(session, row.customer_code)
        try:
            automation.check_card_file(settings, policy, os_name, row.file_path)
            if settings.v2_enabled:
                return None
            code = "V2_OFF"
        except HTTPException as e:
            code, _ = automation.code_and_text(e)
        stored = select(AgentDataStore.id).where(AgentDataStore.flow_id == row.flow_id, AgentDataStore.artifact_name == FILE_ARTIFACT)
        return None if (await session.execute(stored)).first() is not None else code


async def _wait(row: TalonAutomationStart, os_name: str, wait: bool) -> Tuple[Any, Optional[str]]:
    """The flow's state once it has ended, or when the wait is over; or, as soon as CoPilot would refuse
    the file (asked before each poll), the refusal's code."""
    deadline = time.monotonic() + (FLOW_WAIT_SECONDS if wait else 0)
    while True:
        refused = await _refusal(row, os_name)
        if refused is not None:
            return None, refused
        state = await velociraptor.flow_state(row.velociraptor_id, row.flow_id, ROOT_ORG)
        if _ended(state) or time.monotonic() >= deadline:
            return state, None
        await asyncio.sleep(FLOW_POLL_SECONDS)


async def _stop(record_id: int, token: datetime, row: TalonAutomationStart, refused: str) -> Optional[str]:
    """Stop a file CoPilot would now refuse: its flow cancelled unless it has ended, then deleted with
    everything it left on the Velociraptor server. Not best effort, as ``_discard`` is: whatever fails
    raises, so the start goes back to ``pending`` and the next tick tries again. Velociraptor answers a
    cancel that didn't work like one that did, so the state is read back."""
    client, flow_id = row.velociraptor_id, row.flow_id
    logger.warning(f"Talon file collection {record_id}: stopping flow {flow_id} on {client}, CoPilot would refuse the file now ({refused})")
    if not _ended(await velociraptor.flow_state(client, flow_id, ROOT_ORG)):
        await velociraptor.cancel_flow(client, flow_id, ROOT_ORG)
        state = await velociraptor.flow_state(client, flow_id, ROOT_ORG)
        if state is not None and not _ended(state):
            raise RuntimeError("the cancelled flow is still running")
    await velociraptor.delete_flow(client, flow_id, ROOT_ORG)
    return await _settle(record_id, token, "failed", FILE_STOPPED)


async def _discard(client: str, flow_id: str, *, cancel: bool = False) -> None:
    """Delete the flow and everything it left on the Velociraptor server (cancelled first if it may
    still run). Best effort: retention deletes it again."""
    try:
        if cancel:
            await velociraptor.cancel_flow(client, flow_id, ROOT_ORG)
        await velociraptor.delete_flow(client, flow_id, ROOT_ORG)
    except Exception as e:  # noqa: BLE001 - retention tries again
        logger.error(f"Talon file collection: flow {flow_id} on {client} could not be deleted: {type(e).__name__}")


def skipped_for_size(messages: Iterable[str], os_name: str, requested: str) -> bool:
    """Whether the log of a flow with no ``Uploads`` row says a file at the request was found and
    skipped for its size. The artifact's own lines (``SKIPPED_PREFIX``) join a string and a path,
    which Velociraptor 0.76 makes null: both arrive as an empty message (the lab, 2026-12-04), and
    a flow that found nothing logs none, so an empty line is the found file the size check dropped.
    Where the lines are written out, one ending in ``SKIPPED_SUFFIX`` whose text after a
    ``SKIPPED_PREFIX`` is the request (``source_matches``) counts. Every other line, including the
    ones that repeat the path, says nothing: a path can hold those words."""
    for message in messages:
        message = message.rstrip()
        if not message:
            return True
        if not message.endswith(SKIPPED_SUFFIX):
            continue
        body = message[: -len(SKIPPED_SUFFIX)]
        start = body.find(SKIPPED_PREFIX)
        while start != -1:
            if paths.source_matches(os_name, requested, body[start + len(SKIPPED_PREFIX) :]):
                return True
            start = body.find(SKIPPED_PREFIX, start + 1)
    return False


def _upload(rows: List[dict], os_name: str, requested: str) -> Tuple[Optional[str], Optional[Tuple[int, str]]]:
    """The one ``Uploads`` row's verdict: (None, (size, sha256)) when it is the request with a size
    and hash; else the outcome's code (a mismatch, or a row without its size or hash)."""
    if len(rows) != 1 or not paths.source_matches(os_name, requested, rows[0].get("SourceFile")):
        return FILE_PATH_MISMATCH, None
    size, sha256 = rows[0].get("FileSize"), rows[0].get("SourceFileSha256")
    if not isinstance(size, int) or isinstance(size, bool) or not 0 <= size <= MAX_FILE_BYTES:
        return FILE_RESULT_INVALID, None
    if not isinstance(sha256, str) or not SHA256.fullmatch(sha256.lower()):
        return FILE_RESULT_INVALID, None
    return None, (size, sha256.lower())


def upload_matches(uploads: List[dict], size: int) -> bool:
    """Whether the server stored exactly one file, of the size the client listed for the request
    (``uploads()``: ``file_size`` and ``uploaded_size``, both ``size``). What a link points to, or a
    file that changed while it was read, is stored with another size than the one listed: on the
    lab (2026-12-04) a Windows file symbolic link read with ``auto`` was listed at 0 bytes and stored
    its target's 39. A sparse file, stored smaller than its size, isn't kept either."""
    if len(uploads) != 1:
        return False
    listed, stored = uploads[0].get("file_size"), uploads[0].get("uploaded_size")
    if not all(isinstance(value, int) and not isinstance(value, bool) for value in (listed, stored)):
        return False
    return listed == stored == size


async def finish(record_id: int, *, wait: bool) -> Optional[str]:
    """Move one started file collection on (module docstring): its state afterwards, or None when
    another finisher has it or it isn't one to finish."""
    token = await _claim(record_id)
    if token is None:
        return None
    try:
        return await _finish_claimed(record_id, token, wait=wait)
    except Exception as e:  # noqa: BLE001 - back to pending: the next tick tries again
        logger.error(f"Talon file collection {record_id}: finishing failed, to be tried again: {type(e).__name__}")
        await _move(record_id, token, file_state="pending")
        return "pending"


def path_os(canonical: Optional[str]) -> Optional[str]:
    """The OS a stored canonical path is in: a drive is Windows, a leading ``/`` Linux."""
    if isinstance(canonical, str) and re.match(r"[A-Za-z]:\\", canonical):
        return "windows"
    return "linux" if isinstance(canonical, str) and canonical.startswith("/") else None


def _called(row: TalonAutomationStart, what: str) -> str:
    """What the data store's note and the audit events call the collection: an automated one, or one
    a person approved on an investigation's card (talon-analyst plan AP-6b)."""
    if row.mode == automation.CARD_START_MODE:
        return f"Talon {what} approved by {row.username}"
    return f"Talon automated {what}"


async def _finish_claimed(record_id: int, token: datetime, *, wait: bool) -> Optional[str]:
    row = await _row(record_id)
    flow_id, client = (row.flow_id, row.velociraptor_id) if row is not None else (None, None)
    os_name = path_os(row.file_path) if row is not None else None
    if row is None or not flow_id or not client or os_name is None:
        return await _settle(record_id, token, "failed", FILE_RESULT_INVALID)
    state, refused = await _wait(row, os_name, wait)
    if refused is not None:
        return await _stop(record_id, token, row, refused)
    if not _ended(state):
        if utcnow() - row.created_at >= GIVE_UP:
            await _discard(client, flow_id, cancel=True)
            return await _settle(record_id, token, "failed", FILE_TIMED_OUT)
        await _move(record_id, token, file_state="pending")
        return "pending"
    if state in velociraptor.FLOW_ERROR:
        await _discard(client, flow_id)
        return await _settle(record_id, token, "failed", FILE_FLOW_FAILED)
    uploads = await velociraptor.flow_rows(client, flow_id, UPLOADS, UPLOAD_ROWS + 1, ROOT_ORG)
    if not uploads:
        logs = await velociraptor.flow_log_messages(client, flow_id, LOG_LINES, ROOT_ORG)
        skipped = skipped_for_size(logs, os_name, row.file_path)
        return await _settle(record_id, token, "too_large" if skipped else "not_found", FILE_TOO_LARGE if skipped else FILE_NOT_FOUND)
    code, found = _upload(uploads, os_name, row.file_path)
    if code is None and found is not None:
        stored_uploads = await velociraptor.flow_uploads(client, flow_id, UPLOAD_ROWS + 1, ROOT_ORG)
        if not upload_matches(stored_uploads, found[0]):
            code = FILE_SIZE_MISMATCH
    if code is not None or found is None:
        # Nothing is kept unless what Velociraptor matched and read is the request (D107 d).
        await _discard(client, flow_id)
        return await _settle(record_id, token, "mismatch" if code in (FILE_PATH_MISMATCH, FILE_SIZE_MISMATCH) else "failed", code)
    agent = await _agent(row)
    if agent is None:
        # Its agents row is gone or no longer one: there is no data store row to hang the zip on.
        await _discard(client, flow_id)
        return await _settle(record_id, token, "failed", FILE_FETCH_FAILED)
    refused = await _refusal(row, os_name)  # the reads above took a moment
    if refused is not None:
        return await _stop(record_id, token, row, refused)
    token = await _move(record_id, token)  # a heartbeat before the fetch, which can take a while
    if token is None:
        return None
    try:
        stored = await _store(row, agent, flow_id)
    except Exception as e:  # noqa: BLE001 - tried again until GIVE_UP, then nothing is kept
        logger.error(f"Talon file collection {record_id}: the zip of flow {flow_id} could not be stored: {type(e).__name__}")
        too_large = isinstance(e, HTTPException) and e.status_code == 413
        if too_large or utcnow() - row.created_at >= GIVE_UP:
            await _discard(client, flow_id)
            return await _settle(record_id, token, "failed", FILE_TOO_LARGE if too_large else FILE_FETCH_FAILED)
        await _move(record_id, token, file_state="pending")
        return "pending"
    size, sha256 = found
    state = await _settle(record_id, token, "collected", None, file_bytes=size, file_sha256=sha256)
    if state == "collected":
        await record_audit_event(
            action=AuditAction.DATASTORE_FILE_CREATE,
            actor_user_id=row.user_id,
            actor_username=row.username,
            customer_code=row.customer_code,
            entity_type="agent_datastore",
            entity_id=str(stored.id),
            new_value={
                "automation_start_id": row.id,
                "alert_id": row.alert_id,
                "velociraptor_id": client,
                "flow_id": flow_id,
                "file_path": row.file_path,
                "file_bytes": size,
                "file_sha256": sha256,
                "object_key": stored.object_key,
            },
            details=(f"{_called(row, f'file collection {row.id}')}: stored (password-protected zip, deleted after {RETENTION.days} days)"),
        )
    return state


async def _store(row: TalonAutomationStart, agent: Agents, flow_id: str) -> AgentDataStore:
    """The flow's zip, encrypted, into MinIO, and its ``agent_datastore`` row (once: a retry finds it)."""
    async with talon_triggers.new_session() as session:
        existing = (
            (
                await session.execute(
                    select(AgentDataStore).where(
                        AgentDataStore.flow_id == flow_id,
                        AgentDataStore.velociraptor_id == agent.velociraptor_id,
                    ),
                )
            )
            .scalars()
            .first()
        )
        if existing is not None:
            return existing
    data = await velociraptor.fetch_file_from_filestore(
        client_id=agent.velociraptor_id,
        flow_id=flow_id,
        org_id=ROOT_ORG,
        agent_id=agent.agent_id,
        hostname=agent.hostname,
        password=ZIP_PASSWORD,
        max_bytes=MAX_ZIP_BYTES,
    )
    if not data.get("success"):
        raise LookupError("the flow's download")
    stored = AgentDataStore(
        **file_owner(agent),
        velociraptor_id=agent.velociraptor_id,
        artifact_name=FILE_ARTIFACT,
        flow_id=flow_id,
        bucket_name=data["bucket_name"],
        object_key=data["object_key"],
        file_name=data["file_name"],
        content_type="application/zip",
        file_size=data["file_size"],
        file_hash=data["file_hash"],
        collection_time=utcnow(),
        uploaded_by=row.user_id,
        notes=(
            f"{_called(row, 'single-file collection')} (automation start {row.id}, alert {row.alert_id}): a zip encrypted with "
            f"the password {ZIP_PASSWORD}, deleted after {RETENTION.days} days"
        ),
        status="completed",
    )
    async with talon_triggers.new_session() as session:
        session.add(stored)
        await session.commit()
        await session.refresh(stored)
    return stored


async def _settle(record_id: int, token: datetime, state: str, code: Optional[str], **values: Any) -> Optional[str]:
    """The outcome on the start's row (only while this finisher holds it)."""
    moved = await _move(record_id, token, file_state=state, code=code, **values)
    if moved is None:
        return None
    logger.info(f"Talon file collection {record_id}: {state}{f' ({code})' if code else ''}")
    return state


# ── the scheduled job ─────────────────────────────────────────────────────────


async def run_due(now: Optional[datetime] = None) -> Dict[str, int]:
    """One tick of ``invoke_talon_file_collections``: the started file collections due a look
    (``pending`` the background task didn't take, ``finishing`` left stale), each polled once; then
    retention (``run_retention``)."""
    counts: Dict[str, int] = {}
    now = now or utcnow()
    t = TalonAutomationStart
    async with talon_triggers.new_session() as session:
        due = (
            (
                await session.execute(
                    select(t.id)
                    .where(
                        or_(
                            and_(t.file_state == "pending", or_(t.file_checked_at.is_(None), t.file_checked_at <= now - DUE_AFTER)),
                            and_(t.file_state == "finishing", t.file_checked_at < now - STALE_FINISH),
                        ),
                    )
                    .order_by(t.file_checked_at.asc())
                    .limit(BATCH),
                )
            )
            .scalars()
            .all()
        )
    deadline = time.monotonic() + TICK_SECONDS
    for record_id in due:
        if time.monotonic() >= deadline:
            break  # the next tick goes on
        try:
            state = await finish(record_id, wait=False)
        except Exception as e:  # noqa: BLE001 - one start must not stop the rest
            state = "error"
            logger.error(f"Talon file collections: start {record_id} failed: {type(e).__name__}")
        if state is not None:
            counts[state] = counts.get(state, 0) + 1
    counts["deleted"] = await run_retention(now)
    return counts


async def run_retention(now: Optional[datetime] = None) -> int:
    """Delete what each file start older than ``RETENTION`` left (module docstring): how many were
    deleted in full. A start whose deletion fails is tried again on a later tick, after the others."""
    now = now or utcnow()
    t = TalonAutomationStart
    async with talon_triggers.new_session() as session:
        rows = (
            (
                await session.execute(
                    select(t)
                    .where(t.file_state.in_(FINAL_STATES), t.created_at <= now - RETENTION)
                    .order_by(t.file_checked_at.asc())
                    .limit(BATCH),
                )
            )
            .scalars()
            .all()
        )
    deleted = 0
    for row in rows:
        try:
            deleted += await _delete_collection(row)
        except Exception as e:  # noqa: BLE001 - tried again on a later tick
            logger.error(f"Talon file retention: start {row.id} could not be deleted yet: {type(e).__name__}")
            async with talon_triggers.new_session() as session:
                await session.execute(update(t).where(t.id == row.id, t.file_state == row.file_state).values(file_checked_at=_tick()))
                await session.commit()
    return deleted


async def _delete_object(bucket: str, key: str) -> None:
    """Remove one MinIO object; one that is already gone is fine."""
    from miniopy_async.error import S3Error

    from app.data_store.data_store_session import create_session

    async with await create_session() as client:
        try:
            await client.remove_object(bucket, key)
        except S3Error as e:
            if e.code not in ("NoSuchKey", "NoSuchBucket"):
                raise


async def _delete_collection(row: TalonAutomationStart) -> int:
    """MinIO's objects, the ``agent_datastore`` rows, the Velociraptor flow, then the start marked
    ``deleted`` with its audit event (only by the tick that marks it)."""
    t = TalonAutomationStart
    stored: Iterable[AgentDataStore] = []
    if row.flow_id:
        async with talon_triggers.new_session() as session:
            stored = (
                (
                    await session.execute(
                        select(AgentDataStore).where(AgentDataStore.flow_id == row.flow_id, AgentDataStore.artifact_name == FILE_ARTIFACT),
                    )
                )
                .scalars()
                .all()
            )
        for item in stored:
            await _delete_object(item.bucket_name, item.object_key)
        if row.velociraptor_id:
            await velociraptor.delete_flow(row.velociraptor_id, row.flow_id, ROOT_ORG)
    async with talon_triggers.new_session() as session:
        ids = [item.id for item in stored]
        if ids:
            await session.execute(delete(AgentDataStore).where(AgentDataStore.id.in_(ids)))
        result = await session.execute(
            update(t).where(t.id == row.id, t.file_state == row.file_state).values(file_state="deleted", file_checked_at=_tick()),
        )
        await session.commit()
    if result.rowcount != 1:
        return 0
    await record_audit_event(
        action=AuditAction.DATASTORE_FILE_DELETE,
        actor_user_id=None,
        actor_username=RETENTION_ACTOR,
        customer_code=row.customer_code,
        entity_type="talon_automation_start",
        entity_id=str(row.id),
        old_value={
            "automation_start_id": row.id,
            "alert_id": row.alert_id,
            "velociraptor_id": row.velociraptor_id,
            "flow_id": row.flow_id,
            "file_path": row.file_path,
            "file_state": row.file_state,
            "object_keys": [item.object_key for item in stored],
        },
        details=(
            f"{_called(row, f'file collection {row.id}')}: deleted after {RETENTION.days} days "
            "(MinIO, the data store row, the flow and its exports on the Velociraptor server)"
        ),
    )
    return 1
