"""The per-customer automation policy, the global automation switch, and the record and caps of the
Talon service account's automated starts (talon-analyst plan AP-2; SPEC D85, D86, INV-ACT-1).

**The policy** (``talon_automation_policy``, one row per customer) says, level by level, what
talon-analyst's automatic investigations may run on the customer's endpoints: ``off``, ``shadow``
("would-have-run": a dry run, nothing runs), ``propose`` (a card a D47 approver decides, AP-5:
``talon_job_cards``) or ``auto``.
**No row means every level off.** One admin sets it (``GET``/``PUT
/api/talon/v2/automation/{customer_code}``: admin by token scope and database role; the Talon
service account refused, whatever its role, so a compromised talon-analyst can't edit its own
policy). Level 1, and every mode below ``auto``, may be set directly (no shadow gate, Q2/Q6). **At
levels 2-4, ``auto`` is earned or overridden** (talon-analyst plan AP-2b, SPEC D104;
``talon_automation_gate``): the ``PUT`` stores the admin's choice as the level's target, a target of
``auto`` runs as ``propose`` until an admin promotes it (``POST …/promote``: on evidence, or with
``acknowledge_no_evidence``), and CoPilot demotes it back by itself. People judge the automated starts
and dry runs (``PUT /automation/starts/{id}/judgment``); their judgments are the evidence. Raising
level 3 or 4 needs ``acknowledge_risk: true``, recorded with the admin (Q7: one admin). No level can
be raised for a customer the Talon service user isn't assigned to. Every change is audited
``talon_automation.policy_update`` with the old and new values.

**The switch** (``talon_connector_settings.automation_enabled``, ``GET``/``PUT
/api/talon/v2/settings/automation``, admin only, audited the same way): off, every automated start
and dry run is refused, whatever the rows say, and a single file not kept yet is cancelled
(``talon_file_collections``, "Turned off"); another collection already started goes on. Off by default.

**What CoPilot checks** on the service account's start (``talon_collections.start``) and dry run
(``talon_collections.dry_run``), after AP-2a's ``ALERT_REQUIRED``: the switch, the customer's row,
the level CoPilot classifies itself (``classify``: an auto-run artifact is level 1, another catalogue
artifact level 2, anything else no level) and its mode (``auto`` to start; ``shadow`` or ``auto``
for a dry run, and ``propose`` too at levels 2-4, talon-analyst SPEC D105 d: a talon-analyst without
AP-5's cards records a dry run there), the level's
own checks (level 1: EA-4b's allowlist and definition pins; level 2, talon-analyst plan AP-6a: the
artifact on the customer's ``level_2_artifacts`` (``check_level_2_list``), approved for the deployment
with its definition pins, by name only at the catalogue's pins; levels 3-4 aren't startable yet), the
host lock, AP-2a's trigger record, then the caps (``reserve_start``).

**Level 2's single files** (talon-analyst plan AP-6f, SPEC D107) take the same route with
``file_path``: ``Generic.Collectors.File`` is level 2 only then (``classify(artifact, file=True)``),
runs in the stricter of level 2's mode and the customer's ``file_mode``
(``TalonAutomationPolicy.file_effective_mode``), and is checked against the deployment's approval, the
host's OS, the path rules, the deny list and the customer's globs for that OS (``check_file_policy``;
``talon_file_paths``) and against where the path came from (``talon_file_collections``), each time
with the policy as it is then. Its caps are its own (``files_per_alert``, which a start that collected
nothing doesn't use up, ``FILE_STATES_NOTHING``; ``files_per_customer_day`` and
``file_bytes_per_customer_day`` over a rolling 24 hours), besides the per-host and per-customer hourly
ones. The bytes are counted once a file is collected, so a customer's day can go over
``file_bytes_per_customer_day`` by the files started before the sum reached it (each at most 50 MiB).

**A file an investigation's card asks for** (talon-analyst plan AP-6b; ``talon_job_cards``) is started by
the person who approves the card. ``reserve_card_file`` holds it to the same policy under the same lock
(``check_card_file``: files on ``propose`` or ``auto``), with no cap (a person decided), and writes its
``talon_automation_start`` row (``mode = propose``, the approver's) with its audit row before the flow
starts. That row isn't an automated action: it is in no list of them (``list_starts``), can't be judged
(the card's decision is the gate's evidence) and counts in nothing but the customer's
``files_per_customer_day`` and ``file_bytes_per_customer_day``, which the next automated file meets. The
finisher, which asks ``check_card_file`` again until the file is kept, and retention treat it as any file
start's (``talon_file_collections``).

The caps of every start:

- **per alert**: level 1, AP-2a's ``talon_automation_alert_cap`` slot (2 per 2-hour window, every
  job together), its guarded ``UPDATE``; level 2, its own ``level_2_artifacts_per_alert`` (1 per 2
  hours, every job together), counted from ``talon_automation_start``, so it never takes one of
  level 1's slots (talon-analyst plan Q9);
- **per host**: 6 automated starts per hour, every level together, counted by client id;
- **per customer**: 10 collections per hour, levels 1-2 together.

All of it in **one transaction** under the customer's policy row locked ``FOR UPDATE`` (so the
customer's starts are serialized and the counts can't race), which re-reads the switch and the row
(CoPilot enforces its *current* policy, D86 e), takes the alert's slot, counts
``talon_automation_start``, writes the start's row (``reserved``) and its
``talon_automation.start`` audit row, and commits **before the flow starts**. No committed record,
no start (500 ``CAP_UNRECORDED``). A refusal there rolls everything back, the alert's slot included.
After the start the row gets its flow id (``finish_start``). Over a cap is a fixed 429.

A dry run counts its own ``shadow`` rows instead (so the would-have-run list shows what ``auto``
would have done, "capped" included) and never counts against the ``auto`` caps. At most
``DRY_RUNS_PER_CUSTOMER_HOUR`` dry runs are recorded per customer per hour (429, unrecorded).

Every change of the policy or the switch writes its audit row in the change's own transaction
(``_audit_row``), so a change can't commit without it; a refused change is audited as a failure.
"""
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Sequence
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import and_
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models.audit import AuditAction
from app.audit.models.audit import AuditLog
from app.audit.models.audit import AuditResult
from app.audit.services.audit import _client_ip
from app.audit.services.audit import record_audit_event
from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.connectors.talon.models.talon_v2 import AUTOMATION_LEVELS
from app.connectors.talon.models.talon_v2 import AUTOMATION_MODES
from app.connectors.talon.models.talon_v2 import GATED_LEVELS
from app.connectors.talon.models.talon_v2 import TalonAutomationPolicy
from app.connectors.talon.models.talon_v2 import TalonAutomationStart
from app.connectors.talon.models.talon_v2 import TalonConnectorSettings
from app.connectors.talon.schema.talon_automation import TalonAutomationJudgmentResponse
from app.connectors.talon.schema.talon_automation import TalonAutomationJudgmentUpdate
from app.connectors.talon.schema.talon_automation import TalonAutomationPolicyResponse
from app.connectors.talon.schema.talon_automation import TalonAutomationPolicyUpdate
from app.connectors.talon.schema.talon_automation import TalonAutomationPromote
from app.connectors.talon.schema.talon_automation import TalonAutomationStartItem
from app.connectors.talon.schema.talon_automation import TalonAutomationStartsResponse
from app.connectors.talon.schema.talon_automation import TalonAutomationSwitchResponse
from app.connectors.talon.services import talon_automation_gate as gate
from app.connectors.talon.services import talon_file_paths as paths
from app.connectors.talon.services import talon_triggers
from app.connectors.talon.services.talon_service_account import DEFAULT_SERVICE_USERNAME
from app.connectors.talon.services.talon_service_account import effective_username
from app.connectors.talon.services.talon_service_account import is_service_account
from app.connectors.talon.services.talon_service_account import settings_row
from app.connectors.talon.services.talon_service_account import user_id_for
from app.connectors.talon.utils.v2_client import TALON_CONNECTOR
from app.connectors.velociraptor.services.talon_catalogue import LEVEL_2_ARTIFACTS
from app.connectors.velociraptor.services.talon_catalogue import TALON_AUTO_RUN
from app.connectors.velociraptor.services.talon_catalogue import TALON_CATALOGUE
from app.db.universal_models import Customers
from app.middleware.customer_access import customer_access_handler
from app.time_utils import now_utc

