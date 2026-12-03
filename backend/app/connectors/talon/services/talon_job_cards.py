"""An automatic investigation's cards in CoPilot (talon-analyst plan AP-5; SPEC D85 e, D104, D106).

When an automatic investigation calls a collection at a level that is effectively ``propose``,
talon-analyst records a **card**: an action proposal shaped like chat's ``collect_artifact``, bound to
the investigation's job instead of a chat thread, requested by ``talon-investigation`` (no person),
with the job's alert, the automation level and the investigation model at its top. Nothing runs until
a D47 approver (an admin, or a responder with the customer and the alert) approves it; CoPilot then
runs it as it runs an approved chat collection, held to the level's own policy as well. Approving or
denying it is the agreement gate's evidence (D104), as a judgment of an automated start is.

**The read** (``read_job``). When talon-analyst marks a job completed or failed (``PATCH
/api/ai_analyst/jobs/{id}``), CoPilot reads the job's cards once, detached from that request
(``read_later``), with ``identity.job_mirror_identity``: ``GET /v2/jobs/{job_id}/actions``. Only while
"Talon v2" and the automation switch are both on: otherwise nothing is asked and nothing recorded. The
job's ``talon_job_card_read`` row makes it one read: whoever inserts it reads (a job marked ended
again after its read, by talon-analyst or a person, is read again). A read with no usable answer is
``failed`` and tried again (1 minute, doubling, at most every 30 minutes) by the catch-up job
(``run_catch_up``, ``invoke_talon_job_card_reads``), which also reads an ended job whose read the hook
missed (after ``GRACE``, within ``CARD_TTL``), takes over a read left ``reading`` (``STALE_READ``), and
abandons one still failing once the job's cards would have expired (``CARD_TTL``). talon-analyst's 404
is no cards (a job it doesn't know, or a talon-analyst without cards).

Every lifetime counts from the job's ``created_at`` (CoPilot's clock when the job was created), never
its ``completed_at``, which every PATCH to an ended status sets again: a job older than ``CARD_TTL`` is
never read (its cards have expired), however recently someone marked it ended.

**The answer** must name CoPilot's own job, customer and alert. **Each new card is bound** (``bind``)
before it is mirrored, else refused: logged, never mirrored, so never shown, decided or counted.
1. It is this job's, of the job's customer and alert (the alert's own customer the job's too), and
   requested by the investigation.
2. It is a collection CoPilot can run (``talon_action_execution.plan_for``: the record's host and
   client, a catalogue artifact at its pins), which CoPilot classifies at the level talon-analyst says,
   a startable one (``talon_automation.classify``, ``STARTABLE_LEVELS``).
3. The switch is on and the customer's policy has that level on ``propose`` or ``auto``
   (talon-analyst turns an ``auto`` call it downgrades into a card).
4. Its host is on exactly one ``agents`` row, with the card's client, in the root org (no lock here:
   the approval locks the host and checks it again).
5. CoPilot's own trigger record binds it (``talon_triggers.check`` ``as_of`` the job's ``created_at``):
   the alert's newest send before the job began, within 2 hours of it, from the pipeline or an analyst
   (never the portal, a replay or the Talon service account), of the alert's customer, with the host
   among the alert's assets as sent.
A card already mirrored is refreshed as any record is (a changed proposal is refused there). When the
cards a read newly mirrors name one investigation model and talon-analyst proposed every one of them in
the last ``MODEL_FRESH`` (their ``created_at``), the read records that model
(``talon_automation_gate.observe_model``), as a start does, so a card's decision counts in the epoch it
was proposed in; re-marking an old job ended never brings its model back.

**Approving one** (``talon_actions.decide``) is approving a chat collection plus:
- D47 sees the card's alert too (``talon_action_execution.check_d47``: the approver's customer and tags);
- before the claim (``check_before_claim``: a fixed 409, the card stays pending) and again after it,
  under the host's lock (``recheck``: the card ends ``failed``, nothing run): the switch on, the level
  on ``propose`` or ``auto``, CoPilot's classification still the card's level, and the level's own
  policy as an automated start meets it: level 1's allowlist and pins (``auto_run_violation``), level
  2's customer list, deployment approval and pins (``level_2_violation``), and either level's
  definition pin;
- the run gets ``collect_start_limits`` and an audit event naming the alert, the job and the card
  (``bound_plan``). No cap and no trigger window apply: a person approved this one.
**Denying one** needs a reason from the gate's list (``ActionDenyBody``).

**The notifications** (talon-analyst AP-5-6, ``talon_card_notices``): the insert that mirrors a card
still pending queues its ``talon_card_waiting``; each catch-up tick ends with the reminders
(``remind_expiring``), one ``talon_card_expiring`` per card still pending in the last quarter of its
lifetime, before its ``expires_at``. Both for the SOC's internal routes only.

**The gate** (``talon_automation_gate.evidence``) counts the customer's cards of a level, mirrored in
its window, on the current model: an approval (claimed, whatever the run did) agrees, a denial with a
quality reason disagrees; a neutral reason, an expiry or a refusal counts neither way. After a person
decides a card of a gated level, the customer's gated levels are reviewed at once
(``review_after_decision``), as after a judgment.
"""
import json
import time
from dataclasses import dataclass
from dataclasses import replace
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from fastapi import HTTPException
from loguru import logger
from sqlalchemy import and_
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.talon.models.talon_v2 import GATED_LEVELS
from app.connectors.talon.models.talon_v2 import TalonActionRequest
from app.connectors.talon.models.talon_v2 import TalonAutomationPolicy
from app.connectors.talon.models.talon_v2 import TalonConnectorSettings
from app.connectors.talon.models.talon_v2 import TalonJobCardRead
from app.connectors.talon.schema.talon_actions import TalonActionBody
from app.connectors.talon.services import talon_action_execution as execution
from app.connectors.talon.services import talon_action_sync as sync
from app.connectors.talon.services import talon_automation as automation
from app.connectors.talon.services import talon_automation_gate as gate
from app.connectors.talon.services import talon_card_notices as notices
from app.connectors.talon.services import talon_collections as collections
from app.connectors.talon.services import talon_triggers
from app.connectors.talon.services.identity import is_talon_customer_code
from app.connectors.talon.services.identity import job_mirror_identity
from app.connectors.talon.services.talon_service_account import settings_row
from app.connectors.talon.utils.v2_client import v2_request
from app.connectors.velociraptor.services.talon_catalogue import auto_run_violation
from app.connectors.velociraptor.services.talon_catalogue import level_2_violation
from app.connectors.velociraptor.utils.validation import validate_hostname
from app.db.universal_models import Agents
from app.db.universal_models import AiAnalystJob
from app.incidents.models import Alert
from app.time_utils import to_naive_utc

