"""
SOCFortress UBA routes: ``/api/uba``.

Every route but ``/availability`` names its tenant in the path and carries
``verify_customer_code_access``. Reads are admin/analyst; suppressions and
verdicts are analyst actions; native rule scores (tuning risk for a whole
customer) and identity source test/sync (a customer's directory credentials) are
admin only. The caller's username goes to UBA as ``X-UBA-Actor``.

Upstream failures come back as ``{"detail", "reason", "success": false}`` with 502
(or 404 / 409 / 422), never 401/403, which the frontend reads as the analyst's own
session ending (see ``utils/universal.py``).

Entity keys (``upn:jane@contoso.com``, ``windows-demo\\jdoe``, identity ids) travel
as the ``entity_key`` query parameter rather than a path segment. Route ordering:
``/availability`` is the only path without ``{customer_code}`` and is declared first.
"""

from typing import Optional

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Query
from fastapi import Request
from fastapi import Security
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.auth.models.users import User
from app.auth.utils import AuthHandler
from app.connectors.uba.schema.provision import UbaModeRequest
from app.connectors.uba.schema.provision import UbaModeResponse
from app.connectors.uba.schema.provision import UbaProvisionRequest
from app.connectors.uba.schema.provision import UbaProvisionResponse
from app.connectors.uba.schema.provision import UbaProvisionStatusResponse
from app.connectors.uba.schema.provision import UbaRollbackListResponse
from app.connectors.uba.schema.provision import UbaRollbackPlan
from app.connectors.uba.schema.provision import UbaRollbackReportResponse
from app.connectors.uba.schema.provision import UbaRollbackResponse
from app.connectors.uba.schema.provision import UbaRollbackSummary
from app.connectors.uba.schema.uba import UbaAlertThresholdRequest
from app.connectors.uba.schema.uba import UbaAliasUnlinkRequest
from app.connectors.uba.schema.uba import UbaAvailabilityResponse
from app.connectors.uba.schema.uba import UbaBacktestRequest
from app.connectors.uba.schema.uba import UbaCustomerStatusResponse
from app.connectors.uba.schema.uba import UbaFeedbackRequest
from app.connectors.uba.schema.uba import UbaIdentityMergeRequest
from app.connectors.uba.schema.uba import UbaOpeningFalsePositiveRequest
from app.connectors.uba.schema.uba import UbaResponse
from app.connectors.uba.schema.uba import UbaRuleSettingRequest
from app.connectors.uba.schema.uba import UbaScoreRequest
from app.connectors.uba.schema.uba import UbaSuppressionRequest
from app.connectors.uba.services import incident_verdict
from app.connectors.uba.services import provision as provisioning
from app.connectors.uba.services import rollback as rollbacks
from app.connectors.uba.services import uba as svc
from app.connectors.uba.services.incident_verdict import UbaIncidentVerdict
from app.connectors.uba.utils.universal import UbaRequestError
from app.db.db_session import get_db
from app.middleware.customer_access import verify_customer_code_access
from app.soc_management.domain.lifecycle import Actor
from app.soc_management.domain.lifecycle import LifecycleAction
from app.soc_management.services.lifecycle import SlaLifecycleRecorder

uba_router = APIRouter()

_READ = [Security(AuthHandler().require_any_scope("admin", "analyst")), Depends(verify_customer_code_access)]
_ADMIN = [Security(AuthHandler().require_any_scope("admin")), Depends(verify_customer_code_access)]


def _error(e: UbaRequestError) -> JSONResponse:
    return JSONResponse(status_code=e.status_code, content={"detail": e.detail, "reason": e.reason, "success": False})


async def _call(awaitable):
    try:
        return await awaitable
    except UbaRequestError as e:
        return _error(e)


@uba_router.get(
    "/availability",
    response_model=UbaAvailabilityResponse,
    description="Whether the SOCFortress UBA connector is configured and verified. Reads the connector row only; never calls UBA.",
    dependencies=[Security(AuthHandler().require_any_scope("admin", "analyst"))],
)
async def get_uba_availability() -> UbaAvailabilityResponse:
    return await svc.get_availability()


