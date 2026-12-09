"""The agreement gate's notifications and sweep (talon-analyst plan AP-2b; SPEC D104;
``services/talon_automation_gate.py``, ``schedulers/services/invoke_talon_automation_gate_sweep.py``).

Pinned here:
- **the news**: a demotion queues one ``talon_automation_demoted`` notification in its own transaction
  (a judgment's, a new model's, the sweep's), keyed by the policy's version after it; a level whose
  target is ``auto`` queues one ``talon_automation_earned`` when it becomes earned, keyed by the newest
  judged start behind it, and its ``earned`` mark stops a second until it stops being earned or is
  promoted (a demotion that leaves the level earned sets the mark too, so no "earned" follows it);
  each is kicked after the commit, or emitted after it when the outbox couldn't take it;
- **the sweep**: it demotes what time changed (evidence ageing out) and announces an "earned" no
  judgment saw, once; nothing while "Talon v2" is off; only customers with a gated level on or aiming
  at ``auto``; one customer's failure doesn't stop the rest; the job is registered and admin-only;
- **the triggers**: internal routes only (a customer route can't be saved with them), the webhook
  gets the ``automation`` block and ``ai_report: null`` (the event names no alert), the default bodies,
  the test send and the template preview carry the same context.

The gate's harness is ``test_talon_automation_gate``'s, with the notification outbox's table added;
the routes' is ``test_talon_ops_notifications``' (a SQLite file, the outbox and the dispatch loop real,
the webhook a recorder).

Run with: cd backend && python -m pytest tests/test_talon_automation_notifications.py
"""
import asyncio
import json
import os
from contextlib import ExitStack
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import select  # noqa: E402

import app.notifications.services.notifications as svc  # noqa: E402
import tests.test_talon_collect_start as collect_start  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonAutomationPolicy  # noqa: E402
from app.connectors.talon.services import talon_automation as automation  # noqa: E402
from app.connectors.talon.services import talon_automation_gate as gate  # noqa: E402
from app.db.universal_models import NotificationOutbox  # noqa: E402
from app.notifications.schema.notifications import AUTOMATION_TRIGGERS  # noqa: E402
from app.notifications.schema.notifications import (  # noqa: E402
    INTERNAL_ONLY_ROUTE_TRIGGERS,
)
from app.notifications.schema.notifications import INTERNAL_TRIGGERS  # noqa: E402
from app.notifications.schema.notifications import NotificationRouteCreate  # noqa: E402
from app.notifications.services import outbox  # noqa: E402
from app.notifications.services.event_builders import (  # noqa: E402
    talon_automation_event,
)
from app.notifications.services.payload_v1 import v1_envelope  # noqa: E402
from tests.test_talon_actions import ACME  # noqa: E402
from tests.test_talon_actions import GLOBEX  # noqa: E402
from tests.test_talon_actions import as_user  # noqa: E402
from tests.test_talon_automation_gate import OVERRIDE  # noqa: E402
from tests.test_talon_automation_gate import add_starts  # noqa: E402
from tests.test_talon_automation_gate import agrees  # noqa: E402
from tests.test_talon_automation_gate import chain  # noqa: E402
from tests.test_talon_automation_gate import disagrees  # noqa: E402
from tests.test_talon_automation_gate import gated_policy  # noqa: E402
from tests.test_talon_automation_gate import judgment_url  # noqa: E402
from tests.test_talon_automation_gate import set_model  # noqa: E402
from tests.test_talon_automation_policy import DRY_RUN  # noqa: E402
from tests.test_talon_automation_policy import SERVICES_BOUND  # noqa: E402
from tests.test_talon_collect_start import HOST_ARTIFACTS  # noqa: E402
from tests.test_talon_collect_start import SERVICE  # noqa: E402
from tests.test_talon_collect_start import (  # noqa: E402,F401 - autouse
    built_in_velociraptor_definitions,
)
from tests.test_talon_collect_start import call  # noqa: E402
from tests.test_talon_collect_start import configure  # noqa: E402
from tests.test_talon_endpoint_actions import Velociraptor  # noqa: E402
from tests.test_talon_ops_notifications import HOOK  # noqa: E402
from tests.test_talon_ops_notifications import OpsTalon  # noqa: E402
from tests.test_talon_ops_notifications import run as run_routes  # noqa: E402