#: A card's requester (talon-analyst ``talon.actions.INVESTIGATION_REQUESTER``): no CoPilot user id.
REQUESTER = "talon-investigation"
#: What an investigation proposes (levels 1-2's collections; AP-7's commands aren't startable yet).
CARD_ACTIONS = frozenset({"collect_artifact"})
#: The modes a level must have for its cards to be shown and run: ``propose``, or ``auto`` (a call
#: talon-analyst downgraded, injection included, becomes a card).
CARD_MODES = frozenset({"propose", "auto"})
#: ``ai_analyst_job.status`` once talon-analyst has finished with the job.
ENDED = ("completed", "failed")
#: A read with no usable answer is tried again after a minute, doubling, at most every 30 minutes.
FIRST_RETRY = timedelta(minutes=1)
LAST_RETRY = timedelta(minutes=30)
#: talon-analyst's card lifetime (``TALON_INVESTIGATION_ACTION_TTL_HOURS``, 24 by default): a read
#: still failing this long after the job ended is abandoned, and the catch-up looks no further back.
CARD_TTL = timedelta(hours=24)
#: The catch-up leaves an ended job this long to the hook first.
GRACE = timedelta(minutes=2)
#: A ``reading`` row untouched this long belongs to a reader that is gone.
STALE_READ = timedelta(minutes=15)
#: Only cards talon-analyst proposed this recently name the current investigation model.
MODEL_FRESH = talon_triggers.WINDOW
#: Reads per catch-up tick, of each kind, and the tick's own deadline.
BATCH = 50
TICK_SECONDS = 100
#: Cards mirrored from one job at most (talon-analyst's per-run cap is far lower).
CARDS_MAX = 50

