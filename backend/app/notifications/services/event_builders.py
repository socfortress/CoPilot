"""Construct `NotificationEvent`s for CoPilot-originated triggers.

Kept out of the incident modules so the emit points there stay one line, and out
of the notifications service so the dispatch loop has no knowledge of alerts or
cases. Each builder owns two things that are easy to get wrong in-line:

**The dedupe key**, which decides what counts as "the same notification". For
assignments it includes the assignee, so reassigning A → B → A notifies A again
while a no-op write does not.

**The severity**, which decides whether a route's `min_severity` lets it
through. Assignments have no inherent severity and use INFORMATIONAL so they are
governed by the route's trigger filter rather than accidentally suppressed.
"""

from __future__ import annotations

import os
import unicodedata
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from urllib.parse import quote

from app.attack_surface.services.exposure import RULES
from app.incidents.services.alert_severity import default_severity
from app.notifications.schema.events import EntityType
from app.notifications.schema.events import NotificationEvent
from app.notifications.schema.notifications import SEVERITY_ORDER
from app.notifications.schema.notifications import NotificationSeverity
from app.notifications.schema.notifications import NotificationTrigger
from app.time_utils import to_naive_utc

#: Used when an assignment concerns something with no severity of its own — a
#: case or a task. Alerts now carry a stored severity (#1040), so an alert
#: assignment reports the alert's real seriousness instead.
#:
#: INFORMATIONAL rather than something higher: a case assignment is a workflow
#: event, and inventing a severity would let it trip routes tuned for real
#: alerts.
_ASSIGNMENT_SEVERITY = NotificationSeverity.INFORMATIONAL


def _coerce_severity(value: Optional[str]) -> NotificationSeverity:
    """Map a severity string onto the enum, falling back to the deployment default.

    Previously hardcoded Medium here, which is what made non-Wazuh alerts —
    Office 365, CrowdStrike, Carbon Black and the rest, none of which carry a
    rule level — silently invisible to any route gating at High and above.

    The fallback now comes from `DEFAULT_ALERT_SEVERITY` (High unless
    configured otherwise), so an unmapped source is loud by default and the
    behaviour is one setting away from whatever a given SOC wants. See #1040.
    """
    if value:
        try:
            return NotificationSeverity(value)
        except ValueError:
            pass
    return NotificationSeverity(default_severity())


def _copilot_link(path: str) -> Optional[str]:
    """Build a deep link back into CoPilot, when the base URL is configured.

    CoPilot has never known its own public URL — Talon supplied `report_url` on
    the dispatches it pushed. Now that CoPilot emits `investigation_complete`
    itself (and wins the dedupe, since write-back happens first), the link has to
    come from somewhere.

    `COPILOT_URL` is optional: unset means no link, which is the same state as a
    Talon push that omitted one. Set it and every notification gains a working
    link, including triggers Talon never knew about.
    """
    base = (os.getenv("COPILOT_URL") or "").strip().rstrip("/")
    return f"{base}/{path.lstrip('/')}" if base else None


def _alert_page(alert_id: int) -> str:
    """The alert's page in CoPilot's UI, the path its router serves (`IncidentManagement-Alert`).

    The alert triggers linked `/alerts/<id>`, which no route matches, so their links opened the
    Not Found page. The frontend now redirects those old links here too.
    """
    return f"/incident-management/alerts/{alert_id}"


def investigation_complete_event(
    *,
    alert_id: int,
    customer_code: Optional[str],
    severity: Optional[str],
    summary: str,
    alert_name: Optional[str] = None,
    asset_name: Optional[str] = None,
) -> NotificationEvent:
    """An AI investigation finished and its report was written back.

    The dedupe key is identical to the one `event_from_dispatch_request` builds,
    which is what makes CoPilot's own emit and Talon's push converge on a single
    notification rather than two.

    `alert_name` and `asset_name` are optional because Talon's push has never
    carried an asset and may omit the name — but the CoPilot-side emit passes
    both (#1048). Without them the subject degrades to `Alert #14` and the
    seeded template's `{% if context.asset_name %}` can never fire, which is
    what customers were actually receiving.
    """
    return NotificationEvent(
        customer_code=customer_code,
        trigger=NotificationTrigger.INVESTIGATION_COMPLETE,
        severity=_coerce_severity(severity),
        subject=alert_name or f"Alert #{alert_id}",
        summary=summary,
        entity_type=EntityType.ALERT,
        entity_id=alert_id,
        dedupe_key=f"{EntityType.ALERT}:{alert_id}:{NotificationTrigger.INVESTIGATION_COMPLETE.value}",
        link_url=_copilot_link(_alert_page(alert_id)),
        context={"alert_name": alert_name, "asset_name": asset_name},
    )


