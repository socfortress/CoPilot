"""The agreement gate for Talon automation levels 2-4 (talon-analyst plan AP-2b; SPEC D104).

A level above 1 runs on ``auto`` for a customer only once that customer's people have agreed with
that level's actions often enough, or an admin overrides with a recorded acknowledgement. CoPilot
demotes a level from ``auto`` to ``propose`` by itself, and only an admin raises it again. Level 1 is
set directly, as D85 (b) says (``talon_automation``).

**The evidence** is CoPilot's own record of people's decisions on one level's actions for one
customer, never anything talon-analyst sends: a person's judgment on a ``talon_automation_start`` row
(``agree``: "would run" on a dry run, "appropriate" on a start; ``disagree``: "would not run",
"should not have run", with a reason from ``JUDGMENT_REASONS``). Only people D47 and D76 let approve
the action may judge (an admin, or a responder with the customer); never the Talon service account.
``NEUTRAL_REASONS`` count neither way. **An investigation's card** (talon-analyst AP-5, D106;
``talon_job_cards``) counts the same way: an approval (claimed, whatever the run did) agrees, a denial
with a quality reason disagrees; a neutral reason, an expiry, a withdrawal or a refusal counts
neither way. Its level and model are the card's as mirrored (the level checked against CoPilot's own
classification when its job was read), its window the mirror row's ``created_at``.

**The score**: ``agreed`` of ``decided`` judged rows of the level, created in the last 90 days, from
runs on the current investigation model (``TalonConnectorSettings.automation_model``), with a
one-sided 95% Wilson interval (z = 1.645, the confidence of talon-analyst's replay tolerance, D14).
The lower bound decides promotion, the upper bound demotion, so a level doesn't flap in between.

**States** (``state_for``): a target other than ``auto`` is ``not_auto``; a target of ``auto`` runs
as ``propose`` while ``unearned``, ``earned`` (an admin may promote it) or ``demoted``, and as
``auto`` once promoted on evidence (``auto``) or with the acknowledgement (``override``).

**Demotion** (``demote``), at once and always to ``propose``, never ``off``, so evidence keeps
coming: the upper bound under the floor (from ``MIN_DECIDED_TO_DEMOTE`` decisions, so an override
survives a thin record), or ``MARKS_TO_DEMOTE`` "should not have run" marks within 30 days
(``evaluate``, after every judgment), or a start or dry run on another model than the last one
seen (``observe_model``, for every customer). Each one bumps the row's ``version`` and writes its
``talon_automation.policy_update`` audit row in the same transaction, with ``GATE_ACTOR`` as actor.
talon-analyst reads the lowered ``level_N_mode`` at its next run's start (D86 e).

**News** (``GateNews``): every demotion queues a ``talon_automation_demoted`` notification, and a level
whose target is ``auto`` that becomes earned queues one ``talon_automation_earned`` (its ``earned``
mark in the gate entry, set in the same transaction, stops a second until the level stops being
earned; a demotion that leaves the level earned sets it too), both in the notification outbox inside
the change's own transaction (``outbox.enqueue``), delivered after the commit (``deliver``). Internal
routes only. **The sweep** (``sweep``, the ``invoke_talon_automation_gate_sweep`` job) reviews every
customer with a gated level on or aiming at ``auto``, so evidence that ages out of the window demotes,
and an "earned" found without a judgment notifies. Each customer in a transaction of its own under
its row's lock, and every change idempotent, so replicas need no other lock.

What this is not: a security boundary. A compromised talon-analyst can propose only harmless actions
to build a score; the caps, the host binding, the injection downgrade and CoPilot's own
classification stay the boundary (D85). Someone who can steer proposals people deny can push a level
down, which fails safe.
"""
import math
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Tuple