# Why an approval of a card can't run (CoPilot's fixed words): ``not run: <text>`` in a 409 before the
# claim, the re-check's reason after it.
AUTOMATION_OFF = "automated endpoint actions are turned off in CoPilot (Talon settings, automation)"
NO_POLICY = "this customer has no automation policy in CoPilot, so every level is off"
LEVEL_OFF = "the customer's automation policy has this level neither on propose nor on auto"
LEVEL_CHANGED = "CoPilot classifies this collection at another automation level than the proposal's"
NOT_ALLOWED = "the artifact isn't on the Talon collection allowlist in CoPilot (Talon v2 settings, collections)"
NOT_ON_LIST = "the artifact isn't on the customer's level-2 list in its automation policy"
NOT_APPROVED = "the artifact isn't approved for automation level 2 in CoPilot (Talon v2 settings, collections)"
NOT_PINNED = "the parameters aren't exactly the artifact's pinned values"
DEFINITION_CHANGED = (
    "the artifact's Velociraptor definition changed since an admin approved it; an admin must review it and save the Talon "
    "collection setting again"
)
DEFINITIONS_UNREADABLE = "Velociraptor's artifact definitions could not be read; try again"
REASON_REQUIRED = "Denying an investigation's proposal needs a reason from the list"


def _int(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _job_id_ok(job_id: Any) -> bool:
    """talon-analyst's job id form, never a path's dot segment (``.``, ``..``)."""
    return isinstance(job_id, str) and bool(sync.JOB_ID.fullmatch(job_id)) and set(job_id) != {"."}


# ── approving one ─────────────────────────────────────────────────────────────


def policy_refusal(
    settings: Optional[TalonConnectorSettings],
    policy: Optional[TalonAutomationPolicy],
    row: TalonActionRequest,
    plan: execution.Plan,
) -> Optional[str]:
    """Why CoPilot's current settings and the customer's policy don't let this card run (module
    docstring), the definition pin aside; None when they do."""
    if settings is None or not settings.automation_enabled:
        return AUTOMATION_OFF
    if policy is None:
        return NO_POLICY
    artifact = plan.artifact_name or ""
    level = automation.classify(artifact)
    if level is None or level != row.level or level not in automation.STARTABLE_LEVELS:
        return LEVEL_CHANGED
    if policy.mode(level) not in CARD_MODES:
        return LEVEL_OFF
    if level == 1:
        allowed = collections.allowed_artifacts(settings)
        if allowed is None or artifact not in allowed:
            return NOT_ALLOWED
        return NOT_PINNED if auto_run_violation(artifact, plan.parameters, allowed) is not None else None
    if artifact not in (policy.level_2_artifacts or []):
        return NOT_ON_LIST
    approved = automation.level_2_approved(settings)
    if approved is None or artifact not in approved:
        return NOT_APPROVED
    return NOT_PINNED if level_2_violation(artifact, plan.parameters) is not None else None


async def definition_refusal(settings: Optional[TalonConnectorSettings], artifact: str, level: int) -> Optional[str]:
    """The level's definition pin (``talon_collections.check_definition_pin``'s rule): the artifact's
    and its dependencies' definitions exactly the ones an admin saved."""
    pins = (settings.collect_definition_hashes if level == 1 else settings.level_2_definition_hashes) if settings is not None else None
    stored = (pins or {}).get(artifact)
    try:
        current = await collections.current_hashes(artifact)
    except HTTPException as e:
        logger.error(f"Talon card approval: the definitions of {artifact} could not be read (HTTP {e.status_code})")
        return DEFINITIONS_UNREADABLE
    return DEFINITION_CHANGED if not stored or current != stored else None


async def _refusal(row: TalonActionRequest, plan: execution.Plan, session: AsyncSession) -> Optional[str]:
    settings = await settings_row(session)
    policy = await automation.policy_row(session, row.customer_code)
    refused = policy_refusal(settings, policy, row, plan)
    if refused is None:
        refused = await definition_refusal(settings, plan.artifact_name or "", row.level)
    return refused


async def check_before_claim(row: TalonActionRequest, plan: execution.Plan, session: AsyncSession) -> None:
    """A fixed 409 (``not run: …``) unless the card may run now; nothing is claimed, it stays pending."""
    refused = await _refusal(row, plan, session)
    if refused is not None:
        logger.warning(f"Talon v2 action {row.id}: an investigation's card can't run now: {refused}")
        raise HTTPException(status_code=409, detail=f"not run: {refused}")


async def recheck(row: TalonActionRequest, plan: execution.Plan, session: AsyncSession) -> None:
    """``check_before_claim``'s checks again, just before the run, in its transaction (after the host's
    lock): ``RecheckFailed`` with the reason, and nothing runs."""
    refused = await _refusal(row, plan, session)
    if refused is not None:
        raise execution.RecheckFailed(refused)


def bound_plan(row: TalonActionRequest, plan: execution.Plan) -> execution.Plan:
    """The card's run: an approved collection with the automated starts' resource limits, its audit
    event naming the alert, the job and the card."""
    return replace(
        plan,
        limits=collections.collect_start_limits(),
        audit_values={"alert_id": row.alert_id, "job_id": row.job_id, "talon_action_id": row.id, "automation_level": row.level},
    )


async def review_after_decision(row: Optional[TalonActionRequest]) -> None:
    """After a person decided a card of a gated level: the customer's gated levels reviewed now
    (demotion, the "earned" mark), as after a judgment (the sweep would find it later). Never raises."""
    if row is None or row.job_id is None or row.level not in GATED_LEVELS:
        return
    try:
        await gate.review_customer(row.customer_code)
    except Exception as e:  # noqa: BLE001 - the sweep reviews it anyway
        logger.error(f"Talon v2 action {row.id}: reviewing the agreement gate after the decision failed: {type(e).__name__}")


# ── reading a job's cards ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class EndedJob:
    """CoPilot's own row of a job talon-analyst has finished: what the read and the binding trust."""

    id: str
    alert_id: int
    customer_code: str
    created_at: datetime
    completed_at: Optional[datetime]


async def _enabled(session: AsyncSession) -> bool:
    row = await settings_row(session)
    return bool(row is not None and row.v2_enabled and row.automation_enabled)


async def _ended_job(session: AsyncSession, job_id: str) -> Optional[EndedJob]:
    job = await session.get(AiAnalystJob, job_id)
    # MySQL compares the key case-insensitively: the job is exactly this id's.
    if not isinstance(job, AiAnalystJob) or job.id != job_id or job.status not in ENDED:
        return None
    return EndedJob(job.id, job.alert_id, job.customer_code, job.created_at, job.completed_at)


def _expired(job: EndedJob, now: datetime) -> bool:
    """Whether the job's cards would all have expired: ``CARD_TTL`` after the job was created (a card
    is proposed during the run, so never before it), by CoPilot's clock. Never ``completed_at``, which
    a PATCH sets again."""
    return now >= job.created_at + CARD_TTL


def fresh_model(cards: List[TalonActionBody], now: datetime) -> Optional[str]:
    """The investigation model newly mirrored ``cards`` name, when they name exactly one and
    talon-analyst proposed every card naming it within ``MODEL_FRESH`` (its ``created_at``); else None.
    Never the job's ``completed_at``, which any PATCH to an ended status sets again."""
    named = [card for card in cards if card.model is not None]
    if len({card.model for card in named}) != 1:
        return None
    for card in named:
        proposed = to_naive_utc(card.created_at)
        if proposed is None or proposed < now - MODEL_FRESH:
            return None
    return named[0].model


def backoff(attempts: int) -> timedelta:
    """1 minute after the first failed read, doubling, at most ``LAST_RETRY``."""
    return min(FIRST_RETRY * (2 ** max(0, min(attempts, 16) - 1)), LAST_RETRY)


async def _claim(job: EndedJob, now: datetime, *, retry: bool) -> bool:
    """Take the job's read: a new row (``reading``); a ``done`` or ``abandoned`` read older than the
    job's end (it was marked ended again since); or with ``retry`` a ``failed`` row that is due or a
    ``reading`` row left stale. Whether this reader has it."""
    t = TalonJobCardRead
    async with sync.new_session() as session:
        if await session.get(t, job.id) is None:
            session.add(t(job_id=job.id, state="reading", attempts=1, created_at=now, updated_at=now))
            try:
                await session.commit()
                return True
            except IntegrityError:  # another reader inserted it first
                await session.rollback()
        else:
            await session.rollback()
        claimable = []
        if job.completed_at is not None:
            claimable += [
                and_(t.state == "done", t.read_at < job.completed_at),
                and_(t.state == "abandoned", t.updated_at < job.completed_at),
            ]
        if retry:
            claimable += [and_(t.state == "failed", t.next_attempt_at <= now), and_(t.state == "reading", t.updated_at < now - STALE_READ)]
        if not claimable:
            return False
        result = await session.execute(
            update(t)
            .where(t.job_id == job.id, or_(*claimable))
            .values(state="reading", attempts=t.attempts + 1, next_attempt_at=None, updated_at=now),
        )
        await session.commit()
        return result.rowcount == 1


async def _abandon(job_id: str, now: datetime, error: str) -> None:
    t = TalonJobCardRead
    async with sync.new_session() as session:
        await session.execute(
            update(t)
            .where(t.job_id == job_id, t.state.in_(("failed", "reading")))
            .values(state="abandoned", next_attempt_at=None, last_error=error[:255], updated_at=now),
        )
        await session.commit()


async def _settle(job: EndedJob, outcome: str, cards: int, refused: int, error: Optional[str], now: datetime) -> str:
    """Record the read's outcome on its row (only while this reader holds it): ``done``; or ``failed``
    with its next attempt, ``abandoned`` when the job's cards would have expired by then."""
    t = TalonJobCardRead
    async with sync.new_session() as session:
        row = await session.get(t, job.id)
        if outcome == "done":
            state = "done"
            values: Dict[str, Any] = {"cards": cards, "refused": refused, "read_at": now, "next_attempt_at": None}
        else:
            attempts = row.attempts if row is not None else 1
            due = now + backoff(attempts)
            state = "abandoned" if _expired(job, due) else "failed"
            values = {"next_attempt_at": None if state == "abandoned" else due}
        await session.execute(
            update(t)
            .where(t.job_id == job.id, t.state == "reading")
            .values(state=state, last_error=error[:255] if error else None, updated_at=now, **values),
        )
        await session.commit()
    if state != "done":
        logger.warning(f"Talon job {job.id}: its cards could not be read ({error}); {state}")
    elif cards or refused:
        logger.info(f"Talon job {job.id}: {cards} card(s) mirrored, {refused} refused")
    return state


def _items(raw: bytes, job: EndedJob) -> Optional[List[Any]]:
    """The answer's cards, if the answer is CoPilot's own job's (its id, customer and alert)."""
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("actions"), list):
        return None
    if data.get("job_id") != job.id or data.get("customer_code") != job.customer_code or _int(data.get("alert_id")) != job.alert_id:
        return None
    return data["actions"]