@uba_router.get(
    "/{customer_code}/status",
    response_model=UbaCustomerStatusResponse,
    description="UBA for this customer: worker lag, alerts and signals in the last 24 h, open alerts",
    dependencies=_READ,
)
async def get_status(customer_code: str):
    return await _call(svc.get_customer_status(customer_code))


@uba_router.get(
    "/{customer_code}/entities",
    response_model=UbaResponse,
    description="Users, hosts and addresses ranked by current risk (last 14 days, decayed now). native=false ranks by UBA's own findings.",
    dependencies=_READ,
)
async def list_entities(
    customer_code: str,
    entity_type: Optional[str] = Query(None, description="actor | target | host | src_ip"),
    q: Optional[str] = Query(None, max_length=200, description="Substring of the entity name or key"),
    min_risk: float = Query(0.0, ge=0),
    native: bool = Query(True, description="false: leave native alert (Wazuh rule) risk out of the ranking"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    return await _call(
        svc.list_entities(
            customer_code,
            entity_type=entity_type,
            q=q,
            min_risk=min_risk,
            native=str(native).lower(),
            page=page,
            page_size=page_size,
        ),
    )


@uba_router.get(
    "/{customer_code}/entity",
    response_model=UbaResponse,
    description="One entity: current risk by rule, identity and aliases, recent alerts, suppressions",
    dependencies=_READ,
)
async def get_entity(customer_code: str, entity_key: str = Query(..., min_length=1, max_length=512)):
    return await _call(svc.get_entity(customer_code, entity_key))


@uba_router.get(
    "/{customer_code}/entity/risk-history",
    response_model=UbaResponse,
    description="The entity's risk over time, its native part, and the findings and alerts that moved it",
    dependencies=_READ,
)
async def get_entity_risk_history(
    customer_code: str,
    entity_key: str = Query(..., min_length=1, max_length=512),
    since: Optional[str] = Query(None, description="ISO time or duration (default 14d, at most 30d)"),
    step: str = Query("1h", pattern="^(15m|1h|6h|1d)$"),
):
    return await _call(svc.get_entity_risk_history(customer_code, entity_key, since=since, step=step))


@uba_router.get(
    "/{customer_code}/entity/timeline",
    response_model=UbaResponse,
    description="The entity's signals, newest first, including suppressed findings and native alert contributions",
    dependencies=_READ,
)
async def get_entity_timeline(
    customer_code: str,
    entity_key: str = Query(..., min_length=1, max_length=512),
    since: Optional[str] = Query(None, description="ISO time or duration (default 14d)"),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
):
    return await _call(svc.get_entity_timeline(customer_code, entity_key, since=since, page=page, page_size=page_size))


@uba_router.get("/{customer_code}/signals", response_model=UbaResponse, dependencies=_READ)
async def list_signals(
    customer_code: str,
    rule_id: Optional[str] = None,
    entity_key: Optional[str] = None,
    since: Optional[str] = Query(None, description="ISO time or duration (default 24h)"),
    until: Optional[str] = None,
    include_native: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    return await _call(
        svc.list_signals(
            customer_code,
            rule_id=rule_id,
            entity_key=entity_key,
            since=since,
            until=until,
            include_native=str(include_native).lower(),
            page=page,
            page_size=page_size,
        ),
    )


@uba_router.get("/{customer_code}/alerts", response_model=UbaResponse, description="UBA alerts, newest first", dependencies=_READ)
async def list_alerts(
    customer_code: str,
    status: Optional[str] = Query(None, pattern="^(open|closed)$", description="open = no verdict yet"),
    entity_key: Optional[str] = None,
    since: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    return await _call(svc.list_alerts(customer_code, status=status, entity_key=entity_key, since=since, page=page, page_size=page_size))


@uba_router.get(
    "/{customer_code}/alerts/{alert_id}",
    response_model=UbaResponse,
    description="A UBA alert with the signals it was made of and its updates",
    dependencies=_READ,
)
async def get_alert(customer_code: str, alert_id: str):
    return await _call(svc.get_alert(customer_code, alert_id))


@uba_router.get(
    "/{customer_code}/alerts/{alert_id}/evidence",
    response_model=UbaResponse,
    description="Source events recorded for one earlier rule in this alert's opening score",
    dependencies=_READ,
)
async def get_opening_evidence(customer_code: str, alert_id: str, rule_id: str = Query(..., min_length=1, max_length=128)):
    return await _call(svc.get_opening_evidence(customer_code, alert_id, rule_id))


@uba_router.post(
    "/{customer_code}/alerts/{alert_id}/feedback",
    response_model=UbaResponse,
    description=(
        "An analyst's verdict. FALSE_POSITIVE suppresses the alert's rules for the entity (like closing its incident alert "
        "as a false positive). Also recorded on the linked incident alert unless it already has one; `incident` says what happened."
    ),
    dependencies=_READ,
)
async def submit_feedback(
    customer_code: str,
    alert_id: str,
    body: UbaFeedbackRequest,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        result = await svc.submit_feedback(customer_code, alert_id, body, current_user.username)
    except UbaRequestError as e:
        return _error(e)
    # UBA holds the verdict now; the incident alert is a second, best-effort write (#1239).
    incident = await _record_on_incident(customer_code, alert_id, body, request, current_user, db)
    return UbaResponse(**result.model_dump(), incident=incident.model_dump())


async def _record_on_incident(
    customer_code: str,
    alert_id: str,
    body: UbaFeedbackRequest,
    request: Request,
    current_user: User,
    db: AsyncSession,
) -> UbaIncidentVerdict:
    """The UBA verdict on the linked incident alert, audited and on its SLA clock like a verdict
    given there. Never fails the request: UBA has already accepted the verdict."""
    try:
        outcome, updated, previous = await incident_verdict.record_on_incident(customer_code, alert_id, body, current_user, db)
    except Exception as e:
        await db.rollback()
        logger.exception(f"UBA alert {alert_id}: recording the verdict on its incident alert failed")
        reason = e.reason if isinstance(e, UbaRequestError) else "error"
        return UbaIncidentVerdict(status="failed", message=f"The verdict was saved in UBA but not on the incident alert ({reason}).")
    if updated is None:
        return outcome
    await record_audit_event(
        action=AuditAction.ALERT_VERDICT_SET,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        customer_code=updated.customer_code,
        entity_type="alert",
        entity_id=updated.id,
        old_value=previous,
        new_value={
            "verdict": updated.verdict,
            "verdict_reason": updated.verdict_reason,
            "verdict_note": updated.verdict_note,
            "via": "uba",
            "uba_alert_id": alert_id,
        },
        request=request,
    )
    await SlaLifecycleRecorder().alert_action(updated.id, LifecycleAction.VERDICT_SET, Actor.from_user(current_user))
    return outcome


@uba_router.post(
    "/{customer_code}/incidents/{incident_id}/openings/{context_id}/false-positive",
    response_model=UbaResponse,
    dependencies=_READ,
)
async def close_incident_opening(
    customer_code: str,
    incident_id: int,
    context_id: int,
    body: UbaOpeningFalsePositiveRequest,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Save a false positive for one source opening without suppressing rules or setting the shared incident verdict."""
    try:
        result = await incident_verdict.close_opening_without_suppression(customer_code, incident_id, context_id, body, current_user, db)
    except UbaRequestError as e:
        return _error(e)
    if result.success:
        await record_audit_event(
            action=AuditAction.ALERT_VERDICT_SET,
            actor_user_id=current_user.id,
            actor_username=current_user.username,
            customer_code=customer_code,
            entity_type="uba_opening",
            entity_id=result.model_extra["uba_alert_id"],
            new_value={
                "incident_id": incident_id,
                "verdict": "FALSE_POSITIVE",
                "verdict_reason": body.reason.value,
                "verdict_note": body.note,
                "suppress": False,
            },
            request=request,
        )
    return result


@uba_router.get("/{customer_code}/suppressions", response_model=UbaResponse, dependencies=_READ)
async def list_suppressions(customer_code: str, entity_key: Optional[str] = None, include_expired: bool = False):
    return await _call(svc.list_suppressions(customer_code, entity_key=entity_key, include_expired=str(include_expired).lower()))


@uba_router.post(
    "/{customer_code}/suppressions",
    response_model=UbaResponse,
    description="Suppress rules for an entity: their findings are kept but add no risk",
    dependencies=_READ,
)
async def add_suppressions(
    customer_code: str,
    body: UbaSuppressionRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.add_suppressions(customer_code, body, current_user.username))


@uba_router.delete("/{customer_code}/suppressions", response_model=UbaResponse, dependencies=_READ)
async def remove_suppressions(
    customer_code: str,
    entity_key: str = Query(..., min_length=1, max_length=512),
    rule_id: Optional[str] = Query(None, description="Omit to remove all of the entity's suppressions"),
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.remove_suppressions(customer_code, entity_key, rule_id, current_user.username))


@uba_router.get(
    "/{customer_code}/signals/{signal_id}/evidence",
    response_model=UbaResponse,
    description="The source events behind a UBA finding, fetched by UBA from the indexer",
    dependencies=_READ,
)
async def get_signal_evidence(customer_code: str, signal_id: str):
    return await _call(svc.get_signal_evidence(customer_code, signal_id))


@uba_router.get(
    "/{customer_code}/identities/review",
    response_model=UbaResponse,
    description="Identity review: merge candidates from directory syncs, unmatched accounts with recent findings, recent merges",
    dependencies=_READ,
)
async def get_identity_review(
    customer_code: str,
    include_reviewed: bool = False,
    include_changes: bool = False,
    change_page: int = Query(1, ge=1, le=2**31 - 1),
):
    return await _call(svc.get_identity_review(customer_code, include_reviewed, include_changes, change_page))


@uba_router.get(
    "/{customer_code}/identities",
    response_model=UbaResponse,
    description="Identities by name or alias (merge targets), directory users first",
    dependencies=_READ,
)
async def search_identities(customer_code: str, q: str = Query(..., min_length=2, max_length=200)):
    return await _call(svc.search_identities(customer_code, q))


@uba_router.post(
    "/{customer_code}/identities/merge",
    response_model=UbaResponse,
    description="Merge one identity into another (admin). The worker records the change.",
    dependencies=_ADMIN,
)
async def merge_identity(
    customer_code: str,
    body: UbaIdentityMergeRequest,
    identity_id: str = Query(..., min_length=1, max_length=64),
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.merge_identity(customer_code, identity_id, body, current_user.username))


@uba_router.post("/{customer_code}/identities/unlink", response_model=UbaResponse, dependencies=_ADMIN)
async def unlink_aliases(
    customer_code: str,
    body: UbaAliasUnlinkRequest,
    identity_id: str = Query(..., min_length=1, max_length=64),
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.unlink_aliases(customer_code, identity_id, body, current_user.username))


@uba_router.post("/{customer_code}/identity-changes/{change_id}/undo", response_model=UbaResponse, dependencies=_ADMIN)
async def undo_identity_merge(customer_code: str, change_id: str, current_user: User = Depends(AuthHandler().get_current_user)):
    return await _call(svc.undo_identity_merge(customer_code, change_id, current_user.username))


@uba_router.post("/{customer_code}/identity-changes/{change_id}/cancel", response_model=UbaResponse, dependencies=_ADMIN)
async def cancel_identity_change(customer_code: str, change_id: str, current_user: User = Depends(AuthHandler().get_current_user)):
    return await _call(svc.cancel_identity_change(customer_code, change_id, current_user.username))


@uba_router.post(
    "/{customer_code}/identities/reviewed",
    response_model=UbaResponse,
    description="Mark an unmatched account reviewed (kept as it is), or put it back with reviewed=false (admin)",
    dependencies=_ADMIN,
)
async def mark_identity_reviewed(
    customer_code: str,
    identity_id: str = Query(..., min_length=1, max_length=64),
    reviewed: bool = True,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.mark_identity_reviewed(customer_code, identity_id, reviewed, current_user.username))


@uba_router.post(
    "/{customer_code}/identity-candidates/{candidate_id}/dismiss",
    response_model=UbaResponse,
    description="Not the same person: the pair is not suggested again (admin)",
    dependencies=_ADMIN,
)
async def dismiss_merge_candidate(
    customer_code: str,
    candidate_id: int,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.dismiss_merge_candidate(customer_code, candidate_id, current_user.username))


@uba_router.get(
    "/{customer_code}/identity-sources",
    response_model=UbaResponse,
    description="Directory syncs (Entra ID) of this customer and how their last run went; never the secret",
    dependencies=_READ,
)
async def list_identity_sources(customer_code: str):
    return await _call(svc.list_identity_sources(customer_code))


@uba_router.post(
    "/{customer_code}/identity-sources/{source_id}/test",
    response_model=UbaResponse,
    description="Sign in to the directory and check each permission; the result names a missing one",
    dependencies=_ADMIN,
)
async def test_identity_source(
    customer_code: str,
    source_id: str,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.test_identity_source(customer_code, source_id, current_user.username))


@uba_router.post(
    "/{customer_code}/identity-sources/{source_id}/sync",
    response_model=UbaResponse,
    description="Queue a directory sync; UBA's worker runs it within about a minute",
    dependencies=_ADMIN,
)
async def sync_identity_source(
    customer_code: str,
    source_id: str,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.sync_identity_source(customer_code, source_id, current_user.username))


@uba_router.get(
    "/{customer_code}/about",
    response_model=UbaResponse,
    description="What UBA is, how its risk adds up and what each rule means, for people new to it",
    dependencies=_READ,
)
async def get_about(customer_code: str):
    return await _call(svc.get_about())


@uba_router.get(
    "/{customer_code}/rules/catalog",
    response_model=UbaResponse,
    description="UBA's rules (id, name, detector, score, MITRE); the customer code only checks access",
    dependencies=_READ,
)
async def list_rule_catalog(customer_code: str):
    return await _call(svc.list_rule_catalog())


@uba_router.post(
    "/{customer_code}/backtests",
    response_model=UbaResponse,
    description="Queue a backtest: what UBA's rules would have found over recent history (nothing is alerted)",
    dependencies=_READ,
)
async def create_backtest(
    customer_code: str,
    body: UbaBacktestRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.create_backtest(customer_code, body, current_user.username))


@uba_router.get("/{customer_code}/backtests", response_model=UbaResponse, dependencies=_READ)
async def list_backtests(customer_code: str, limit: int = Query(20, ge=1, le=100)):
    return await _call(svc.list_backtests(customer_code, limit))


@uba_router.get("/{customer_code}/backtests/{job_id}", response_model=UbaResponse, dependencies=_READ)
async def get_backtest(customer_code: str, job_id: str):
    return await _call(svc.get_backtest(customer_code, job_id))


@uba_router.post("/{customer_code}/backtests/{job_id}/cancel", response_model=UbaResponse, dependencies=_READ)
async def cancel_backtest(
    customer_code: str,
    job_id: str,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.cancel_backtest(customer_code, job_id, current_user.username))


@uba_router.get(
    "/{customer_code}/rules/stats",
    response_model=UbaResponse,
    description="What each UBA rule found for this customer",
    dependencies=_READ,
)
async def get_rule_stats(customer_code: str, since: str = Query("24h", description="ISO time or duration")):
    return await _call(svc.get_rule_stats(customer_code, since))


@uba_router.get(
    "/{customer_code}/rule-settings",
    response_model=UbaResponse,
    description="Every UBA rule as it applies to this customer (on or off, points) and its alert threshold, with who changed them",
    dependencies=_READ,
)
async def get_rule_settings(customer_code: str):
    return await _call(svc.get_rule_settings(customer_code))


@uba_router.put(
    "/{customer_code}/rule-settings/{rule_id}",
    response_model=UbaResponse,
    description="Turn a UBA rule off or on, or give it other points, for this customer (admin)",
    dependencies=_ADMIN,
)
async def set_rule_setting(
    customer_code: str,
    rule_id: str,
    body: UbaRuleSettingRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.set_rule_setting(customer_code, rule_id, body, current_user.username))


@uba_router.delete(
    "/{customer_code}/rule-settings/{rule_id}",
    response_model=UbaResponse,
    description="Back to the built-in setting of a UBA rule for this customer (admin)",
    dependencies=_ADMIN,
)
async def reset_rule_setting(customer_code: str, rule_id: str, current_user: User = Depends(AuthHandler().get_current_user)):
    return await _call(svc.reset_rule_setting(customer_code, rule_id, current_user.username))


@uba_router.put(
    "/{customer_code}/risk-policy",
    response_model=UbaResponse,
    description="This customer's UBA alert threshold (admin)",
    dependencies=_ADMIN,
)
async def set_alert_threshold(
    customer_code: str,
    body: UbaAlertThresholdRequest,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.set_alert_threshold(customer_code, body, current_user.username))


@uba_router.delete(
    "/{customer_code}/risk-policy",
    response_model=UbaResponse,
    description="Back to UBA's built-in alert threshold for this customer (admin)",
    dependencies=_ADMIN,
)
async def reset_alert_threshold(customer_code: str, current_user: User = Depends(AuthHandler().get_current_user)):
    return await _call(svc.reset_alert_threshold(customer_code, current_user.username))


@uba_router.get(
    "/{customer_code}/native-overrides",
    response_model=UbaResponse,
    description="Per-customer risk score of native alert rules (e.g. Wazuh rule id -> score)",
    dependencies=_READ,
)
async def get_native_overrides(customer_code: str, integration: str = "wazuh"):
    return await _call(svc.get_native_overrides(customer_code, integration))


@uba_router.put("/{customer_code}/native-overrides/{rule_id}", response_model=UbaResponse, dependencies=_ADMIN)
async def set_native_override(
    customer_code: str,
    rule_id: str,
    body: UbaScoreRequest,
    integration: str = "wazuh",
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.set_native_override(customer_code, rule_id, body, integration, current_user.username))


@uba_router.delete("/{customer_code}/native-overrides/{rule_id}", response_model=UbaResponse, dependencies=_ADMIN)
async def delete_native_override(
    customer_code: str,
    rule_id: str,
    integration: str = "wazuh",
    current_user: User = Depends(AuthHandler().get_current_user),
):
    return await _call(svc.delete_native_override(customer_code, rule_id, integration, current_user.username))


@uba_router.get(
    "/{customer_code}/provisioning",
    response_model=UbaProvisionStatusResponse,
    description="Whether UBA is set up for this customer, its onboarding progress, and the streams provisioning would use",
    dependencies=_ADMIN,
)
async def get_provisioning(customer_code: str, session: AsyncSession = Depends(get_db)):
    return await _call(provisioning.get_provisioning_status(customer_code, session))


@uba_router.post(
    "/{customer_code}/provision",
    response_model=UbaProvisionResponse,
    description=(
        "Set UBA up for this customer: register it with UBA (history replay, then live), create the Graylog "
        "UBA FEED streams, routing pipelines and output next to its Wazuh and Office365 streams, and the UBA "
        "ALERTS input and stream. Optionally deploys UBA's Wazuh rules and restarts the manager. Safe to run again."
    ),
    dependencies=_ADMIN,
)
async def provision(customer_code: str, request: UbaProvisionRequest, session: AsyncSession = Depends(get_db)):
    return await _call(provisioning.provision_uba(customer_code, request, session))


@uba_router.put(
    "/{customer_code}/mode",
    response_model=UbaModeResponse,
    description=(
        "Active: UBA alerts become CoPilot incident alerts. Learning: UBA keeps processing and learning and records its alerts "
        "on the UBA page, but CoPilot gets none (not even later, when it is set back to active)"
    ),
    dependencies=_ADMIN,
)
async def set_mode(
    customer_code: str,
    body: UbaModeRequest,
    request: Request,
    current_user: User = Depends(AuthHandler().get_current_user),
):
    try:
        result = await provisioning.set_mode(customer_code, body.mode)
    except UbaRequestError as e:
        return _error(e)
    await record_audit_event(
        action=AuditAction.UBA_MODE_CHANGE,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        customer_code=customer_code,
        entity_type="uba_tenant",
        entity_id=customer_code,
        new_value={"mode": body.mode},
        request=request,
    )
    return result


@uba_router.get(
    "/{customer_code}/rollback",
    response_model=UbaRollbackPlan,
    description=(
        "Preview of a UBA rollback: the Graylog objects UBA setup made for this customer that would be removed (in order), "
        "the shared ones kept, conflicts that would be left alone, and the customer's streams that keep running"
    ),
    dependencies=_ADMIN,
)
async def get_rollback_plan(customer_code: str, session: AsyncSession = Depends(get_db)):
    return await _call(rollbacks.get_rollback_plan(customer_code, session))


@uba_router.post(
    "/{customer_code}/rollback",
    response_model=UbaRollbackResponse,
    description=(
        "Roll UBA back for this customer: disconnect its UBA routing, remove the output to UBA, the routing pipelines and rules, "
        "the feed streams and its UBA alerts stream (the shared input only once no customer uses it), deactivate it in UBA, then "
        "check its own streams and Graylog's event definitions. Keeps UBA's and CoPilot's history. Safe to run again; "
        "set-up recreates everything"
    ),
    dependencies=_ADMIN,
)
async def roll_back(
    customer_code: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(AuthHandler().get_current_user),
):
    try:
        report = await rollbacks.roll_back(customer_code, session, current_user.id, current_user.username)
    except UbaRequestError as e:
        return _error(e)
    except HTTPException:
        raise
    except Exception:
        await session.rollback()
        logger.exception(f"UBA rollback of {customer_code} failed")
        raise HTTPException(status_code=500, detail="Failed to roll UBA back")
    await record_audit_event(
        action=AuditAction.UBA_ROLLBACK,
        actor_user_id=current_user.id,
        actor_username=current_user.username,
        customer_code=customer_code,
        entity_type="uba_rollback",
        entity_id=report.id,
        result="success" if report.status == "completed" else "failure",
        new_value={
            "status": report.status,
            "steps": [s.model_dump() for s in report.steps],
            "verification": [c.model_dump() for c in report.verification],
        },
        details=report.message,
        request=request,
    )
    return UbaRollbackResponse(success=report.status == "completed", message=report.message or "", report=report)


@uba_router.get(
    "/{customer_code}/rollbacks",
    response_model=UbaRollbackListResponse,
    description="This customer's UBA rollbacks, newest first",
    dependencies=_ADMIN,
)
async def list_rollbacks(customer_code: str, session: AsyncSession = Depends(get_db)):
    rows = await rollbacks.list_rollbacks(customer_code, session)
    return UbaRollbackListResponse(rollbacks=[UbaRollbackSummary.model_validate(r) for r in rows])


@uba_router.get(
    "/{customer_code}/rollbacks/{rollback_id}",
    response_model=UbaRollbackReportResponse,
    description="One UBA rollback: the snapshot taken before it, every step and the checks",
    dependencies=_ADMIN,
)
async def get_rollback(customer_code: str, rollback_id: int, session: AsyncSession = Depends(get_db)):
    return UbaRollbackReportResponse(report=await rollbacks.get_rollback(customer_code, rollback_id, session))