def ai_report_reviewed_event(
    *,
    alert_id: int,
    report_id: int,
    customer_code: Optional[str],
    severity: Optional[str],
    summary: str,
    reviewer: Optional[str] = None,
    verdict: Optional[str] = None,
    alert_name: Optional[str] = None,
    asset_name: Optional[str] = None,
) -> NotificationEvent:
    """An analyst signed off on an AI report.

    Exists as a separate trigger rather than a flag on the route so an operator
    can run an internal route on submission AND a customer-facing route only
    after review — two different audiences at two different moments, which a
    boolean could not express.

    Keyed on the alert, not the report: "this alert's findings have been
    reviewed" happens once. A second reviewer, or a revision, does not re-notify.

    This trigger resolves against **both** scopes (`DUAL_SCOPE_TRIGGERS`), so one
    sign-off can reach an internal route and a customer-facing one through
    separate routes. The customer half is still governed by the #1014 opt-out.
    """
    return NotificationEvent(
        customer_code=customer_code,
        trigger=NotificationTrigger.AI_REPORT_REVIEWED,
        # The alert's own name when we have it. `Reviewed: alert #14` was the
        # only thing a recipient saw before, which is unreadable in a channel
        # that carries several customers.
        subject=f"Reviewed: {alert_name}" if alert_name else f"Reviewed: alert #{alert_id}",
        severity=_coerce_severity(severity),
        summary=summary,
        entity_type=EntityType.ALERT,
        entity_id=alert_id,
        dedupe_key=f"{EntityType.ALERT}:{alert_id}:{NotificationTrigger.AI_REPORT_REVIEWED.value}",
        link_url=_copilot_link(_alert_page(alert_id)),
        actor_username=reviewer,
        context={
            "report_id": report_id,
            "reviewer": reviewer,
            "verdict": verdict,
            "alert_name": alert_name,
            "asset_name": asset_name,
        },
    )


def alert_created_event(
    *,
    alert_id: int,
    customer_code: str,
    alert_title: Optional[str],
    severity: Optional[str] = None,
    rule_level: Optional[int] = None,
    asset_name: Optional[str] = None,
    link_url: Optional[str] = None,
) -> NotificationEvent:
    """A new alert landed.

    Only ever built for genuinely new alerts — `create_alert()` short-circuits
    on recurrence before reaching the emit point, so a repeated alert does not
    re-notify.
    """
    title = alert_title or f"Alert #{alert_id}"
    return NotificationEvent(
        customer_code=customer_code,
        trigger=NotificationTrigger.ALERT_CREATED,
        severity=_coerce_severity(severity),
        subject=title,
        summary=f"A new alert was created for {customer_code}.",
        entity_type=EntityType.ALERT,
        entity_id=alert_id,
        dedupe_key=f"{EntityType.ALERT}:{alert_id}:{NotificationTrigger.ALERT_CREATED.value}",
        link_url=link_url or _copilot_link(_alert_page(alert_id)),
        context={"alert_name": title, "rule_level": rule_level, "asset_name": asset_name},
    )


def _assignment_event(
    *,
    trigger: NotificationTrigger,
    entity_type: str,
    severity: NotificationSeverity = _ASSIGNMENT_SEVERITY,
    entity_id: int,
    title: Optional[str],
    assignee: Optional[str],
    actor: Optional[str],
    customer_code: Optional[str],
    summary: str,
    link_url: Optional[str] = None,
    extra: Optional[dict[str, Any]] = None,
) -> NotificationEvent:
    """Shared shape for the three assignment triggers.

    The dedupe key includes the assignee on purpose: reassigning A → B → A
    should notify A the second time, which a key of just (entity, trigger)
    could not express. `unassigned` keeps a clear-out distinct from an
    assignment.
    """
    context: dict[str, Any] = {"title": title}
    if extra:
        context.update(extra)
    return NotificationEvent(
        customer_code=customer_code,
        trigger=trigger,
        severity=severity,
        subject=title or f"{entity_type} #{entity_id}",
        summary=summary,
        entity_type=entity_type,
        entity_id=entity_id,
        dedupe_key=f"{entity_type}:{entity_id}:{trigger.value}:{assignee or 'unassigned'}",
        link_url=link_url,
        assignee_username=assignee,
        actor_username=actor,
        context=context,
    )