from fastapi import HTTPException
from loguru import logger
from sqlalchemy import and_
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models.audit import AuditAction
from app.audit.models.audit import AuditLog
from app.audit.models.audit import AuditResult
from app.connectors.talon.models.talon_v2 import GATED_LEVELS
from app.connectors.talon.models.talon_v2 import TalonActionRequest
from app.connectors.talon.models.talon_v2 import TalonAutomationPolicy
from app.connectors.talon.models.talon_v2 import TalonAutomationStart
from app.connectors.talon.models.talon_v2 import TalonConnectorSettings
from app.connectors.talon.schema.talon_automation import TalonAutomationLevelGate
from app.connectors.talon.services import talon_triggers
from app.connectors.talon.services.talon_service_account import settings_row
from app.connectors.talon.utils.v2_client import TALON_CONNECTOR
from app.notifications.schema.events import NotificationEvent
from app.notifications.services import outbox
from app.notifications.services.emit import emit
from app.notifications.services.event_builders import talon_automation_event

#: The lower bound each level's agreement must reach (D104 d).
FLOORS: Mapping[int, float] = {2: 0.80, 3: 0.85, 4: 0.90}
#: One-sided 95% (D14's confidence).
Z = 1.645
#: The judged rows that count: created in the last 90 days.
WINDOW = timedelta(days=90)
#: "Should not have run" marks on ``auto`` starts within 30 days that demote a level (D104 f).
MARK_WINDOW = timedelta(days=30)
MARKS_TO_DEMOTE: Mapping[int, int] = {2: 2, 3: 2, 4: 1}
#: The upper bound demotes only from this many decisions: with none agreeing, one disagreement puts the
#: bound at 0.73, under every floor, which would demote an override on the first "would not run" and
#: make level 2's two marks moot. D104: "an override survives a thin record"; the marks stay the fast path.
MIN_DECIDED_TO_DEMOTE = 5
#: Past this many further agreements, ``agreements_needed`` is null.
MAX_NEEDED = 1000

JUDGMENTS = ("agree", "disagree")
#: A ``disagree``'s reasons. These count against Talon ...
QUALITY_REASONS = frozenset({"NOT_NEEDED", "WRONG_TARGET", "TOO_INTRUSIVE", "UNSAFE", "OTHER"})
#: ... these neither way: they say nothing about Talon's judgement.
NEUTRAL_REASONS = frozenset({"DUPLICATE", "HOST_UNAVAILABLE", "ALREADY_COLLECTED"})
JUDGMENT_REASONS = QUALITY_REASONS | NEUTRAL_REASONS
#: A dry run (any verdict: it is what Talon asked for), or a start that started or may have.
JUDGEABLE_START_VERDICTS = ("started", "unknown")
#: An investigation's card a person approved and talon-analyst granted (``talon_actions``), whatever
#: the run did since: an agreement. ``claim_lost`` stays one until talon-analyst says otherwise.
APPROVED_CARD_STATES = ("claimed", "executing", "executed", "failed", "unreported", "claim_lost")

#: The actor of the gate's own changes (demotions, a new model) in the policy row and the audit.
GATE_ACTOR = "agreement gate"

AGREEMENT_FELL = "AGREEMENT_FELL"
SHOULD_NOT_HAVE_RUN = "SHOULD_NOT_HAVE_RUN"
MODEL_CHANGED = "MODEL_CHANGED"
MODEL_UNRECORDED = "not started: CoPilot could not record the investigation model"

#: What an admin acknowledges to turn ``auto`` on for an unearned level (D104 e).
NO_EVIDENCE_TEXT = (
    "This level hasn't earned auto: too few of this customer's people's decisions on its actions agree with Talon yet. "
    "Turning auto on now runs these actions without a person approving each one, on no evidence that Talon chooses them "
    "well for this customer. CoPilot still demotes the level by itself if a run is marked 'should not have run' or the "
    "investigation model changes."
)


def utcnow() -> datetime:
    return talon_triggers.utcnow()


