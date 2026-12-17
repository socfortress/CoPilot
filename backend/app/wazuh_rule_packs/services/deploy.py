"""
Deploying SOCFortress packs to the Wazuh manager, and rolling a deployment back (#1447, PR D).

- **Preview** (``preview``): the stored release against a fresh read of the manager (its files, every rule it lists,
  ossec.conf's ``<ruleset>``, its CDB lists, version and nodes), through ``domain/preview.py``. Writes nothing.
- **Deploy** (``start_deploy``): the ruleset lock, then a fresh plan whose review token must be the one the admin
  reviewed (else a 409 with the new preview), then the deployment is recorded and runs in the background, holding the
  lock, while the browser polls ``GET /deployments/{id}``. The run is the shared ruleset transaction
  (``connectors/wazuh_manager/services/ruleset_transaction.py``) with the files' earlier copies kept in MinIO, a
  logtest gate (no new load message that drops or ignores a rule: ``domain/load_messages.py``) and analysisd's log read
  after the restart. Any failure puts the files back.
- **History**: every deploy and rollback is ``deployments/<id>/record.json`` in the ``wazuh-rule-packs`` bucket, written
  at every step; a record still running whose heartbeat stopped reads as interrupted. **Rollback** puts a deployment's
  files back as they were before it, through the same transaction, where every file still holds what the deployment
  wrote or what it found. Its checks also accept the load messages its deployment found before writing (they come back
  with the earlier files), and fail on any other new one.

Audited ``wazuh_rules.deploy`` and ``wazuh_rules.rollback``, refusals included. No table, no migration.
"""

import asyncio
import secrets
from contextlib import AsyncExitStack
from datetime import datetime
from datetime import timedelta
from typing import Dict
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from fastapi.responses import JSONResponse
from loguru import logger

from app.audit.models.audit import AuditAction
from app.audit.models.audit import AuditResult
from app.audit.services.audit import record_audit_event
from app.connectors.wazuh_manager.services.ruleset_api import RulesetApiError
from app.connectors.wazuh_manager.services.ruleset_api import gather_limited
from app.connectors.wazuh_manager.services.ruleset_transaction import FileBefore
from app.connectors.wazuh_manager.services.ruleset_transaction import FileChange
from app.connectors.wazuh_manager.services.ruleset_transaction import RulesetBusy
from app.connectors.wazuh_manager.services.ruleset_transaction import TransactionResult
from app.connectors.wazuh_manager.services.ruleset_transaction import ruleset_lock
from app.connectors.wazuh_manager.services.ruleset_transaction import run_transaction
from app.signed_release import parse_utc
from app.signed_release import utc_text
from app.wazuh_rule_packs.domain import load_messages
from app.wazuh_rule_packs.domain.bundle import VerifiedRelease
from app.wazuh_rule_packs.domain.classify import released_names
from app.wazuh_rule_packs.domain.preview import DEFAULT_RULE_DIRS
from app.wazuh_rule_packs.domain.preview import ManagerView
from app.wazuh_rule_packs.domain.preview import Plan
from app.wazuh_rule_packs.domain.preview import UnknownSelection
from app.wazuh_rule_packs.domain.preview import build_preview
from app.wazuh_rule_packs.domain.preview import loaded_rule
from app.wazuh_rule_packs.domain.preview import sha256
from app.wazuh_rule_packs.domain.rules_xml import RuleFileError
from app.wazuh_rule_packs.domain.rules_xml import parse_rules
from app.wazuh_rule_packs.schema.deploy import Deployment
from app.wazuh_rule_packs.schema.deploy import DeploymentFile
from app.wazuh_rule_packs.schema.deploy import DeploymentState
from app.wazuh_rule_packs.schema.deploy import DeploymentStep
from app.wazuh_rule_packs.schema.deploy import DeploymentSummary
from app.wazuh_rule_packs.schema.deploy import DeployRequest
from app.wazuh_rule_packs.schema.deploy import DeploySelection
from app.wazuh_rule_packs.schema.deploy import DeployStarted
from app.wazuh_rule_packs.schema.deploy import OnDiskFile
from app.wazuh_rule_packs.schema.deploy import Preview
from app.wazuh_rule_packs.schema.deploy import RollbackOutcome
from app.wazuh_rule_packs.services import inventory
from app.wazuh_rule_packs.services import packs
from app.wazuh_rule_packs.services import store
from app.wazuh_rule_packs.services.sync import _now