MODEL, NEW_MODEL = "claude-sonnet-5-5", "claude-sonnet-6"
DEMOTED, EARNED = "talon_automation_demoted", "talon_automation_earned"


def run(calls=(), *, setup=None, after=None, enabled=True):
    """``test_talon_automation_gate``'s harness with the outbox's table: configure ACME (level 1 on
    ``auto``, the switch on), ``setup(ctx)``, send each ``(name, method, route, payload)``, then
    ``after(ctx)``. Answers the responses and ctx, with the outbox rows, the policies and what was
    kicked or emitted."""
    tables = [*collect_start.AUTOMATION_TABLES, NotificationOutbox.__table__]

    async def scenario(client, ctx):
        with ExitStack() as stack:
            Velociraptor(stack, host_artifacts=HOST_ARTIFACTS)
            stack.enter_context(patch.object(automation, "record_audit_event", ctx.audit))
            ctx.kicked, ctx.emitted = [], []
            stack.enter_context(patch.object(outbox, "kick", lambda event: ctx.kicked.append(event.dedupe_key)))
            stack.enter_context(patch.object(gate, "emit", lambda event: ctx.emitted.append(event.dedupe_key)))
            await configure(ctx)
            if setup is not None:
                await setup(ctx)
            responses = [await client.request(m, r, json=p, headers=as_user(n)) for n, m, r, p in calls]
            ctx.after = await after(ctx) if after is not None else None
            async with ctx.db.session() as session:
                ctx.outbox = (await session.execute(select(NotificationOutbox).order_by(NotificationOutbox.id))).scalars().all()
                ctx.policies = {p.customer_code: p for p in (await session.execute(select(TalonAutomationPolicy))).scalars().all()}
        return responses, ctx

    with patch.object(collect_start, "AUTOMATION_TABLES", tables):
        return call(scenario, enabled=enabled)


def events(ctx, trigger=None):
    """The queued events, decoded, optionally of one trigger."""
    out = [json.loads(row.event_json) for row in ctx.outbox]
    return [e for e in out if trigger is None or e["trigger"] == trigger]


# ── the news ──────────────────────────────────────────────────────────────────


def test_a_demotion_queues_one_demoted_notification_in_its_transaction():
    async def seed(ctx):
        await set_model(ctx, MODEL)
        return await add_starts(ctx, level=4, mode="auto", verdict="started", model=MODEL)

    (response,), ctx = run(
        [("resp", "PUT", judgment_url(1), {"judgment": "disagree", "reason": "UNSAFE"})],
        setup=chain(gated_policy({4: ("auto", "auto", OVERRIDE)}, version=3), seed),
    )
    assert response.status_code == 200
    (event,) = events(ctx)
    assert event["trigger"] == DEMOTED and event["customer_code"] == ACME and event["severity"] == "Medium"
    assert event["entity_type"] == "automation_policy" and event["entity_id"] == 4  # the version after the demotion
    assert event["dedupe_key"] == f"automation:demoted:{ACME}:4:4" and ctx.kicked == [event["dedupe_key"]]
    block = event["context"]["automation"]
    assert (block["level"], block["state"], block["code"]) == (4, "demoted", gate.SHOULD_NOT_HAVE_RUN)
    assert (block["target_mode"], block["effective_mode"], block["model"], block["policy_version"]) == ("auto", "propose", MODEL, 4)
    assert block["reason"] == "1 'should not have run' mark in the last 30 days" and (block["agreed"], block["decided"]) == (0, 1)
    assert event["subject"] == f"Talon automation: level 4 for {ACME} demoted to propose"


def test_the_eleventh_agreement_announces_earned_once_and_its_mark_stops_a_second():
    async def seed(ctx):
        await add_starts(ctx, agrees(10))
        return await add_starts(ctx, [(None, None), (None, None)])

    (eleventh, twelfth), ctx = run(
        [("admin", "PUT", judgment_url(11), {"judgment": "agree"}), ("admin", "PUT", judgment_url(12), {"judgment": "agree"})],
        setup=chain(gated_policy({2: ("auto", "propose", None)}), seed),
    )
    assert eleventh.json()["message"] == "Judgment saved; level 2 has earned auto" and twelfth.json()["message"] == "Judgment saved"
    (event,) = events(ctx)
    assert event["trigger"] == EARNED and event["severity"] == "Low" and event["entity_id"] == 11
    assert event["dedupe_key"] == f"automation:earned:{ACME}:2:11" and ctx.kicked == [event["dedupe_key"]]
    assert event["context"]["automation"]["state"] == "earned" and event["context"]["automation"]["effective_mode"] == "propose"
    assert event["summary"].startswith("11 of 11 decisions agreed with Talon")
    assert ctx.policies[ACME].gate["2"]["earned"]["start_id"] == 11