#: The caps (plan Q9, D85 h), by name, with their defaults. A policy may only lower them. CoPilot
#: enforces ``ENFORCED_CAPS`` on starts today; the others are stored for the levels that use them
#: (AP-7 commands).
CAP_DEFAULTS: Mapping[str, int] = {
    "per_alert": talon_triggers.PER_ALERT_CAP,  # level 1 per run, enforced per alert per 2 h (AP-2a)
    "per_host_hour": 6,  # automated starts per host per hour, every level together
    "per_customer_hour": 10,  # collections per customer per hour, levels 1-2 together
    "level_2_artifacts_per_alert": 1,
    "files_per_alert": 1,
    "files_per_customer_day": 10,
    "file_bytes_per_customer_day": 500 * 1024 * 1024,
    "commands_per_alert": 3,
    "free_form_per_alert": 1,
    "commands_per_customer_day": 20,
}
ENFORCED_CAPS = (
    "per_alert",
    "per_host_hour",
    "per_customer_hour",
    "level_2_artifacts_per_alert",
    "files_per_alert",
    "files_per_customer_day",
    "file_bytes_per_customer_day",
)
#: The levels whose ``auto`` starts CoPilot can make today: level 2's artifacts since AP-6a (SPEC D105)
#: and its single files since AP-6f (D107); levels 3-4 come with AP-7/8.
STARTABLE_LEVELS = (1, 2)
#: Level 2's single files (talon-analyst plan AP-6f, D107): the one artifact a file is collected with.
FILE_ARTIFACT = "Generic.Collectors.File"
#: A file start that collected nothing, since no file was at the path or it was over the size limit,
#: doesn't use up ``files_per_alert`` (talon-analyst SPEC D109): malware often deletes the file it
#: dropped, and the alert's one file should be one that is there. Every start counts as one of the
#: alert's ``FILE_TRIES_PER_ALERT``, and in the hourly caps and ``files_per_customer_day``.
FILE_STATES_NOTHING = ("not_found", "too_large")
FILE_TRIES_PER_ALERT = 3
HOUR = timedelta(hours=1)
#: The customer's file caps count a rolling day (D107 d).
DAY = timedelta(hours=24)
#: What ``auto`` and the dry run count.
COUNTED_AUTO = ("reserved", "started", "failed", "unknown")
WOULD_START = "would_start"
#: The modes a level (or its files) must have for an investigation's card to be shown and run:
#: ``propose``, or ``auto`` (a call talon-analyst downgraded, injection included, becomes a card).
CARD_MODES = frozenset({"propose", "auto"})
#: The ``mode`` of the row a card's approved file start leaves (talon-analyst plan AP-6b), and its
#: verdicts the customer's day caps count: every one that started, or may have.
CARD_START_MODE = "propose"
CARD_STARTED = "card_started"
COUNTED_CARDS = ("reserved", CARD_STARTED, "unknown")
#: The rows people read and judge as automated actions (``list_starts``): never a card's.
LISTED_MODES = ("auto", "shadow")
#: The bound on recorded dry runs per customer per hour (every verdict): over it, a 429, unrecorded.
#: Well above what ``auto``'s caps let through (10 an hour), so it only stops a flood.
DRY_RUNS_PER_CUSTOMER_HOUR = 60
RANK = {mode: rank for rank, mode in enumerate(AUTOMATION_MODES)}

#: The honest risk (D85), acknowledged by the admin who raises level 3 or 4.
RISK_TEXT = (
    "At levels 3 and 4 an automatic investigation runs commands on the alert's host without a person approving each one. "
    "Anyone who can write text into this customer's logs can try to steer such a command onto that host. The filters, the "
    "injection downgrade and the caps reduce this risk; they don't remove it."
)

# ── fixed texts ───────────────────────────────────────────────────────────────
#: The start route's refusals (also the dry run's verdicts): fixed texts, never a part of the request.
AUTOMATION_OFF = "not started: automated endpoint actions are turned off in CoPilot (Talon settings, automation)"
NO_POLICY = "not started: this customer has no automation policy in CoPilot, so every level is off"
LEVEL_OFF = "not started: the customer's automation policy has this level off"
LEVEL_SHADOW = "not started: the customer's automation policy has this level in shadow mode (would-have-run), which runs nothing"
LEVEL_PROPOSE = "not started: the customer's automation policy has this level in propose mode, which runs only what an analyst approves"
NOT_AUTOMATABLE = "The Talon service account may not start this collection"  # the same text as EA-4b's SERVICE_REFUSED
LEVEL_NOT_AVAILABLE = "not started: CoPilot can't start this level's automated actions yet"
HOST_CAP = "not started: this host has reached its hourly cap of automated starts"
NOT_ON_LIST = "not started: this artifact isn't on the customer's level-2 list in its automation policy"
LEVEL_2_ALERT_CAP = "not started: this alert has reached its cap of automated level-2 collections"
CUSTOMER_CAP = "not started: this customer has reached its hourly cap of automated collections"
#: Level 2's single files (talon-analyst plan AP-6f, D107).
FILE_OFF = "not started: the customer's automation policy has single files off (its file mode, or level 2's mode)"
FILE_SHADOW = "not started: the customer's automation policy runs single files in shadow mode (would-have-run), which runs nothing"
FILE_PROPOSE = "not started: the customer's automation policy runs single files in propose mode, which runs only what an analyst approves"
FILE_NOT_APPROVED = "not started: single-file collection isn't approved for automation in CoPilot (Talon v2 settings, collections)"
FILE_HOST_OS = "not started: CoPilot collects single files only from Windows and Linux hosts, and this host's OS is neither"
FILE_PATH_TEXTS = {
    paths.FILE_PATH_REFUSED: "not started: the file path isn't one CoPilot's path rules accept",
    paths.FILE_DENIED: "not started: the file is on CoPilot's list of files it never collects automatically",
    paths.FILE_NOT_ALLOWED: "not started: none of the customer's file globs for this host's OS allows this path",
}
FILE_ALERT_CAP = "not started: this alert has reached its cap of automatically collected files"
FILE_DAY_CAP = "not started: this customer has reached its cap of automatically collected files (files or bytes) for the last 24 hours"
DRY_RUN_UNRECORDED = "CoPilot could not record the dry run"
DRY_RUN_CAP = "not recorded: this customer has reached its hourly bound on dry runs"
#: The routes' own refusals.
ADMIN_ONLY = "Only an admin may read or change the Talon automation policy"
SERVICE_REFUSED = "The Talon service account may not read or change the Talon automation policy"
NO_CUSTOMER = "customer_code is not a customer"
VERSION_CHANGED = "The automation policy changed since it was read; read it again and review the change"
RISK_NOT_ACKNOWLEDGED = "Raising level 3 or 4 needs acknowledge_risk: true (the admin acknowledges the risk text)"
SERVICE_USER_UNASSIGNED = "No level can be raised: the Talon service user isn't assigned to this customer"
BAD_ARTIFACTS = "level_2_artifacts may only add Talon catalogue artifacts outside the auto-run subset (level 1's)"
NOT_APPROVED_ARTIFACTS = (
    "level_2_artifacts may only add artifacts approved for automation level 2 in CoPilot (Talon v2 settings, collections)"
)
BAD_GLOBS = (
    "file_allow_globs: at most 32 globs per OS, each an absolute path in that OS's form of at most 512 characters, where * "
    "matches within a folder, ** any number of folders and ? one character (no [ ] { }, no . or .. folders, and nothing the "
    "file path rules refuse); globs already stored may stay"
)
BAD_CAPS = "caps: only known cap names, each a whole number between 0 and its default"
#: The agreement gate's refusals (talon-analyst plan AP-2b, D104).
NOT_TARGET_AUTO = "This level's mode isn't auto: set it to auto first (PUT), then promote it"
NO_START = "No such automated start"
JUDGE_ROLES = "Only an admin, or a responder assigned to the customer, may judge Talon's automated actions"
SERVICE_JUDGE_REFUSED = "The Talon service account may not read or judge automated actions"
NOT_JUDGEABLE = "Only a dry run, or an automated start that started or may have, can be judged"
REASON_REQUIRED = "A disagree judgment needs a reason from the list"
REASON_NOT_ALLOWED = "Only a disagree judgment takes a reason"
STARTS_ROLES = "Only an admin, an analyst or a responder may read the automated actions"
#: D47 and D76: who may approve an endpoint collection or command, and so judge one (by ``role_id``).
JUDGE_ROLE_IDS = frozenset({RoleEnum.admin, RoleEnum.responder})
READ_ROLE_IDS = frozenset({RoleEnum.admin, RoleEnum.analyst, RoleEnum.responder})
STARTS_PAGE_MAX = 200

MODE_REFUSAL = {"off": LEVEL_OFF, "shadow": LEVEL_SHADOW, "propose": LEVEL_PROPOSE}
FILE_MODE_REFUSAL = {"off": FILE_OFF, "shadow": FILE_SHADOW, "propose": FILE_PROPOSE}


def utcnow() -> datetime:
    return talon_triggers.utcnow()


# ── the gate ──────────────────────────────────────────────────────────────────


def classify(artifact: str, file: bool = False) -> Optional[int]:
    """CoPilot's own level for a collection (D86 d), by name: an auto-run artifact is level 1 (its
    parameters are then held to the pins, ``auto_run_violation``), another catalogue artifact level
    2, anything else none (never startable by the service account). A single file (``file``: the
    body names ``file_path``, talon-analyst plan AP-6f) is level 2 with ``Generic.Collectors.File``
    and nothing else."""
    if file:
        return 2 if artifact == FILE_ARTIFACT else None
    if artifact in TALON_AUTO_RUN:
        return 1
    if artifact in TALON_CATALOGUE:
        return 2
    return None


async def policy_row(session: AsyncSession, customer_code: Optional[str], lock: bool = False) -> Optional[TalonAutomationPolicy]:
    if not customer_code:
        return None
    query = select(TalonAutomationPolicy).where(TalonAutomationPolicy.customer_code == customer_code)
    if lock:
        query = query.with_for_update()
    row = (await session.execute(query)).scalars().first()
    # MySQL compares case-insensitively; a policy is the exact customer's.
    return row if isinstance(row, TalonAutomationPolicy) and row.customer_code == customer_code else None