async def _host(session: AsyncSession, hostname: str, client: str) -> Optional[Agents]:
    """The host's one ``agents`` row, carrying ``client``, in the root org; None otherwise (no lock)."""
    rows = (await session.execute(select(Agents).where(func.lower(Agents.hostname) == hostname.lower()))).scalars().all()
    if len(rows) != 1:
        return None
    agent = rows[0]
    if execution.canonical_client_id(agent.velociraptor_id) != client or agent.velociraptor_org != collections.ROOT_ORG:
        return None
    return agent


async def bind(body: TalonActionBody, job: EndedJob) -> Optional[str]:
    """Why a card talon-analyst listed for ``job`` can't be mirrored (module docstring, checks 1-5),
    in CoPilot's fixed words; None when it binds."""
    if body.job_id != job.id or body.thread_id is not None:
        return "it is another job's"
    if body.customer_code != job.customer_code:
        return "it is another customer's"
    if _int(body.alert_id) != job.alert_id or _int((body.provenance or {}).get("alert_id")) != job.alert_id:
        return "it is another alert's"
    if body.user_id != REQUESTER:
        return "the investigation didn't request it"
    if body.action not in CARD_ACTIONS:
        return "it isn't an action an investigation proposes"
    transient = TalonActionRequest(
        id=body.id,
        action=body.action,
        customer_code=body.customer_code,
        target=dict(body.target),
        args=dict(body.args),
    )
    try:
        plan = execution.plan_for(transient)
        validate_hostname(plan.hostname)
    except (execution.ProposalShape, HTTPException):
        return "CoPilot can't run it as proposed"
    level = automation.classify(plan.artifact_name or "")
    if level is None or level != body.level or level not in automation.STARTABLE_LEVELS:
        return "CoPilot doesn't classify it at its automation level"
    async with sync.new_session() as session:
        settings = await settings_row(session)
        if settings is None or not settings.automation_enabled:
            return AUTOMATION_OFF
        policy = await automation.policy_row(session, job.customer_code)
        if policy is None or policy.mode(level) not in CARD_MODES:
            return LEVEL_OFF
        alert_customer = (await session.execute(select(Alert.customer_code).where(Alert.id == job.alert_id))).scalars().first()
        if alert_customer != job.customer_code:
            return "the job's alert is another customer's"
        agent = await _host(session, plan.hostname, plan.velociraptor_id)
        if agent is None:
            return "its host is not on exactly one root-org agent carrying its client"
        try:
            await talon_triggers.check(
                session,
                job.alert_id,
                plan.hostname,
                plan.velociraptor_id,
                agent.customer_code,
                as_of=job.created_at,
                what="an investigation's card",
            )
        except HTTPException as e:
            return str(e.detail)
    return None


