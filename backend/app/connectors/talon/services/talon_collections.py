"""The collection start route for investigations, and its second gate for talon-analyst's service
account (talon-analyst plan EA-4b; SPEC D77, INV-ACT-1's stated exception).

An investigation collects an **auto-run** artifact (process, network, service, scheduled-task and
startup state) on the alert's own host without an approval, as talon-analyst's CoPilot service user
(analyst role, assigned only to the live customers). ``/collect`` can't serve it: it waits up to
``VELOCIRAPTOR_FLOW_TIMEOUT``, uploads the flow to MinIO and answers rows without the flow id.
``POST /api/artifacts/collect/start`` (``start``) starts the flow and answers its id, never rows.

**In order** (a refusal starts nothing):
1. the shape: a root-org client id (``C.`` and 16 hex digits), parameters as an ``env`` list of
   short plain-text values, each name once (400);
2. ``enforce_hostname_access`` on the host (403/404);
3. the artifact. **The Talon service account** (``talon_service_account.is_service_account``: the
   user id recorded with the setting, the user named by ``collect_service_username``, and
   ``talon-analyst``, whatever its role; every other route that starts endpoint work refuses it)
   must name its alert (403 ``ALERT_REQUIRED``, first); the body's ``model`` is recorded
   (talon-analyst plan AP-2b, ``talon_automation_gate.observe_model``: a model other than the last
   one seen demotes every level 2-4 on ``auto``, for every customer); then it must pass the **automation policy**
   (talon-analyst plan AP-2, ``talon_automation.check_policy``): the global switch
   (``automation_enabled``), the host's customer's ``talon_automation_policy`` row (none: every level
   off), and the level CoPilot classifies itself (an auto-run artifact is level 1, another catalogue
   artifact level 2, anything else none) on ``auto`` (``off``, ``shadow`` and ``propose`` start
   nothing) and startable here (levels 1 and 2), each a fixed 403. **Level 1:** it must name an
   artifact on the admin's allowlist (``collect_allowed_artifacts``) with exactly its pins and
   nothing else (``talon_catalogue.auto_run_violation``), else 403; **with the allowlist unset it
   starts nothing** (403); and the artifact's and its dependencies' definitions must have the
   SHA-256s saved with the allowlist (``collect_definition_hashes``), else 403 until an admin reviews
   the change and saves again. **Level 2** (talon-analyst plan AP-6a, SPEC D105): the artifact on
   the customer's ``level_2_artifacts`` (403 ``NOT_ON_LIST``), approved for the deployment
   (``level_2_allowed_artifacts``, 403 ``LEVEL_2_NOT_APPROVED``), sent by name only, with exactly
   the catalogue's pins and no settable value (``talon_catalogue.level_2_violation``, 403), and its
   definitions the ones approved (``level_2_definition_hashes``, 403 ``DEFINITION_CHANGED``).
   **A single file** (talon-analyst plan AP-6f, SPEC D107: ``file_path``, with
   ``Generic.Collectors.File`` and no parameters, else 400 ``FILE_BODY``; the service account only,
   else 403 ``FILE_SERVICE_ONLY``): level 2 in the stricter of its mode and the customer's
   ``file_mode``; ``Generic.Collectors.File`` approved for the deployment (``file_collection_approved``,
   403 ``FILE_NOT_APPROVED``) with its definitions the ones approved (``file_definition_hash``, 403
   ``FILE_DEFINITION_CHANGED``); the host's OS, the path rules, the deny list and the customer's globs
   (``talon_automation.check_file_policy``, 403 ``FILE_HOST_OS``, ``FILE_PATH_REFUSED``,
   ``FILE_DENIED``, ``FILE_NOT_ALLOWED``); and where the path came from
   (``talon_file_collections.check_provenance``, 403 ``FILE_NOT_A_CANDIDATE``).
   Everyone else: no command, script, quarantine or remediation artifact (403), then ``/collect``'s
   own analyst policy as usual;
4. in a fresh transaction, the host's ``agents`` rows locked and checked as for an approved Talon
   action (``talon_action_execution.lock_and_check_host``): exactly one row with the host name,
   carrying the body's client id, in the root org, no other row claiming that client (409);
5. for the service account when the body names ``alert_id`` (talon-analyst plan AP-2a), the binding
   to CoPilot's own record of what it sent Talon (``talon_triggers``): the alert's newest record
   sent within 2 hours, from the alert pipeline or an analyst (never the customer portal or a
   replay), the host one of the alert's assets as they were when it was sent and of the alert's
   customer (403); then, in one transaction under the customer's policy row lock
   (``talon_automation.reserve_start``, AP-2), the policy again (as it is now; level 2's list too),
   the per-alert cap (level 1's slot, or level 2's own; a file's are its own, with the customer's
   files and bytes over a rolling day),
   the per-host and per-customer hourly caps (429 over one), and the start's
   ``talon_automation_start`` row with its ``talon_automation.start`` audit row, committed before
   the flow starts (500 ``CAP_UNRECORDED`` if it can't be). Everyone else's ``alert_id`` and
   ``job_id`` are ignored;
6. ``/collect``'s shared start function (``routes.artifacts.start_collection_as``), under the locks:
   the caller's access to every row of the host, the host's artifact list (400), the analyst policy
   (for the service account: the auto-run allowlist instead, plus
   ``collection_policy.enforce_auto_run_definitions``: built-in definitions, no tools, imports or
   elevated permissions, for the artifact and its dependencies), the parameter names, the ``ARTIFACT_COLLECT`` audit event once
   with the caller as the actor (bound to an alert, its ``new_value`` also names the alert, the job id
   as sent, and the trigger: its id, source and user), and EA-1's parameterized start with the resource limits
   (``collect_start_limits``) as ``collect_client`` arguments. No wait, no MinIO upload, no rows.
   A single file starts through ``routes.artifacts.start_file_collection_as`` instead (the host
   checks, the spec built literally and parsed back to the one path, the pins
   ``talon_file_collections.file_pins`` for the host's OS), and ``talon_file_collections``' finisher
   takes it from there: the file reaches MinIO only if what Velociraptor matched and read is the request.

``POST /api/talon/v2/automation/dry-run`` (``dry_run``) runs the same checks for the service account
on the same body, with the level on ``shadow`` or ``auto`` (and ``propose`` at levels 2-4, SPEC D105 d,
for a talon-analyst that records dry runs there rather than AP-5's cards), records the verdict and
starts nothing. An investigation's card (AP-5) never comes here: CoPilot reads it when the job ends
(``talon_job_cards``) and runs it only once a person approves it.

The answer is ``{success, message, flow_id, client_id, artifact}``; ``flow_id`` only in
talon-analyst's ``F.[A-Za-z0-9]{1,64}`` form. Every refusal is a fixed text with its status (never
the host, the artifact or a value back), and a server error starting the flow is "CoPilot could not
start the collection". Only validated values are logged; never a parameter value.

**The setting** is an admin's (by ``role_id``), on the Talon connector's ``talon_connector_settings``
row beside the "Talon v2" switch: ``GET``/``PUT /api/talon/v2/settings/collections``, audited
``connector.update``: level 1's allowlist and its pins, and level 2's approved artifacts and their
pins (``level_2_artifacts``, only when sent; SPEC D105 c), each list's pins its own; and level 2's
single files (``file_collection_approved``, only when sent; AP-6f): approving pins
``Generic.Collectors.File``'s definitions as Velociraptor has them then, once their shape is the one
the pins and the finisher rely on (``talon_file_collections.definition_violation``). The route itself
is behind "Talon v2" (D54): 404 while it is off.
"""
from typing import Any
from typing import Dict
from typing import FrozenSet
from typing import List
from typing import Optional
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.connectors.talon.models.talon_v2 import TalonConnectorSettings
from app.connectors.talon.schema.talon_automation import TalonAutomationDryRunResponse
from app.connectors.talon.schema.talon_collections import CollectStartBody
from app.connectors.talon.schema.talon_collections import CollectStartResponse
from app.connectors.talon.schema.talon_collections import (
    TalonCollectionSettingsResponse,
)
from app.connectors.talon.services import talon_action_execution as execution
from app.connectors.talon.services import talon_automation as automation
from app.connectors.talon.services import talon_automation_gate as gate
from app.connectors.talon.services import talon_file_collections as files
from app.connectors.talon.services import talon_file_paths as paths
from app.connectors.talon.services import talon_triggers
from app.connectors.talon.services.talon_service_account import DEFAULT_SERVICE_USERNAME
from app.connectors.talon.services.talon_service_account import effective_username
from app.connectors.talon.services.talon_service_account import is_service_account
from app.connectors.talon.services.talon_service_account import settings_row
from app.connectors.talon.services.talon_service_account import user_id_for
from app.connectors.talon.utils.v2_client import TALON_CONNECTOR
from app.connectors.velociraptor.routes import artifacts as velociraptor_routes
from app.connectors.velociraptor.schema.artifacts import CollectArtifactBody
from app.connectors.velociraptor.schema.artifacts import ParameterKeyValue
from app.connectors.velociraptor.services.artifacts import FlowLimits
from app.connectors.velociraptor.services.collection_policy import auto_run_definitions
from app.connectors.velociraptor.services.collection_policy import built_in_violation
from app.connectors.velociraptor.services.collection_policy import definition_hashes
from app.connectors.velociraptor.services.collection_policy import response_artifacts
from app.connectors.velociraptor.services.collection_policy import structure_violation
from app.connectors.velociraptor.services.talon_catalogue import LEVEL_2_ARTIFACTS
from app.connectors.velociraptor.services.talon_catalogue import TALON_AUTO_RUN
from app.connectors.velociraptor.services.talon_catalogue import TALON_CATALOGUE
from app.connectors.velociraptor.services.talon_catalogue import auto_run_violation
from app.connectors.velociraptor.services.talon_catalogue import is_response_artifact
from app.connectors.velociraptor.services.talon_catalogue import level_2_violation
from app.connectors.velociraptor.utils.universal import _positive_int_from_env
from app.connectors.velociraptor.utils.validation import validate_artifact_name
from app.connectors.velociraptor.utils.validation import validate_hostname
from app.middleware.customer_access import customer_code_for_hostname
from app.middleware.customer_access import enforce_hostname_access
from app.time_utils import now_utc

