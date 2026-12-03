"""Notifications for an automatic investigation's cards (talon-analyst plan AP-5-6; AP-5, SPEC D106;
``services/talon_card_notices.py``, ``event_builders.talon_card_event``, and the cards' paths through
``talon_action_sync.store_body`` and ``talon_job_cards.remind_expiring``).

Pinned here:
- **the event**: CoPilot's mirror of the card only (customer, alert, job, level, host, artifact, model,
  times, fixed words for a downgrade), never the model's reason; a host's invisible characters
  written out; Medium, High for a flagged or unknown downgrade, Medium for a level lowered mid-run;
  ``entity_type`` ``talon_card`` with the alert as its id and the card in its dedupe key; the alert's
  page as its link, and the Approvals tab;
- **waiting**: one per card, queued in the transaction that first mirrors it (an insert that loses the
  race takes its notification with it; a queue failure that aborts the transaction mirrors nothing and
  the read is tried again); kicked after the commit, or emitted when the outbox couldn't take it; none
  for a card the binding refuses, one mirrored already decided or past its expiry, a card read again,
  or a chat proposal;
- **expiring**: one per card still pending in the last quarter of its own lifetime and before its
  expiry, from the catch-up tick (counted; nothing while the switch is off); none for a decided or
  expired card, never twice (a second replica's claim finds it reminded or decided), none for a card
  mirrored already in its last quarter; one card's failure doesn't stop the rest, and it is tried
  again;
- **the triggers**: internal routes only (a customer route can't be saved with them, and one in the
  database never matches); the webhook and the Shuffle envelope get the ``talon_card`` block and
  ``ai_report: null``; the default bodies, the test send and the template preview;
- the migration up and down.

The cards' harness is ``test_talon_job_cards``' (real routers, a real in-memory database, a fake
talon-analyst with an investigation's cards); the routes' is ``test_talon_ops_notifications``' (a
SQLite file, the outbox and the dispatch loop real, the webhook a recorder).

Run with: cd backend && python -m pytest tests/test_talon_card_notifications.py
"""
import asyncio
import json
import os
import unicodedata
import uuid
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import update  # noqa: E402

import app.notifications.services.notifications as svc  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonActionRequest  # noqa: E402
from app.connectors.talon.services import talon_card_notices as notices  # noqa: E402
from app.connectors.talon.services import talon_job_cards as cards  # noqa: E402
from app.db.universal_models import AiAnalystJob  # noqa: E402
from app.db.universal_models import NotificationOutbox  # noqa: E402
from app.notifications.schema.notifications import CARD_TRIGGERS  # noqa: E402
from app.notifications.schema.notifications import (  # noqa: E402
    INTERNAL_ONLY_ROUTE_TRIGGERS,
)
from app.notifications.schema.notifications import INTERNAL_TRIGGERS  # noqa: E402
from app.notifications.schema.notifications import NotificationRouteCreate  # noqa: E402
from app.notifications.services import outbox  # noqa: E402
from app.notifications.services.event_builders import talon_card_event  # noqa: E402
from app.notifications.services.payload_v1 import v1_envelope  # noqa: E402
from tests.test_talon_actions import ACME  # noqa: E402
from tests.test_talon_actions import HOST  # noqa: E402
from tests.test_talon_actions import approve  # noqa: E402
from tests.test_talon_actions import as_user  # noqa: E402
from tests.test_talon_actions import row_of  # noqa: E402
from tests.test_talon_automation_policy import _migration  # noqa: E402
from tests.test_talon_collect_start import (  # noqa: E402,F401 - autouse
    built_in_velociraptor_definitions,
)
from tests.test_talon_collect_start import set_policy  # noqa: E402
from tests.test_talon_job_cards import ALERT  # noqa: E402
from tests.test_talon_job_cards import BINDINGS  # noqa: E402
from tests.test_talon_job_cards import DNS  # noqa: E402
from tests.test_talon_job_cards import JOB  # noqa: E402
from tests.test_talon_job_cards import M5_11A_MIGRATION  # noqa: E402
from tests.test_talon_job_cards import MIGRATION as AP5_MIGRATION  # noqa: E402
from tests.test_talon_job_cards import MODEL  # noqa: E402
from tests.test_talon_job_cards import PSLIST  # noqa: E402
from tests.test_talon_job_cards import TARGET  # noqa: E402
from tests.test_talon_job_cards import add_job  # noqa: E402
from tests.test_talon_job_cards import card_args  # noqa: E402
from tests.test_talon_job_cards import deny_with  # noqa: E402
from tests.test_talon_job_cards import mirrored  # noqa: E402
from tests.test_talon_job_cards import read_and_card  # noqa: E402
from tests.test_talon_job_cards import read_row  # noqa: E402
from tests.test_talon_job_cards import run  # noqa: E402
from tests.test_talon_job_cards import tamper  # noqa: E402
from tests.test_talon_job_cards import utcnow  # noqa: E402
from tests.test_talon_ops_notifications import HOOK  # noqa: E402
from tests.test_talon_ops_notifications import OpsTalon  # noqa: E402
from tests.test_talon_ops_notifications import run as run_routes  # noqa: E402