async def _mirror(item: Any, job: EndedJob) -> Tuple[bool, Optional[TalonActionBody]]:
    """One listed card: refreshed if mirrored already, else bound and mirrored. (mirrored, the card
    when newly mirrored)."""
    try:
        body = sync.parse_item(item)
    except sync.ProposalProblem as e:
        logger.error(f"Talon job {job.id}: a listed card is not a record CoPilot can mirror: {e}")
        return False, None
    async with sync.new_session() as session:
        known = await session.get(TalonActionRequest, body.id) is not None
    if known:
        await sync.store_body(body)  # its proposal never changes: a changed one is refused there
        return True, None
    refused = await bind(body, job)
    if refused is not None:
        logger.warning(f"Talon job {job.id}: card {body.id} not mirrored: {refused}")
        return False, None
    await sync.store_body(body, bound=True)
    return True, body


async def _read(job: EndedJob, now: datetime) -> Tuple[str, int, int, Optional[str]]:
    """Ask talon-analyst for the job's cards and mirror them: (outcome, mirrored, refused, error)."""
    if not is_talon_customer_code(job.customer_code):
        return "done", 0, 0, "the job's customer code is not one talon-analyst accepts"
    answer = await v2_request("GET", f"/v2/jobs/{job.id}/actions", job_mirror_identity(job.customer_code))
    if answer.status == 404:
        return "done", 0, 0, None
    if answer.status is None or not 200 <= answer.status < 300:
        return "failed", 0, 0, f"no usable answer ({answer.status or 'none'})"
    items = _items(answer.body, job)
    if items is None:
        return "failed", 0, 0, "talon-analyst's answer is not this job's cards"
    mirrored, refused = 0, 0
    new: List[TalonActionBody] = []
    if len(items) > CARDS_MAX:
        logger.error(f"Talon job {job.id}: {len(items)} cards listed; only the first {CARDS_MAX} are read")
        refused += len(items) - CARDS_MAX
    for item in items[:CARDS_MAX]:
        ok, card = await _mirror(item, job)
        if ok:
            mirrored += 1
            if card is not None:
                new.append(card)
        else:
            refused += 1
    model = fresh_model(new, now)
    if model is not None:
        # The run's investigation model, as a start or dry run records it (D104 g). Level 1 or 2 alike:
        # a failure is logged only, since nothing runs on it here.
        await gate.observe_model(model, required=False)
    return "done", mirrored, refused, None