def test_losing_earned_drops_the_mark_so_earning_it_again_is_news_again():
    async def seed(ctx):
        await add_starts(ctx, agrees(10))
        return await add_starts(ctx, [(None, None), (None, None)])

    calls = [
        ("admin", "PUT", judgment_url(11), {"judgment": "agree"}),  # 11 of 11: earned (lower 0.80), announced
        ("admin", "PUT", judgment_url(11), {"judgment": "disagree", "reason": "NOT_NEEDED"}),  # 10 of 11: lower 0.68, mark dropped
        ("admin", "PUT", judgment_url(11), {"judgment": None}),  # 10 of 10: lower 0.79, still not earned
        ("admin", "PUT", judgment_url(12), {"judgment": "agree"}),  # 11 of 11 again: earned, announced again
    ]
    responses, ctx = run(calls, setup=chain(gated_policy({2: ("auto", "propose", None)}), seed))
    assert [r.status_code for r in responses] == [200] * 4
    assert [e["dedupe_key"] for e in events(ctx)] == [f"automation:earned:{ACME}:2:11", f"automation:earned:{ACME}:2:12"]
    assert ctx.policies[ACME].gate["2"]["earned"]["start_id"] == 12


def test_a_demotion_that_leaves_the_level_earned_isnt_followed_by_an_earned():
    """Two "should not have run" marks demote level 2, but thirty agreements keep its lower bound over
    the floor: the SOC hears of the demotion only, now and from the sweep after it."""

    async def seed(ctx):
        await add_starts(ctx, agrees(30))
        return await add_starts(ctx, [(None, None), (None, None)], mode="auto", verdict="started")

    async def after(ctx):
        return await gate.sweep()

    responses, ctx = run(
        [
            ("admin", "PUT", judgment_url(31), {"judgment": "disagree", "reason": "UNSAFE"}),
            ("admin", "PUT", judgment_url(32), {"judgment": "disagree", "reason": "UNSAFE"}),  # 30 of 32: lower 0.83
        ],
        setup=chain(gated_policy({2: ("auto", "auto", None)}), seed),
        after=after,
    )
    assert [r.status_code for r in responses] == [200, 200] and responses[1].json()["message"].endswith("level 2 was demoted to propose")
    (event,) = events(ctx)
    assert event["trigger"] == DEMOTED and event["context"]["automation"]["code"] == gate.SHOULD_NOT_HAVE_RUN
    assert ctx.after["earned"] == 0 and ctx.policies[ACME].level_2_mode == "propose"
    assert ctx.policies[ACME].gate["2"]["earned"]["start_id"] == 32 and responses[1].json()["level_gate"]["state"] == "demoted"


def test_promotion_clears_the_earned_mark():
    async def seed(ctx):
        await add_starts(ctx, agrees(10))
        return await add_starts(ctx)

    responses, ctx = run(
        [
            ("admin", "PUT", judgment_url(11), {"judgment": "agree"}),
            (
                "admin",
                "POST",
                f"/talon/v2/automation/{ACME}/promote",
                {"level": 2, "acknowledge_no_evidence": False, "expected_version": 1},
            ),
        ],
        setup=chain(gated_policy({2: ("auto", "propose", None)}), seed),
    )
    assert responses[1].status_code == 200 and ctx.policies[ACME].level_2_mode == "auto"
    assert "earned" not in (ctx.policies[ACME].gate or {}).get("2", {})