@dataclass
class GateNews:
    """A notification the gate queued in a change's transaction: ``queued`` False when the outbox row
    couldn't be added (the event is then emitted after the commit instead)."""

    event: NotificationEvent
    queued: bool

    @property
    def demoted(self) -> bool:
        return self.event.trigger.value == "talon_automation_demoted"


def deliver(news: Iterable[GateNews]) -> None:
    """After the commit: deliver each queued row now (``outbox.kick``), or emit an event the outbox
    couldn't take in the transaction. Never raises."""
    for item in news:
        try:
            if item.queued:
                outbox.kick(item.event)
            else:
                emit(item.event)
        except Exception as e:  # noqa: BLE001 - the outbox's job delivers a queued row anyway
            logger.error(f"Could not deliver a Talon automation notification ({item.event.dedupe_key}): {type(e).__name__}")


async def _queue(session: AsyncSession, event: NotificationEvent) -> GateNews:
    """The event's outbox row in the caller's transaction (it commits, or rolls back, with the change)."""
    return GateNews(event=event, queued=await outbox.enqueue(event, session))


# ── the numbers ───────────────────────────────────────────────────────────────


def wilson(agreed: int, decided: int, z: float = Z) -> Tuple[float, float]:
    """The Wilson score interval of ``agreed / decided``: (0, 1) with no decisions."""
    if decided <= 0:
        return 0.0, 1.0
    p = agreed / decided
    denominator = 1 + z * z / decided
    centre = p + z * z / (2 * decided)
    spread = z * math.sqrt(p * (1 - p) / decided + z * z / (4 * decided * decided))
    return max(0.0, (centre - spread) / denominator), min(1.0, (centre + spread) / denominator)


def agreements_needed(agreed: int, decided: int, floor: float) -> Optional[int]:
    """How many further agreeing decisions, with none against, bring the lower bound to ``floor``
    (0 when it is there already; None past ``MAX_NEEDED``)."""
    for more in range(MAX_NEEDED + 1):
        if wilson(agreed + more, decided + more)[0] >= floor:
            return more
    return None


# ── the evidence ──────────────────────────────────────────────────────────────


def _epoch(model: Optional[str]) -> Any:
    """Rows of runs on the current model; before any model was seen, rows that named none."""
    return TalonAutomationStart.model == model if model is not None else TalonAutomationStart.model.is_(None)


def _cards(customer_code: str, level: int, model: Optional[str], now: datetime) -> Tuple[Any, Any, Any]:
    """The customer's investigation cards of the level, mirrored in the window, on the model (its
    conditions), and what makes one an agreement or a disagreement (module docstring)."""
    t = TalonActionRequest
    counted = and_(
        t.job_id.is_not(None),
        t.customer_code == customer_code,
        t.level == level,
        t.created_at >= now - WINDOW,
        t.model == model if model is not None else t.model.is_(None),
    )
    agree = and_(t.decision == "approve", t.state.in_(APPROVED_CARD_STATES))
    disagree = and_(t.decision == "deny", t.state == "denied", t.deny_reason.in_(QUALITY_REASONS))
    return counted, agree, disagree


async def card_evidence(session: AsyncSession, customer_code: str, level: int, model: Optional[str], now: datetime) -> Tuple[int, int]:
    """(agreed, decided) among the customer's investigation cards of the level."""
    counted, agree, disagree = _cards(customer_code, level, model, now)

    async def count(condition: Any) -> int:
        return int((await session.execute(select(func.count()).select_from(TalonActionRequest).where(counted, condition))).scalar_one())

    agreed = await count(agree)
    return agreed, agreed + await count(disagree)