WAITING, EXPIRING = "talon_card_waiting", "talon_card_expiring"
REMINDER_MIGRATION = AP5_MIGRATION.with_name("d106f2a9c4e1_add_talon_card_reminded_at.py")
REASON = "the process list shows what ran"  # the model's reason on ``CardTalon.card``: never in a notification
PROPOSED = datetime(2026, 12, 3, 9, 0)


def card(**over):
    """A card event with made-up values: a level 2 collection of DNS on WKSTN-014, proposed at 09:00
    UTC and expiring 24 h later, 4 minutes after it was proposed."""
    fields = {
        "expiring": False,
        "card_id": "card-1",
        "customer_code": "ACME",
        "alert_id": 4821,
        "job_id": "copilot-inv-4821-1796290000000",
        "level": 2,
        "artifact": DNS,
        "hostname": "WKSTN-014",
        "model": MODEL,
        "downgrade": None,
        "proposed_at": PROPOSED,
        "expires_at": PROPOSED + timedelta(hours=24),
        "now": PROPOSED + timedelta(minutes=4),
        **over,
    }
    return talon_card_event(**fields)


async def queued(ctx):
    """The outbox's events, decoded, oldest first."""
    async with ctx.db.session() as session:
        rows = (await session.execute(select(NotificationOutbox).order_by(NotificationOutbox.id))).scalars().all()
    return [json.loads(row.event_json) for row in rows]


def keys(events):
    return [e["dedupe_key"] for e in events]


def waiting_key(rid):
    return f"talon_card:waiting:{rid}"


def expiring_key(rid):
    return f"talon_card:expiring:{rid}"


async def pending_card(ctx, *, proposed_ago, lifetime=timedelta(hours=24)):
    """A mirrored card still pending, seeded without a read (so without its "waiting"): proposed
    ``proposed_ago``, expiring ``lifetime`` after that; its id."""
    now = utcnow()
    proposed = now - proposed_ago
    row = TalonActionRequest(
        id=str(uuid.uuid4()),
        job_id=JOB,
        alert_id=ALERT,
        level=2,
        model=MODEL,
        tool_call_id="talon-slot-1",
        customer_code=ACME,
        requester_user_id=cards.REQUESTER,
        action="collect_artifact",
        side_effect="endpoint-action",
        target=dict(TARGET),
        args=card_args(DNS),
        reason=REASON,
        provenance={},
        talon_status="pending",
        talon_created_at=proposed,
        expires_at=proposed + lifetime,
        synced_at=now,
        created_at=now,
        updated_at=now,
        state_changed_at=now,
    )
    async with ctx.db.session() as session:
        session.add(row)
        await session.commit()
    return row.id


# ── the event ─────────────────────────────────────────────────────────────────