def alert_assigned_event(
    *,
    alert_id: int,
    title: Optional[str],
    assignee: Optional[str],
    actor: Optional[str],
    customer_code: Optional[str] = None,
    severity: Optional[str] = None,
) -> NotificationEvent:
    """An alert changed hands.

    Carries the alert's own severity when the caller supplies it — being handed
    a Critical alert is not the same event as being handed an Informational one,
    and a route gating at High should see the first. Falls back to the
    assignment default when unknown.
    """
    return _assignment_event(
        trigger=NotificationTrigger.ALERT_ASSIGNED,
        severity=_coerce_severity(severity) if severity else _ASSIGNMENT_SEVERITY,
        entity_type=EntityType.ALERT,
        entity_id=alert_id,
        title=title,
        assignee=assignee,
        actor=actor,
        customer_code=customer_code,
        summary=(f"Alert #{alert_id} was assigned to {assignee}." if assignee else f"Alert #{alert_id} was unassigned."),
    )


def case_assigned_event(
    *,
    case_id: int,
    title: Optional[str],
    assignee: Optional[str],
    actor: Optional[str],
    customer_code: Optional[str] = None,
) -> NotificationEvent:
    return _assignment_event(
        trigger=NotificationTrigger.CASE_ASSIGNED,
        entity_type=EntityType.CASE,
        entity_id=case_id,
        title=title,
        assignee=assignee,
        actor=actor,
        customer_code=customer_code,
        summary=(f"Case #{case_id} was assigned to {assignee}." if assignee else f"Case #{case_id} was unassigned."),
    )


def case_task_assigned_event(
    *,
    task_id: int,
    case_id: int,
    title: Optional[str],
    assignee: Optional[str],
    actor: Optional[str],
    customer_code: Optional[str] = None,
) -> NotificationEvent:
    return _assignment_event(
        trigger=NotificationTrigger.CASE_TASK_ASSIGNED,
        entity_type=EntityType.CASE_TASK,
        entity_id=task_id,
        title=title,
        assignee=assignee,
        actor=actor,
        customer_code=customer_code,
        summary=(f"Task '{title}' on case #{case_id} was assigned to {assignee}." if assignee else f"Task '{title}' was unassigned."),
        extra={"case_id": case_id},
    )


def sla_event(
    *,
    breached: bool,
    entity_type: str,
    entity_id: int,
    title: Optional[str],
    severity: Optional[str],
    customer_code: Optional[str],
    assignee: Optional[str],
    clock: str,
    due_at: datetime,
    opened_at: datetime,
    now: datetime,
    status: Optional[str] = None,
) -> NotificationEvent:
    """An SLA clock of an alert or case turned at risk, or breached (#1187).

    The dedupe key is per clock: an item can be at risk on its acknowledgement and,
    hours later, on its resolution, and both are news. The scheduler's own stamps
    already guarantee once-per-clock; the key keeps the dispatch log saying the same.

    Carries the item's severity, so a route gated at High hears only about the clocks
    that matter to it, and the assignee, so an ``assignee`` route reaches the analyst
    whose item is running late.
    """
    trigger = NotificationTrigger.SLA_BREACHED if breached else NotificationTrigger.SLA_AT_RISK
    what = "Case" if entity_type == EntityType.CASE else "Alert"
    minutes = round(abs((now - due_at).total_seconds()) / 60)
    timing = f"{minutes} min overdue" if breached else f"{minutes} min left"
    path = f"/incident-management/cases/{entity_id}" if entity_type == EntityType.CASE else f"/incident-management/alerts/{entity_id}"
    return NotificationEvent(
        customer_code=customer_code or "",
        trigger=trigger,
        severity=_coerce_severity(severity),
        subject=f"SLA {'breached' if breached else 'at risk'}: {what} #{entity_id}" + (f" — {title}" if title else ""),
        summary=f"The {clock} target of {what.lower()} #{entity_id} {'was due' if breached else 'is due'} at {due_at:%Y-%m-%d %H:%M} UTC ({timing}).",
        entity_type=entity_type,
        entity_id=entity_id,
        dedupe_key=f"{entity_type}:{entity_id}:{trigger.value}:{clock}",
        link_url=_copilot_link(path),
        assignee_username=assignee,
        actor_username=None,
        context={
            "title": title,
            "clock": clock,
            "due_at": f"{due_at:%Y-%m-%d %H:%M}",
            "opened_at": f"{opened_at:%Y-%m-%d %H:%M}",
            "remaining_minutes": None if breached else minutes,
            "overdue_minutes": minutes if breached else None,
            "status": status,
        },
    )


#: A portal user's urgency (#1305) as the notification severity a route's minimum compares.
QUESTION_URGENCY_SEVERITY = {
    "low": NotificationSeverity.LOW,
    "normal": NotificationSeverity.MEDIUM,
    "high": NotificationSeverity.HIGH,
}