def test_a_new_model_notifies_each_demoted_level():
    async def seed(ctx):
        await set_model(ctx, MODEL)

    setup = chain(
        gated_policy({2: ("auto", "auto", OVERRIDE), 3: ("auto", "propose", None)}),
        gated_policy({4: ("auto", "auto", OVERRIDE)}, customer=GLOBEX),
        seed,
    )
    (dry,), ctx = run([(SERVICE, "POST", DRY_RUN, {**SERVICES_BOUND, "model": NEW_MODEL})], setup=setup)
    assert dry.status_code == 200
    demoted = events(ctx, DEMOTED)
    assert sorted((e["customer_code"], e["context"]["automation"]["level"]) for e in demoted) == [(ACME, 2), (GLOBEX, 4)]
    codes = {e["context"]["automation"]["code"] for e in demoted}
    assert codes == {gate.MODEL_CHANGED} and sorted(ctx.kicked) == sorted(e["dedupe_key"] for e in demoted)


def test_an_event_the_outbox_cant_take_is_emitted_after_the_commit():
    async def seed(ctx):
        return await add_starts(ctx, level=4, mode="auto", verdict="started")

    with patch.object(outbox, "enqueue", AsyncMock(return_value=False)):
        (response,), ctx = run(
            [("resp", "PUT", judgment_url(1), {"judgment": "disagree", "reason": "UNSAFE"})],
            setup=chain(gated_policy({4: ("auto", "auto", OVERRIDE)}), seed),
        )
    assert response.status_code == 200 and ctx.outbox == [] and ctx.kicked == []
    assert ctx.emitted == [f"automation:demoted:{ACME}:4:2"] and ctx.policies[ACME].level_4_mode == "propose"


# ── the sweep ─────────────────────────────────────────────────────────────────


def test_the_sweep_announces_an_earned_level_once():
    async def seed(ctx):
        await add_starts(ctx, agrees(11))  # judged elsewhere: no judgment saw the level earn

    async def after(ctx):
        return [await gate.sweep(), await gate.sweep()]

    _, ctx = run(setup=chain(gated_policy({2: ("auto", "propose", None)}), seed), after=after)
    first, second = ctx.after
    assert (first["customers"], first["earned"], first["demoted"]) == (1, 1, 0) and second["earned"] == 0
    (event,) = events(ctx)
    assert event["trigger"] == EARNED and event["dedupe_key"] == f"automation:earned:{ACME}:2:11"


def test_the_sweep_demotes_what_time_changed():
    """Eleven agreements earned the level; ninety-one days later they no longer count, and the six
    recent disagreements put the upper bound under the floor. No judgment came, so the sweep demotes."""

    async def seed(ctx):
        await add_starts(ctx, agrees(11), age=timedelta(days=91))
        await add_starts(ctx, disagrees(6))

    async def after(ctx):
        return await gate.sweep()

    _, ctx = run(setup=chain(gated_policy({2: ("auto", "auto", None)}), seed), after=after)
    assert ctx.after["demoted"] == 1 and ctx.policies[ACME].level_2_mode == "propose"
    (event,) = events(ctx)
    assert event["trigger"] == DEMOTED and event["context"]["automation"]["code"] == gate.AGREEMENT_FELL
    assert event["context"]["automation"]["reason"].startswith("0 of 6 decisions agreed with Talon")


def test_the_sweep_does_nothing_while_talon_v2_is_off():
    async def seed(ctx):
        await add_starts(ctx, agrees(11))

    async def after(ctx):
        return await gate.sweep()

    _, ctx = run(setup=chain(gated_policy({2: ("auto", "propose", None)}), seed), after=after, enabled=False)
    assert ctx.after == {"customers": 0, "demoted": 0, "earned": 0, "failed": 0} and ctx.outbox == []


def test_the_sweep_reviews_only_customers_with_a_gated_level_on_or_aiming_at_auto():
    async def after(ctx):
        return await gate.sweep()

    # ACME has level 1 on auto only (the harness's), GLOBEX level 3 on propose with no target of auto.
    _, ctx = run(setup=gated_policy({3: ("propose", "propose", None)}, customer=GLOBEX), after=after)
    assert ctx.after["customers"] == 0


def test_one_customers_failure_doesnt_stop_the_sweep():
    async def seed(ctx):
        await add_starts(ctx, agrees(11), customer=GLOBEX)

    real = gate._review_customer

    async def flaky(code):
        if code == ACME:
            raise RuntimeError("row gone")
        return await real(code)

    async def after(ctx):
        with patch.object(gate, "_review_customer", flaky):
            return await gate.sweep()

    setup = chain(gated_policy({2: ("auto", "propose", None)}), gated_policy({2: ("auto", "propose", None)}, customer=GLOBEX), seed)
    _, ctx = run(setup=setup, after=after)
    assert (ctx.after["customers"], ctx.after["failed"], ctx.after["earned"]) == (2, 1, 1)
    assert [e["customer_code"] for e in events(ctx)] == [GLOBEX]