def check_policy(
    settings: Optional[TalonConnectorSettings],
    policy: Optional[TalonAutomationPolicy],
    level: Optional[int],
    *,
    dry_run: bool,
    file: bool = False,
) -> None:
    """The switch, the row, the level and its mode, in that order: a fixed 403 unless the level is
    on ``auto`` (a dry run: ``shadow`` or ``auto``, and ``propose`` at levels 2-4, so a level whose
    target is ``auto`` gathers evidence while it runs as ``propose`` on a talon-analyst that records
    dry runs there rather than AP-5's cards: talon-analyst SPEC D105 d) and startable here. Anything
    not on ``auto`` is never started (D86 i); a card runs only once a person approves it
    (``talon_job_cards``). A single file (``file``, AP-6f) runs in the stricter of level 2's mode and
    the customer's ``file_mode`` (``file_effective_mode``), with its own texts."""
    if settings is None or not settings.automation_enabled:
        raise HTTPException(status_code=403, detail=AUTOMATION_OFF)
    if policy is None:
        raise HTTPException(status_code=403, detail=NO_POLICY)
    if level is None:
        raise HTTPException(status_code=403, detail=NOT_AUTOMATABLE)
    mode = policy.file_effective_mode() if file else policy.mode(level)
    recorded = mode == "shadow" or (mode == "propose" and level in GATED_LEVELS)
    if mode != "auto" and not (dry_run and recorded):
        refusals = FILE_MODE_REFUSAL if file else MODE_REFUSAL
        raise HTTPException(status_code=403, detail=refusals.get(mode, FILE_OFF if file else LEVEL_OFF))
    if level not in STARTABLE_LEVELS:
        raise HTTPException(status_code=403, detail=LEVEL_NOT_AVAILABLE)


def check_level_2_list(policy: Optional[TalonAutomationPolicy], level: Optional[int], artifact: str) -> None:
    """Level 2's own policy check (talon-analyst plan AP-6a): a fixed 403 unless the artifact is on the
    customer's ``level_2_artifacts``. Exact names: the list is the admin's choice for this customer."""
    if level == 2 and artifact not in ((policy.level_2_artifacts if policy is not None else None) or []):
        raise HTTPException(status_code=403, detail=NOT_ON_LIST)


def file_globs(policy: Optional[TalonAutomationPolicy], os_name: Optional[str]) -> List[str]:
    """The customer's stored file globs for the OS, strings only (the matcher ignores the invalid ones)."""
    stored = policy.file_allow_globs if policy is not None and isinstance(policy.file_allow_globs, dict) else {}
    globs = stored.get(os_name) if isinstance(os_name, str) else None
    return [glob for glob in globs if isinstance(glob, str)] if isinstance(globs, list) else []


def check_file_policy(
    settings: Optional[TalonConnectorSettings],
    policy: Optional[TalonAutomationPolicy],
    os_name: Optional[str],
    file_path: str,
) -> str:
    """Level 2's file checks against the deployment and the policy as they are now (talon-analyst
    plan AP-6f, D107 d), each a fixed 403, in order: the deployment's approval (its definition pin is
    ``talon_collections``'), then ``_check_file_path``. Returns the canonical path. Where the path came
    from is ``talon_file_collections.check_provenance``'s."""
    if settings is None or not settings.file_collection_approved:
        raise HTTPException(status_code=403, detail=FILE_NOT_APPROVED)
    return _check_file_path(policy, os_name, file_path)


def _check_file_path(policy: Optional[TalonAutomationPolicy], os_name: Optional[str], file_path: str) -> str:
    """The host's OS (``os_name``: ``talon_file_collections.file_os`` of CoPilot's ``agents`` row), the
    path rules, the deny list and the customer's globs for that OS (``talon_file_paths.check``), each a
    fixed 403. Returns the canonical path."""
    if os_name not in paths.OS_NAMES:
        raise HTTPException(status_code=403, detail=FILE_HOST_OS)
    code, canonical = paths.check(os_name, file_path, file_globs(policy, os_name))
    if code is not None or canonical is None:
        raise HTTPException(status_code=403, detail=FILE_PATH_TEXTS.get(code, FILE_PATH_TEXTS[paths.FILE_PATH_REFUSED]))
    return canonical


def check_card_file(
    settings: Optional[TalonConnectorSettings],
    policy: Optional[TalonAutomationPolicy],
    os_name: Optional[str],
    file_path: str,
    *,
    binding: bool = False,
) -> str:
    """What an investigation's file card is held to each time CoPilot looks at it (talon-analyst plan
    AP-6b, D107 d; ``talon_job_cards``: when it is bound, before the claim and after the host's lock;
    then ``reserve_card_file``), with the settings and the policy as they are then: the switch, the
    row, files on ``propose`` or ``auto`` (``file_effective_mode``: a ``file_mode`` turned ``off`` stops
    the next card too), then ``check_file_policy``. A fixed 403 otherwise; returns the canonical path.

    ``binding``: all of it but the deployment's approval, which an admin can still give while the card
    waits (``talon_job_cards.file_refusal``)."""
    if settings is None or not settings.automation_enabled:
        raise HTTPException(status_code=403, detail=AUTOMATION_OFF)
    if policy is None:
        raise HTTPException(status_code=403, detail=NO_POLICY)
    mode = policy.file_effective_mode()
    if mode not in CARD_MODES:
        raise HTTPException(status_code=403, detail=FILE_MODE_REFUSAL.get(mode, FILE_OFF))
    if binding:
        return _check_file_path(policy, os_name, file_path)
    return check_file_policy(settings, policy, os_name, file_path)


def stored_file_path(os_name: Optional[str], file_path: Optional[str]) -> Optional[str]:
    """What a start or dry run row records as its path: the canonical path, or, for one the path
    rules refuse, the request with every character outside printable ASCII written ``<U+XXXX>``
    (so it can be stored, and shows what it held), cut at ``MAX_PATH`` characters."""
    if file_path is None:
        return None
    if os_name in paths.OS_NAMES:
        try:
            return paths.canonical_path(os_name, file_path)
        except paths.PathRefused:
            pass
    shown = "".join(ch if " " <= ch <= "~" else f"<U+{ord(ch):04X}>" for ch in file_path[: paths.MAX_PATH])
    return shown + ("<...>" if len(file_path) > paths.MAX_PATH else "")


def level_2_approved(settings: Optional[TalonConnectorSettings]) -> Optional[frozenset]:
    """The level-2 artifacts approved for the deployment (talon-analyst SPEC D105 c), level-2 names only;
    None when none were ever approved."""
    if settings is None or settings.level_2_allowed_artifacts is None:
        return None
    return frozenset(name for name in settings.level_2_allowed_artifacts if isinstance(name, str) and name in LEVEL_2_ARTIFACTS)


def effective_caps(policy: Optional[TalonAutomationPolicy]) -> Dict[str, int]:
    """The defaults, lowered by the row's overrides (never raised, whatever is stored)."""
    caps = dict(CAP_DEFAULTS)
    for name, value in ((policy.caps if policy is not None else None) or {}).items():
        if name in caps and isinstance(value, int) and not isinstance(value, bool):
            caps[name] = max(0, min(caps[name], value))
    return caps


async def _count(session: AsyncSession, *conditions: Any) -> int:
    return int((await session.execute(select(func.count()).select_from(TalonAutomationStart).where(*conditions))).scalar_one())


async def _cap_refusal(
    session: AsyncSession,
    caps: Mapping[str, int],
    *,
    mode: str,
    verdicts: Sequence[str],
    customer_code: str,
    client: str,
    now: datetime,
) -> Optional[str]:
    """The per-host and per-customer caps, counted from ``talon_automation_start`` rows of ``mode``."""
    counted = (TalonAutomationStart.mode == mode, TalonAutomationStart.verdict.in_(verdicts), TalonAutomationStart.created_at >= now - HOUR)
    if await _count(session, *counted, TalonAutomationStart.velociraptor_id == client) >= caps["per_host_hour"]:
        return HOST_CAP
    if (
        await _count(session, *counted, TalonAutomationStart.customer_code == customer_code, TalonAutomationStart.level.in_((1, 2)))
        >= caps["per_customer_hour"]
    ):
        return CUSTOMER_CAP
    return None