def test_the_waiting_event_is_the_mirrors_card_and_links_its_alert(monkeypatch):
    monkeypatch.setenv("COPILOT_URL", "https://copilot.example.com")
    event = card()
    assert event.trigger.value == WAITING and event.severity.value == "Medium" and event.customer_code == "ACME"
    assert event.subject == f"Talon card waiting: {DNS} on WKSTN-014 (ACME, alert 4821)"
    assert event.summary == (
        "The automatic investigation of alert 4821 proposes a level 2 collection. Approve or deny it by 2026-12-04 09:00 UTC."
    )
    # Not an alert event: no AI report is ever attached to it. The alert is its id; the card its key.
    assert (event.entity_type, event.entity_id, event.dedupe_key) == ("talon_card", 4821, "talon_card:waiting:card-1")
    assert event.link_url == "https://copilot.example.com/incident-management/alerts/4821"
    assert event.context == {
        "title": event.subject,
        "talon_card": {
            "state": "waiting",
            "card_id": "card-1",
            "customer_code": "ACME",
            "alert_id": 4821,
            "job_id": "copilot-inv-4821-1796290000000",
            "level": 2,
            "artifact": DNS,
            "hostname": "WKSTN-014",
            "model": MODEL,
            "downgrade": None,
            "proposed_at": "2026-12-03T09:00:00Z",
            "expires_at": "2026-12-04T09:00:00Z",
            "alert_url": "https://copilot.example.com/incident-management/alerts/4821",
            "approvals_url": "https://copilot.example.com/ai-analyst?tab=approvals",
        },
    }
    monkeypatch.delenv("COPILOT_URL")
    unlinked = card()
    assert unlinked.link_url is None and unlinked.context["talon_card"]["approvals_url"] is None


def test_the_expiring_event_says_when_and_how_long_is_left():
    event = card(expiring=True, now=PROPOSED + timedelta(hours=18, minutes=10))
    assert event.trigger.value == EXPIRING and event.severity.value == "Medium" and event.dedupe_key == "talon_card:expiring:card-1"
    assert event.subject == f"Talon card expiring: {DNS} on WKSTN-014 (ACME, alert 4821)"
    assert event.summary == (
        "Nobody has decided the level 2 collection the investigation of alert 4821 proposed. "
        "It expires at 2026-12-04 09:00 UTC, in 5 h 50 min, and then never runs."
    )
    assert event.context["talon_card"]["state"] == "expiring"
    last = card(expiring=True, now=PROPOSED + timedelta(hours=23, minutes=59, seconds=30))
    assert last.summary.endswith("in 0 min, and then never runs.")


@pytest.mark.parametrize(
    ("rule", "shown", "severity", "words"),
    [
        (None, None, "Medium", None),
        ("policy", "policy", "Medium", "the level was lowered while the investigation ran."),
        ("flagged", "flagged", "High", "the investigation read text the injection defender flagged or couldn't fully scan"),
        ("other", "other", "High", "Talon lowered the collection to a proposal."),
        ("a-rule-of-a-newer-talon", "other", "High", "Talon lowered the collection to a proposal."),
    ],
)
def test_a_flagged_or_unknown_downgrade_is_high_and_a_level_lowered_mid_run_medium(rule, shown, severity, words):
    for expiring in (False, True):
        event = card(downgrade=rule, expiring=expiring)
        assert event.severity.value == severity and event.context["talon_card"]["downgrade"] == shown
        if words is None:
            assert "Proposed instead of run on Auto" not in event.summary
        else:
            assert f"Proposed instead of run on Auto: {words}" in event.summary
        # A rule CoPilot doesn't know is never repeated.
        assert "a-rule-of-a-newer-talon" not in event.model_dump_json()


def test_a_hosts_invisible_characters_are_written_out():
    event = card(hostname="WKSTN‮-014​", expiring=True)
    assert event.subject == f"Talon card expiring: {DNS} on WKSTN⟨U+202E⟩-014⟨U+200B⟩ (ACME, alert 4821)"
    assert event.context["talon_card"]["hostname"] == "WKSTN⟨U+202E⟩-014⟨U+200B⟩"
    text = event.subject + event.summary + json.dumps(event.context, ensure_ascii=False)
    assert not [ch for ch in text if unicodedata.category(ch) in {"Cc", "Cf"}]


@pytest.mark.parametrize(
    ("provenance", "rule"),
    [
        (None, None),
        ("flagged", None),
        ({}, None),
        ({"downgraded_from": None, "downgrade": None}, None),
        ({"downgraded_from": "auto", "downgrade": "flagged"}, "flagged"),
        ({"downgraded_from": "auto", "downgrade": "policy"}, "policy"),
        ({"downgraded_from": "auto", "downgrade": None}, "other"),
        ({"downgraded_from": "auto", "downgrade": "budget"}, "other"),
        ({"downgrade": "flagged"}, "flagged"),
        ({"downgrade": ""}, None),
        ({"downgrade": 7}, None),
    ],
)
def test_the_downgrade_is_read_as_the_cards_banner_reads_it(provenance, rule):
    # ``approvals.ts`` ``downgradeWarning``: a rule, or ``downgraded_from: auto`` without one.
    assert notices.downgrade_of(provenance) == rule