#: The resource limits' settings (environment), their defaults and their ceilings. The timeout is
#: at most 300 s: talon-analyst's one-collection-per-host lock assumes a flow ends by then.
LIMIT_SETTINGS = {
    "timeout": ("VELOCIRAPTOR_COLLECT_START_TIMEOUT", 300, 300),
    "cpu_limit": ("VELOCIRAPTOR_COLLECT_START_CPU_LIMIT", 25, 100),
    "max_rows": ("VELOCIRAPTOR_COLLECT_START_MAX_ROWS", 10000, None),
    "max_bytes": ("VELOCIRAPTOR_COLLECT_START_MAX_BYTES", 1048576, None),
}

STARTED = "Velociraptor flow started"
NO_FLOW_ID = "Velociraptor gave no usable flow id"
OTHER_CLIENT = "the flow started on another Velociraptor client than the request's"
START_FAILED = "CoPilot could not start the collection"
NOT_CLIENT = "velociraptor_id must be the host's root-org Velociraptor client id (C. and 16 hex digits)"
UNSET = "the Talon service account has no collection allowlist in CoPilot (Talon v2 settings, collections)"
RESPONSE_ARTIFACT = "command, script, quarantine and remediation artifacts can't be started here"
ADMIN_ONLY = "Only an admin may read or change the Talon collection setting"
#: This route's refusals are fixed texts: never the host, the artifact or a value back.
BAD_REQUEST = "not started: the request is not one CoPilot can start (host, artifact or parameters)"
NOT_APPLICABLE = "not started: the artifact or its parameters don't apply to this host"
NO_ACCESS = "not started: no access to this host"
NOT_FOUND = "not started: the host or its Velociraptor client was not found"
SERVICE_REFUSED = "The Talon service account may not start this collection"
POLICY_REFUSED = "not started: this artifact can't be collected by this user"
DEFINITION_CHANGED = (
    "The Talon service account may not start this collection: its Velociraptor definition changed since the setting was saved; "
    "an admin must review it and save the Talon collection setting again"
)
LEVEL_2_NOT_APPROVED = (
    "The Talon service account may not start this collection: the artifact isn't approved for automation level 2 in CoPilot "
    "(Talon v2 settings, collections)"
)
LEVEL_2_DEFINITION_CHANGED = (
    "The Talon service account may not start this collection: its Velociraptor definition changed since it was approved for "
    "automation level 2; an admin must review it and save the level-2 approval again"
)
DRY_RUN_SERVICE_ONLY = "Only the Talon service account may ask CoPilot for a dry run"
WOULD_START_TEXT = "would start: every check passed; nothing was started (dry run)"
DEFINITIONS_UNREADABLE = "Velociraptor's artifact definitions could not be read, so the Talon collection setting was not saved"
DEFINITION_REFUSED = "allowed_artifacts names an artifact whose definition in Velociraptor's root org can't be pinned (not found, not built in, or not read-only)"
LEVEL_2_DEFINITION_REFUSED = (
    "level_2_artifacts names an artifact whose definition in Velociraptor's root org can't be pinned (not found, not built in, "
    "or not read-only)"
)
BAD_LEVEL_2 = "level_2_artifacts may only name level-2 artifacts: Talon catalogue artifacts outside the auto-run subset"
#: Level 2's single files (talon-analyst plan AP-6f, D107).
FILE_SERVICE_ONLY = "file_path is for the Talon service account's automated collections only"
FILE_BODY = "not started: a file_path request names the artifact Generic.Collectors.File and no parameters"
FILE_DEFINITION_CHANGED = (
    "The Talon service account may not collect files: Generic.Collectors.File's Velociraptor definition changed since it was "
    "approved; an admin must review it and approve it again"
)
FILE_DEFINITION_REFUSED = (
    "file_collection_approved: Generic.Collectors.File's definition in Velociraptor's root org can't be pinned (not found, not "
    "built in, not read-only, or without the parameters and sources CoPilot relies on)"
)
#: A file_path longer than this is refused as a malformed request before anything else (the path
#: rules refuse anything over ``talon_file_paths.MAX_PATH`` anyway, with a recorded verdict).
FILE_PATH_BODY_MAX = 8 * 1024
#: The org the service account collects in: ``lock_and_check_host`` refuses any other.
ROOT_ORG = "root"
FIXED_BY_STATUS = {400: NOT_APPLICABLE, 403: POLICY_REFUSED, 404: NOT_FOUND}
# The dry run's codes for this route's own fixed texts.
automation.register_codes(
    [
        ("UNSET", UNSET),
        ("SERVICE_REFUSED", SERVICE_REFUSED),
        ("DEFINITION_CHANGED", DEFINITION_CHANGED),
        ("DEFINITION_CHANGED", LEVEL_2_DEFINITION_CHANGED),
        ("LEVEL_2_NOT_APPROVED", LEVEL_2_NOT_APPROVED),
        ("BAD_REQUEST", BAD_REQUEST),
        ("NOT_APPLICABLE", NOT_APPLICABLE),
        ("NOT_FOUND", NOT_FOUND),
        ("POLICY_REFUSED", POLICY_REFUSED),
        ("START_FAILED", START_FAILED),
        ("FILE_SERVICE_ONLY", FILE_SERVICE_ONLY),
        ("FILE_BODY", FILE_BODY),
        ("FILE_DEFINITION_CHANGED", FILE_DEFINITION_CHANGED),
    ],
)