async def _file_cap_refusal(
    session: AsyncSession,
    caps: Mapping[str, int],
    *,
    mode: str,
    verdicts: Sequence[str],
    alert_id: int,
    customer_code: str,
    now: datetime,
) -> Optional[str]:
    """Level 2's file caps (talon-analyst plan AP-6f, D107 d), counted from ``talon_automation_start``
    file rows of ``mode``: ``files_per_alert`` in the per-alert window, without the starts that
    collected nothing (``FILE_STATES_NOTHING``; at most ``FILE_TRIES_PER_ALERT`` starts with them, D109),
    then the customer's files and collected bytes over a rolling day (``DAY``). A file's bytes count
    once it is collected. An ``auto`` start's day also counts the files people approved on cards
    (``COUNTED_CARDS``, AP-6b)."""
    own = and_(TalonAutomationStart.mode == mode, TalonAutomationStart.verdict.in_(verdicts))
    file = TalonAutomationStart.artifact == FILE_ARTIFACT
    tries = (
        own,
        file,
        TalonAutomationStart.alert_id == alert_id,
        TalonAutomationStart.created_at >= now - talon_triggers.WINDOW,
    )
    state = TalonAutomationStart.file_state
    used = await _count(session, *tries, or_(state.is_(None), state.notin_(FILE_STATES_NOTHING)))
    if used >= caps["files_per_alert"] or await _count(session, *tries) >= FILE_TRIES_PER_ALERT:
        return FILE_ALERT_CAP
    cards = and_(TalonAutomationStart.mode == CARD_START_MODE, TalonAutomationStart.verdict.in_(COUNTED_CARDS))
    day = (
        or_(own, cards) if mode == "auto" else own,
        file,
        TalonAutomationStart.customer_code == customer_code,
        TalonAutomationStart.created_at >= now - DAY,
    )
    if await _count(session, *day) >= caps["files_per_customer_day"]:
        return FILE_DAY_CAP
    collected = (await session.execute(select(func.coalesce(func.sum(TalonAutomationStart.file_bytes), 0)).where(*day))).scalar_one()
    if int(collected or 0) >= caps["file_bytes_per_customer_day"]:
        return FILE_DAY_CAP
    return None


def _start_row(
    *,
    user: Any,
    binding: Optional[talon_triggers.Binding],
    alert_id: int,
    customer_code: str,
    hostname: str,
    client: str,
    level: Optional[int],
    mode: str,
    artifact: str,
    parameters: Iterable[Tuple[str, str]],
    job_id: Optional[str],
    verdict: str,
    code: Optional[str],
    policy: Optional[TalonAutomationPolicy],
    now: datetime,
    model: Optional[str] = None,
    file_path: Optional[str] = None,
) -> TalonAutomationStart:
    return TalonAutomationStart(
        model=model,
        file_path=file_path,
        customer_code=customer_code,
        alert_id=alert_id,
        hostname=hostname,
        velociraptor_id=client,
        level=level,
        mode=mode,
        artifact=artifact,
        parameters=[[key, value] for key, value in parameters],
        trigger_id=binding.trigger_id if binding else None,
        trigger_source=binding.source if binding else None,
        trigger_user_id=binding.user_id if binding else None,
        trigger_username=binding.username if binding else None,
        job_id=job_id,
        verdict=verdict,
        code=code,
        policy_version=policy.version if policy is not None else None,
        user_id=getattr(user, "id", None),
        username=getattr(user, "username", None),
        created_at=now,
    )


async def reserve_start(
    *,
    user: Any,
    binding: talon_triggers.Binding,
    customer_code: str,
    hostname: str,
    client: str,
    level: int,
    artifact: str,
    parameters: Sequence[Tuple[str, str]],
    job_id: Optional[str],
    request: Optional[Request],
    model: Optional[str] = None,
    file_path: Optional[str] = None,
    os_name: Optional[str] = None,
) -> int:
    """The policy re-check, the caps, the start's row and its audit row, in one transaction under the
    customer's policy row lock, committed before the flow starts (module docstring). Returns the
    row's id; a fixed 403 or 429 otherwise (nothing kept), or 500 ``CAP_UNRECORDED`` (no start).
    ``file_path`` (a single file, AP-6f): its checks again with the policy as it is now
    (``check_file_policy``, on ``os_name``, the locked ``agents`` row's), then its own caps; the row
    records the canonical path."""
    try:
        async with talon_triggers.new_session() as session:
            await talon_triggers.ensure_cap_row(session, binding)
            policy = await policy_row(session, customer_code, lock=True)
            settings = await settings_row(session)
            file = file_path is not None
            check_policy(settings, policy, level, dry_run=False, file=file)
            canonical = check_file_policy(settings, policy, os_name, file_path) if file else None
            if not file:
                check_level_2_list(policy, level, artifact)
            caps, now = effective_caps(policy), utcnow()
            if file:
                refused = await _file_cap_refusal(
                    session,
                    caps,
                    mode="auto",
                    verdicts=COUNTED_AUTO,
                    alert_id=binding.alert_id,
                    customer_code=customer_code,
                    now=now,
                )
                if refused is not None:
                    logger.warning(f"Refused an automated file start for alert {binding.alert_id}: {refused}")
                    raise HTTPException(status_code=429, detail=refused)
            elif level == 2:
                # Level 2's own per-alert cap (Q9), counted under this lock: never one of level 1's slots.
                if (
                    await _alert_count(session, binding.alert_id, level, mode="auto", verdicts=COUNTED_AUTO, now=now)
                    >= caps["level_2_artifacts_per_alert"]
                ):
                    logger.warning(f"Refused an automated level-2 start for alert {binding.alert_id}: its per-alert cap is reached")
                    raise HTTPException(status_code=429, detail=LEVEL_2_ALERT_CAP)
            elif not await talon_triggers._take_slot(session, binding.alert_id, customer_code, now, caps["per_alert"]):
                logger.warning(
                    f"Refused an automated start for alert {binding.alert_id}: the per-alert cap ({caps['per_alert']}) is reached",
                )
                raise HTTPException(status_code=429, detail=talon_triggers.ALERT_CAP)
            refused = await _cap_refusal(
                session,
                caps,
                mode="auto",
                verdicts=COUNTED_AUTO,
                customer_code=customer_code,
                client=client,
                now=now,
            )
            if refused is not None:
                logger.warning(f"Refused an automated start on {client} for {customer_code}: {refused}")
                raise HTTPException(status_code=429, detail=refused)
            row = _start_row(
                user=user,
                binding=binding,
                alert_id=binding.alert_id,
                customer_code=customer_code,
                hostname=hostname,
                client=client,
                level=level,
                mode="auto",
                artifact=artifact,
                parameters=parameters,
                job_id=job_id,
                verdict="reserved",
                code=None,
                policy=policy,
                now=now,
                model=model,
                file_path=canonical,
            )
            session.add(row)
            await session.flush()
            session.add(
                _audit_row(
                    user=user,
                    action=AuditAction.TALON_AUTOMATION_START,
                    customer_code=customer_code,
                    entity_type="talon_automation_start",
                    entity_id=str(row.id),
                    new_value={
                        "automation_start_id": row.id,
                        "level": level,
                        "mode": "auto",
                        "artifact": artifact,
                        **({"file_path": canonical} if file else {}),
                        "hostname": hostname,
                        "velociraptor_id": client,
                        "policy_version": row.policy_version,
                        **binding.audit_values(job_id),
                    },
                    request=request,
                    details=f"Automated level {level} {'file ' if file else ''}start reserved for alert {binding.alert_id} ({binding.source})",
                ),
            )
            await session.commit()
            return row.id
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - no committed record, no start
        logger.error(f"Could not record an automated start for alert {binding.alert_id}: {type(e).__name__}")
        raise HTTPException(status_code=500, detail=talon_triggers.CAP_UNRECORDED) from None


async def reserve_card_file(
    *,
    user: Any,
    action_id: str,
    alert_id: int,
    customer_code: str,
    hostname: str,
    client: str,
    job_id: str,
    model: Optional[str],
    file_path: str,
    os_name: Optional[str],
    request: Optional[Request],
) -> int:
    """An approved file card's start (talon-analyst plan AP-6b; module docstring): ``check_card_file``
    again under the customer's policy row lock, then its row (``mode = propose``, ``reserved``, the
    approver's) and audit row, committed before the flow starts. No cap: a person approved it.
    Returns the row's id; a fixed 403 otherwise (nothing kept), or 500 ``CAP_UNRECORDED`` (no start)."""
    try:
        async with talon_triggers.new_session() as session:
            policy = await policy_row(session, customer_code, lock=True)
            settings = await settings_row(session)
            canonical = check_card_file(settings, policy, os_name, file_path)
            level = classify(FILE_ARTIFACT, file=True)
            row = _start_row(
                user=user,
                binding=None,
                alert_id=alert_id,
                customer_code=customer_code,
                hostname=hostname,
                client=client,
                level=level,
                mode=CARD_START_MODE,
                artifact=FILE_ARTIFACT,
                parameters=(),
                job_id=job_id,
                verdict="reserved",
                code=None,
                policy=policy,
                now=utcnow(),
                model=model,
                file_path=canonical,
            )
            session.add(row)
            await session.flush()
            session.add(
                _audit_row(
                    user=user,
                    action=AuditAction.TALON_AUTOMATION_START,
                    customer_code=customer_code,
                    entity_type="talon_automation_start",
                    entity_id=str(row.id),
                    new_value={
                        "automation_start_id": row.id,
                        "level": level,
                        "mode": CARD_START_MODE,
                        "artifact": FILE_ARTIFACT,
                        "file_path": canonical,
                        "hostname": hostname,
                        "velociraptor_id": client,
                        "policy_version": row.policy_version,
                        "alert_id": alert_id,
                        "job_id": job_id,
                        "talon_action_id": action_id,
                    },
                    request=request,
                    details=f"Level {level} file start reserved for an approved card of alert {alert_id}",
                ),
            )
            await session.commit()
            return row.id
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - no committed record, no start
        logger.error(f"Could not record the file start of Talon card {action_id}: {type(e).__name__}")
        raise HTTPException(status_code=500, detail=talon_triggers.CAP_UNRECORDED) from None