PLAN_DEADLINE_SECONDS = 50.0  # a deploy request plans again before answering, under nginx's 60 s
STALE_HEARTBEAT = timedelta(minutes=15)  # longer than any one step's wait (the restart's 240 s)
LOG_SETTLE_SECONDS = 5  # analysisd answers its stats before its first log lines are read back
HISTORY_LIMIT = 50
MAX_MESSAGES = 200
MAX_MESSAGES_BEFORE = 2000
DEPLOY = "deploy"
ROLLBACK = "rollback"
UNDOABLE = frozenset({DeploymentState.SUCCEEDED, DeploymentState.INTERRUPTED, DeploymentState.ROLLBACK_FAILED})

_running: Set[str] = set()  # deployments this process is running
_tasks: Set[asyncio.Task] = set()  # strong references: a task nobody holds can be collected mid-run
_sleep = asyncio.sleep  # the waits between polls (tests make them instant)


def new_id(moment: Optional[datetime] = None) -> str:
    """Sortable by time: 20261214T190619Z-1a2b3c4d."""
    return f"{(moment or _now()).strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(4)}"


def _strings(value) -> List[str]:
    values = value if isinstance(value, list) else [value] if isinstance(value, str) else []
    cleaned = []
    for item in values:
        if isinstance(item, str) and item.strip():
            text = item.strip().rstrip("/")
            cleaned.append(text[len("/var/ossec/") :] if text.startswith("/var/ossec/") else text)
    return cleaned


async def read_view(release: VerifiedRelease, api) -> ManagerView:
    """The manager as a preview needs it, read now. RulesetApiError when its files or rules can't be listed."""
    snapshot = await inventory.read_manager(released_names(release.manifest), api=api, keep_contents=True)
    if snapshot.cluster_enabled is None:
        raise RulesetApiError("the Wazuh API didn't say whether the manager runs a cluster")
    items = await api.rules()
    rules = [rule for rule in (loaded_rule(item, position) for position, item in enumerate(items)) if rule is not None]
    config = await api.ruleset_config()
    nodes = await api.nodes()
    rule_dirs = (_strings(config.get("rule_dir")) if config else []) or list(DEFAULT_RULE_DIRS)
    return ManagerView(
        inventory=snapshot.inventory,
        contents=snapshot.contents,
        rules=rules,
        rule_dirs=rule_dirs,
        rule_exclude=_strings(config.get("rule_exclude")) if config else [],
        declared_lists=_strings(config.get("list")) if config else None,
        present_lists=await api.cdb_lists(),
        ruleset_read=config is not None,
        version=snapshot.version,
        clustered=snapshot.cluster_enabled,
        nodes=nodes or ["manager"],
        read_at=utc_text(_now()),
    )


async def _plan(release: VerifiedRelease, selection: DeploySelection, api) -> Plan:
    try:
        async with asyncio.timeout(PLAN_DEADLINE_SECONDS):
            view = await read_view(release, api)
        return build_preview(release, selection, view)
    except UnknownSelection as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RulesetApiError as e:
        raise HTTPException(status_code=502, detail=f"The Wazuh manager couldn't be read: {e}.")
    except TimeoutError:
        raise HTTPException(status_code=502, detail=f"The Wazuh manager didn't answer within {int(PLAN_DEADLINE_SECONDS)} seconds.")


async def preview(selection: DeploySelection, api=None) -> Preview:
    release = await packs._release_or_409()
    return (await _plan(release, selection, api or packs.manager_api())).preview