async def read_job(job_id: str, *, retry: bool = False, now: Optional[datetime] = None) -> str:
    """One read of an ended job's cards (module docstring). ``retry`` (the catch-up): take over a
    ``failed`` read that is due or a ``reading`` one left stale; without it, only a job never read.
    Returns ``off``, ``skipped``, ``done``, ``failed`` or ``abandoned``."""
    if not _job_id_ok(job_id):
        return "skipped"
    now = now or sync.utcnow()
    async with sync.new_session() as session:
        if not await _enabled(session):
            return "off"
        job = await _ended_job(session, job_id)
    if job is None:
        if retry:
            await _abandon(job_id, now, "the job is gone, or not ended")
        return "skipped"
    if _expired(job, now):
        # However recently it was marked ended: its cards have expired, so nothing is asked.
        if retry:
            await _abandon(job_id, now, "the job's cards have expired")
            return "abandoned"
        return "skipped"
    if not await _claim(job, now, retry=retry):
        return "skipped"
    try:
        outcome, mirrored, refused, error = await _read(job, now)
    except Exception as e:  # noqa: BLE001 - tried again later
        logger.error(f"Talon job {job_id}: reading its cards failed in CoPilot: {type(e).__name__}")
        outcome, mirrored, refused, error = "failed", 0, 0, "the read failed in CoPilot"
    return await _settle(job, outcome, mirrored, refused, error, now)