#: How much of the question an event carries: enough to triage from a chat message.
QUESTION_EXCERPT = 500


def customer_question_event(
    *,
    request_id: int,
    entity_type: str,
    entity_id: int,
    title: Optional[str],
    customer_code: str,
    urgency: str,
    asked_by: str,
    question: str,
) -> NotificationEvent:
    """A Customer Portal user asked the SOC a question about an alert or a case (#1305).

    Internal routes only: the customer asked it, so it never goes out on their own channel.
    One notification per question (the dedupe key is the request's id); the urgency the user
    picked is the severity a route's minimum compares.
    """
    what = "Case" if entity_type == EntityType.CASE else "Alert"
    path = f"/incident-management/cases/{entity_id}" if entity_type == EntityType.CASE else f"/incident-management/alerts/{entity_id}"
    excerpt = question if len(question) <= QUESTION_EXCERPT else question[: QUESTION_EXCERPT - 1] + "…"
    return NotificationEvent(
        customer_code=customer_code,
        trigger=NotificationTrigger.CUSTOMER_QUESTION,
        severity=QUESTION_URGENCY_SEVERITY.get(urgency, NotificationSeverity.MEDIUM),
        subject=f"Customer question on {what.lower()} #{entity_id}" + (f" — {title}" if title else ""),
        summary=f"{asked_by} ({customer_code}) asked the SOC about {what.lower()} #{entity_id}.",
        entity_type=entity_type,
        entity_id=entity_id,
        dedupe_key=f"customer_question:{request_id}",
        link_url=_copilot_link(path),
        assignee_username=None,
        actor_username=asked_by,
        context={"title": title, "question": excerpt, "urgency": urgency, "asked_by": asked_by, "request_id": request_id},
    )


#: Words for an ops finding's kind in the summary (talon-analyst's phase-1 kinds); any other kind is
#: shown as written, underscores as spaces.
OPS_KIND_WORDS = {
    "never_connected": "an agent that never connected",
    "wazuh_quiet": "an endpoint Wazuh stopped seeing",
    "velociraptor_quiet": "an endpoint Velociraptor stopped seeing",
    "wazuh_only": "an endpoint only Wazuh sees",
    "velociraptor_only": "an endpoint only Velociraptor sees",
    "silent": "a log source gone silent",
    "dropped": "a log source whose volume dropped",
    "no_data": "a log source with no data",
}

#: The Ops tab of the AI Analyst page, opened on one finding.
OPS_PAGE_PATH = "/ai-analyst?tab=ops&finding={id}"


def ops_dedupe_key(finding: Any) -> str:
    """Once per notification epoch and severity: `ops:<id>:<notify_epoch>:<severity>`.

    talon-analyst raises a finding's `notify_epoch` every time it clears `notified_at`: the finding
    is new or came back after resolving, its severity rose, or its mute expired (its migration
    0024). Each of those is news and gets a new key; a finding read again in the same epoch (its
    `notified` post failed, a crash) keeps its key and is never sent twice.

    A talon-analyst from before `notify_epoch` sends none: then the epoch is `fs<first_seen as Unix
    seconds>`, which still moves when a resolved finding comes back (its `first_seen` is reset), but
    not on an expired mute or a fall-then-rise in severity. The `fs` prefix keeps the two forms apart.
    """
    epoch = getattr(finding, "notify_epoch", None)
    if not isinstance(epoch, int) or isinstance(epoch, bool):
        first_seen = getattr(finding, "first_seen", None)
        epoch = f"fs{int(first_seen.timestamp())}" if first_seen is not None else "fs0"
    return f"ops:{finding.id}:{epoch}:{finding.severity}"


def talon_ops_finding_event(finding: Any, *, job_title: Optional[str] = None) -> NotificationEvent:
    """A Talon ops finding (talon-analyst D96, plan OJ-5) for the SOC's internal routes.

    `finding` is one CoPilot already parsed and checked (`TalonOpsFinding`). The subject and summary
    are made here from code's fields only (the title, the job, the kind, the customer, the times);
    the model's `why` and `recommendation` travel only in `context.ops_finding`, as plain text.
    """
    from app.notifications.services.ops_finding_v1 import OPS_SEVERITY
    from app.notifications.services.ops_finding_v1 import build_ops_finding_v1
    from app.notifications.services.ops_finding_v1 import ops_finding_v1_json

    link = _copilot_link(OPS_PAGE_PATH.format(id=finding.id))
    block = build_ops_finding_v1(finding, ops_url=link)
    customer = finding.customer_code
    kind = OPS_KIND_WORDS.get(finding.kind, finding.kind.replace("_", " "))
    where = f"customer {customer}" if customer else "the platform"
    last_seen = f"{finding.last_seen:%Y-%m-%d %H:%M} UTC" if finding.last_seen else "unknown"
    return NotificationEvent(
        customer_code=customer,
        trigger=NotificationTrigger.TALON_OPS_FINDING,
        severity=OPS_SEVERITY[finding.severity],
        subject=f"Talon ops: {block['title']}",
        summary=f"{job_title or finding.job} found {kind} for {where} (severity {finding.severity}, last seen {last_seen}).",
        entity_type=EntityType.OPS_FINDING,
        entity_id=finding.id,
        dedupe_key=ops_dedupe_key(finding),
        link_url=link,
        context={"title": block["title"], "ops_finding": block, "ops_finding_json": ops_finding_v1_json(block)},
    )