@pytest.mark.parametrize(
    ("proposed", "expires", "before_expiry"),
    [
        (PROPOSED, PROPOSED + timedelta(hours=24), timedelta(hours=6)),
        (PROPOSED, PROPOSED + timedelta(hours=8), timedelta(hours=2)),
        (None, PROPOSED + timedelta(hours=24), timedelta(hours=6)),  # no proposal time: the default lifetime
        (PROPOSED + timedelta(hours=25), PROPOSED + timedelta(hours=24), timedelta(hours=6)),  # nonsense: the default
    ],
)
def test_the_reminder_comes_in_the_last_quarter_of_the_cards_own_lifetime(proposed, expires, before_expiry):
    row = SimpleNamespace(talon_created_at=proposed, expires_at=expires)
    assert notices.remind_at(row) == expires - before_expiry


# ── waiting ───────────────────────────────────────────────────────────────────


def test_a_mirrored_card_queues_one_waiting_notification_in_its_transaction():
    async def scenario(client, ctx):
        rid, outcome = await read_and_card(ctx)
        return rid, outcome, await queued(ctx), ctx.kicked, await row_of(ctx, rid)

    rid, outcome, events, kicked, row = run(scenario)
    assert outcome == "done"
    (event,) = events
    assert event["trigger"] == WAITING and event["dedupe_key"] == waiting_key(rid) and kicked == [waiting_key(rid)]
    assert (event["customer_code"], event["entity_type"], event["entity_id"], event["severity"]) == (ACME, "talon_card", ALERT, "Medium")
    block = event["context"]["talon_card"]
    assert (block["state"], block["card_id"], block["job_id"], block["alert_id"], block["level"]) == ("waiting", rid, JOB, ALERT, 1)
    assert (block["artifact"], block["hostname"], block["model"], block["downgrade"]) == (PSLIST, HOST, MODEL, None)
    assert REASON not in json.dumps(event)  # never the model's reason
    assert row.state == "pending" and row.reminded_at is None


def test_reading_the_job_again_queues_no_second():
    async def scenario(client, ctx):
        await add_job(ctx)
        rid = ctx.talon.card()
        t0 = utcnow()
        first = await cards.read_job(JOB, now=t0)
        async with ctx.db.session() as session:
            await session.execute(update(AiAnalystJob).values(completed_at=t0 + timedelta(minutes=1)))
            await session.commit()
        reread = await cards.read_job(JOB, now=t0 + timedelta(minutes=2))
        return rid, (first, reread), await queued(ctx), ctx.kicked

    rid, outcomes, events, kicked = run(scenario)
    assert outcomes == ("done", "done") and keys(events) == [waiting_key(rid)] and kicked == [waiting_key(rid)]


@pytest.mark.parametrize("case", ["another level", "no trigger", "a portal trigger"])
def test_a_card_the_binding_refuses_notifies_nothing(case):
    setup, _ = BINDINGS[case]

    async def scenario(client, ctx):
        await add_job(ctx)
        ctx.talon.card()
        await setup(ctx)
        return await cards.read_job(JOB), await read_row(ctx), await mirrored(ctx), await queued(ctx), ctx.kicked

    outcome, read, rows, events, kicked = run(scenario)
    assert outcome == "done" and read.refused == 1 and rows == [] and events == [] and kicked == []


def _past_expiry(ctx, rid):
    """talon-analyst's clock behind CoPilot's: the card listed pending, its expiry already past."""
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    tamper(ctx, item=lambda listed: listed.update(expires_at=past))


@pytest.mark.parametrize(
    ("case", "state"),
    [("expired", "expired"), ("denied", "denied"), ("approved", "refused"), ("pending past its expiry", "pending")],
)
def test_a_card_mirrored_already_decided_or_past_its_expiry_notifies_nothing(case, state):
    async def scenario(client, ctx):
        await add_job(ctx)
        rid = ctx.talon.card()
        rec = ctx.talon.records[rid]
        if case == "expired":
            rec["expires_at"] = datetime.now(UTC) - timedelta(minutes=1)
        elif case == "pending past its expiry":
            _past_expiry(ctx, rid)
        else:
            rec["status"] = case
        return await cards.read_job(JOB), await row_of(ctx, rid), await queued(ctx), ctx.kicked

    outcome, row, events, kicked = run(scenario)
    assert outcome == "done" and row.state == state and row.reminded_at is None
    assert events == [] and kicked == []