async def finish_start(
    record_id: int,
    verdict: str,
    flow_id: Optional[str] = None,
    code: Optional[str] = None,
    file_state: Optional[str] = None,
) -> None:
    """The start's outcome on its row. Best effort: the slot is spent and audited either way.

    ``file_state`` (a single file's start: ``pending``) hands the flow to the finisher
    (``talon_file_collections``), which moves it on from there."""
    values = {"verdict": verdict, "flow_id": flow_id, "code": code, "finished_at": utcnow()}
    if file_state is not None:
        values.update(file_state=file_state, file_checked_at=utcnow().replace(microsecond=0))
    try:
        async with talon_triggers.new_session() as session:
            await session.execute(
                update(TalonAutomationStart).where(TalonAutomationStart.id == record_id).values(**values),
            )
            await session.commit()
    except Exception as e:  # noqa: BLE001 - logged, never the start's answer
        logger.error(f"Could not record the outcome of automated start {record_id}: {type(e).__name__}")


async def _alert_count(
    session: AsyncSession,
    alert_id: int,
    level: Optional[int],
    *,
    mode: str,
    verdicts: Sequence[str],
    now: datetime,
) -> int:
    """The alert's rows of ``level`` and ``mode`` in the per-alert window (2 hours, every job
    together), single files left out: they have caps of their own (``_file_cap_refusal``)."""
    return await _count(
        session,
        TalonAutomationStart.mode == mode,
        TalonAutomationStart.verdict.in_(verdicts),
        TalonAutomationStart.alert_id == alert_id,
        TalonAutomationStart.level == level,
        TalonAutomationStart.created_at >= now - talon_triggers.WINDOW,
        or_(TalonAutomationStart.artifact.is_(None), TalonAutomationStart.artifact != FILE_ARTIFACT),
    )


async def dry_run_caps(
    session: AsyncSession,
    policy: Optional[TalonAutomationPolicy],
    *,
    alert_id: int,
    customer_code: str,
    client: str,
    level: Optional[int] = 1,
    file: bool = False,
) -> None:
    """The caps as ``auto`` would apply them, counted from the dry runs' own ``would_start`` rows: a
    fixed 429 over one. The per-alert cap is the level's own (level 1's slots, level 2's
    ``level_2_artifacts_per_alert``, a single file's ``files_per_alert`` and day caps), so no kind's
    dry runs fill another's. A dry run collects nothing, so the day's bytes never refuse one."""
    caps, now = effective_caps(policy), utcnow()
    if file:
        refused = await _file_cap_refusal(
            session,
            caps,
            mode="shadow",
            verdicts=(WOULD_START,),
            alert_id=alert_id,
            customer_code=customer_code,
            now=now,
        )
        if refused is not None:
            raise HTTPException(status_code=429, detail=refused)
    else:
        alert_runs = await _alert_count(session, alert_id, level, mode="shadow", verdicts=(WOULD_START,), now=now)
        if level == 2 and alert_runs >= caps["level_2_artifacts_per_alert"]:
            raise HTTPException(status_code=429, detail=LEVEL_2_ALERT_CAP)
        if level != 2 and alert_runs >= caps["per_alert"]:
            raise HTTPException(status_code=429, detail=talon_triggers.ALERT_CAP)
    refused = await _cap_refusal(session, caps, mode="shadow", verdicts=(WOULD_START,), customer_code=customer_code, client=client, now=now)
    if refused is not None:
        raise HTTPException(status_code=429, detail=refused)


async def record_dry_run(
    *,
    user: Any,
    binding: Optional[talon_triggers.Binding],
    alert_id: int,
    customer_code: str,
    hostname: str,
    client: str,
    level: Optional[int],
    artifact: str,
    parameters: Sequence[Tuple[str, str]],
    job_id: Optional[str],
    refusal: Optional[Tuple[int, str, str]],
    model: Optional[str] = None,
    file_path: Optional[str] = None,
    os_name: Optional[str] = None,
) -> Tuple[int, Optional[Tuple[int, str, str]], Optional[TalonAutomationPolicy]]:
    """Check the caps (when nothing refused it yet) and record the dry run's verdict (``mode =
    shadow``) in a session of its own. Returns the row's id, the refusal (status, code, text) or
    None, and the policy it was checked against. 500 ``DRY_RUN_UNRECORDED`` if it can't be written.
    ``file_path`` (a single file, AP-6f): its checks again under the lock, as ``reserve_start``'s, and
    the row records the path (``stored_file_path``)."""
    try:
        async with talon_triggers.new_session() as session:
            # The customer's row locked (when there is one), so the bound below is exact.
            policy = await policy_row(session, customer_code, lock=True)
            recorded = await _count(
                session,
                TalonAutomationStart.mode == "shadow",
                TalonAutomationStart.customer_code == customer_code,
                TalonAutomationStart.created_at >= utcnow() - HOUR,
            )
            if recorded >= DRY_RUNS_PER_CUSTOMER_HOUR:
                await session.rollback()
                logger.warning(f"Refused a dry run for alert {alert_id}: {customer_code} has {recorded} dry runs in the last hour")
                raise HTTPException(status_code=429, detail=DRY_RUN_CAP)
            file = file_path is not None
            if refusal is None:
                try:
                    settings = await settings_row(session)
                    check_policy(settings, policy, level, dry_run=True, file=file)
                    if file:
                        check_file_policy(settings, policy, os_name, file_path)
                    else:
                        check_level_2_list(policy, level, artifact)
                    await dry_run_caps(
                        session,
                        policy,
                        alert_id=alert_id,
                        customer_code=customer_code,
                        client=client,
                        level=level,
                        file=file,
                    )
                except HTTPException as e:
                    refusal = (e.status_code, *code_and_text(e))
            row = _start_row(
                user=user,
                binding=binding,
                alert_id=alert_id,
                customer_code=customer_code,
                hostname=hostname,
                client=client,
                level=level,
                mode="shadow",
                artifact=artifact,
                parameters=parameters,
                job_id=job_id,
                verdict="refused" if refusal else WOULD_START,
                code=refusal[1] if refusal else None,
                policy=policy,
                now=utcnow(),
                model=model,
                file_path=stored_file_path(os_name, file_path),
            )
            session.add(row)
            await session.commit()
            return row.id, refusal, policy
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - a dry run CoPilot couldn't record is no answer
        logger.error(f"Could not record a dry run for alert {alert_id}: {type(e).__name__}")
        raise HTTPException(status_code=500, detail=DRY_RUN_UNRECORDED) from None


#: Every fixed text the start route and the dry run answer, by code (the dry run's ``code``).
_CODES: Dict[str, str] = {}


def register_codes(pairs: Iterable[Tuple[str, str]]) -> None:
    for code, text in pairs:
        _CODES.setdefault(text, code)


register_codes(
    [
        ("AUTOMATION_OFF", AUTOMATION_OFF),
        ("NO_POLICY", NO_POLICY),
        ("LEVEL_OFF", LEVEL_OFF),
        ("LEVEL_SHADOW", LEVEL_SHADOW),
        ("LEVEL_PROPOSE", LEVEL_PROPOSE),
        ("SERVICE_REFUSED", NOT_AUTOMATABLE),  # EA-4b's text: no level, or not the allowlist's pins
        ("LEVEL_NOT_AVAILABLE", LEVEL_NOT_AVAILABLE),
        ("HOST_CAP", HOST_CAP),
        ("CUSTOMER_CAP", CUSTOMER_CAP),
        ("NOT_ON_LIST", NOT_ON_LIST),
        ("LEVEL_2_ALERT_CAP", LEVEL_2_ALERT_CAP),
        ("ALERT_REQUIRED", talon_triggers.ALERT_REQUIRED),
        ("NO_TRIGGER", talon_triggers.NO_TRIGGER),
        ("PORTAL_TRIGGER", talon_triggers.PORTAL_TRIGGER),
        ("REPLAY_TRIGGER", talon_triggers.REPLAY_TRIGGER),
        ("OTHER_CUSTOMER", talon_triggers.OTHER_CUSTOMER),
        ("SERVICE_TRIGGER", talon_triggers.SERVICE_TRIGGER),
        ("NOT_ALERT_HOST", talon_triggers.NOT_ALERT_HOST),
        ("ALERT_CAP", talon_triggers.ALERT_CAP),
        ("CAP_UNRECORDED", talon_triggers.CAP_UNRECORDED),
        ("FILE_OFF", FILE_OFF),
        ("FILE_SHADOW", FILE_SHADOW),
        ("FILE_PROPOSE", FILE_PROPOSE),
        ("FILE_NOT_APPROVED", FILE_NOT_APPROVED),
        ("FILE_HOST_OS", FILE_HOST_OS),
        *FILE_PATH_TEXTS.items(),
        ("FILE_ALERT_CAP", FILE_ALERT_CAP),
        ("FILE_DAY_CAP", FILE_DAY_CAP),
    ],
)


def code_and_text(e: HTTPException) -> Tuple[str, str]:
    """A refusal's code and fixed text. A text no code names (the host re-check's 409 names what
    failed in CoPilot's own words) is ``HOST_RECHECK`` for a 409, else ``REFUSED``."""
    text = e.detail if isinstance(e.detail, str) else ""
    code = _CODES.get(text) or ("HOST_RECHECK" if e.status_code == 409 else "REFUSED")
    return code, text