#: The customer's AI Automation section (``CustomerDetailsTabs.vue``, ``?tab=`` names the section).
AUTOMATION_PAGE_PATH = "/customers/{code}?tab=AI%20Automation"


def automation_settings_link(customer_code: str) -> Optional[str]:
    return _copilot_link(AUTOMATION_PAGE_PATH.format(code=quote(customer_code, safe="")))


def talon_automation_event(
    *,
    earned: bool,
    customer_code: str,
    level: int,
    entity_id: int,
    reason: str,
    code: Optional[str],
    agreed: int,
    decided: int,
    lower_bound: float,
    upper_bound: float,
    floor: float,
    model: Optional[str],
    policy_version: int,
    target_mode: str,
    effective_mode: str,
    card_id: Optional[str] = None,
) -> NotificationEvent:
    """A customer's Talon automation level 2-4 earned ``auto``, or was demoted from it (talon-analyst
    plan AP-2b, SPEC D104; ``services/talon_automation_gate.py``), for the SOC's internal routes.

    Every field is CoPilot's own: the gate's numbers and reason, the customer's code and the
    investigation model talon-analyst named (``CollectStartBody.model``'s pattern: letters, digits and
    ``._:/-`` only). The dedupe key names the change, so each one notifies once: a demotion by the
    policy's version after it, an "earned" by the newest judged start behind it, and the newest decided
    investigation card (``card_id``, a talon-analyst action id) when one counts."""
    state = "earned" if earned else "demoted"
    link = automation_settings_link(customer_code)
    block: Dict[str, Any] = {
        "customer_code": customer_code,
        "level": level,
        "state": state,
        "code": code,
        "reason": reason,
        "target_mode": target_mode,
        "effective_mode": effective_mode,
        "agreed": agreed,
        "decided": decided,
        "lower_bound": round(lower_bound, 4),
        "upper_bound": round(upper_bound, 4),
        "floor": floor,
        "model": model,
        "policy_version": policy_version,
        "settings_url": link,
    }
    if earned:
        subject = f"Talon automation: level {level} for {customer_code} has earned auto"
        summary = (
            f"{agreed} of {decided} decisions agreed with Talon (lower bound {lower_bound:.2f}, floor {floor:.2f}). "
            f"An admin can now turn auto on for level {level}."
        )
    else:
        subject = f"Talon automation: level {level} for {customer_code} demoted to propose"
        summary = f"CoPilot moved level {level} from auto to propose: {reason}. Only an admin can turn auto back on."
    return NotificationEvent(
        customer_code=customer_code,
        trigger=NotificationTrigger.TALON_AUTOMATION_EARNED if earned else NotificationTrigger.TALON_AUTOMATION_DEMOTED,
        severity=NotificationSeverity.LOW if earned else NotificationSeverity.MEDIUM,
        subject=subject,
        summary=summary,
        entity_type=EntityType.AUTOMATION_POLICY,
        entity_id=entity_id,
        dedupe_key=f"automation:{state}:{customer_code}:{level}:{entity_id}" + (f":{card_id}" if card_id is not None else ""),
        link_url=link,
        context={"title": subject, "automation": block},
    )


#: The AI Analyst page's Approvals tab (``AiAnalyst.vue`` opens it from ``?tab=approvals``).
APPROVALS_PAGE_PATH = "/ai-analyst?tab=approvals"

#: Why talon-analyst proposed a card instead of running it on ``auto`` (its ``provenance.downgrade``),
#: in CoPilot's own words (the card's banner, ``approvals.ts`` ``DOWNGRADE_*``). ``other`` is a rule
#: CoPilot doesn't know, whose name is never repeated.
CARD_DOWNGRADES: Dict[str, str] = {
    "flagged": (
        "Proposed instead of run on Auto: the investigation read text the injection defender flagged or couldn't "
        "fully scan, so Talon didn't run the collection on its own."
    ),
    "policy": "Proposed instead of run on Auto: the level was lowered while the investigation ran.",
    "other": "Proposed instead of run on Auto: Talon lowered the collection to a proposal.",
}