def test_an_insert_that_loses_the_race_takes_its_notification_with_it():
    real, news = notices.queue_waiting, []

    async def scenario(client, ctx):
        async def another_sync_first(session, row, now):
            # Another sync mirrors the card between this one's look and its commit.
            async with ctx.db.session() as other:
                other.add(TalonActionRequest(**{c: getattr(row, c) for c in TalonActionRequest.__table__.columns.keys()}))
                await other.commit()
            news.append(await real(session, row, now))
            return news[-1]

        with patch.object(notices, "queue_waiting", another_sync_first):
            rid, outcome = await read_and_card(ctx)
        return rid, outcome, await mirrored(ctx), await queued(ctx), ctx.kicked

    rid, outcome, rows, events, kicked = run(scenario)
    # Queued in the losing insert's transaction, then rolled back with it (the other sync's row is
    # this test's, without a notification); the second try refreshed the winner's row instead.
    assert [(n.event.dedupe_key, n.queued) for n in news] == [(waiting_key(rid), True)]
    assert outcome == "done" and [r.id for r in rows] == [rid]
    assert events == [] and kicked == []


def test_a_queue_failure_that_aborts_the_transaction_mirrors_nothing_and_the_read_is_tried_again():
    async def scenario(client, ctx):
        with patch.object(outbox, "enqueue", AsyncMock(side_effect=RuntimeError("deadlock"))):
            rid, outcome = await read_and_card(ctx)
        return rid, outcome, await read_row(ctx), await mirrored(ctx), await queued(ctx)

    rid, outcome, read, rows, events = run(scenario)
    assert outcome == "failed" and read.state == "failed" and read.next_attempt_at is not None
    assert rows == [] and events == []


def test_a_waiting_notification_the_outbox_cant_take_is_emitted_after_the_commit():
    emitted = []

    async def scenario(client, ctx):
        with patch.object(outbox, "enqueue", AsyncMock(return_value=False)), patch.object(
            notices,
            "emit",
            lambda e: emitted.append(e.dedupe_key),
        ):
            rid, outcome = await read_and_card(ctx)
        return rid, outcome, await mirrored(ctx), await queued(ctx), ctx.kicked

    rid, outcome, rows, events, kicked = run(scenario)
    assert outcome == "done" and [r.id for r in rows] == [rid]
    assert events == [] and kicked == [] and emitted == [waiting_key(rid)]


def test_a_chat_proposal_never_notifies():
    async def scenario(client, ctx):
        rid = ctx.talon.add("set_alert_status", alert_id=ctx.alert_id)
        read = await client.get(f"/talon/actions/{rid}", headers=as_user("ana"))
        row = await row_of(ctx, rid)
        reminded = await cards.remind_expiring(row.expires_at - timedelta(minutes=1))
        return read, row, reminded, await queued(ctx), ctx.kicked

    read, row, reminded, events, kicked = run(scenario)
    assert read.status_code == 200 and row.thread_id is not None and row.state == "pending"
    assert reminded == 0 and events == [] and kicked == [] and row.reminded_at is None


# ── expiring ──────────────────────────────────────────────────────────────────


def test_a_card_nobody_decides_gets_one_reminder_in_the_last_quarter_of_its_life():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        row = await row_of(ctx, rid)
        due = notices.remind_at(row)
        counts = [await cards.remind_expiring(due + delta) for delta in (-timedelta(minutes=1), timedelta(minutes=1), timedelta(hours=1))]
        return rid, row, due, counts, await queued(ctx), ctx.kicked, await row_of(ctx, rid)

    rid, row, due, counts, events, kicked, after = run(scenario)
    assert row.expires_at - due == timedelta(hours=6)  # a quarter of talon-analyst's 24 h
    assert counts == [0, 1, 0]
    assert keys(events) == [waiting_key(rid), expiring_key(rid)] and kicked == keys(events)
    expiring = events[1]
    assert (expiring["trigger"], expiring["severity"], expiring["entity_type"], expiring["entity_id"]) == (
        EXPIRING,
        "Medium",
        "talon_card",
        ALERT,
    )
    assert expiring["summary"].endswith("in 5 h 59 min, and then never runs.") and REASON not in json.dumps(expiring)
    assert after.state == "pending" and after.reminded_at == due + timedelta(minutes=1)