def _written_rule_ids(changes) -> Set[int]:
    ids: Set[int] = set()
    for change in changes:
        if change.content is not None and change.dir == "etc/rules":
            try:
                ids.update(rule.id for rule in parse_rules(change.content))
            except RuleFileError:
                continue
    return ids


async def _audit(action: AuditAction, deployment: Deployment, ok: bool, details: str, actor, request: Optional[Request]) -> None:
    await record_audit_event(
        action=action,
        actor_user_id=getattr(actor, "id", None),
        actor_username=getattr(actor, "username", None),
        entity_type="wazuh_rules_deployment",
        entity_id=deployment.id,
        result=AuditResult.SUCCESS if ok else AuditResult.FAILURE,
        old_value={"files": [{"path": f"{f.dir}/{f.name}", "sha256": f.before_sha256} for f in deployment.files]},
        new_value={
            "state": deployment.state.value,
            "kind": deployment.kind,
            "rollback_of": deployment.rollback_of,
            "release_sequence": deployment.release_sequence,
            "bundle_sha256": deployment.bundle_sha256,
            "packs": deployment.packs,
            "files": [{"path": f"{f.dir}/{f.name}", "action": f.action, "sha256": f.after_sha256} for f in deployment.files],
            "nodes": deployment.nodes,
        },
        details=details[:2000],
        request=request,
    )


class _Recorder:
    """The deployment's record, written at every step with a heartbeat. A write that fails doesn't stop the change."""

    def __init__(self, deployment: Deployment):
        self.deployment = deployment

    async def save(self) -> None:
        self.deployment.heartbeat_at = utc_text(_now())
        try:
            await store.write_deployment(self.deployment)
        except Exception as e:  # noqa: BLE001 - the next step writes it again
            logger.warning(f"Wazuh rule packs: deployment {self.deployment.id}'s record couldn't be written ({type(e).__name__})")

    async def step(self, name: str, status: str, detail: str) -> None:
        steps = self.deployment.steps
        at = utc_text(_now())
        if status != "running" and steps and steps[-1].name == name and steps[-1].status == "running":
            steps[-1] = DeploymentStep(name=name, status=status, detail=detail, at=at)
        else:
            steps.append(DeploymentStep(name=name, status=status, detail=detail, at=at))
        await self.save()


def _failure_text(why: str, failing: List[str], where: str) -> str:
    more = f" (and {len(failing) - 1} more)" if len(failing) > 1 else ""
    return f"{where}: {failing[0]}{more}" if failing else why


def _reference(baseline: Optional[List[str]], accepted: Optional[List[str]]) -> Optional[List[str]]:
    """What the two checks compare with: logtest's messages before the write and, for a rollback, those its deployment
    found before it, which the files it puts back bring back. None when neither is known."""
    if baseline is None and accepted is None:
        return None
    return [*(baseline or []), *(accepted or [])]