#: The downgrades that make a card's notification High: the run was flagged, or CoPilot can't tell
#: why it was downgraded. A level lowered while the run went on (``policy``) stays Medium.
CARD_HIGH_DOWNGRADES = frozenset({"flagged", "other"})

#: Characters a reader can't see, or that move or break the text around them: shown as ``⟨U+XXXX⟩``.
_UNSEEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})


def _visible(text: str) -> str:
    """``text`` with every control, format (bidi, zero-width) or line-separator character written as
    ``⟨U+XXXX⟩``, so a host name can't hide or reorder what a notification says around it."""
    return "".join(f"⟨U+{ord(ch):04X}⟩" if unicodedata.category(ch) in _UNSEEN_CATEGORIES else ch for ch in text)


def _utc_iso(moment: Optional[datetime]) -> Optional[str]:
    naive = to_naive_utc(moment)
    return None if naive is None else naive.isoformat(timespec="seconds") + "Z"


def _time_left(delta: timedelta) -> str:
    minutes = max(0, int(delta.total_seconds() // 60))
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def talon_card_event(
    *,
    expiring: bool,
    card_id: str,
    customer_code: str,
    alert_id: int,
    job_id: str,
    level: Optional[int],
    artifact: str,
    hostname: str,
    model: Optional[str],
    downgrade: Optional[str],
    proposed_at: Optional[datetime],
    expires_at: datetime,
    now: datetime,
    file: bool = False,
) -> NotificationEvent:
    """An automatic investigation's card waits for a person's decision, or nobody has decided it and
    it expires soon (talon-analyst plan AP-5-6; ``connectors/talon/services/talon_card_notices.py``),
    for the SOC's internal routes.

    Every value is CoPilot's mirror of the card, which the binding checked against CoPilot's own job,
    alert, agent and catalogue before mirroring it: the customer, alert, job, level, host, artifact and
    model, the times, and fixed words for a downgrade (``CARD_DOWNGRADES``). Never the model's reason
    or anything else it wrote, nor the path of a single file (``file``: the card asks for one,
    talon-analyst plan AP-6b, and the summary says so). The host and artifact are shown with their
    invisible characters written out (``_visible``). ``EntityType.TALON_CARD``, so no AI report rides
    it; ``entity_id`` is the alert, and the dedupe key names the card, so each card notifies once of
    each kind."""
    state = "expiring" if expiring else "waiting"
    if downgrade is not None and downgrade not in CARD_DOWNGRADES:
        downgrade = "other"
    expires = to_naive_utc(expires_at)
    host, what = _visible(hostname), _visible(artifact)
    collection = "single-file collection" if file else "collection"
    if level is not None:
        collection = f"level {level} {collection}"
    alert_link = _copilot_link(f"/incident-management/alerts/{alert_id}")
    approvals_link = _copilot_link(APPROVALS_PAGE_PATH)
    deadline = expires.strftime("%Y-%m-%d %H:%M UTC")
    if expiring:
        subject = f"Talon card expiring: {what} on {host} ({customer_code}, alert {alert_id})"
        summary = (
            f"Nobody has decided the {collection} the investigation of alert {alert_id} proposed. It expires at {deadline}, "
            f"in {_time_left(expires - to_naive_utc(now))}, and then never runs."
        )
    else:
        subject = f"Talon card waiting: {what} on {host} ({customer_code}, alert {alert_id})"
        summary = f"The automatic investigation of alert {alert_id} proposes a {collection}. Approve or deny it by {deadline}."
    if downgrade is not None:
        summary += " " + CARD_DOWNGRADES[downgrade]
    block: Dict[str, Any] = {
        "state": state,
        "card_id": card_id,
        "customer_code": customer_code,
        "alert_id": alert_id,
        "job_id": job_id,
        "level": level,
        "artifact": what,
        "hostname": host,
        "model": model,
        "downgrade": downgrade,
        "proposed_at": _utc_iso(proposed_at),
        "expires_at": _utc_iso(expires),
        "alert_url": alert_link,
        "approvals_url": approvals_link,
    }
    return NotificationEvent(
        customer_code=customer_code,
        trigger=NotificationTrigger.TALON_CARD_EXPIRING if expiring else NotificationTrigger.TALON_CARD_WAITING,
        severity=NotificationSeverity.HIGH if downgrade in CARD_HIGH_DOWNGRADES else NotificationSeverity.MEDIUM,
        subject=subject,
        summary=summary,
        entity_type=EntityType.TALON_CARD,
        entity_id=alert_id,
        dedupe_key=f"talon_card:{state}:{card_id}",
        link_url=alert_link,
        context={"title": subject, "talon_card": block},
    )


#: The SOCFortress packs tab of Detections → Wazuh Rules (#1447)
WAZUH_RULES_PAGE_PATH = "/agents/detection-rules?tab=packs"
#: Packs named in one notification; the block says how many changed in all
MAX_LISTED_PACKS = 20


def wazuh_rule_pack_released_event(
    *,
    sequence: int,
    previous_sequence: int,
    commit: str,
    created_at: str,
    packs: list,
) -> NotificationEvent:
    """A SOCFortress Wazuh rules release whose packs changed (#1447). PACKS: (id, title) of the changed ones, from the
    signed manifest. About the deployment, never a customer: internal routes only, no AI report."""
    count = len(packs)
    listed = [{"id": pack_id, "title": title} for pack_id, title in packs[:MAX_LISTED_PACKS]]
    noun = "pack" if count == 1 else "packs"
    subject = f"SOCFortress Wazuh rules: release {sequence} changed {count} {noun}"
    names = ", ".join(p["title"] for p in listed) + (f" and {count - len(listed)} more" if count > len(listed) else "")
    summary = (
        f"Release {sequence} of the SOCFortress Wazuh rules changed {count} {noun} since release {previous_sequence}: "
        f"{names}. Nothing changes on the Wazuh manager until an admin installs an update."
    )
    link = _copilot_link(WAZUH_RULES_PAGE_PATH)
    block = {
        "sequence": sequence,
        "previous_sequence": previous_sequence,
        "commit": commit,
        "created_at": created_at,
        "changed_pack_count": count,
        "changed_packs": listed,
        "packs_url": link,
    }
    return NotificationEvent(
        customer_code=None,
        trigger=NotificationTrigger.WAZUH_RULE_PACK_RELEASED,
        severity=NotificationSeverity.LOW,
        subject=subject,
        summary=summary,
        entity_type=EntityType.WAZUH_RULES_RELEASE,
        entity_id=sequence,
        dedupe_key=f"wazuh_rule_packs:{sequence}",
        link_url=link,
        context={"title": subject, "wazuh_rules": block},
    )


def wazuh_rules_sample_event() -> NotificationEvent:
    """The template preview's and the test send's release, built by the same code as a real one."""
    return wazuh_rule_pack_released_event(
        sequence=742,
        previous_sequence=736,
        commit="6c283d4cc55d99db30b2c060baad71c8866a0b79",
        created_at="2026-12-14T04:43:18Z",
        packs=[("windows-sysmon", "Windows Sysmon"), ("office365", "Microsoft 365")],
    )


#: Services or exposures named in one notification (#1468); the block says how many there are in all
MAX_LISTED_NEWS = 20

_SCAN_WORDS = {"sample": "first sample", "daily": "daily scan", "weekly": "weekly scan", "udp": "UDP scan"}


def _found_by(scan: Dict[str, Any]) -> str:
    """The scan in words: "the daily scan", "the weekly scan ana started", "the check ana asked for"."""
    who = scan["started_by"] or "someone"
    if scan["started"] == "recheck":
        return f"the check {who} asked for"
    what = f"the {_SCAN_WORDS.get(scan['profile'], 'scan')}"
    return what if scan["started"] == "schedule" else f"{what} {who} started"


def _on_assets(listed: List[Dict[str, Any]], asset_count: int) -> str:
    return f"on {listed[0]['asset']}" if asset_count == 1 else f"on {asset_count} assets"


def _port(entry: Dict[str, Any]) -> str:
    return f"port {entry['port']}/{entry['transport']}"


def attack_surface_services_event(
    scan: Dict[str, Any],
    services: List[Dict[str, Any]],
    *,
    count: int,
    asset_count: int,
) -> NotificationEvent:
    """Ports of a customer's external attack surface that answer now and didn't before (#1468,
    ``app/attack_surface/services/news.py``, which says what may be in here). ``services``: the first
    ``MAX_LISTED_NEWS`` of ``count``, on ``asset_count`` addresses and names. Medium, whatever answers: what is
    wrong with it is an exposure's to say."""
    first, where = services[0], _on_assets(services, asset_count)
    if count == 1:
        headline = f"{_port(first)} is {'open again' if first['returned'] else 'now open'} {where}"
        found = f"{_port(first)} open {where}"
    else:
        headline, found = f"{count} new services {where}", f"{count} newly open ports {where}"
    block = {"count": count, "asset_count": asset_count, "severities": {}, "services": services, "exposures": []}
    trigger = NotificationTrigger.ATTACK_SURFACE_NEW_SERVICES
    return _attack_surface_event(trigger, NotificationSeverity.MEDIUM, scan, headline, found, "services", "changes", block)


def attack_surface_exposures_event(
    scan: Dict[str, Any],
    exposures: List[Dict[str, Any]],
    *,
    severities: Dict[str, int],
    asset_count: int,
) -> NotificationEvent:
    """Exposures a scan of a customer's external attack surface opened (#1468), as severe as the worst of them.
    ``exposures``: the ``MAX_LISTED_NEWS`` most severe. ``severities``: how many there are of each, in all."""
    first, where, count = exposures[0], _on_assets(exposures, asset_count), sum(severities.values())
    counted = [(severity, severities[severity]) for severity in reversed(SEVERITY_ORDER) if severities.get(severity)]
    if count == 1:
        headline, found = f"{first['title']} {where}", f"a new exposure {where}, {_port(first)}: {first['title']}"
    else:
        headline = f"{count} new exposures {where}"
        found = f"{headline}: " + ", ".join(f"{number} {severity}" for severity, number in counted)
    block = {"count": count, "asset_count": asset_count, "severities": dict(counted), "services": [], "exposures": exposures}
    trigger = NotificationTrigger.ATTACK_SURFACE_NEW_EXPOSURES
    return _attack_surface_event(trigger, NotificationSeverity(counted[0][0]), scan, headline, found, "exposures", "exposures", block)


def attack_surface_sample_event(trigger: NotificationTrigger) -> NotificationEvent:
    """The template preview's and the test send's scan, built by the same code as a real one."""
    scan = {
        "customer_code": "ACME",
        "run_id": "5f0c2ab91d3e4c7f8a6b1e2d3c4f5a60",
        "scan_id": 318,
        "profile": "daily",
        "started": "schedule",
        "started_by": None,
    }
    address = {"asset": "203.0.113.10", "asset_kind": "ip", "asset_id": 41, "service_id": 97, "port": 3389, "transport": "tcp"}
    website = {"asset": "shop.example.com", "asset_kind": "dns_domain", "asset_id": 52, "service_id": 104, "port": 443, "transport": "tcp"}
    if trigger == NotificationTrigger.ATTACK_SURFACE_NEW_SERVICES:
        services = [
            {**address, "name": "ms-wbt-server", "returned": False, "seen_at": "2026-12-24T01:32:10Z"},
            {**website, "name": "https", "returned": True, "seen_at": "2026-12-24T02:05:41Z"},
        ]
        return attack_surface_services_event(scan, services, count=2, asset_count=2)
    exposures = [
        {
            **place,
            "rule": rule,
            "title": RULES[rule].title,
            "severity": severity,
            "remediation": RULES[rule].remediation,
            "identified": True,
            "returned": False,
            "seen_at": seen_at,
        }
        for place, rule, severity, seen_at in (
            (address, "exposed_rdp", "High", "2026-12-24T01:32:10Z"),
            (website, "certificate_expired", "Medium", "2026-12-24T02:05:41Z"),
        )
    ]
    return attack_surface_exposures_event(scan, exposures, severities={"High": 1, "Medium": 1}, asset_count=2)


def _attack_surface_event(
    trigger: NotificationTrigger,
    severity: NotificationSeverity,
    scan: Dict[str, Any],
    headline: str,
    found: str,
    about: str,
    tab: str,
    block: Dict[str, Any],
) -> NotificationEvent:
    """``scan`` is the run, whose id is in the dedupe key: a run tells each kind once. The link opens the
    customer's Attack Surface page on ``tab``, over it the asset when it is all about one."""
    code, found_by = scan["customer_code"], _found_by(scan)
    link = _copilot_link(f"/attack-surface?customer={quote(code, safe='')}&tab={tab}")
    if link and block["asset_count"] == 1:
        link += f"&asset={block[about][0]['asset_id']}"
    title = f"Attack surface: {headline} ({code})"
    return NotificationEvent(
        customer_code=code,
        trigger=trigger,
        severity=severity,
        subject=title,
        summary=f"{found_by[0].upper()}{found_by[1:]} found {found}.",
        entity_type=EntityType.ATTACK_SURFACE_SCAN,
        entity_id=scan["scan_id"],
        dedupe_key=f"attack_surface:{about}:{scan['run_id']}",
        link_url=link,
        actor_username=scan["started_by"],
        context={"title": title, "attack_surface": {**scan, "found_by": found_by, **block, "page_url": link}},
    )