@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_a_decided_card_gets_no_reminder(decision):
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        if decision == "approve":
            response = await approve(client, "resp", rid)
        else:
            response = await deny_with(client, "resp", rid, {"reason": "NOT_NEEDED"})
        row = await row_of(ctx, rid)
        reminded = await cards.remind_expiring(notices.remind_at(row) + timedelta(minutes=1))
        return rid, response, reminded, await queued(ctx), await row_of(ctx, rid)

    rid, response, reminded, events, row = run(scenario)
    assert response.status_code == 200 and reminded == 0 and row.reminded_at is None
    assert [e["dedupe_key"] for e in events if e["trigger"] in CARD_TRIGGERS] == [waiting_key(rid)]


def test_no_reminder_once_the_card_has_expired():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        row = await row_of(ctx, rid)
        counts = [await cards.remind_expiring(row.expires_at + delta) for delta in (timedelta(0), timedelta(hours=1))]
        return rid, counts, await queued(ctx), await row_of(ctx, rid)

    rid, counts, events, row = run(scenario)
    assert counts == [0, 0] and keys(events) == [waiting_key(rid)] and row.reminded_at is None


def test_a_card_mirrored_already_in_its_last_quarter_gets_no_reminder():
    async def scenario(client, ctx):
        await add_job(ctx)
        rid = ctx.talon.card()
        rec = ctx.talon.records[rid]
        rec["created_at"] -= timedelta(hours=20)
        rec["expires_at"] -= timedelta(hours=20)  # 4 h of 24 left when the job's read mirrors it
        outcome = await cards.read_job(JOB)
        row = await row_of(ctx, rid)
        reminded = await cards.remind_expiring(utcnow() + timedelta(minutes=1))
        return rid, outcome, row, reminded, await queued(ctx)

    rid, outcome, row, reminded, events = run(scenario)
    assert outcome == "done" and row.state == "pending" and row.reminded_at is not None and reminded == 0
    # Its "waiting" said when it expires; no reminder follows it.
    (event,) = events
    assert event["dedupe_key"] == waiting_key(rid)
    assert event["summary"].endswith(f"Approve or deny it by {row.expires_at:%Y-%m-%d %H:%M} UTC.")


@pytest.mark.parametrize("meanwhile", ["reminded by another replica", "decided", "expired early"])
def test_the_claim_is_one_reminder_across_replicas(meanwhile):
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        seen = await row_of(ctx, rid)  # what a replica read before its claim
        now = notices.remind_at(seen) + timedelta(minutes=1)
        if meanwhile == "reminded by another replica":
            first = await cards._remind(seen, now)
        else:
            first = None
            values = {"state": "approving"} if meanwhile == "decided" else {"expires_at": now - timedelta(seconds=1)}
            async with ctx.db.session() as session:
                await session.execute(update(TalonActionRequest).where(TalonActionRequest.id == rid).values(**values))
                await session.commit()
        late = await cards._remind(seen, now + timedelta(seconds=5))
        return rid, first, late, await queued(ctx), ctx.kicked

    rid, first, late, events, kicked = run(scenario)
    assert late is False
    if meanwhile == "reminded by another replica":
        assert first is True and keys(events) == [waiting_key(rid), expiring_key(rid)] and kicked == keys(events)
    else:
        assert keys(events) == [waiting_key(rid)] and kicked == [waiting_key(rid)]


def test_the_catch_up_tick_sends_the_reminders_and_counts_them():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        row = await row_of(ctx, rid)
        counts = await cards.run_catch_up(notices.remind_at(row) + timedelta(minutes=1))
        return rid, counts, await queued(ctx)

    rid, counts, events = run(scenario)
    assert counts["reminded"] == 1 and keys(events) == [waiting_key(rid), expiring_key(rid)]