async def _execute(
    deployment: Deployment,
    changes: List[FileChange],
    watched: Set[int],
    api,
    recorder: _Recorder,
    sleep,
    accepted: Optional[List[str]] = None,
) -> TransactionResult:
    baseline, why = await api.logtest_load_messages()
    if baseline is None:
        logger.warning(
            f"Wazuh rule packs: no logtest baseline before deployment {deployment.id} ({why}); only messages naming its rules count",
        )
    deployment.messages_before = load_messages.warnings(baseline)[:MAX_MESSAGES_BEFORE] if baseline is not None else None
    known = _reference(baseline, accepted)

    async def keep_before(befores: List[FileBefore]) -> None:
        for before in befores:
            if before.content is not None:
                await store.write_before(deployment.id, before.dir, before.name, before.content)
        found = {(b.dir, b.name): sha256(b.content) for b in befores}
        for f in deployment.files:
            f.before_sha256 = found.get((f.dir, f.name), f.before_sha256)
        await recorder.save()

    async def gate() -> Optional[str]:
        messages, problem = await api.logtest_load_messages()
        if messages is None:
            return f"the logtest check couldn't run ({problem})"
        recorded, failing = load_messages.problems(messages, known, watched)
        deployment.load_messages = recorded[:MAX_MESSAGES]
        await recorder.save()
        return _failure_text("", failing, "Wazuh would not load the new ruleset as reviewed") or None

    async def after_restart(starts: Dict[str, str], clustered: bool) -> Optional[str]:
        await sleep(LOG_SETTLE_SECONDS)
        failing: List[str] = []
        for node, started in sorted(starts.items()):
            lines = await api.analysisd_warnings_since(node, started, clustered)
            if lines is None:
                deployment.log_warnings.append(f"{node}: analysisd's log couldn't be read after the restart")
                continue
            recorded, bad = load_messages.problems(lines, known, watched)
            deployment.log_warnings += [f"{node}: {m}" for m in recorded][:MAX_MESSAGES]
            failing += [f"{node}: {m}" for m in bad]
        await recorder.save()
        return _failure_text("", failing, "analysisd reported loading problems after the restart") or None

    return await run_transaction(
        changes,
        api=api,
        on_step=recorder.step,
        keep_before=keep_before,
        gate=gate,
        after_restart=after_restart,
        sleep=sleep,
    )


def _outcome(deployment: Deployment, result: Optional[TransactionResult]) -> Tuple[DeploymentState, str]:
    what = "deploy" if deployment.kind == DEPLOY else "rollback"
    if result is None:
        return DeploymentState.ROLLBACK_FAILED, (
            f"The {what} stopped unexpectedly. The manager's files may be part-way: read the manager again on the packs tab, "
            "or roll this deployment back."
        )
    if result.ok:
        written = len([f for f in deployment.files if f.action == "write"])
        verb = "Deployed" if deployment.kind == DEPLOY else "Rolled back"
        return DeploymentState.SUCCEEDED, (
            f"{verb}: {written} written, {len(deployment.files) - written} deleted; analysisd restarted on {', '.join(result.nodes)}."
        )
    if result.rollback is None:  # it stopped before writing anything (the transaction's text says so)
        return DeploymentState.FAILED, f"The {what} stopped: {result.why}."
    if result.rollback.ok:
        return DeploymentState.ROLLED_BACK, f"The {what} failed at {result.step} ({result.why}). {result.rollback.detail}"
    return DeploymentState.ROLLBACK_FAILED, f"The {what} failed at {result.step} ({result.why}), and {result.rollback.detail}"


async def _run(
    deployment: Deployment,
    changes: List[FileChange],
    watched: Set[int],
    api,
    held: AsyncExitStack,
    actor,
    request: Optional[Request],
    sleep=asyncio.sleep,
    accepted: Optional[List[str]] = None,
) -> None:
    """The deployment, in the background, holding the ruleset lock it was handed."""
    recorder = _Recorder(deployment)
    _running.add(deployment.id)
    try:
        async with held:
            result: Optional[TransactionResult] = None
            try:
                result = await _execute(deployment, changes, watched, api, recorder, sleep, accepted)
            except Exception as e:  # noqa: BLE001 - recorded as an unknown state, never left "running"
                logger.exception(f"Wazuh rule packs: deployment {deployment.id} stopped unexpectedly: {type(e).__name__}")
            deployment.state, deployment.message = _outcome(deployment, result)
            if result is not None and result.rollback is not None:
                deployment.rollback = RollbackOutcome(
                    ok=result.rollback.ok,
                    detail=result.rollback.detail,
                    restarted=result.rollback.restarted,
                    on_disk=[OnDiskFile(path=d.path, sha256=d.sha256, as_it_was=d.as_it_was) for d in result.rollback.on_disk],
                )
            deployment.can_roll_back = deployment.kind == DEPLOY and deployment.state in UNDOABLE
            deployment.finished_at = utc_text(_now())
            await recorder.save()
            if deployment.kind == ROLLBACK and deployment.state == DeploymentState.SUCCEEDED:
                await _mark_rolled_back(deployment)
            action = AuditAction.WAZUH_RULES_DEPLOY if deployment.kind == DEPLOY else AuditAction.WAZUH_RULES_ROLLBACK
            await _audit(action, deployment, deployment.state == DeploymentState.SUCCEEDED, deployment.message, actor, request)
            logger.info(f"Wazuh rule packs: {deployment.kind} {deployment.id}: {deployment.state.value}: {deployment.message}")
    finally:
        _running.discard(deployment.id)
        packs.forget_manager_cache()
        await _refresh_catalog()