async def _read_detached(job_id: str) -> None:
    try:
        await read_job(job_id)
    except Exception as e:  # noqa: BLE001 - a detached task: logged, never raised; the catch-up reads it
        logger.error(f"Talon job {job_id}: reading its cards failed: {type(e).__name__}")


def read_later(job_id: str) -> None:
    """The hand-off of ``PATCH /api/ai_analyst/jobs/{id}`` when talon-analyst marks a job completed or
    failed: its cards read detached from the request (held until done). Never raises."""
    if not _job_id_ok(job_id):
        return
    try:
        sync.spawn(_read_detached(job_id))
    except Exception as e:  # noqa: BLE001 - the catch-up reads it
        logger.error(f"Talon job {job_id}: could not start reading its cards: {type(e).__name__}")


async def _reminder_candidates(now: datetime) -> List[TalonActionRequest]:
    """The cards still ``pending``, not reminded and not expired, soonest expiry first."""
    r = TalonActionRequest
    async with sync.new_session() as session:
        return list(
            (
                await session.execute(
                    select(r)
                    .where(r.job_id.is_not(None), r.state == "pending", r.reminded_at.is_(None), r.expires_at > now)
                    .order_by(r.expires_at.asc())
                    .limit(BATCH),
                )
            )
            .scalars()
            .all(),
        )