def test_no_reminders_while_the_automation_switch_is_off():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        await set_policy(ctx, level_1="propose", automation=False)
        row = await row_of(ctx, rid)
        counts = await cards.run_catch_up(notices.remind_at(row) + timedelta(minutes=1))
        return rid, counts, await queued(ctx), await row_of(ctx, rid)

    rid, counts, events, row = run(scenario)
    assert not any(counts.values()) and keys(events) == [waiting_key(rid)] and row.reminded_at is None


def test_one_cards_failed_reminder_doesnt_stop_the_rest_and_is_tried_again():
    real, tried = notices.queue, []

    async def flaky(session, event):
        tried.append(event.dedupe_key)
        if len(tried) == 1:
            raise RuntimeError("the outbox table is locked")
        return await real(session, event)

    async def scenario(client, ctx):
        first = await pending_card(ctx, proposed_ago=timedelta(hours=19))
        second = await pending_card(ctx, proposed_ago=timedelta(hours=18, minutes=30))
        with patch.object(notices, "queue", flaky):
            reminded = await cards.remind_expiring(utcnow())
        again = await cards.remind_expiring(utcnow())
        return first, second, (reminded, again), await queued(ctx), ctx.kicked

    first, second, counts, events, kicked = run(scenario)
    assert tried == [expiring_key(first), expiring_key(second)]  # the soonest expiry first
    assert counts == (1, 1) and keys(events) == [expiring_key(second), expiring_key(first)] and kicked == keys(events)


# ── the triggers ──────────────────────────────────────────────────────────────


def test_the_triggers_are_internal_only():
    assert CARD_TRIGGERS == {WAITING, EXPIRING}
    assert CARD_TRIGGERS <= INTERNAL_TRIGGERS and CARD_TRIGGERS <= INTERNAL_ONLY_ROUTE_TRIGGERS


@pytest.mark.parametrize("trigger", [WAITING, EXPIRING])
def test_a_customer_route_cant_be_saved_with_them(trigger):
    payload = NotificationRouteCreate(name="ACME", trigger=trigger, channel="webhook", config={"url": HOOK}, min_severity="Informational")
    with pytest.raises(HTTPException) as refused:
        asyncio.run(svc.create_route("ACME", payload, "admin", AsyncMock()))
    assert refused.value.status_code == 400 and "internal routes only" in refused.value.detail


def test_a_card_event_reaches_internal_routes_only(tmp_path, monkeypatch):
    async def scenario(h):
        await h.add_route("SOC cards", scope="internal", trigger=WAITING)
        await h.add_route("SOC cards, High only", scope="internal", trigger=WAITING, min_severity="High")
        await h.add_route("ACME's channel", scope="customer", customer_code="ACME", trigger=WAITING)
        medium = await h.dispatch(card())
        high = await h.dispatch(card(card_id="card-2", downgrade="flagged"))
        return medium.dispatched, high.dispatched, len(h.webhooks)

    # Medium: never the High-only route; High: both internal routes; never ACME's.
    assert run_routes(tmp_path, monkeypatch, OpsTalon([]), scenario) == (1, 2, 3)


def test_the_webhook_gets_the_card_block_and_no_ai_report(tmp_path, monkeypatch):
    async def scenario(h):
        config = {"url": HOOK, "method": "POST", "headers": None, "include_full_report": True}
        await h.add_route("SOC cards", scope="internal", trigger=EXPIRING, config=config)
        await h.dispatch(card(expiring=True, now=datetime(2026, 12, 4, 3, 0)))
        return h.webhooks[0]["structured_payload"]

    payload = run_routes(tmp_path, monkeypatch, OpsTalon([]), scenario)
    assert payload["ai_report"] is None and "report_markdown" not in payload
    # The v1 keys keep their names (docs/user/notifications.md, "The talon_card block").
    assert (payload["alert_id"], payload["customer_code"]) == (4821, "ACME")
    assert payload["report_url"] == "https://copilot.example.com/incident-management/alerts/4821"
    block = payload["talon_card"]
    assert (block["state"], block["card_id"], block["level"], block["artifact"], block["hostname"]) == (
        "expiring",
        "card-1",
        2,
        DNS,
        "WKSTN-014",
    )
    assert (block["expires_at"], block["approvals_url"]) == ("2026-12-04T09:00:00Z", "https://copilot.example.com/ai-analyst?tab=approvals")