async def _refresh_catalog() -> None:
    """The Detection Catalog's copy of the ruleset (never raises)."""
    try:
        from app.integrations.copilot_searches.services.wazuh_rules_cache import (
            wazuh_rules_cache,
        )

        await wazuh_rules_cache.refresh()
    except Exception as e:  # noqa: BLE001 - the catalog refreshes itself within the hour
        logger.warning(f"Wazuh rule packs: the Detection Catalog's rules weren't refreshed ({type(e).__name__})")


async def _mark_rolled_back(rollback: Deployment) -> None:
    try:
        original = await store.read_deployment(rollback.rollback_of)
        if original is not None:
            original.rolled_back_by = rollback.id
            original.can_roll_back = False
            await store.write_deployment(original)
    except Exception as e:  # noqa: BLE001 - the rollback's own record says what it undid
        logger.warning(f"Wazuh rule packs: deployment {rollback.rollback_of} wasn't marked rolled back ({type(e).__name__})")


def _start(deployment, changes, watched, api, held, actor, request, accepted: Optional[List[str]] = None) -> None:
    task = asyncio.create_task(_run(deployment, changes, watched, api, held, actor, request, sleep=_sleep, accepted=accepted))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _take_lock(label: str) -> AsyncExitStack:
    stack = AsyncExitStack()
    try:
        await stack.enter_async_context(ruleset_lock(label))
    except RulesetBusy as e:
        await stack.aclose()
        raise HTTPException(status_code=409, detail=str(e))
    return stack


def _refusal(status: int, message: str, **extra) -> JSONResponse:
    return JSONResponse(status_code=status, content={"success": False, "message": message, "detail": message, **extra})


async def start_deploy(body: DeployRequest, actor, request: Optional[Request], api=None):
    """The deploy the admin reviewed, started in the background (DeployStarted), or a refusal; a review that no longer
    matches the manager is a 409 carrying the new preview."""
    release = await packs._release_or_409()
    api = api or packs.manager_api()
    selection = DeploySelection(packs=body.packs, files=body.files)
    stack = await _take_lock(f"a deploy by {getattr(actor, 'username', 'an admin')}")
    try:
        plan = await _plan(release, selection, api)
        if plan.preview.review_token != body.review_token:
            message = "The manager or the release changed since this review: nothing was deployed. Review the new preview."
            await _audit_refusal(release, plan, message, actor, request)
            await stack.aclose()
            return _refusal(409, message, preview=plan.preview.model_dump(mode="json"))
        if not plan.preview.can_deploy:
            message = "This deploy is blocked: " + " ".join(plan.preview.blockers)
            await _audit_refusal(release, plan, message, actor, request)
            await stack.aclose()
            return _refusal(409, message, preview=plan.preview.model_dump(mode="json"))
        deployment = _deployment(DEPLOY, release, plan, actor)
        try:
            await store.write_deployment(deployment)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(
                status_code=502,
                detail=f"The deployment couldn't be recorded in MinIO ({type(e).__name__}): nothing was deployed.",
            )
    except BaseException:
        await stack.aclose()
        raise
    changes = [FileChange(c.dir, c.name, c.content, c.expected_sha256) for c in plan.changes]
    watched = _written_rule_ids(plan.changes) | {p.rule_id for p in plan.preview.parents}
    _start(deployment, changes, watched, api, stack.pop_all(), actor, request)
    return DeployStarted(
        deployment_id=deployment.id,
        message=f"Deploying {len(deployment.files)} file change{'s' if len(deployment.files) != 1 else ''}; "
        f"the manager restarts on {', '.join(deployment.nodes)}.",
    )