async def evidence(session: AsyncSession, customer_code: str, level: int, model: Optional[str], now: datetime) -> Tuple[int, int]:
    """(agreed, decided) for the customer's level (module docstring): judged starts and dry runs,
    and decided investigation cards."""
    card_agreed, card_decided = await card_evidence(session, customer_code, level, model, now)
    rows = (
        await session.execute(
            select(TalonAutomationStart.judgment, func.count())
            .where(
                TalonAutomationStart.customer_code == customer_code,
                TalonAutomationStart.level == level,
                TalonAutomationStart.judgment.in_(JUDGMENTS),
                or_(TalonAutomationStart.judgment_reason.is_(None), TalonAutomationStart.judgment_reason.notin_(NEUTRAL_REASONS)),
                TalonAutomationStart.created_at >= now - WINDOW,
                _epoch(model),
            )
            .group_by(TalonAutomationStart.judgment),
        )
    ).all()
    counts = {judgment: int(count) for judgment, count in rows}
    agreed = counts.get("agree", 0)
    return agreed + card_agreed, agreed + counts.get("disagree", 0) + card_decided


async def marks(session: AsyncSession, customer_code: str, level: int, model: Optional[str], now: datetime) -> int:
    """ "Should not have run" marks on the level's ``auto`` starts, judged in the last 30 days."""
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(TalonAutomationStart)
                .where(
                    TalonAutomationStart.customer_code == customer_code,
                    TalonAutomationStart.level == level,
                    TalonAutomationStart.mode == "auto",
                    TalonAutomationStart.judgment == "disagree",
                    TalonAutomationStart.judgment_reason.in_(QUALITY_REASONS),
                    TalonAutomationStart.judged_at >= now - MARK_WINDOW,
                    _epoch(model),
                ),
            )
        ).scalar_one(),
    )


def is_judgeable(row: TalonAutomationStart) -> bool:
    """A dry run of a classified level, or a start that started or may have."""
    if row.level is None:
        return False
    return row.mode == "shadow" or (row.mode == "auto" and row.verdict in JUDGEABLE_START_VERDICTS)


# ── a level's state ───────────────────────────────────────────────────────────


def _entry(row: Optional[TalonAutomationPolicy], level: int) -> Dict[str, Any]:
    gate = row.gate if row is not None and isinstance(row.gate, dict) else {}
    entry = gate.get(str(level))
    return dict(entry) if isinstance(entry, dict) else {}


def state_for(row: Optional[TalonAutomationPolicy], level: int, earned: bool) -> str:
    target = row.target_mode(level) if row is not None else "off"
    if target != "auto":
        return "not_auto"
    entry = _entry(row, level)
    if row.mode(level) == "auto":
        return "override" if entry.get("override") else "auto"
    if entry.get("demoted"):
        return "demoted"
    return "earned" if earned else "unearned"