def collect_start_limits() -> FlowLimits:
    """The flow's resource limits, from the environment (``LIMIT_SETTINGS``): a positive integer
    each, else the default; above a ceiling, the ceiling."""
    values = {}
    for field, (name, default, ceiling) in LIMIT_SETTINGS.items():
        value = _positive_int_from_env(name, default)
        if ceiling is not None and value > ceiling:
            logger.warning(f"{name}={value} is above {ceiling}; using {ceiling}")
            value = ceiling
        values[field] = value
    return FlowLimits(**values)


# ── who the gate holds (``talon_service_account``) ────────────────────────────


def allowed_artifacts(row: Optional[TalonConnectorSettings]) -> Optional[FrozenSet[str]]:
    """The service account's allowlist, auto-run names only; None when unset (it starts nothing)."""
    if row is None or row.collect_allowed_artifacts is None:
        return None
    return frozenset(name for name in row.collect_allowed_artifacts if isinstance(name, str) and name in TALON_AUTO_RUN)


# ── the start ─────────────────────────────────────────────────────────────────


def _parameters(value: Optional[Dict[str, Any]]) -> Tuple[Tuple[str, str], ...]:
    """The body's parameters as ``(key, value)`` pairs (an approved collection's rules: an ``env``
    list, each name once, each value a short plain string); a fixed 400 otherwise."""
    if value is None:
        return ()
    try:
        return execution._parameters(value)
    except execution.ProposalShape:
        raise HTTPException(status_code=400, detail=BAD_REQUEST) from None