async def _audit_refusal(release: VerifiedRelease, plan: Plan, message: str, actor, request) -> None:
    await record_audit_event(
        action=AuditAction.WAZUH_RULES_DEPLOY,
        actor_user_id=getattr(actor, "id", None),
        actor_username=getattr(actor, "username", None),
        entity_type="wazuh_rules_deployment",
        entity_id=None,
        result=AuditResult.FAILURE,
        new_value={"release_sequence": release.sequence, "packs": plan.preview.selection.packs, "files": plan.preview.selection.files},
        details=message[:2000],
        request=request,
    )


def _deployment(kind: str, release: Optional[VerifiedRelease], plan: Optional[Plan], actor, **extra) -> Deployment:
    now = utc_text(_now())
    files = []
    if plan is not None:
        files = [
            DeploymentFile(
                dir=c.dir,
                name=c.name,
                action="write" if c.content is not None else "delete",
                pack=c.pack,
                before_sha256=c.expected_sha256,
                after_sha256=sha256(c.content),
            )
            for c in plan.changes
        ]
    return Deployment(
        id=new_id(),
        kind=kind,
        state=DeploymentState.RUNNING,
        message="Under way.",
        requested_by=getattr(actor, "username", None),
        requested_by_id=getattr(actor, "id", None),
        started_at=now,
        heartbeat_at=now,
        release_sequence=release.sequence if release else None,
        release_commit=release.manifest.commit if release else None,
        bundle_sha256=release.bundle_sha256 if release else None,
        packs=plan.preview.selection.packs if plan else [],
        files=files,
        steps=[DeploymentStep(name="review", status="done", detail="the manager still matches the review", at=now)] if plan else [],
        nodes=plan.preview.nodes if plan else [],
        clustered=plan.preview.clustered if plan else False,
        **extra,
    )


def _shown(deployment: Deployment) -> Deployment:
    """A record as it reads now: one still running whose heartbeat stopped was interrupted (CoPilot stopped)."""
    if deployment.state != DeploymentState.RUNNING or deployment.id in _running:
        return deployment
    beat = parse_utc(deployment.heartbeat_at or deployment.started_at)
    if beat is None or _now() - beat > STALE_HEARTBEAT:
        return deployment.model_copy(
            update={
                "state": DeploymentState.INTERRUPTED,
                "message": "CoPilot stopped while this ran: the manager's files may be part-way. Read the manager again on the "
                "packs tab, or roll this deployment back.",
                "can_roll_back": deployment.kind == DEPLOY and deployment.rolled_back_by is None,
            },
        )
    return deployment


async def get_deployment(deployment_id: str) -> Deployment:
    try:
        deployment = await store.read_deployment(deployment_id)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"The deployment couldn't be read from MinIO ({type(e).__name__}).")
    if deployment is None:
        raise HTTPException(status_code=404, detail="No such deployment.")
    return _shown(deployment)


async def list_deployments(limit: int = HISTORY_LIMIT) -> List[DeploymentSummary]:
    try:
        ids = sorted(await store.list_deployment_ids(), reverse=True)[:limit]
        records = await gather_limited([store.read_deployment(i) for i in ids], 8)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"The deployments couldn't be read from MinIO ({type(e).__name__}).")
    summaries = []
    for record in records:
        if record is None:
            continue
        shown = _shown(record)
        written = len([f for f in shown.files if f.action == "write"])
        summaries.append(
            DeploymentSummary(
                id=shown.id,
                kind=shown.kind,
                rollback_of=shown.rollback_of,
                state=shown.state,
                message=shown.message,
                requested_by=shown.requested_by,
                started_at=shown.started_at,
                finished_at=shown.finished_at,
                release_sequence=shown.release_sequence,
                packs=shown.packs,
                writes=written,
                deletes=len(shown.files) - written,
                rolled_back_by=shown.rolled_back_by,
                can_roll_back=shown.can_roll_back,
            ),
        )
    return summaries