def test_the_shuffle_envelope_carries_the_block_too():
    envelope = v1_envelope(card(downgrade="policy"), None)
    assert envelope["ai_report"] is None and envelope["talon_card"]["downgrade"] == "policy"


def test_the_default_bodies(monkeypatch):
    monkeypatch.setenv("COPILOT_URL", "https://copilot.example.com")
    waiting = svc._format_default_body(card())
    assert waiting.startswith("*Talon card waiting* — a collection to decide")
    assert "Customer: `ACME`" in waiting and "Alert: #4821" in waiting and "Automation level: 2" in waiting
    assert f"Collection: `{DNS}` on `WKSTN-014`" in waiting and f"Investigation model: `{MODEL}`" in waiting
    assert "Approve or deny it by 2026-12-04 09:00 UTC." in waiting
    assert "Open the alert in CoPilot: https://copilot.example.com/incident-management/alerts/4821" in waiting
    assert waiting.endswith("Approvals: https://copilot.example.com/ai-analyst?tab=approvals")
    expiring = svc._format_default_body(card(expiring=True, now=datetime(2026, 12, 4, 3, 0), downgrade="flagged"))
    assert expiring.startswith("*Talon card expiring* — nobody has decided it yet")
    assert "in 6 h 0 min, and then never runs." in expiring and "injection defender flagged" in expiring


@pytest.mark.parametrize("trigger", [WAITING, EXPIRING])
def test_the_test_send_and_the_preview_carry_the_card_context(trigger):
    route = SimpleNamespace(id=3, name="SOC", trigger=trigger, customer_code=None, created_by="lead")
    event = svc._sample_event_for(route)
    assert event.entity_type == "talon_card" and event.assignee_username is None
    assert event.context["talon_card"]["state"] == ("waiting" if trigger == WAITING else "expiring")
    from app.notifications.services.templates import sample_event

    preview = sample_event(trigger, None)
    assert preview.trigger.value == trigger and preview.dedupe_key == "preview" and preview.entity_type == "talon_card"
    block = preview.context["talon_card"]
    assert (block["alert_id"], block["level"], block["artifact"], block["hostname"]) == (4821, 2, DNS, "WKSTN-014")
    if trigger == EXPIRING:
        assert preview.summary.endswith("in 6 h 0 min, and then never runs.")


# ── the migration ─────────────────────────────────────────────────────────────


def test_the_migration_adds_reminded_at_and_drops_it():
    import sqlalchemy as sa

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    base, ap5 = _migration("m5_11a_for_ap5_6", M5_11A_MIGRATION), _migration("ap5_for_ap5_6", AP5_MIGRATION)
    migration = _migration("ap5_6_migration", REMINDER_MIGRATION)
    assert (migration.revision, migration.down_revision) == ("d106f2a9c4e1", ap5.revision)
    insert = (
        "INSERT INTO talon_action_request (id, thread_id, tool_call_id, customer_code, requester_user_id, action, side_effect, "
        "target, args, reason, provenance, talon_status, expires_at) VALUES ('card', NULL, 'call', 'ACME', :user, "
        "'collect_artifact', 'endpoint-action', '{}', '{}', '', '{}', 'pending', '2026-12-04')"
    )
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        operations = Operations(MigrationContext.configure(conn))
        with patch.object(base, "op", operations), patch.object(ap5, "op", operations), patch.object(migration, "op", operations):
            base.upgrade()
            ap5.upgrade()
            before = {c["name"] for c in sa.inspect(conn).get_columns("talon_action_request")}
            conn.execute(sa.text(insert), {"user": cards.REQUESTER})
            migration.upgrade()
            columns = {c["name"]: c for c in sa.inspect(conn).get_columns("talon_action_request")}
            assert set(columns) == before | {"reminded_at"} and columns["reminded_at"]["nullable"] is True
            assert set(TalonActionRequest.__table__.columns.keys()) == set(columns) | {"state_changed_at"}  # d5b11a2b3c4d's
            # Nothing is backfilled: a card pending now is reminded in its last quarter.
            assert list(conn.execute(sa.text("SELECT id, reminded_at FROM talon_action_request"))) == [("card", None)]
            migration.downgrade()
            assert {c["name"] for c in sa.inspect(conn).get_columns("talon_action_request")} == before
            assert [r[0] for r in conn.execute(sa.text("SELECT id FROM talon_action_request"))] == ["card"]