def _fixed(e: HTTPException, default: str) -> HTTPException:
    """A refusal from CoPilot's own checks, with its status and a fixed text (theirs name the host,
    the artifact or a parameter)."""
    if e.status_code >= 500:
        return HTTPException(status_code=e.status_code, detail=START_FAILED)
    return HTTPException(status_code=e.status_code, detail=FIXED_BY_STATUS.get(e.status_code, default))


async def current_hashes(artifact: str, fresh: bool = False) -> Dict[str, str]:
    """The SHA-256s of the artifact's and its dependencies' definitions in the root org (cached a
    minute, ``collection_policy.auto_run_definitions``)."""
    return definition_hashes(await auto_run_definitions(artifact, ROOT_ORG, fresh=fresh))


async def check_definition_pin(row: Optional[TalonConnectorSettings], artifact: str, level: int = 1) -> None:
    """403 unless the artifact's definitions are exactly the ones an admin saved the setting with:
    level 1's allowlist pins, or level 2's approval pins."""
    pins = (row.collect_definition_hashes if level == 1 else row.level_2_definition_hashes) if row is not None else None
    stored = (pins or {}).get(artifact)
    try:
        current = await current_hashes(artifact)
    except HTTPException as e:
        logger.error(f"Collection start: the definitions of {artifact} could not be read (HTTP {e.status_code})")
        raise HTTPException(status_code=e.status_code if e.status_code >= 500 else 502, detail=START_FAILED) from None
    if not stored or current != stored:
        logger.warning(f"Refused a collection start of {artifact} by the Talon service account: its definitions differ from the saved pin")
        raise HTTPException(status_code=403, detail=DEFINITION_CHANGED if level == 1 else LEVEL_2_DEFINITION_CHANGED)


async def check_file_definition_pin(row: Optional[TalonConnectorSettings]) -> None:
    """403 ``FILE_DEFINITION_CHANGED`` unless ``Generic.Collectors.File``'s definitions are exactly the
    ones an admin approved (``file_definition_hash``)."""
    stored = row.file_definition_hash if row is not None else None
    try:
        current = await current_hashes(files.FILE_ARTIFACT)
    except HTTPException as e:
        logger.error(f"Collection start: the definitions of {files.FILE_ARTIFACT} could not be read (HTTP {e.status_code})")
        raise HTTPException(status_code=e.status_code if e.status_code >= 500 else 502, detail=START_FAILED) from None
    if not stored or current != stored:
        logger.warning(f"Refused a file start by the Talon service account: {files.FILE_ARTIFACT}'s definitions differ from the approval")
        raise HTTPException(status_code=403, detail=FILE_DEFINITION_CHANGED)


async def pin_definitions(artifacts: Optional[List[str]], refused: str = DEFINITION_REFUSED) -> Optional[Dict[str, Dict[str, str]]]:
    """Read each allowed artifact's definitions afresh and return their hashes; refuse to save one
    the start route would refuse (``enforce_auto_run_definitions``) or that can't be read."""
    if artifacts is None:
        return None
    pins = {}
    for artifact in artifacts:
        try:
            definitions = await auto_run_definitions(artifact, ROOT_ORG, fresh=True)
        except HTTPException as e:
            logger.error(f"Talon collection setting: the definitions of {artifact} could not be read (HTTP {e.status_code})")
            raise HTTPException(status_code=502, detail=DEFINITIONS_UNREADABLE) from None
        reason = built_in_violation(artifact, definitions) or next(filter(None, (structure_violation(d) for d in definitions)), None)
        if reason is None and artifact == files.FILE_ARTIFACT:
            reason = files.definition_violation(definitions)
        if reason is not None:
            logger.warning(f"Talon collection setting: {artifact} can't be pinned: {reason}")
            raise HTTPException(status_code=400, detail=refused)
        pins[artifact] = definition_hashes(definitions)
    return pins


def _shape(body: CollectStartBody) -> Tuple[Tuple[Tuple[str, str], ...], str, str, str]:
    """Step 1: the parameters, the client id, the host and the artifact, validated (fixed 400s). A
    ``file_path`` body names ``Generic.Collectors.File`` and no parameters (``FILE_BODY``)."""
    if body.file_path is not None and (
        body.artifact_name != files.FILE_ARTIFACT or body.parameters or len(body.file_path) > FILE_PATH_BODY_MAX
    ):
        raise HTTPException(status_code=400, detail=FILE_BODY)
    parameters = _parameters(body.parameters)
    client = execution.canonical_client_id(body.velociraptor_id)
    try:
        hostname, artifact = validate_hostname(body.hostname), validate_artifact_name(body.artifact_name)
    except HTTPException:
        raise HTTPException(status_code=400, detail=BAD_REQUEST) from None
    if client is None:
        raise HTTPException(status_code=400, detail=NOT_CLIENT)
    return parameters, client, hostname, artifact


async def _host_access(user: User, hostname: str, session: AsyncSession) -> None:
    """Step 2: ``enforce_hostname_access``, with fixed texts."""
    try:
        await enforce_hostname_access(user, hostname, session)
    except HTTPException as e:
        raise HTTPException(status_code=e.status_code, detail=NO_ACCESS if e.status_code == 403 else NOT_FOUND) from None