# ── the policy routes ─────────────────────────────────────────────────────────


async def _refuse_non_admin(user: User, session: AsyncSession) -> None:
    """The Talon service account first (whatever its role), then the database role."""
    if is_service_account(user, await settings_row(session)):
        logger.warning(f"Refused the Talon service account {getattr(user, 'username', '?')} on the automation policy")
        raise HTTPException(status_code=403, detail=SERVICE_REFUSED)
    if getattr(user, "role_id", None) != RoleEnum.admin:
        raise HTTPException(status_code=403, detail=ADMIN_ONLY)


async def _require_customer(session: AsyncSession, customer_code: str) -> None:
    """An exact-case ``customers`` row (MySQL compares case-insensitively); a fixed 404 otherwise."""
    if len(customer_code) > 64:
        raise HTTPException(status_code=404, detail=NO_CUSTOMER)
    codes = (await session.execute(select(Customers.customer_code).where(Customers.customer_code == customer_code))).scalars().all()
    if customer_code not in set(codes):
        raise HTTPException(status_code=404, detail=NO_CUSTOMER)


async def service_user_assigned(session: AsyncSession, customer_code: str) -> bool:
    """Whether a Talon service user (the recorded id, the configured name or ``talon-analyst``)
    exists and may see the customer (its assignments; an admin sees every customer)."""
    row = await settings_row(session)
    ids = {row.collect_service_user_id if row is not None else None}
    for name in {effective_username(row), DEFAULT_SERVICE_USERNAME}:
        ids.add(await user_id_for(session, name))
    for user_id in sorted(i for i in ids if i is not None):
        user = await session.get(User, user_id)
        if user is not None and await customer_access_handler.check_customer_access(user, customer_code, session):
            return True
    return False


def _snapshot(row: Optional[TalonAutomationPolicy]) -> Dict[str, Any]:
    """What the audit records as the old or new value."""
    if row is None:
        return {"exists": False, **{f"level_{level}_mode": "off" for level in AUTOMATION_LEVELS}, "file_mode": "off", "version": 0}
    return {
        "exists": True,
        **{f"level_{level}_mode": row.mode(level) for level in AUTOMATION_LEVELS},
        **{f"level_{level}_target_mode": row.target_mode(level) for level in GATED_LEVELS},
        "gate": row.gate,
        "level_2_artifacts": row.level_2_artifacts,
        "file_mode": row.files_mode(),
        "file_allow_globs": row.file_allow_globs,
        "caps": row.caps,
        "risk_acknowledged_by_user_id": row.risk_acknowledged_by_user_id,
        "risk_acknowledged_by_username": row.risk_acknowledged_by_username,
        "risk_acknowledged_at": row.risk_acknowledged_at.isoformat() if row.risk_acknowledged_at else None,
        "version": row.version,
    }


async def _describe(
    session: AsyncSession,
    customer_code: str,
    row: Optional[TalonAutomationPolicy],
    message: str,
) -> TalonAutomationPolicyResponse:
    settings = await settings_row(session)
    model, now = (settings.automation_model if settings is not None else None), utcnow()
    return TalonAutomationPolicyResponse(
        success=True,
        message=message,
        customer_code=customer_code,
        exists=row is not None,
        automation_enabled=bool(settings is not None and settings.automation_enabled),
        # The admin's choice (the PUT's fields); at levels 2-4 the enforced mode is in level_gates.
        **{f"level_{level}_mode": row.target_mode(level) if row is not None else "off" for level in AUTOMATION_LEVELS},
        level_gates=[await gate.level_gate(session, row, customer_code, level, model, now) for level in GATED_LEVELS],
        automation_model=model,
        automation_model_since=settings.automation_model_since if settings is not None else None,
        no_evidence_acknowledgement_text=gate.NO_EVIDENCE_TEXT,
        level_2_artifacts=row.level_2_artifacts if row is not None else None,
        level_2_approved_artifacts=sorted(approved) if (approved := level_2_approved(settings)) is not None else None,
        file_mode=row.files_mode() if row is not None else "off",
        file_effective_mode=row.file_effective_mode() if row is not None else "off",
        file_allow_globs=row.file_allow_globs if row is not None else None,
        file_invalid_globs=stored_invalid_globs(row),
        file_collection_approved=bool(settings is not None and settings.file_collection_approved),
        caps=row.caps if row is not None else None,
        effective_caps=effective_caps(row),
        cap_defaults=dict(CAP_DEFAULTS),
        enforced_caps=list(ENFORCED_CAPS),
        startable_levels=list(STARTABLE_LEVELS),
        service_user_assigned=await service_user_assigned(session, customer_code),
        risk_acknowledgement_text=RISK_TEXT,
        risk_acknowledged_by_user_id=row.risk_acknowledged_by_user_id if row is not None else None,
        risk_acknowledged_by_username=row.risk_acknowledged_by_username if row is not None else None,
        risk_acknowledged_at=row.risk_acknowledged_at if row is not None else None,
        shadow_reviewed=row.shadow_reviewed if row is not None else None,
        version=row.version if row is not None else 0,
        updated_by_user_id=row.updated_by_user_id if row is not None else None,
        updated_by_username=row.updated_by_username if row is not None else None,
        updated_at=row.updated_at if row is not None else None,
    )


async def get_policy(user: User, session: AsyncSession, customer_code: str) -> TalonAutomationPolicyResponse:
    await _refuse_non_admin(user, session)
    await _require_customer(session, customer_code)
    return await _describe(session, customer_code, await policy_row(session, customer_code), "Talon automation policy retrieved")


def _clean_artifacts(value: Optional[List[str]]) -> Optional[List[str]]:
    """The list as sent, each name once. What it adds is checked against the row it replaces
    (``_added_artifacts``); names already on the row stay, so the form round-trips its list."""
    if value is None:
        return None
    return sorted(set(value))


def _added_artifacts(
    artifacts: Optional[List[str]],
    row: Optional[TalonAutomationPolicy],
    settings: Optional[TalonConnectorSettings],
) -> Optional[str]:
    """Why the PUT's ``level_2_artifacts`` can't be saved, or None: every name it adds must be a
    level-2 artifact (outside the auto-run subset, D105 b) approved for the deployment (D105 c)."""
    added = set(artifacts or []) - set(((row.level_2_artifacts if row is not None else None) or []))
    if any(name not in LEVEL_2_ARTIFACTS for name in added):
        return BAD_ARTIFACTS
    if added - (level_2_approved(settings) or frozenset()):
        return NOT_APPROVED_ARTIFACTS
    return None


def stored_invalid_globs(row: Optional[TalonAutomationPolicy]) -> Dict[str, List[str]]:
    """The stored globs, per OS, the glob syntax refuses (a policy saved before AP-6f's check): the
    matcher never uses them (``talon_file_paths.allowed``), and the policy answer lists them."""
    out = {}
    for os_name in paths.OS_NAMES:
        invalid = paths.invalid_globs(os_name, file_globs(row, os_name))
        if invalid:
            out[os_name] = invalid
    return out


def _clean_globs(value: Optional[Dict[str, List[str]]], row: Optional[TalonAutomationPolicy]) -> Optional[Dict[str, List[str]]]:
    """Each OS's globs once each, at most 32; every glob it adds must pass the glob syntax
    (``talon_file_paths.valid_glob``). Globs already stored for the OS may stay as they are, so a
    form round-trips a list saved before the check (``stored_invalid_globs`` names them)."""
    if value is None:
        return None
    out = {}
    for os_name, globs in value.items():
        kept = set(file_globs(row, os_name))
        if len(globs) > 32 or any(not isinstance(g, str) or (g not in kept and not paths.valid_glob(os_name, g)) for g in globs):
            raise HTTPException(status_code=400, detail=BAD_GLOBS)
        out[os_name] = sorted(set(globs))
    return out


def _clean_caps(value: Optional[Dict[str, int]]) -> Optional[Dict[str, int]]:
    if value is None:
        return None
    if any(name not in CAP_DEFAULTS or not 0 <= cap <= CAP_DEFAULTS[name] for name, cap in value.items()):
        raise HTTPException(status_code=400, detail=BAD_CAPS)
    return dict(sorted(value.items()))


def _audit_row(
    *,
    user: Any,
    action: AuditAction,
    entity_type: str,
    entity_id: str,
    customer_code: Optional[str] = None,
    old_value: Optional[Dict[str, Any]] = None,
    new_value: Optional[Dict[str, Any]] = None,
    request: Optional[Request] = None,
    details: Optional[str] = None,
) -> AuditLog:
    """An ``audit_log`` row to add to the change's own session, so the change and its audit commit
    together or not at all (``record_audit_event`` writes in a session of its own, best effort)."""
    return AuditLog(
        action=action.value,
        actor_user_id=getattr(user, "id", None),
        actor_username=getattr(user, "username", None),
        customer_code=customer_code,
        entity_type=entity_type,
        entity_id=entity_id,
        result=AuditResult.SUCCESS.value,
        old_value=old_value,
        new_value=new_value,
        source_ip=_client_ip(request),
        details=details,
    )


