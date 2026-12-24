"""The trigger-agnostic event envelope every dispatch flows through.

``DispatchRequest`` (the body Talon POSTs to ``/notifications/dispatch``) is
shaped entirely around a completed AI investigation — it *requires* a severity
assessment and a summary, and offers a report URL. An "alert assigned to Bob"
event has none of those, so new triggers (#1006) cannot reuse it.

``NotificationEvent`` is the shape the dispatch loop and every channel provider
actually consume. ``DispatchRequest`` is adapted into one at the route boundary,
which keeps Talon's contract byte-for-byte unchanged while freeing the internals
to grow new event types.

This module is deliberately schema-only: no DB columns correspond to it. The
persisted side of the same generalization (``entity_type`` / ``entity_id`` /
``dedupe_key`` on the dispatch log) is #1019.
"""

from __future__ import annotations

from typing import Any
from typing import Dict
from typing import Optional

from pydantic import BaseModel
from pydantic import Field

from app.notifications.schema.notifications import DispatchRequest
from app.notifications.schema.notifications import NotificationSeverity
from app.notifications.schema.notifications import NotificationTrigger


class EntityType:
    """What kind of object an event is about.

    Plain string constants rather than an enum: the dispatch log column added in
    #1019 is a varchar, and new entity types should be a data-only change.
    """

    ALERT = "alert"
    CASE = "case"
    CASE_TASK = "case_task"
    # #999: the temporary-password email is about a user account, not an alert.
    # It never reaches the dispatch log — its sender is SMTP, not a channel
    # provider — but it flows through the same `NotificationEvent` so it can be
    # rendered by the same sandboxed Jinja and authored in the same editor.
    USER = "user"
    # A Talon ops finding (talon-analyst D96): `entity_id` is talon-analyst's finding id.
    OPS_FINDING = "ops_finding"
    # A customer's Talon automation policy (talon-analyst AP-2b, D104): `entity_id` is the policy's
    # version after a demotion, or the newest judged start behind an "earned".
    AUTOMATION_POLICY = "automation_policy"
    # An automatic investigation's card (talon-analyst AP-5-6): `entity_id` is the card's alert; the
    # dedupe key names the card. Not ALERT, so no AI report is ever attached to it.
    TALON_CARD = "talon_card"
    # A SOCFortress Wazuh rules release (#1447): `entity_id` is the release's number (its sequence).
    WAZUH_RULES_RELEASE = "wazuh_rules_release"
    # A scan of a customer's external attack surface (#1468): `entity_id` is the run's last job, the
    # dedupe key names the run.
    ATTACK_SURFACE_SCAN = "attack_surface_scan"


class NotificationEvent(BaseModel):
    """One thing that happened, in a form any channel can render.

    Field notes:

    ``customer_code`` is Optional because internal-scope routes (#1018) belong
    to no tenant. Today every event carries one.

    ``entity_id`` is the alert id for AI triggers, so it maps onto the existing
    ``notification_dispatch_log.alert_id`` column without a schema change.

    ``dedupe_key`` is carried on the envelope rather than derived at write time
    so each trigger owns its own idempotency semantics — notably, manual sends
    (#1010) need a per-invocation unique key to stay repeatable. Unused until
    #1019 puts it on the log; present here so the shape is settled first.

    ``context`` holds trigger-specific extras that would otherwise bloat the
    envelope — ``alert_name`` for investigations, task titles for assignments.
    Template rendering and the webhook payload read from it.
    """

    customer_code: Optional[str] = None
    trigger: NotificationTrigger
    severity: NotificationSeverity
    subject: str = Field(description="One-line title. Email subject, card title, chat message heading.")
    summary: str = Field(description="Human-readable body.")
    entity_type: str = EntityType.ALERT
    entity_id: int
    dedupe_key: str
    link_url: Optional[str] = Field(default=None, description="Deep link back into CoPilot.")
    assignee_username: Optional[str] = None
    actor_username: Optional[str] = None
    context: Dict[str, Any] = Field(default_factory=dict)
    #: Set by a manual send with "Include the AI investigation report" unticked: the operator
    #: chose to send without it, so no route gets any of the report (no flat fields, no
    #: `ai_report`, no `{{report}}`, no `context.ai_report`), whatever its own settings.
    exclude_ai_report: bool = False

    @property
    def alert_id(self) -> int:
        """Back-compat accessor while the log column is still ``alert_id``.

        Removed in #1019 when the column becomes ``entity_id``.
        """
        return self.entity_id


def event_from_dispatch_request(req: DispatchRequest) -> NotificationEvent:
    """Adapt Talon's request body into the internal envelope.

    Every field the pre-refactor dispatch loop read off ``DispatchRequest`` has
    to survive this mapping unchanged, because the rendered body and the webhook
    JSON payload are both external contracts. In particular ``alert_name`` and
    ``report_url`` keep their ``None``-vs-empty-string distinction: the webhook
    payload sends ``None``, while template substitution renders ``""``.
    """
    return NotificationEvent(
        customer_code=req.customer_code,
        trigger=req.trigger,
        severity=req.severity_assessment,
        subject=req.alert_name or f"Alert #{req.alert_id}",
        summary=req.summary,
        entity_type=EntityType.ALERT,
        entity_id=req.alert_id,
        dedupe_key=f"{EntityType.ALERT}:{req.alert_id}:{req.trigger.value}",
        link_url=req.report_url,
        context={"alert_name": req.alert_name},
    )