async def _service_gate(
    user: User,
    row: Optional[TalonConnectorSettings],
    session: AsyncSession,
    hostname: str,
    artifact: str,
    parameters: Tuple[Tuple[str, str], ...],
    *,
    dry_run: bool,
    file_path: Optional[str] = None,
    client: Optional[str] = None,
    alert_id: Optional[int] = None,
) -> Tuple[str, Optional[int]]:
    """Step 3 for the Talon service account, after ``ALERT_REQUIRED``: the automation policy
    (``talon_automation.check_policy``: the switch, the host's customer's row, the level CoPilot
    classifies and its mode), then the level's own checks: level 1's (EA-4b's allowlist, the pins,
    the definition pin), level 2's (``_level_2_gate``) or a single file's (``_file_gate``). Returns
    the host's customer and the level; a fixed refusal otherwise."""
    customer = await customer_code_for_hostname(session, hostname)
    if customer is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    file = file_path is not None
    level = automation.classify(artifact, file=file)
    policy = await automation.policy_row(session, customer)
    automation.check_policy(row, policy, level, dry_run=dry_run, file=file)
    if file:
        await _file_gate(row, policy, session, hostname, file_path, client=client, alert_id=alert_id, customer=customer)
        return customer, level
    if level == 2:
        await _level_2_gate(user, row, policy, artifact, parameters)
        return customer, level
    allowed = allowed_artifacts(row)
    if allowed is None:
        logger.warning(f"Refused a collection start by the Talon service account {user.username}: no allowlist is set")
        raise HTTPException(status_code=403, detail=UNSET)
    refused = auto_run_violation(artifact, parameters, allowed)
    if refused is not None:
        # The artifact name is validated (``validate_artifact_name``); a value never reaches here.
        logger.warning(f"Refused a collection start of {artifact} by the Talon service account {user.username}: {refused}")
        raise HTTPException(status_code=403, detail=SERVICE_REFUSED)
    await check_definition_pin(row, artifact)
    return customer, level


async def _level_2_gate(
    user: User,
    row: Optional[TalonConnectorSettings],
    policy: Any,
    artifact: str,
    parameters: Tuple[Tuple[str, str], ...],
) -> None:
    """Level 2's checks (talon-analyst plan AP-6a, SPEC D105), each a fixed 403: the artifact on the
    customer's ``level_2_artifacts``, approved for the deployment, sent by name only (the catalogue's
    pins, no settable value), and its definitions the ones approved."""
    automation.check_level_2_list(policy, 2, artifact)
    approved = automation.level_2_approved(row)
    if approved is None or artifact not in approved:
        logger.warning(f"Refused a level-2 start of {artifact} by the Talon service account {user.username}: not approved for level 2")
        raise HTTPException(status_code=403, detail=LEVEL_2_NOT_APPROVED)
    refused = level_2_violation(artifact, parameters)
    if refused is not None:
        # The artifact name is validated, and a parameter name too (``_parameters``); never a value.
        logger.warning(f"Refused a level-2 start of {artifact} by the Talon service account {user.username}: {refused}")
        raise HTTPException(status_code=403, detail=SERVICE_REFUSED)
    await check_definition_pin(row, artifact, level=2)


async def _file_gate(
    row: Optional[TalonConnectorSettings],
    policy: Any,
    session: AsyncSession,
    hostname: str,
    file_path: str,
    *,
    client: Optional[str],
    alert_id: Optional[int],
    customer: str,
) -> str:
    """A single file's checks (talon-analyst plan AP-6f, D107), each a fixed refusal, in order: the
    deployment's approval and its definition pin, then the host's OS (its ``agents`` rows'), the path
    rules, the deny list and the customer's globs for that OS (``check_file_policy``), then where the
    path came from (``check_provenance``). Returns the canonical path."""
    if row is None or not row.file_collection_approved:
        raise HTTPException(status_code=403, detail=automation.FILE_NOT_APPROVED)
    await check_file_definition_pin(row)
    os_name = await files.host_os(session, hostname)
    canonical = automation.check_file_policy(row, policy, os_name, file_path)
    if client is None or alert_id is None:
        raise HTTPException(status_code=403, detail=files.NOT_A_CANDIDATE)
    await files.check_provenance(
        session,
        alert_id=alert_id,
        customer_code=customer,
        hostname=hostname,
        client=client,
        os_name=os_name,
        canonical=canonical,
    )
    return canonical