async def _audit_refusal(user: Any, e: HTTPException, request: Optional[Request], **where: Any) -> None:
    """A refused change, audited as a failure (as ``talon_budget.update`` is). Nothing changed, so
    best effort is enough here."""
    await record_audit_event(
        action=AuditAction.TALON_AUTOMATION_POLICY_UPDATE,
        actor_user_id=getattr(user, "id", None),
        actor_username=getattr(user, "username", None),
        result=AuditResult.FAILURE,
        request=request,
        details=f"Refused (HTTP {e.status_code}): {e.detail}",
        **where,
    )


async def update_policy(
    user: User,
    session: AsyncSession,
    customer_code: str,
    body: TalonAutomationPolicyUpdate,
    request: Optional[Request] = None,
) -> TalonAutomationPolicyResponse:
    """Replace the customer's policy (module docstring), under its row locked, audited with the old
    and new values in the same transaction; every refusal audited as a failure."""
    where = {"customer_code": customer_code[:50], "entity_type": "talon_automation_policy", "entity_id": customer_code[:256]}
    try:
        return await _update_policy(user, session, customer_code, body, request)
    except HTTPException as e:
        await _audit_refusal(user, e, request, new_value=body.model_dump(), **where)
        raise


async def _update_policy(
    user: User,
    session: AsyncSession,
    customer_code: str,
    body: TalonAutomationPolicyUpdate,
    request: Optional[Request],
) -> TalonAutomationPolicyResponse:
    await _refuse_non_admin(user, session)
    await _require_customer(session, customer_code)
    artifacts, caps = _clean_artifacts(body.level_2_artifacts), _clean_caps(body.caps)
    modes = {level: getattr(body, f"level_{level}_mode") for level in AUTOMATION_LEVELS}
    for attempt in range(2):
        row = await policy_row(session, customer_code, lock=True)
        old = _snapshot(row)
        try:
            # The globs it adds are checked against the row it replaces (globs already stored may stay).
            globs = _clean_globs(body.file_allow_globs, row)
        except HTTPException:
            await session.rollback()
            raise
        refused = _added_artifacts(artifacts, row, await settings_row(session))
        if refused is not None:
            await session.rollback()
            raise HTTPException(status_code=400, detail=refused)
        # The admin's choices (at levels 2-4 the targets, D104): a demoted level re-saved as auto isn't raised.
        current = {level: row.target_mode(level) if row is not None else "off" for level in AUTOMATION_LEVELS}
        raised = [level for level in AUTOMATION_LEVELS if RANK[modes[level]] > RANK[current[level]]]
        # Files (AP-6f): left out, the stored mode stays; raising it is raising level 2's files.
        file_mode = body.file_mode if body.file_mode is not None else old["file_mode"]
        if RANK[file_mode] > RANK[old["file_mode"]] and 2 not in raised:
            raised.append(2)
        if body.expected_version != old["version"]:
            await session.rollback()
            raise HTTPException(status_code=409, detail=VERSION_CHANGED)
        risky = [level for level in raised if level in (3, 4)]
        if risky and not body.acknowledge_risk:
            await session.rollback()
            raise HTTPException(status_code=400, detail=RISK_NOT_ACKNOWLEDGED)
        if raised and not await service_user_assigned(session, customer_code):
            await session.rollback()
            raise HTTPException(status_code=409, detail=SERVICE_USER_UNASSIGNED)
        now = now_utc()
        if row is None:
            row = TalonAutomationPolicy(customer_code=customer_code, version=0, created_at=now)
            session.add(row)
        row.level_1_mode = modes[1]
        # Levels 2-4: the targets; auto runs as propose until earned and promoted, or overridden (D104).
        gate.apply_targets(row, modes)
        row.level_2_artifacts, row.file_mode, row.file_allow_globs, row.caps = artifacts, file_mode, globs, caps
        if risky:
            row.risk_acknowledged_by_user_id, row.risk_acknowledged_by_username, row.risk_acknowledged_at = user.id, user.username, now
        elif modes[3] == "off" and modes[4] == "off":
            row.risk_acknowledged_by_user_id = row.risk_acknowledged_by_username = row.risk_acknowledged_at = None
        row.version = (row.version or 0) + 1
        row.updated_by_user_id, row.updated_by_username, row.updated_at = user.id, user.username, now
        session.add(
            _audit_row(
                user=user,
                action=AuditAction.TALON_AUTOMATION_POLICY_UPDATE,
                customer_code=customer_code,
                entity_type="talon_automation_policy",
                entity_id=customer_code,
                old_value=old,
                new_value={**_snapshot(row), "acknowledge_risk": bool(risky)},
                request=request,
                details=(
                    f"Talon automation policy for {customer_code} set to version {row.version}"
                    + (f"; the risk of level(s) {', '.join(map(str, risky))} acknowledged" if risky else "")
                    + "".join(
                        f"; level {level} runs as propose until it is promoted (D104)"
                        for level in GATED_LEVELS
                        if row.target_mode(level) == "auto" and row.mode(level) != "auto"
                    )
                ),
            ),
        )
        try:
            await session.commit()
        except IntegrityError:  # another admin created the row first: read it again
            await session.rollback()
            if attempt:
                raise
            continue
        return await _describe(session, customer_code, row, "Talon automation policy saved")
    raise AssertionError("unreachable")


# ── the agreement gate's routes (talon-analyst plan AP-2b, D104) ──────────────


def not_earned_text(level: int, agreed: int, decided: int, lower: float) -> str:
    return (
        f"Level {level} isn't earned yet: {agreed} of {decided} decisions agreed with Talon (lower bound {lower:.2f}, floor "
        f"{gate.FLOORS[level]:.2f}). Send acknowledge_no_evidence: true to turn auto on without evidence"
    )


async def promote_level(
    user: User,
    session: AsyncSession,
    customer_code: str,
    body: TalonAutomationPromote,
    request: Optional[Request] = None,
) -> TalonAutomationPolicyResponse:
    """``POST /automation/{customer_code}/promote``: turn ``auto`` on for a level 2-4 whose target is
    ``auto``, on evidence (the level is earned) or with the admin's acknowledgement (recorded as an
    override). The policy ``PUT``'s rules (an admin, the customer, the version, the service user's
    assignment) and its audit, in the same transaction; refusals audited as failures."""
    where = {"customer_code": customer_code[:50], "entity_type": "talon_automation_policy", "entity_id": customer_code[:256]}
    try:
        return await _promote_level(user, session, customer_code, body, request)
    except HTTPException as e:
        await _audit_refusal(user, e, request, new_value={"promote": body.model_dump()}, **where)
        raise


async def _promote_level(
    user: User,
    session: AsyncSession,
    customer_code: str,
    body: TalonAutomationPromote,
    request: Optional[Request],
) -> TalonAutomationPolicyResponse:
    await _refuse_non_admin(user, session)
    await _require_customer(session, customer_code)
    level = body.level
    row = await policy_row(session, customer_code, lock=True)
    if row is None or body.expected_version != row.version:
        await session.rollback()
        raise HTTPException(status_code=409, detail=VERSION_CHANGED)
    if row.target_mode(level) != "auto":
        await session.rollback()
        raise HTTPException(status_code=409, detail=NOT_TARGET_AUTO)
    if row.mode(level) == "auto":
        await session.rollback()
        return await _describe(session, customer_code, await policy_row(session, customer_code), f"Level {level} is already on auto")
    if not await service_user_assigned(session, customer_code):
        await session.rollback()
        raise HTTPException(status_code=409, detail=SERVICE_USER_UNASSIGNED)
    now = utcnow()
    model = await gate.current_model(session)
    agreed, decided = await gate.evidence(session, customer_code, level, model, now)
    lower = gate.wilson(agreed, decided)[0]
    earned = lower >= gate.FLOORS[level]
    if not earned and not body.acknowledge_no_evidence:
        await session.rollback()
        raise HTTPException(status_code=409, detail=not_earned_text(level, agreed, decided, lower))
    old = _snapshot(row)
    gate.promote(row, level, user, override=not earned, now=now)
    row.version = (row.version or 0) + 1
    row.updated_by_user_id, row.updated_by_username, row.updated_at = user.id, user.username, now_utc()
    session.add(
        _audit_row(
            user=user,
            action=AuditAction.TALON_AUTOMATION_POLICY_UPDATE,
            customer_code=customer_code,
            entity_type="talon_automation_policy",
            entity_id=customer_code,
            old_value=old,
            new_value={
                **_snapshot(row),
                "promoted_level": level,
                "acknowledge_no_evidence": not earned,
                "agreed": agreed,
                "decided": decided,
                "lower_bound": round(lower, 4),
            },
            request=request,
            details=(
                f"Level {level} of {customer_code}'s Talon automation promoted to auto "
                + (f"on evidence ({agreed} of {decided} agreed)" if earned else "without evidence (override acknowledged)")
            ),
        ),
    )
    await session.commit()
    return await _describe(
        session,
        customer_code,
        row,
        f"Level {level} is on auto" + ("" if earned else " (override: no evidence yet)"),
    )


