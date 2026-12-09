"""Notifications for an automatic investigation's cards (talon-analyst plan AP-5-6; AP-5, SPEC D106).

A card waits for a person: nothing runs until a D47 approver approves it, and talon-analyst expires it
``TALON_INVESTIGATION_ACTION_TTL_HOURS`` after proposing it (24 h by default), after which it never
runs and its decision is lost as evidence (D104). Two internal-only triggers tell the SOC
(``event_builders.talon_card_event``):

- ``talon_card_waiting``, once per card: queued in the transaction that first mirrors it
  (``talon_action_sync.store_body(..., bound=True)``, the job's read), so the card and its
  notification commit, or roll back, together. A card the binding refused is never mirrored and
  notifies nothing; one mirrored already decided or expired notifies nothing either.
- ``talon_card_expiring``, once per card still ``pending`` in the last quarter of its lifetime (6 h of
  the default 24 h, as an SLA is "at risk"): queued by the catch-up job
  (``talon_job_cards.remind_expiring``) in the transaction of the guarded UPDATE that sets
  ``reminded_at``, so two replicas never both send it, and never once ``expires_at`` has passed. A
  card mirrored already in its last quarter gets ``reminded_at`` with its "waiting", which said when
  it expires.

Both are internal only (``INTERNAL_ONLY_ROUTE_TRIGGERS``): a card is the SOC's to decide. Severity
Medium; High when talon-analyst proposed it instead of running it on ``auto`` because the run was
flagged, or for a reason CoPilot doesn't know (``event_builders.CARD_HIGH_DOWNGRADES``). Every value is
the mirror's, after the binding; never the model's reason, and never a single file's path (talon-analyst
plan AP-6b), which is the endpoint's text: the card shows it.

A queued row is kicked after the commit (``deliver``); an event the outbox couldn't take in the
transaction is emitted after it instead (durable, not atomic), as the agreement gate does.
"""
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Iterable
from typing import Optional

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.talon.models.talon_v2 import TalonActionRequest
from app.connectors.talon.services.talon_automation import FILE_ARTIFACT
from app.notifications.schema.events import NotificationEvent
from app.notifications.services import outbox
from app.notifications.services.emit import emit
from app.notifications.services.event_builders import talon_card_event

#: A card's lifetime when its record doesn't give one: talon-analyst's default TTL.
DEFAULT_LIFETIME = timedelta(hours=24)
#: The reminder comes in the last 1/``REMIND_SHARE`` of a card's lifetime: 6 h of 24.
REMIND_SHARE = 4
#: A single file's action (``talon_action_sync.CARD_ONLY_ACTIONS``, whose module imports this one): its
#: card's arguments name no artifact, it is always collected with ``FILE_ARTIFACT``.
FILE_ACTION = "collect_endpoint_file"
#: talon-analyst's downgrade rules the card's banner names (``approvals.ts`` ``downgradeWarning``).
KNOWN_DOWNGRADES = frozenset({"flagged", "policy"})


@dataclass(frozen=True)
class CardNews:
    """A card notification queued in a transaction: ``queued`` False when the outbox row couldn't be
    added (the event is then emitted after the commit instead)."""

    event: NotificationEvent
    queued: bool


def lifetime(row: TalonActionRequest) -> timedelta:
    """From talon-analyst's proposal to its expiry; ``DEFAULT_LIFETIME`` when the record doesn't say."""
    proposed, expires = row.talon_created_at, row.expires_at
    if proposed is None or expires is None or expires <= proposed:
        return DEFAULT_LIFETIME
    return expires - proposed


def remind_at(row: TalonActionRequest) -> datetime:
    """When the card's last quarter begins: ``expires_at`` less a quarter of its lifetime."""
    return row.expires_at - lifetime(row) / REMIND_SHARE


def downgrade_of(provenance: Any) -> Optional[str]:
    """Why talon-analyst proposed the card instead of running it on ``auto``, as the card's banner
    reads its provenance: None when it didn't, ``flagged`` or ``policy``, else ``other`` (a rule
    CoPilot doesn't know, whose name is never repeated)."""
    p = provenance if isinstance(provenance, dict) else {}
    rule = p.get("downgrade")
    rule = rule if isinstance(rule, str) and rule else None
    if p.get("downgraded_from") != "auto" and rule is None:
        return None
    return rule if rule in KNOWN_DOWNGRADES else "other"


def card_event(row: TalonActionRequest, *, expiring: bool, now: datetime) -> Optional[NotificationEvent]:
    """The card's notification, from its mirror row; None for a row that isn't a card or names no host
    and artifact (never so after the binding, which ran them through ``plan_for``)."""
    if row.job_id is None or row.alert_id is None:
        return None
    hostname = (row.target or {}).get("hostname")
    file = row.action == FILE_ACTION
    artifact = FILE_ARTIFACT if file else (row.args or {}).get("artifact_name")
    if not isinstance(hostname, str) or not hostname or not isinstance(artifact, str) or not artifact:
        return None
    return talon_card_event(
        expiring=expiring,
        card_id=row.id,
        customer_code=row.customer_code,
        alert_id=row.alert_id,
        job_id=row.job_id,
        level=row.level,
        artifact=artifact,
        file=file,
        hostname=hostname,
        model=row.model,
        downgrade=downgrade_of(row.provenance),
        proposed_at=row.talon_created_at,
        expires_at=row.expires_at,
        now=now,
    )


async def queue(session: AsyncSession, event: NotificationEvent) -> CardNews:
    """The event's outbox row in the caller's transaction (it commits, or rolls back, with it). Raises
    only what ``outbox.enqueue`` raises: a failure that has already aborted the transaction."""
    return CardNews(event=event, queued=await outbox.enqueue(event, session))


async def queue_waiting(session: AsyncSession, row: TalonActionRequest, now: datetime) -> Optional[CardNews]:
    """In the transaction that first mirrors ``row``: a card still pending before its expiry gets its
    ``talon_card_waiting`` notification, and ``reminded_at`` too when it is already in its last
    quarter. None, nothing queued, for anything else."""
    if row.state != "pending" or row.expires_at <= now:
        return None
    event = card_event(row, expiring=False, now=now)
    if event is None:
        return None
    if now >= remind_at(row):
        row.reminded_at = now
    return await queue(session, event)


def deliver(news: Iterable[Optional[CardNews]]) -> None:
    """After the commit: deliver each queued row now (``outbox.kick``), or emit an event the outbox
    couldn't take in the transaction. Never raises."""
    for item in news:
        if item is None:
            continue
        try:
            if item.queued:
                outbox.kick(item.event)
            else:
                emit(item.event)
        except Exception as e:  # noqa: BLE001 - the outbox's job delivers a queued row anyway
            logger.error(f"Could not deliver a Talon card notification ({item.event.dedupe_key}): {type(e).__name__}")


__all__ = [
    "DEFAULT_LIFETIME",
    "REMIND_SHARE",
    "CardNews",
    "card_event",
    "deliver",
    "downgrade_of",
    "lifetime",
    "queue",
    "queue_waiting",
    "remind_at",
]