async def start(user: User, body: CollectStartBody, request: Optional[Request], session: AsyncSession) -> CollectStartResponse:
    """Start one collection and answer its flow id (module docstring)."""
    parameters, client, hostname, artifact = _shape(body)
    await _host_access(user, hostname, session)
    row = await settings_row(session)
    service = is_service_account(user, row)
    file_path = body.file_path
    level = None
    if file_path is not None and not service:
        # Analysts collect files with the manual file route; this one is the service account's.
        raise HTTPException(status_code=403, detail=FILE_SERVICE_ONLY)
    if service:
        # Every start by the service account is bound to an alert CoPilot sent (talon-analyst AP-2a):
        # without one, nothing to bind, so nothing starts.
        if body.alert_id is None:
            logger.warning(f"Refused a collection start by the Talon service account {user.username}: no alert_id")
            raise HTTPException(status_code=403, detail=talon_triggers.ALERT_REQUIRED)
        # The run's investigation model first (talon-analyst AP-2b, D104 g): a new one demotes every level
        # 2-4 on auto before this start's own level is checked.
        await gate.observe_model(body.model, required=gate.gated([automation.classify(artifact, file=file_path is not None)]))
        _, level = await _service_gate(
            user,
            row,
            session,
            hostname,
            artifact,
            parameters,
            dry_run=False,
            file_path=file_path,
            client=client,
            alert_id=body.alert_id,
        )
    elif is_response_artifact(artifact) or artifact in response_artifacts():
        raise HTTPException(status_code=403, detail=RESPONSE_ARTIFACT)

    # A fresh transaction, so the host's locks are taken before anything else is read in it (the
    # start function's own reads then see the rows as they were locked).
    await session.rollback()
    record_id = None
    try:
        try:
            agent = await execution.lock_and_check_host(session, hostname, client)
        except execution.RecheckFailed as e:
            raise HTTPException(status_code=409, detail=f"not started: {e}") from None
        # The service account's start bound to an alert: CoPilot's own trigger record (plain reads,
        # after the host's lock), then the policy again and the caps, with the start's record and its
        # audit row, all committed before the flow (talon-analyst AP-2, ``talon_automation``).
        binding = None
        # A single file: the OS of the agents row now locked, for the checks under the policy's lock.
        os_name = files.file_os(agent.os) if file_path is not None else None
        if service:
            binding = await talon_triggers.check(session, body.alert_id, hostname, client, agent.customer_code)
            record_id = await automation.reserve_start(
                user=user,
                binding=binding,
                customer_code=agent.customer_code,
                hostname=hostname,
                client=client,
                level=level,
                artifact=artifact,
                parameters=parameters,
                job_id=body.job_id,
                request=request,
                model=body.model,
                file_path=file_path,
                os_name=os_name,
            )
        # Every value logged here is validated: the host is the agents row's, the client canonical,
        # the artifact a name, the alert an integer. Never the parameters: their names are logged by
        # the parameter check, their values nowhere.
        bound = f", bound to alert {binding.alert_id} ({binding.source}), automated start {record_id}" if binding else ""
        logger.info(f"Collection start: {artifact} on {hostname} ({client}) for user {getattr(user, 'username', '?')}{bound}")
        collect_body = CollectArtifactBody(
            hostname=hostname,
            artifact_name=artifact,
            parameters={"env": [ParameterKeyValue(key=key, value=value) for key, value in parameters]} if parameters else None,
        )
        audit_values = {**binding.audit_values(body.job_id), "automation_start_id": record_id} if binding else None
        try:
            if file_path is not None:
                # The path as reserve_start checked it (canonical), built into the spec literally.
                try:
                    canonical = paths.canonical_path(os_name, file_path)
                except paths.PathRefused:  # reserve_start refused it already: never here
                    raise HTTPException(status_code=403, detail=automation.FILE_PATH_TEXTS[paths.FILE_PATH_REFUSED]) from None
                started = await velociraptor_routes.start_file_collection_as(
                    user,
                    hostname,
                    os_name,
                    canonical,
                    request,
                    session,
                    pins=files.file_pins(os_name),
                    limits=files.file_limits(collect_start_limits()),
                    audit_values=audit_values,
                )
            else:
                started = await velociraptor_routes.start_collection_as(
                    user,
                    collect_body,
                    request,
                    session,
                    # The service account's values are its pins (levels 1 and 2 alike), sent as written
                    # (as for an approved Talon collection); other callers keep /collect's VQL unescaping.
                    literal_values=service,
                    require_built_in=service,
                    analyst_policy=not service,
                    limits=collect_start_limits(),
                    audit_values=audit_values,
                )
        except HTTPException as e:
            if e.status_code >= 500:
                logger.error(f"Collection start of {artifact} on {client} failed in CoPilot (HTTP {e.status_code})")
            if record_id is not None:
                # A 4xx started nothing; a 5xx may have (EA-4b: "could not start" names the request).
                await automation.finish_start(record_id, "failed" if e.status_code < 500 else "unknown", code=f"HTTP_{e.status_code}")
            raise _fixed(e, POLICY_REFUSED) from None
    finally:
        await session.rollback()  # releases the host's locks
    try:
        response = started_response(started, client)
    except HTTPException:
        if record_id is not None:
            await automation.finish_start(record_id, "unknown", code="NO_FLOW_ID")
        raise
    if record_id is not None:
        await automation.finish_start(
            record_id,
            "started",
            flow_id=response.flow_id,
            file_state="pending" if file_path is not None else None,
        )
        if file_path is not None:
            files.finish_later(record_id)
    return response


async def dry_run(user: User, body: CollectStartBody, request: Optional[Request], session: AsyncSession) -> TalonAutomationDryRunResponse:
    """``POST /api/talon/v2/automation/dry-run`` (talon-analyst plan AP-2, "What CoPilot checks" 1-7):
    the start route's checks for the Talon service account, on the same body, with the level's mode
    ``shadow`` or ``auto``, and the caps counted from earlier dry runs; then the verdict recorded
    (``talon_automation_start``, ``mode = shadow``) and answered. **Nothing starts**: no flow, no
    slot, no ``ARTIFACT_COLLECT``. Before the verdict can be recorded (the shape, the host's access,
    a caller who isn't the service account, no ``alert_id``, a host without a customer) it answers
    the start route's refusal, unrecorded."""
    parameters, client, hostname, artifact = _shape(body)
    await _host_access(user, hostname, session)
    row = await settings_row(session)
    if not is_service_account(user, row):
        raise HTTPException(status_code=403, detail=DRY_RUN_SERVICE_ONLY)
    if body.alert_id is None:
        raise HTTPException(status_code=403, detail=talon_triggers.ALERT_REQUIRED)
    customer = await customer_code_for_hostname(session, hostname)
    if customer is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    file_path = body.file_path
    level, binding, refusal = automation.classify(artifact, file=file_path is not None), None, None
    # A single file's OS: the host's agents rows' now, the locked row's once it is locked.
    os_name = await files.host_os(session, hostname) if file_path is not None else None
    await gate.observe_model(body.model, required=gate.gated([level]))
    try:
        await _service_gate(
            user,
            row,
            session,
            hostname,
            artifact,
            parameters,
            dry_run=True,
            file_path=file_path,
            client=client,
            alert_id=body.alert_id,
        )
        await session.rollback()
        try:
            agent = await execution.lock_and_check_host(session, hostname, client)
        except execution.RecheckFailed as e:
            raise HTTPException(status_code=409, detail=f"not started: {e}") from None
        customer = agent.customer_code
        if file_path is not None:
            os_name = files.file_os(agent.os)
        binding = await talon_triggers.check(session, body.alert_id, hostname, client, agent.customer_code)
    except HTTPException as e:
        if e.status_code >= 500:
            logger.error(f"Dry run of {artifact} on {client}: CoPilot's checks failed (HTTP {e.status_code})")
        refusal = (e.status_code, *automation.code_and_text(e))
    finally:
        await session.rollback()  # releases the host's locks; nothing more is read under them
    record_id, refusal, policy = await automation.record_dry_run(
        user=user,
        binding=binding,
        alert_id=body.alert_id,
        customer_code=customer,
        hostname=hostname,
        client=client,
        level=level,
        artifact=artifact,
        parameters=parameters,
        job_id=body.job_id,
        refusal=refusal,
        model=body.model,
        file_path=file_path,
        os_name=os_name,
    )
    verdict = "refused" if refusal else "would_start"
    logger.info(f"Dry run: {artifact} on {hostname} ({client}) for alert {body.alert_id}: {verdict}{f' ({refusal[1]})' if refusal else ''}")
    if policy is None or level is None:
        mode = None
    else:
        mode = policy.file_effective_mode() if file_path is not None else policy.mode(level)
    return TalonAutomationDryRunResponse(
        success=True,
        message=refusal[2] if refusal else WOULD_START_TEXT,
        verdict=verdict,
        code=refusal[1] if refusal else None,
        status_code=refusal[0] if refusal else None,
        level=level,
        mode=mode,
        record_id=record_id,
    )