def _start_item(row: TalonAutomationStart) -> TalonAutomationStartItem:
    parameters = row.parameters if isinstance(row.parameters, list) else None
    return TalonAutomationStartItem(
        id=row.id,
        created_at=row.created_at,
        alert_id=row.alert_id,
        hostname=row.hostname,
        velociraptor_id=row.velociraptor_id,
        level=row.level,
        mode=row.mode,
        artifact=row.artifact,
        parameters=[[str(key), str(value)] for key, value in parameters] if parameters else parameters,
        file_path=row.file_path,
        file_bytes=row.file_bytes,
        file_sha256=row.file_sha256,
        file_state=row.file_state,
        verdict=row.verdict,
        code=row.code,
        job_id=row.job_id,
        trigger_source=row.trigger_source,
        model=row.model,
        judgeable=gate.is_judgeable(row),
        judgment=row.judgment,
        judgment_reason=row.judgment_reason,
        judged_by_username=row.judged_by_username,
        judged_at=row.judged_at,
    )


async def list_starts(
    user: User,
    session: AsyncSession,
    customer_code: str,
    *,
    alert_id: Optional[int] = None,
    level: Optional[int] = None,
    mode: Optional[str] = None,
    judged: Optional[bool] = None,
    limit: int = 50,
    before_id: Optional[int] = None,
) -> TalonAutomationStartsResponse:
    """``GET /automation/{customer_code}/starts``: the customer's automated starts and dry runs,
    newest first, with their judgments (the AI report's automated actions and the would-have-run
    list read it). Never the row of a file a person approved on a card (``LISTED_MODES``): the card
    shows it. An admin, an analyst or a responder with the customer; never the service account."""
    if is_service_account(user, await settings_row(session)):
        raise HTTPException(status_code=403, detail=SERVICE_JUDGE_REFUSED)
    if getattr(user, "role_id", None) not in READ_ROLE_IDS:
        raise HTTPException(status_code=403, detail=STARTS_ROLES)
    await _require_customer(session, customer_code)
    await customer_access_handler.enforce_customer_access(user, customer_code, session)
    query = select(TalonAutomationStart).where(
        TalonAutomationStart.customer_code == customer_code,
        TalonAutomationStart.mode.in_(LISTED_MODES),
    )
    if alert_id is not None:
        query = query.where(TalonAutomationStart.alert_id == alert_id)
    if level is not None:
        query = query.where(TalonAutomationStart.level == level)
    if mode is not None:
        query = query.where(TalonAutomationStart.mode == mode)
    if judged is not None:
        query = query.where(TalonAutomationStart.judgment.is_not(None) if judged else TalonAutomationStart.judgment.is_(None))
    if before_id is not None:
        query = query.where(TalonAutomationStart.id < before_id)
    limit = max(1, min(limit, STARTS_PAGE_MAX))
    rows = (await session.execute(query.order_by(TalonAutomationStart.id.desc()).limit(limit))).scalars().all()
    return TalonAutomationStartsResponse(
        success=True,
        message="Talon automated starts retrieved",
        customer_code=customer_code,
        # MySQL compares case-insensitively; the rows are the exact customer's.
        starts=[_start_item(row) for row in rows if row.customer_code == customer_code],
        can_judge=getattr(user, "role_id", None) in JUDGE_ROLE_IDS,
        next_before_id=rows[-1].id if len(rows) == limit else None,
    )


async def judge(
    user: User,
    session: AsyncSession,
    start_id: int,
    body: TalonAutomationJudgmentUpdate,
    request: Optional[Request] = None,
) -> TalonAutomationJudgmentResponse:
    """``PUT /automation/starts/{start_id}/judgment``: a person's judgment of an automated start or a
    dry run (D104 a), audited ``talon_automation.judgment`` in the same transaction, and the level's
    demotion rules applied to it there (``talon_automation_gate.evaluate``), under the customer's policy
    row lock. Who: an admin, or a responder assigned to the customer (D47, D76, by ``role_id``); never
    the Talon service account. Another customer's row reads as missing (404)."""
    if is_service_account(user, await settings_row(session)):
        logger.warning(f"Refused the Talon service account {getattr(user, 'username', '?')} on an automation judgment")
        raise HTTPException(status_code=403, detail=SERVICE_JUDGE_REFUSED)
    if getattr(user, "role_id", None) not in JUDGE_ROLE_IDS:
        raise HTTPException(status_code=403, detail=JUDGE_ROLES)
    row = await session.get(TalonAutomationStart, start_id)
    if row is None or not await customer_access_handler.check_customer_access(user, row.customer_code, session):
        raise HTTPException(status_code=404, detail=NO_START)
    if not gate.is_judgeable(row):
        raise HTTPException(status_code=409, detail=NOT_JUDGEABLE)
    if body.judgment == "disagree" and body.reason is None:
        raise HTTPException(status_code=400, detail=REASON_REQUIRED)
    if body.judgment != "disagree" and body.reason is not None:
        raise HTTPException(status_code=400, detail=REASON_NOT_ALLOWED)
    customer, level = row.customer_code, row.level
    # A fresh transaction: the customer's policy row first (as every change of it), then the start.
    await session.rollback()
    policy = await policy_row(session, customer, lock=True)
    start = (
        (await session.execute(select(TalonAutomationStart).where(TalonAutomationStart.id == start_id).with_for_update())).scalars().first()
    )
    if start is None:
        await session.rollback()
        raise HTTPException(status_code=404, detail=NO_START)
    old = {"judgment": start.judgment, "judgment_reason": start.judgment_reason, "judged_by_username": start.judged_by_username}
    now = utcnow()
    start.judgment, start.judgment_reason = body.judgment, body.reason
    if body.judgment is None:
        start.judged_by_user_id = start.judged_by_username = start.judged_at = None
    else:
        start.judged_by_user_id, start.judged_by_username, start.judged_at = user.id, user.username, now
    session.add(
        _audit_row(
            user=user,
            action=AuditAction.TALON_AUTOMATION_JUDGMENT,
            customer_code=customer,
            entity_type="talon_automation_start",
            entity_id=str(start_id),
            old_value=old,
            new_value={"judgment": body.judgment, "judgment_reason": body.reason, "level": level, "mode": start.mode},
            request=request,
            details=f"Automated start {start_id} (level {level}, {start.mode}) judged {body.judgment or 'cleared'}"
            + (f" ({body.reason})" if body.reason else ""),
        ),
    )
    await session.flush()
    model = await gate.current_model(session)
    # Demotion and the "earned" mark, with their notifications, in this transaction; delivered after it.
    news = await gate.review_level(session, policy, level, model, now) if policy is not None and level in GATED_LEVELS else []
    await session.commit()
    gate.deliver(news)
    demoted = any(item.demoted for item in news)
    level_gate = await gate.level_gate(session, policy, customer, level, model) if level in GATED_LEVELS else None
    return TalonAutomationJudgmentResponse(
        success=True,
        message="Judgment saved"
        + (f"; level {level} was demoted to propose" if demoted else "")
        + (f"; level {level} has earned auto" if any(not item.demoted for item in news) else ""),
        start=_start_item(start),
        level_gate=level_gate,
    )


# ── the global switch ─────────────────────────────────────────────────────────


def _switch_response(row: Optional[TalonConnectorSettings], message: str) -> TalonAutomationSwitchResponse:
    return TalonAutomationSwitchResponse(
        success=True,
        message=message,
        connector_name=TALON_CONNECTOR,
        automation_enabled=bool(row is not None and row.automation_enabled),
        updated_by_user_id=row.updated_by_user_id if row is not None else None,
        updated_at=row.updated_at if row is not None else None,
    )


async def get_switch(user: User, session: AsyncSession) -> TalonAutomationSwitchResponse:
    await _refuse_non_admin(user, session)
    return _switch_response(await settings_row(session), "Talon automation switch retrieved")


async def update_switch(
    user: User,
    session: AsyncSession,
    enabled: bool,
    request: Optional[Request] = None,
) -> TalonAutomationSwitchResponse:
    """Turn every automated start on or off (a new settings row leaves "Talon v2" off), under the
    settings row locked, audited in the same transaction; a refusal audited as a failure."""
    try:
        await _refuse_non_admin(user, session)
    except HTTPException as e:
        await _audit_refusal(
            user,
            e,
            request,
            entity_type="connector",
            entity_id=TALON_CONNECTOR,
            new_value={"automation_enabled": enabled},
        )
        raise
    for attempt in range(2):
        query = select(TalonConnectorSettings).where(TalonConnectorSettings.connector_name == TALON_CONNECTOR).with_for_update()
        row = (await session.execute(query)).scalars().first()
        old = bool(row is not None and row.automation_enabled)
        if row is None:
            row = TalonConnectorSettings(connector_name=TALON_CONNECTOR)
            session.add(row)
        row.automation_enabled = enabled
        row.updated_by_user_id = user.id
        row.updated_at = now_utc()
        session.add(
            _audit_row(
                user=user,
                action=AuditAction.TALON_AUTOMATION_POLICY_UPDATE,
                entity_type="connector",
                entity_id=TALON_CONNECTOR,
                old_value={"automation_enabled": old},
                new_value={"automation_enabled": enabled},
                request=request,
                details=f"Talon automation turned {'on' if enabled else 'off'} for connector '{TALON_CONNECTOR}'",
            ),
        )
        try:
            await session.commit()
            break
        except IntegrityError:
            await session.rollback()
            if attempt:
                raise
    return _switch_response(row, f"Talon automation turned {'on' if enabled else 'off'}")