def test_the_job_is_registered_and_admin_only():
    from app.schedulers import scheduler
    from app.schedulers.routes.scheduler import ADMIN_ONLY_JOBS
    from app.schedulers.services.invoke_talon_automation_gate_sweep import JOB_ID
    from app.schedulers.services.invoke_talon_automation_gate_sweep import (
        invoke_talon_automation_gate_sweep,
    )
    from tests.test_scheduler_job_registration import _known_job_ids

    assert JOB_ID in _known_job_ids() and JOB_ID in ADMIN_ONLY_JOBS
    assert scheduler.get_function_by_name(JOB_ID) is invoke_talon_automation_gate_sweep


def test_a_failed_tick_raises_nothing():
    from app.schedulers.services import invoke_talon_automation_gate_sweep as job

    with patch.object(job, "sweep", AsyncMock(side_effect=RuntimeError("database gone"))):
        asyncio.run(job.invoke_talon_automation_gate_sweep())


# ── the triggers ──────────────────────────────────────────────────────────────


def sample(earned, **over):
    """A level 3 event with the gate's own numbers: 28 of 29 earned it (lower bound 0.8593, floor 0.85);
    20 of 22 is under it (0.7591), the demotion's two marks aside."""
    fields = {
        "earned": earned,
        "customer_code": "ACME CO",
        "level": 3,
        "entity_id": 9,
        "reason": "28 of 29 decisions agreed with Talon" if earned else "2 'should not have run' marks in the last 30 days",
        "code": None if earned else gate.SHOULD_NOT_HAVE_RUN,
        "agreed": 28 if earned else 20,
        "decided": 29 if earned else 22,
        "lower_bound": 0.8593 if earned else 0.7591,
        "upper_bound": 0.9923 if earned else 0.9694,
        "floor": 0.85,
        "model": MODEL,
        "policy_version": 9,
        "target_mode": "auto",
        "effective_mode": "propose",
        **over,
    }
    return talon_automation_event(**fields)


def test_the_triggers_are_internal_only():
    assert AUTOMATION_TRIGGERS == {EARNED, DEMOTED}
    assert AUTOMATION_TRIGGERS <= INTERNAL_TRIGGERS and AUTOMATION_TRIGGERS <= INTERNAL_ONLY_ROUTE_TRIGGERS


@pytest.mark.parametrize("trigger", [EARNED, DEMOTED])
def test_a_customer_route_cant_be_saved_with_them(trigger):
    payload = NotificationRouteCreate(name="ACME", trigger=trigger, channel="webhook", config={"url": HOOK}, min_severity="Informational")
    with pytest.raises(HTTPException) as refused:
        asyncio.run(svc.create_route("ACME", payload, "admin", AsyncMock()))
    assert refused.value.status_code == 400 and "internal routes only" in refused.value.detail


def test_the_event_names_only_codes_fields_and_links_the_customers_automation_section(monkeypatch):
    monkeypatch.setenv("COPILOT_URL", "https://copilot.example.com")
    demoted, earned = sample(False), sample(True)
    assert demoted.subject == "Talon automation: level 3 for ACME CO demoted to propose" and demoted.severity.value == "Medium"
    assert demoted.summary == (
        "CoPilot moved level 3 from auto to propose: 2 'should not have run' marks in the last 30 days. Only an admin can turn auto back on."
    )
    assert earned.subject == "Talon automation: level 3 for ACME CO has earned auto" and earned.severity.value == "Low"
    assert (
        earned.summary == "28 of 29 decisions agreed with Talon (lower bound 0.86, floor 0.85). An admin can now turn auto on for level 3."
    )
    assert demoted.link_url == "https://copilot.example.com/customers/ACME%20CO?tab=AI%20Automation"
    assert demoted.context["automation"]["settings_url"] == demoted.link_url
    assert (demoted.dedupe_key, earned.dedupe_key) == ("automation:demoted:ACME CO:3:9", "automation:earned:ACME CO:3:9")
    monkeypatch.delenv("COPILOT_URL")
    assert sample(False).link_url is None