async def start_rollback(deployment_id: str, actor, request: Optional[Request], api=None):
    """Put a deployment's files back as they were before it, in the background. 409 when a file holds neither what the
    deployment wrote nor what it found, or its earlier copy isn't kept."""
    original = await get_deployment(deployment_id)
    if original.kind != DEPLOY or original.state not in UNDOABLE or original.rolled_back_by:
        raise HTTPException(
            status_code=409,
            detail="Only a deployment that changed the manager, and wasn't rolled back yet, can be rolled back.",
        )
    api = api or packs.manager_api()
    stack = await _take_lock(f"a rollback by {getattr(actor, 'username', 'an admin')}")
    try:
        changes, problem = await _rollback_changes(original, api)
        if problem:
            raise HTTPException(status_code=409, detail=problem)
        if not changes:
            raise HTTPException(
                status_code=409,
                detail="Every file already holds what it held before this deployment: nothing to roll back.",
            )
        deployment = _deployment(ROLLBACK, None, None, actor, rollback_of=original.id)
        deployment.release_sequence = original.release_sequence
        deployment.packs = original.packs
        deployment.nodes = original.nodes
        deployment.clustered = original.clustered
        deployment.files = [
            DeploymentFile(
                dir=c.dir,
                name=c.name,
                action="write" if c.content is not None else "delete",
                before_sha256=c.expected_sha256,
                after_sha256=sha256(c.content),
            )
            for c in changes
        ]
        deployment.steps = [
            DeploymentStep(name="review", status="done", detail="every file is as this deployment left it", at=deployment.started_at),
        ]
        try:
            await store.write_deployment(deployment)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(
                status_code=502,
                detail=f"The rollback couldn't be recorded in MinIO ({type(e).__name__}): nothing was changed.",
            )
    except BaseException:
        await stack.aclose()
        raise
    watched = _written_rule_ids(changes)
    _start(deployment, changes, watched, api, stack.pop_all(), actor, request, accepted=original.messages_before)
    return DeployStarted(
        deployment_id=deployment.id,
        message=f"Rolling back {len(changes)} file change{'s' if len(changes) != 1 else ''}; the manager restarts on {', '.join(deployment.nodes)}.",
    )


async def _rollback_changes(original: Deployment, api) -> Tuple[List[FileChange], Optional[str]]:
    """The writes and deletes that put ORIGINAL's files back, each checked against what the file holds now."""
    changes: List[FileChange] = []
    for f in original.files:
        read = await api.read(f.dir, f.name)
        if read.state == "error":
            return [], f"{f.dir}/{f.name} couldn't be read on the manager ({read.detail}): nothing was changed."
        now = sha256(read.content) if read.state == "ok" else None
        if now == f.before_sha256:
            continue  # never written, or already put back
        if now != f.after_sha256:
            return [], f"{f.dir}/{f.name} changed on the manager since this deployment: it isn't rolled back over that change."
        if f.before_sha256 is None:
            changes.append(FileChange(f.dir, f.name, None, now))
            continue
        try:
            kept = await store.read_before(original.id, f.dir, f.name)
        except Exception as e:  # noqa: BLE001
            return [], f"The earlier copy of {f.dir}/{f.name} couldn't be read from MinIO ({type(e).__name__})."
        if kept is None or sha256(kept) != f.before_sha256:
            return [], f"The earlier copy of {f.dir}/{f.name} isn't kept as it was: it can't be put back."
        changes.append(FileChange(f.dir, f.name, kept, now))
    return changes, None