def started_response(started: Any, client: str) -> CollectStartResponse:
    """The answer for a started flow, its id in talon-analyst's form on the request's client; a 502
    otherwise (the flow may have started: the message says so)."""
    flow_id = getattr(started, "flow_id", None)
    if not isinstance(flow_id, str) or not execution.TALON_FLOW_ID.fullmatch(flow_id):
        logger.error("Collection start: Velociraptor started a flow but gave no usable flow id")
        raise HTTPException(status_code=502, detail=NO_FLOW_ID)
    if execution.canonical_client_id(getattr(started, "client_id", None)) != client:
        logger.error("Collection start: the flow started on another client than the request's")
        raise HTTPException(status_code=502, detail=OTHER_CLIENT)
    return CollectStartResponse(success=True, message=STARTED, flow_id=flow_id, client_id=client, artifact=started.artifact)


# ── the setting ───────────────────────────────────────────────────────────────


def require_admin(user: User) -> None:
    """By the user's role in the database, not only the token's scope (as the Talon v2 setting)."""
    if getattr(user, "role_id", None) != RoleEnum.admin:
        raise HTTPException(status_code=403, detail=ADMIN_ONLY)


def _settings_response(
    row: Optional[TalonConnectorSettings],
    message: str,
    exists: bool,
    user_id: Optional[int],
) -> TalonCollectionSettingsResponse:
    configured = row.collect_service_username if row is not None else None
    listed = allowed_artifacts(row)
    return TalonCollectionSettingsResponse(
        success=True,
        message=message,
        connector_name=TALON_CONNECTOR,
        service_username=effective_username(row),
        service_username_configured=configured,
        service_user_exists=exists,
        service_user_id=user_id,
        recorded_service_user_id=row.collect_service_user_id if row is not None else None,
        allowed_artifacts=sorted(listed) if listed is not None else None,
        auto_run_catalogue={name: dict(entry.pinned) for name, entry in TALON_AUTO_RUN.items()},
        level_2_artifacts=sorted(approved) if (approved := automation.level_2_approved(row)) is not None else None,
        level_2_catalogue={name: dict(TALON_CATALOGUE[name].pinned) for name in sorted(LEVEL_2_ARTIFACTS)},
        file_collection_approved=bool(row is not None and row.file_collection_approved),
        file_pins={os_name: files.file_pins(os_name) for os_name in paths.OS_NAMES},
        file_definition_hash=row.file_definition_hash if row is not None else None,
        updated_by_user_id=row.updated_by_user_id if row is not None else None,
        updated_at=row.updated_at if row is not None else None,
    )


async def _matches(artifacts: Optional[List[str]], stored: Dict[str, Dict[str, str]]) -> Dict[str, Optional[bool]]:
    """Per artifact, whether Velociraptor's definitions still have the stored hashes (None: unreadable)."""
    matches: Dict[str, Optional[bool]] = {}
    for artifact in artifacts or []:
        try:
            matches[artifact] = bool(stored.get(artifact)) and await current_hashes(artifact) == stored.get(artifact)
        except HTTPException:
            matches[artifact] = None  # Velociraptor couldn't be read
    return matches


async def _describe(session: AsyncSession, row: Optional[TalonConnectorSettings], message: str) -> TalonCollectionSettingsResponse:
    user_id = await user_id_for(session, effective_username(row))
    response = _settings_response(row, message, user_id is not None, user_id)
    stored = (row.collect_definition_hashes if row is not None else None) or {}
    response.definition_hashes = stored
    response.definitions_match = await _matches(response.allowed_artifacts, stored)
    stored_2 = (row.level_2_definition_hashes if row is not None else None) or {}
    response.level_2_definition_hashes = stored_2
    response.level_2_definitions_match = await _matches(response.level_2_artifacts, stored_2)
    if response.file_collection_approved:
        stored_file = {files.FILE_ARTIFACT: response.file_definition_hash or {}}
        response.file_definition_matches = (await _matches([files.FILE_ARTIFACT], stored_file))[files.FILE_ARTIFACT]
    return response


async def get_settings(user: User, session: AsyncSession) -> TalonCollectionSettingsResponse:
    require_admin(user)
    return await _describe(session, await settings_row(session), "Talon collection setting retrieved")