def test_an_automation_event_reaches_internal_routes_only(tmp_path, monkeypatch):
    async def scenario(h):
        await h.add_route("SOC automation", scope="internal", trigger=DEMOTED)
        await h.add_route("SOC automation, High only", scope="internal", trigger=DEMOTED, min_severity="High")
        await h.add_route("ACME's channel", scope="customer", customer_code="ACME", trigger=DEMOTED)
        response = await h.dispatch(sample(False, customer_code="ACME"))
        assert response.dispatched == 1 and len(h.webhooks) == 1  # Medium: never the High-only route, never ACME's

    run_routes(tmp_path, monkeypatch, OpsTalon([]), scenario)


def test_the_webhook_gets_the_automation_block_and_no_ai_report(tmp_path, monkeypatch):
    async def scenario(h):
        config = {"url": HOOK, "method": "POST", "headers": None, "include_full_report": True}
        await h.add_route("SOC automation", scope="internal", trigger=EARNED, config=config)
        await h.dispatch(sample(True, customer_code="ACME"))
        payload = h.webhooks[0]["structured_payload"]
        assert payload["ai_report"] is None and "report_markdown" not in payload
        # The v1 keys keep their names (docs/user/notifications.md, "The automation block").
        assert (payload["alert_id"], payload["alert_name"], payload["customer_code"]) == (9, None, "ACME")
        assert payload["report_url"] == "https://copilot.example.com/customers/ACME?tab=AI%20Automation"
        block = payload["automation"]
        assert (block["state"], block["level"], block["agreed"], block["decided"], block["floor"]) == ("earned", 3, 28, 29, 0.85)
        assert (block["lower_bound"], block["upper_bound"], block["code"], block["model"]) == (0.8593, 0.9923, None, MODEL)

    run_routes(tmp_path, monkeypatch, OpsTalon([]), scenario)


def test_the_shuffle_envelope_carries_the_block_too():
    envelope = v1_envelope(sample(False), None)
    assert envelope["ai_report"] is None and envelope["automation"]["code"] == gate.SHOULD_NOT_HAVE_RUN


def test_the_default_bodies(monkeypatch):
    monkeypatch.setenv("COPILOT_URL", "https://copilot.example.com")
    demoted = svc._format_default_body(sample(False))
    assert demoted.startswith("*Talon automation* — level 3 demoted to propose")
    assert "Customer: `ACME CO`" in demoted and "Why: 2 'should not have run' marks in the last 30 days" in demoted
    assert f"Investigation model: `{MODEL}`" in demoted and "Only an admin can turn auto back on." in demoted
    assert "Open in CoPilot: https://copilot.example.com/customers/ACME%20CO?tab=AI%20Automation" in demoted
    earned = svc._format_default_body(sample(True))
    assert earned.startswith("*Talon automation* — level 3 has earned auto") and "Why:" not in earned
    assert "Agreement: 28 of 29 decisions (lower bound 0.8593, floor 0.85)" in earned and "An admin can now turn auto on." in earned
    assert "Agreement: 20 of 22 decisions (lower bound 0.7591, floor 0.85)" in demoted


@pytest.mark.parametrize("trigger", [EARNED, DEMOTED])
def test_the_test_send_and_the_preview_carry_the_automation_context(trigger):
    route = SimpleNamespace(id=3, name="SOC", trigger=trigger, customer_code=None, created_by="lead")
    event = svc._sample_event_for(route)
    assert event.entity_type == "automation_policy" and event.assignee_username is None
    assert event.context["automation"]["state"] == ("earned" if trigger == EARNED else "demoted")
    from app.notifications.services.templates import sample_event

    preview = sample_event(trigger, None)
    assert preview.trigger.value == trigger and preview.context["automation"]["level"] == 2 and preview.dedupe_key == "preview"


def test_a_judgment_on_a_level_not_aiming_at_auto_queues_nothing():
    async def seed(ctx):
        await add_starts(ctx, agrees(10))
        return await add_starts(ctx)

    (response,), ctx = run(
        [("admin", "PUT", judgment_url(11), {"judgment": "agree"})],
        setup=chain(gated_policy({2: ("propose", "propose", None)}), seed),
    )
    assert response.status_code == 200 and response.json()["message"] == "Judgment saved"
    assert ctx.outbox == [] and ctx.kicked == [] and ctx.policies[ACME].gate is None