def _when(value: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


async def level_gate(
    session: AsyncSession,
    row: Optional[TalonAutomationPolicy],
    customer_code: str,
    level: int,
    model: Optional[str],
    now: Optional[datetime] = None,
) -> TalonAutomationLevelGate:
    """One gated level's state, with its evidence counted now."""
    now = now or utcnow()
    agreed, decided = await evidence(session, customer_code, level, model, now)
    lower, upper = wilson(agreed, decided)
    floor = FLOORS[level]
    entry = _entry(row, level)
    override, demoted = entry.get("override") or {}, entry.get("demoted") or {}
    return TalonAutomationLevelGate(
        level=level,
        target_mode=row.target_mode(level) if row is not None else "off",
        effective_mode=row.mode(level) if row is not None else "off",
        state=state_for(row, level, lower >= floor),
        floor=floor,
        agreed=agreed,
        decided=decided,
        lower_bound=round(lower, 4),
        upper_bound=round(upper, 4),
        earned=lower >= floor,
        agreements_needed=agreements_needed(agreed, decided, floor),
        should_not_have_run_marks=await marks(session, customer_code, level, model, now),
        marks_to_demote=MARKS_TO_DEMOTE[level],
        override_by_username=override.get("username"),
        override_at=_when(override.get("at")),
        demoted_at=_when(demoted.get("at")),
        demoted_code=demoted.get("code"),
        demoted_reason=demoted.get("reason"),
    )


# ── changes to a policy row ───────────────────────────────────────────────────


def _set_entry(row: TalonAutomationPolicy, level: int, entry: Dict[str, Any]) -> None:
    """Replace the level's gate entry (a new dict, so the JSON column is seen as changed)."""
    gate = dict(row.gate) if isinstance(row.gate, dict) else {}
    if entry:
        gate[str(level)] = entry
    else:
        gate.pop(str(level), None)
    row.gate = gate or None


def apply_targets(row: TalonAutomationPolicy, modes: Mapping[int, str]) -> None:
    """The policy ``PUT`` at levels 2-4: the admin's choice is the target. A target other than
    ``auto`` is the effective mode too, and clears the level's gate entry. A target of ``auto`` keeps
    a level already on ``auto`` (earned or overridden) on it, and runs any other as ``propose`` until
    an admin promotes it (``promote``)."""
    for level in GATED_LEVELS:
        target = modes[level]
        setattr(row, f"level_{level}_target_mode", target)
        if target != "auto":
            setattr(row, f"level_{level}_mode", target)
            _set_entry(row, level, {})
        elif row.mode(level) != "auto":
            setattr(row, f"level_{level}_mode", "propose")


def promote(row: TalonAutomationPolicy, level: int, user: Any, *, override: bool, now: datetime) -> None:
    """Turn ``auto`` on for the level: on evidence, or with the admin's override recorded. Its demotion
    and its "earned" marker go: a later demotion or a new "earned" is news again."""
    entry = _entry(row, level)
    entry.pop("demoted", None)
    entry.pop("earned", None)
    if override:
        entry["override"] = {"user_id": getattr(user, "id", None), "username": getattr(user, "username", None), "at": now.isoformat()}
    else:
        entry.pop("override", None)
    _set_entry(row, level, entry)
    setattr(row, f"level_{level}_mode", "auto")


def _gate_audit_row(
    *,
    customer_code: Optional[str],
    entity_type: str,
    entity_id: str,
    old_value: Dict[str, Any],
    new_value: Dict[str, Any],
    details: str,
) -> AuditLog:
    return AuditLog(
        action=AuditAction.TALON_AUTOMATION_POLICY_UPDATE.value,
        actor_user_id=None,
        actor_username=GATE_ACTOR,
        customer_code=customer_code,
        entity_type=entity_type,
        entity_id=entity_id,
        result=AuditResult.SUCCESS.value,
        old_value=old_value,
        new_value=new_value,
        source_ip=None,
        details=details,
    )


async def demote(
    session: AsyncSession,
    row: TalonAutomationPolicy,
    level: int,
    code: str,
    reason: str,
    now: datetime,
    model: Optional[str] = None,
) -> Optional[GateNews]:
    """Lower the level from ``auto`` to ``propose`` (nothing if it isn't on ``auto``), keep the
    target, record why, bump the version, and add the audit row and the ``talon_automation_demoted``
    notification to ``session``. The caller commits, then ``deliver``s.

    A level its marks demoted can still meet its floor (two marks at level 2 among thirty agreements):
    its ``earned`` mark is then set here, so the demotion isn't followed by an "earned" notification
    for the same evidence. Earning it again after losing it is news again (``refresh_earned``)."""
    if level not in GATED_LEVELS or row.mode(level) != "auto":
        return None
    agreed, decided = await evidence(session, row.customer_code, level, model, now)
    lower, upper = wilson(agreed, decided)
    entry = _entry(row, level)
    had_override = bool(entry.pop("override", None))
    entry.pop("earned", None)
    entry["demoted"] = {"at": now.isoformat(), "code": code, "reason": reason, "model": model}
    if lower >= FLOORS[level]:
        start_id, card_id = await _newest_evidence(session, row.customer_code, level, model, now)
        entry["earned"] = {"at": now.isoformat(), "agreed": agreed, "decided": decided, "start_id": start_id, "model": model}
        if card_id is not None:
            entry["earned"]["card_id"] = card_id
    _set_entry(row, level, entry)
    old_version = row.version or 0
    setattr(row, f"level_{level}_mode", "propose")
    row.version = old_version + 1
    row.updated_by_user_id, row.updated_by_username, row.updated_at = None, GATE_ACTOR, now
    session.add(
        _gate_audit_row(
            customer_code=row.customer_code,
            entity_type="talon_automation_policy",
            entity_id=row.customer_code,
            old_value={f"level_{level}_mode": "auto", "override": had_override, "version": old_version},
            new_value={f"level_{level}_mode": "propose", "demoted_code": code, "model": model, "version": row.version},
            details=f"Level {level} of {row.customer_code}'s Talon automation demoted from auto to propose: {reason}",
        ),
    )
    logger.warning(f"Talon automation level {level} for {row.customer_code} demoted from auto to propose ({code}): {reason}")
    event = talon_automation_event(
        earned=False,
        customer_code=row.customer_code,
        level=level,
        entity_id=row.version,
        reason=reason,
        code=code,
        agreed=agreed,
        decided=decided,
        lower_bound=lower,
        upper_bound=upper,
        floor=FLOORS[level],
        model=model,
        policy_version=row.version,
        target_mode=row.target_mode(level),
        effective_mode="propose",
    )
    return await _queue(session, event)


async def evaluate(session: AsyncSession, row: TalonAutomationPolicy, level: int, model: Optional[str], now: datetime) -> List[GateNews]:
    """Demote a level on ``auto`` whose marks reached ``MARKS_TO_DEMOTE``, or whose upper bound fell
    below its floor from ``MIN_DECIDED_TO_DEMOTE`` decisions. The caller holds the row's lock and commits."""
    if level not in GATED_LEVELS or row.mode(level) != "auto":
        return []
    count = await marks(session, row.customer_code, level, model, now)
    news: Optional[GateNews] = None
    if count >= MARKS_TO_DEMOTE[level]:
        noun = "mark" if count == 1 else "marks"
        news = await demote(
            session,
            row,
            level,
            SHOULD_NOT_HAVE_RUN,
            f"{count} 'should not have run' {noun} in the last 30 days",
            now,
            model,
        )
    else:
        agreed, decided = await evidence(session, row.customer_code, level, model, now)
        upper = wilson(agreed, decided)[1]
        if decided >= MIN_DECIDED_TO_DEMOTE and upper < FLOORS[level]:
            reason = (
                f"{agreed} of {decided} decisions agreed with Talon: the upper bound {upper:.2f} is under the floor {FLOORS[level]:.2f}"
            )
            news = await demote(session, row, level, AGREEMENT_FELL, reason, now, model)
    return [news] if news is not None else []


async def _newest_evidence(
    session: AsyncSession,
    customer_code: str,
    level: int,
    model: Optional[str],
    now: datetime,
) -> Tuple[int, Optional[str]]:
    """The newest judged start (0 for none) and the newest decided card (None for none) that count
    for the level: an "earned" is named by them."""
    counted, agree, disagree = _cards(customer_code, level, model, now)
    card = (
        await session.execute(
            select(TalonActionRequest.id)
            .where(counted, or_(agree, disagree))
            .order_by(TalonActionRequest.decided_at.desc(), TalonActionRequest.id.desc())
            .limit(1),
        )
    ).scalar_one_or_none()
    newest = (
        await session.execute(
            select(func.max(TalonAutomationStart.id)).where(
                TalonAutomationStart.customer_code == customer_code,
                TalonAutomationStart.level == level,
                TalonAutomationStart.judgment.in_(JUDGMENTS),
                TalonAutomationStart.created_at >= now - WINDOW,
                _epoch(model),
            ),
        )
    ).scalar_one()
    return int(newest or 0), card


async def refresh_earned(
    session: AsyncSession,
    row: TalonAutomationPolicy,
    level: int,
    model: Optional[str],
    now: datetime,
) -> List[GateNews]:
    """A level whose target is ``auto`` and that isn't on it: when it is earned and wasn't known to be,
    mark it (``gate[level].earned``) and queue one ``talon_automation_earned``; when it no longer is,
    drop the mark, so earning it again is news again. Any other level keeps no mark. The caller holds
    the row's lock and commits."""
    entry = _entry(row, level)
    if row.target_mode(level) != "auto" or row.mode(level) == "auto":
        if entry.pop("earned", None) is not None:
            _set_entry(row, level, entry)
        return []
    agreed, decided = await evidence(session, row.customer_code, level, model, now)
    lower, upper = wilson(agreed, decided)
    if lower < FLOORS[level]:
        if entry.pop("earned", None) is not None:
            _set_entry(row, level, entry)
        return []
    if entry.get("earned"):
        return []
    start_id, card_id = await _newest_evidence(session, row.customer_code, level, model, now)
    entry["earned"] = {"at": now.isoformat(), "agreed": agreed, "decided": decided, "start_id": start_id, "model": model}
    if card_id is not None:
        entry["earned"]["card_id"] = card_id
    _set_entry(row, level, entry)
    reason = f"{agreed} of {decided} decisions agreed with Talon"
    event = talon_automation_event(
        earned=True,
        customer_code=row.customer_code,
        level=level,
        entity_id=start_id,
        card_id=card_id,
        reason=reason,
        code=None,
        agreed=agreed,
        decided=decided,
        lower_bound=lower,
        upper_bound=upper,
        floor=FLOORS[level],
        model=model,
        policy_version=row.version or 0,
        target_mode="auto",
        effective_mode=row.mode(level),
    )
    logger.info(f"Talon automation level {level} for {row.customer_code} has earned auto: {reason}")
    return [await _queue(session, event)]


async def review_level(
    session: AsyncSession,
    row: TalonAutomationPolicy,
    level: int,
    model: Optional[str],
    now: datetime,
) -> List[GateNews]:
    """Every rule for one level, as a judgment or the sweep leaves it: demotion, then the "earned" mark."""
    news = await evaluate(session, row, level, model, now)
    return news + await refresh_earned(session, row, level, model, now)


# ── the investigation model ───────────────────────────────────────────────────


async def current_model(session: AsyncSession) -> Optional[str]:
    row = await settings_row(session)
    return row.automation_model if row is not None else None


async def observe_model(model: Optional[str], *, required: bool) -> None:
    """Record the model a start or dry run named (D104 g), in a session of its own. The first model
    seen starts the epoch; another one starts a new epoch and demotes every level 2-4 on ``auto``,
    for every customer, in the same transaction (the settings row locked first, then the policy rows
    in order, so concurrent starts can't race it), each demotion's notification with it. Nothing for
    a request that names no model.

    ``required`` (a start or dry run of a gated level): a failure is a fixed 500, so a level-2-4
    action never runs before a model change is recorded. Otherwise a failure is logged only (level 1
    doesn't depend on the epoch)."""
    if not model:
        return
    news: List[GateNews] = []
    try:
        async with talon_triggers.new_session() as session:
            row = await settings_row(session)
            if row is None or row.automation_model == model:
                return
            query = select(TalonConnectorSettings).where(TalonConnectorSettings.connector_name == TALON_CONNECTOR).with_for_update()
            row = (await session.execute(query)).scalars().first()
            if row is None or row.automation_model == model:
                await session.rollback()
                return
            previous, now = row.automation_model, utcnow()
            row.automation_model, row.automation_model_since = model, now
            session.add(
                _gate_audit_row(
                    customer_code=None,
                    entity_type="connector",
                    entity_id=TALON_CONNECTOR,
                    old_value={"automation_model": previous},
                    new_value={"automation_model": model},
                    details=(
                        f"Talon's investigation model is now {model}" + (f" (was {previous})" if previous else " (the first one seen)")
                    ),
                ),
            )
            if previous is not None:
                policies = (
                    (await session.execute(select(TalonAutomationPolicy).order_by(TalonAutomationPolicy.customer_code).with_for_update()))
                    .scalars()
                    .all()
                )
                reason = f"the investigation model changed from {previous} to {model}"
                for policy in policies:
                    for level in GATED_LEVELS:
                        item = await demote(session, policy, level, MODEL_CHANGED, reason, now, model)
                        if item is not None:
                            news.append(item)
            await session.commit()
    except Exception as e:  # noqa: BLE001 - a gated level's action never runs on an unrecorded model change
        logger.error(f"Could not record Talon's investigation model: {type(e).__name__}")
        if required:
            raise HTTPException(status_code=500, detail=MODEL_UNRECORDED) from None
        return
    deliver(news)


# ── the sweep ─────────────────────────────────────────────────────────────────


def _needs_review() -> Any:
    """Rows with a gated level on, or aiming at, ``auto``: the only levels the gate changes or marks.
    (Not ``gate IS NOT NULL``: the JSON column stores an empty gate as JSON ``null``, which isn't SQL
    NULL, and a target other than ``auto`` clears its level's entry anyway.)"""
    columns = []
    for level in GATED_LEVELS:
        columns += [
            getattr(TalonAutomationPolicy, f"level_{level}_mode") == "auto",
            getattr(TalonAutomationPolicy, f"level_{level}_target_mode") == "auto",
        ]
    return or_(*columns)


async def _review_customer(customer_code: str) -> List[GateNews]:
    """One customer's gated levels, under its row's lock, in a transaction of its own."""
    async with talon_triggers.new_session() as session:
        query = select(TalonAutomationPolicy).where(TalonAutomationPolicy.customer_code == customer_code).with_for_update()
        row = (await session.execute(query)).scalars().first()
        if not isinstance(row, TalonAutomationPolicy) or row.customer_code != customer_code:
            await session.rollback()
            return []
        model, now = await current_model(session), utcnow()
        before = (row.version, row.gate)
        news: List[GateNews] = []
        for level in GATED_LEVELS:
            news += await review_level(session, row, level, model, now)
        if news or (row.version, row.gate) != before:
            await session.commit()
        else:
            await session.rollback()
    deliver(news)
    return news


async def review_customer(customer_code: str) -> List[GateNews]:
    """One customer's gated levels reviewed now (``_review_customer``), as the sweep would later: after a
    person decided an investigation's card (``talon_job_cards.review_after_decision``)."""
    return await _review_customer(customer_code)


async def sweep() -> Dict[str, int]:
    """Review every customer with a gated level on, or aiming at, ``auto`` (module docstring). Nothing
    while the "Talon v2" setting is off. One customer's failure is logged and the rest go on."""
    counts = {"customers": 0, "demoted": 0, "earned": 0, "failed": 0}
    async with talon_triggers.new_session() as session:
        settings = await settings_row(session)
        if settings is None or not settings.v2_enabled:
            return counts
        codes = (
            (
                await session.execute(
                    select(TalonAutomationPolicy.customer_code).where(_needs_review()).order_by(TalonAutomationPolicy.customer_code),
                )
            )
            .scalars()
            .all()
        )
    for code in codes:
        counts["customers"] += 1
        try:
            news = await _review_customer(code)
        except Exception as e:  # noqa: BLE001 - the next customer, and the next sweep, go on
            counts["failed"] += 1
            logger.error(f"Talon automation sweep: could not review {code}: {type(e).__name__}")
            continue
        counts["demoted"] += sum(1 for item in news if item.demoted)
        counts["earned"] += sum(1 for item in news if not item.demoted)
    return counts


def gated(levels: Iterable[Optional[int]]) -> bool:
    return any(level in GATED_LEVELS for level in levels)