async def _remind(row: TalonActionRequest, now: datetime) -> bool:
    """One card's reminder: the guarded UPDATE that sets its ``reminded_at`` (only while it is still
    pending, unreminded and unexpired) and its ``talon_card_expiring`` in the same transaction; after
    the commit, delivered. False when the claim found it decided, expired or reminded already (by
    another replica), or there is nothing to name."""
    event = notices.card_event(row, expiring=True, now=now)
    if event is None:
        return False
    r = TalonActionRequest
    async with sync.new_session() as session:
        claimed = await session.execute(
            update(r).where(r.id == row.id, r.state == "pending", r.reminded_at.is_(None), r.expires_at > now).values(reminded_at=now),
        )
        if claimed.rowcount != 1:
            await session.rollback()
            return False
        news = await notices.queue(session, event)
        await session.commit()
    notices.deliver([news])
    return True


async def remind_expiring(now: datetime) -> int:
    """The catch-up's reminders (talon-analyst AP-5-6, ``talon_card_notices``): each card still
    ``pending`` and not reminded, in the last quarter of its lifetime and before its ``expires_at``,
    gets one ``talon_card_expiring`` (``_remind``), so two replicas never both send it. How many were
    queued."""
    reminded = 0
    for row in await _reminder_candidates(now):
        if now < notices.remind_at(row):
            continue
        try:
            reminded += await _remind(row, now)
        except Exception as e:  # noqa: BLE001 - one card must not stop the rest; the next tick tries it again
            logger.error(f"Talon card {row.id}: its reminder failed: {type(e).__name__}")
    return reminded


async def run_catch_up(now: Optional[datetime] = None) -> Dict[str, int]:
    """One tick of ``invoke_talon_job_card_reads`` (module docstring): the reads that are due again,
    then the ended jobs nobody read, then the cards' reminders (``remind_expiring``). Nothing while
    "Talon v2" or the automation switch is off."""
    counts = {"done": 0, "failed": 0, "abandoned": 0, "skipped": 0, "off": 0, "reminded": 0}
    fixed = now
    now = now or sync.utcnow()
    t, job = TalonJobCardRead, AiAnalystJob
    async with sync.new_session() as session:
        if not await _enabled(session):
            return counts
        due = (
            (
                await session.execute(
                    select(t.job_id)
                    .where(
                        or_(
                            and_(t.state == "failed", t.next_attempt_at <= now),
                            and_(t.state == "reading", t.updated_at < now - STALE_READ),
                        ),
                    )
                    .order_by(t.updated_at.asc())
                    .limit(BATCH),
                )
            )
            .scalars()
            .all()
        )
        missed = (
            (
                await session.execute(
                    select(job.id)
                    .where(
                        job.created_at >= now - CARD_TTL,
                        job.status.in_(ENDED),
                        or_(job.completed_at.is_(None), job.completed_at <= now - GRACE),
                        ~select(t.job_id).where(t.job_id == job.id).exists(),
                    )
                    .order_by(job.created_at.desc())
                    .limit(BATCH),
                )
            )
            .scalars()
            .all()
        )
    deadline = time.monotonic() + TICK_SECONDS
    for job_id in list(due) + list(missed):
        if time.monotonic() >= deadline:
            break  # the next tick goes on
        try:
            counts[await read_job(job_id, retry=True, now=now)] += 1
        except Exception as e:  # noqa: BLE001 - one job must not stop the rest
            counts["failed"] += 1
            logger.error(f"Talon job card catch-up: a read failed: {type(e).__name__}")
    try:
        # A clock of its own after the reads, which can take a while: never a reminder after an expiry.
        counts["reminded"] = await remind_expiring(fixed or sync.utcnow())
    except Exception as e:  # noqa: BLE001 - the next tick tries again
        logger.error(f"Talon job card catch-up: the reminders failed: {type(e).__name__}")
    return counts


__all__ = [
    "CARD_ACTIONS",
    "CARD_MODES",
    "CARD_TTL",
    "REASON_REQUIRED",
    "REQUESTER",
    "EndedJob",
    "bind",
    "bound_plan",
    "check_before_claim",
    "definition_refusal",
    "fresh_model",
    "policy_refusal",
    "read_job",
    "read_later",
    "recheck",
    "remind_expiring",
    "review_after_decision",
    "run_catch_up",
]