def _clean_username(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    if not value or value != value.strip() or any(not ch.isprintable() for ch in value):
        raise HTTPException(status_code=400, detail="service_username must be a user name without spaces at its ends or control characters")
    return value


def _clean_artifacts(value: Optional[List[str]]) -> Optional[List[str]]:
    if value is None:
        return None
    unknown = [name for name in value if name not in TALON_AUTO_RUN]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"allowed_artifacts may only name auto-run artifacts ({', '.join(sorted(TALON_AUTO_RUN))})",
        )
    return sorted(set(value))


def _clean_level_2(value: Optional[List[str]]) -> Optional[List[str]]:
    if value is None:
        return None
    if any(name not in LEVEL_2_ARTIFACTS for name in value):
        raise HTTPException(status_code=400, detail=BAD_LEVEL_2)
    return sorted(set(value))


async def update_settings(
    user: User,
    session: AsyncSession,
    service_username: Optional[str],
    artifacts: Optional[List[str]],
    request: Optional[Request] = None,
    *,
    level_2_artifacts: Optional[List[str]] = None,
    level_2_given: bool = False,
    file_collection_approved: Optional[bool] = None,
) -> TalonCollectionSettingsResponse:
    """Set the service account's name and allowlist and, when given, level 2's approved artifacts and
    the approval of single files (admin only), audited with the old and new values. Each list is
    pinned afresh when saved; approving files pins ``Generic.Collectors.File`` afresh (a shape the
    pins and the finisher can't rely on is refused, ``FILE_DEFINITION_REFUSED``), and withdrawing the
    approval drops its pin."""
    require_admin(user)
    username, listed = _clean_username(service_username), _clean_artifacts(artifacts)
    listed_2 = _clean_level_2(level_2_artifacts) if level_2_given else None
    row = await settings_row(session)
    old = {
        "collect_service_username": row.collect_service_username if row is not None else None,
        "collect_service_user_id": row.collect_service_user_id if row is not None else None,
        "collect_allowed_artifacts": row.collect_allowed_artifacts if row is not None else None,
        "level_2_allowed_artifacts": row.level_2_allowed_artifacts if row is not None else None,
        "file_collection_approved": bool(row is not None and row.file_collection_approved),
        "file_definition_hash": row.file_definition_hash if row is not None else None,
    }
    # The id of the one user with the name, recorded so a rename keeps it in the gate.
    service_user_id = await user_id_for(session, username or DEFAULT_SERVICE_USERNAME)
    # The definitions as Velociraptor has them now: what the admin is approving.
    pins = await pin_definitions(listed)
    level_2 = (listed_2, await pin_definitions(listed_2, LEVEL_2_DEFINITION_REFUSED)) if level_2_given else None
    file_approval = None
    if file_collection_approved is True:
        file_pins = await pin_definitions([files.FILE_ARTIFACT], FILE_DEFINITION_REFUSED)
        file_approval = (True, file_pins[files.FILE_ARTIFACT])
    elif file_collection_approved is False:
        file_approval = (False, None)
    old["collect_definition_hashes"] = row.collect_definition_hashes if row is not None else None
    old["level_2_definition_hashes"] = row.level_2_definition_hashes if row is not None else None
    new = {
        "collect_service_username": username,
        "collect_service_user_id": service_user_id,
        "collect_allowed_artifacts": listed,
        "collect_definition_hashes": pins,
        "level_2_allowed_artifacts": level_2[0] if level_2 is not None else old["level_2_allowed_artifacts"],
        "level_2_definition_hashes": level_2[1] if level_2 is not None else old["level_2_definition_hashes"],
        "file_collection_approved": file_approval[0] if file_approval is not None else old["file_collection_approved"],
        "file_definition_hash": file_approval[1] if file_approval is not None else old["file_definition_hash"],
    }
    row = await _store(session, username, service_user_id, listed, pins, user.id, level_2=level_2, file_approval=file_approval)
    await record_audit_event(
        action=AuditAction.CONNECTOR_UPDATE,
        actor_user_id=user.id,
        actor_username=user.username,
        entity_type="connector",
        entity_id=TALON_CONNECTOR,
        old_value=old,
        new_value=new,
        request=request,
        details=f"Talon collection setting changed for connector '{TALON_CONNECTOR}'",
    )
    return await _describe(session, row, "Talon collection setting saved")


async def _store(
    session: AsyncSession,
    username: Optional[str],
    service_user_id: Optional[int],
    artifacts: Optional[List[str]],
    pins: Optional[Dict[str, Dict[str, str]]],
    user_id: int,
    level_2: Optional[Tuple[Optional[List[str]], Optional[Dict[str, Dict[str, str]]]]] = None,
    file_approval: Optional[Tuple[bool, Optional[Dict[str, str]]]] = None,
) -> TalonConnectorSettings:
    """Upsert the row (a new row leaves "Talon v2" off). Two admins creating it at once: the loser
    updates the winner's row. ``level_2`` (the approved list and its pins) and ``file_approval`` (the
    approval of single files and its pin) only when they were sent."""
    for attempt in range(2):
        row = await settings_row(session)
        if row is None:
            row = TalonConnectorSettings(connector_name=TALON_CONNECTOR)
            session.add(row)
        row.collect_service_username = username
        row.collect_service_user_id = service_user_id
        row.collect_allowed_artifacts = artifacts
        row.collect_definition_hashes = pins
        if level_2 is not None:
            row.level_2_allowed_artifacts, row.level_2_definition_hashes = level_2
        if file_approval is not None:
            row.file_collection_approved, row.file_definition_hash = file_approval
        row.updated_by_user_id = user_id
        row.updated_at = now_utc()
        try:
            await session.commit()
            return row
        except IntegrityError:
            await session.rollback()
            if attempt:
                raise
    raise AssertionError("unreachable")
