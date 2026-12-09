"""An automatic investigation's cards in CoPilot (talon-analyst plan AP-5; SPEC D85 e, D104, D106;
``services/talon_job_cards.py``, and the cards' paths through ``talon_actions``,
``talon_action_execution``, ``talon_automation_gate`` and ``invoke_talon_job_card_reads``).

The harness is ``test_talon_collect_start``'s (real routers, a real in-memory database, ACME's alert 1
with HOST as its asset and a pipeline trigger sent just now), with the job, read and outbox tables
added, Velociraptor the endpoint tests' recorder, and talon-analyst a ``CardTalon``:
``test_talon_actions``' ``FakeTalon`` plus a job's cards (``GET /v2/jobs/{id}/actions``) and the
outcome's binding (exactly one of ``job_id`` and ``thread_id``).

Pinned here:
- **the read**: when a job is marked completed or failed (never while it runs), only while "Talon
  v2" and the automation switch are on; as ``copilot-job-mirror`` with the job's customer; once per
  job (again only once the job is marked ended again); talon-analyst's 404 is no cards; an answer
  that isn't CoPilot's own job, customer and alert mirrors nothing; a read with no usable answer is
  retried with its back-off by the catch-up, which also reads an ended job the hook missed, takes
  over a read left half done, and abandons one still failing once the cards would have expired;
- **the binding**: a card of another job, customer or alert, not requested by the investigation, not
  a collection, not one CoPilot runs, classified at another level, of a level neither on propose
  nor on auto, on a host that isn't one root-org agent with its client, or without CoPilot's own
  trigger record from before the job began (none, too old, sent after the job began, from the portal
  or a replay, another host) is never mirrored, and its refusal is logged without the host; a card is
  never mirrored by its own GET; one mirrored already is refreshed, and refused if it changed;
- **approving**: D47 with the card's alert; the level's own policy before the claim (a 409, the card
  still pending, nothing claimed) and again after the host's lock (``failed``, nothing started); the
  run with the automated starts' limits, its audit event naming the alert, the job and the card; the
  outcome posted with ``job_id``; level 2 on the customer's list and the deployment's approval;
- **denying** needs a reason from the gate's list (400 without, 422 outside it), stored and sent
  nowhere but the mirror; a chat proposal's stays optional; a card can't be withdrawn; an alert's
  cards are listed with ``scope=alert``, to those who may decide them;
- **the gate**: an approved card agrees, a denial with a quality reason disagrees; a neutral reason,
  an expiry, a refusal, a decision in flight, another model, another level and an old card count
  neither way; deciding a card reviews the gate at once (an "earned" named by the card, a mark
  dropped by a quality denial); a recent job's model is recorded, an old one's or two models never;
- the migration up and down; the catch-up job registered and admin-only.

Run with: cd backend && python -m pytest tests/test_talon_job_cards.py
"""
import asyncio
import json
import os
import uuid
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from loguru import logger  # noqa: E402
from sqlalchemy import delete  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import update  # noqa: E402

import tests.test_talon_actions as harness  # noqa: E402
import tests.test_talon_collect_start as collect_start  # noqa: E402
from app.ai_analyst.routes import ai_analyst as ai_analyst_routes  # noqa: E402
from app.ai_analyst.schema.ai_analyst import UpdateJobRequest  # noqa: E402
from app.audit.models.audit import AuditAction  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonActionRequest  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonAutomationPolicy  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonConnectorSettings  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonInvestigationTrigger  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonJobCardRead  # noqa: E402
from app.connectors.talon.schema.talon_actions import TalonActionBody  # noqa: E402
from app.connectors.talon.services import talon_action_execution as execution  # noqa: E402
from app.connectors.talon.services import talon_action_sync as sync  # noqa: E402
from app.connectors.talon.services import talon_automation_gate as gate  # noqa: E402
from app.connectors.talon.services import talon_collections  # noqa: E402
from app.connectors.talon.services import talon_job_cards as cards  # noqa: E402
from app.connectors.talon.services import talon_triggers  # noqa: E402
from app.db.universal_models import AiAnalystJob  # noqa: E402
from app.db.universal_models import NotificationOutbox  # noqa: E402
from app.notifications.services import outbox  # noqa: E402
from tests.test_talon_actions import ACME  # noqa: E402
from tests.test_talon_actions import GLOBEX  # noqa: E402
from tests.test_talon_actions import HOST  # noqa: E402
from tests.test_talon_actions import THREAD  # noqa: E402
from tests.test_talon_actions import VID  # noqa: E402
from tests.test_talon_actions import agent_row  # noqa: E402
from tests.test_talon_actions import approve  # noqa: E402
from tests.test_talon_actions import as_user  # noqa: E402
from tests.test_talon_actions import audit_actions  # noqa: E402
from tests.test_talon_actions import claims  # noqa: E402
from tests.test_talon_actions import results  # noqa: E402
from tests.test_talon_actions import row_of  # noqa: E402
from tests.test_talon_actions import user_ns  # noqa: E402
from tests.test_talon_automation_gate import add_starts  # noqa: E402
from tests.test_talon_automation_gate import agrees  # noqa: E402
from tests.test_talon_automation_gate import set_model  # noqa: E402
from tests.test_talon_automation_policy import _migration  # noqa: E402
from tests.test_talon_collect_start import HOST_ARTIFACTS  # noqa: E402
from tests.test_talon_collect_start import OTHER_VID  # noqa: E402
from tests.test_talon_collect_start import (  # noqa: E402,F401 - autouse
    built_in_velociraptor_definitions,
)
from tests.test_talon_collect_start import call  # noqa: E402
from tests.test_talon_collect_start import configure  # noqa: E402
from tests.test_talon_collect_start import pins_for  # noqa: E402
from tests.test_talon_collect_start import set_policy  # noqa: E402
from tests.test_talon_endpoint_actions import FLOW  # noqa: E402
from tests.test_talon_endpoint_actions import Velociraptor  # noqa: E402

JOB = "copilot-inv-1-1764680000000"  # talon-analyst's `/investigate` job id
OTHER_JOB = "copilot-inv-1-1764680000999"
ALERT = collect_start.TRIGGERED_ALERT
MODEL, OTHER_MODEL = "claude-sonnet-5-5", "claude-sonnet-6"
PSLIST = "Windows.System.Pslist"  # auto-run: level 1
DNS = "Windows.System.DNSCache"  # catalogue, not auto-run: level 2
TARGET = {"customer_code": ACME, "agent_id": "021", "velociraptor_id": VID, "hostname": HOST, "os": "windows"}
MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "d106c5a2e7b4_add_talon_job_cards.py"
M5_11A_MIGRATION = MIGRATION.with_name("d5b11a1c2e3f_add_talon_action_request.py")
TABLES = [*collect_start.AUTOMATION_TABLES, AiAnalystJob.__table__, TalonJobCardRead.__table__, NotificationOutbox.__table__]


def card_args(artifact=PSLIST):
    """A card's arguments as talon-analyst writes them (``workflows.automation._card``): the record's
    host and client, the artifact, its catalogue pins as ``env`` (none for these two)."""
    return {"hostname": HOST, "velociraptor_id": VID, "artifact_name": artifact, "parameters": {"env": []}}


class CardTalon(harness.FakeTalon):
    """``FakeTalon`` plus an investigation's cards, by talon-analyst's AP-5 rules (``talon.api.actions``):
    ``GET /v2/jobs/{id}/actions`` (the job's customer in ``X-Talon-Customers``, else the unknown job's
    404; the cards the role may decide, oldest first, a due expiry marked) and the outcome's binding
    (exactly one of ``thread_id`` and ``job_id``, else 422; the other record's, 409)."""

    def __init__(self):
        super().__init__()
        self.jobs = {}

    def job(self, job_id=JOB, customer=ACME, alert_id=ALERT):
        self.jobs[job_id] = {"customer_code": customer, "alert_id": alert_id}

    def card(self, job_id=JOB, *, artifact=PSLIST, level=1, alert_id=ALERT, model=MODEL, slot=1, **over):
        provenance = {
            "untrusted_seen": False,
            "injection_detected": False,
            "review_signal": False,
            "unscanned_chars": 0,
            "injection_detections": 0,
            "catalogue_note": "the running processes",
            "source": "investigation",
            "alert_id": alert_id,
            "level": level,
            "endpoint_collection_id": slot,
            "downgraded_from": None,
            "downgrade": None,
            "model": model,
        }
        rid = self.add(
            "collect_artifact",
            user=cards.REQUESTER,
            thread=None,
            target=dict(TARGET),
            args=card_args(artifact),
            provenance=provenance,
            tool_call_id=f"talon-slot-{slot}",
            reason="the process list shows what ran",
            ttl=timedelta(hours=24),
            **over,
        )
        self.records[rid].update(job_id=job_id, alert_id=alert_id, level=level, model=model)
        return rid

    async def default(self, request):
        path = request.url.path
        if request.method == "GET" and path.startswith("/v2/jobs/") and path.endswith("/actions"):
            job_id = path[len("/v2/jobs/") : -len("/actions")]
            job, customers = self.jobs.get(job_id), request.headers["x-talon-customers"]
            if job is None or not (customers == "*" or job["customer_code"] in customers.split(",")):
                return httpx.Response(404, json={"detail": "job not found"})
            role, listed = request.headers["x-talon-role"], []
            for rec in sorted(self.records.values(), key=lambda r: r["created_at"]):
                if rec.get("job_id") == job_id and role in harness.APPROVERS[harness.CLASSES[rec["action"]]]:
                    self._expire(rec)
                    listed.append(self.body(rec))
            return httpx.Response(200, json={"job_id": job_id, **job, "actions": listed})
        return await super().default(request)

    async def _outcome(self, request, rec, who, allows, may_decide):
        body = json.loads(request.content)
        if ("thread_id" in body) == ("job_id" in body):
            return httpx.Response(422, json={"detail": "exactly one of thread_id and job_id"})
        if rec.get("job_id") is not None:
            if body.get("job_id") != rec["job_id"]:
                return httpx.Response(409, json={"detail": "the action is not of that job"})
            if body["decided_by"] == rec["user_id"]:
                return httpx.Response(403, json={"detail": "the requester can't decide this action"})
        elif body.get("thread_id") != rec["thread_id"]:
            return httpx.Response(409, json={"detail": "the action is not of that thread"})
        relayed = {**{k: v for k, v in body.items() if k != "job_id"}, "thread_id": rec["thread_id"]}
        return await super()._outcome(
            httpx.Request("POST", request.url, content=json.dumps(relayed).encode()),
            rec,
            who,
            allows,
            may_decide,
        )


def run(scenario, *, enabled=True, level_1="propose"):
    """``test_talon_collect_start``'s harness with the job, read and outbox tables and a ``CardTalon``:
    ACME configured (EA-4b's allowlist and pins, the switch on, level 1 on ``level_1``), Velociraptor
    the endpoint tests' recorder (``ctx.vr``), the gate's news recorded (``ctx.kicked``); then
    ``scenario(client, ctx)``."""

    async def outer(client, ctx):
        with ExitStack() as stack:
            ctx.vr = Velociraptor(stack, host_artifacts=HOST_ARTIFACTS)
            ctx.kicked, ctx.emitted = [], []
            stack.enter_context(patch.object(outbox, "kick", lambda event: ctx.kicked.append(event.dedupe_key)))
            stack.enter_context(patch.object(gate, "emit", lambda event: ctx.emitted.append(event.dedupe_key)))
            await configure(ctx, level_1=level_1)
            return await scenario(client, ctx)

    with patch.object(collect_start, "AUTOMATION_TABLES", TABLES):
        return call(outer, enabled=enabled, talon=CardTalon())


def utcnow():
    return talon_triggers.utcnow()


async def add_job(ctx, job_id=JOB, *, alert_id=ALERT, customer=ACME, status="completed", age=None, ended_age=timedelta(0), talon=True):
    """CoPilot's job row, created ``age`` ago (default: as it ended) and, once completed or failed,
    ended ``ended_age`` ago; and the same job at talon-analyst (``talon``)."""
    now = utcnow()
    age = age if age is not None else ended_age
    ended = now - ended_age if status in cards.ENDED else None
    async with ctx.db.session() as session:
        session.add(
            AiAnalystJob(
                id=job_id,
                alert_id=alert_id,
                customer_code=customer,
                status=status,
                triggered_by="webhook",
                created_at=now - age,
                completed_at=ended,
            ),
        )
        await session.commit()
    if talon:
        ctx.talon.job(job_id, customer, alert_id)


async def trigger(ctx, *, ago=None, at=None, **values):
    """The alert's seeded trigger record, sent ``ago`` before now (or ``at``), with ``values``."""
    if ago is not None:
        values["sent_at"] = utcnow() - ago
    if at is not None:
        values["sent_at"] = at
    async with ctx.db.session() as session:
        await session.execute(update(TalonInvestigationTrigger).values(**values))
        await session.commit()


async def settings(ctx, **values):
    async with ctx.db.session() as session:
        await session.execute(update(TalonConnectorSettings).where(TalonConnectorSettings.connector_name == "Talon").values(**values))
        await session.commit()


async def level_2(ctx, *, listed=True, approved=True, mode="propose", target="propose", level_1="propose"):
    """Level 2 for ACME: ``DNS`` approved for the deployment with its pins (``approved``) and on the
    customer's list (``listed``), the level on ``mode`` aiming at ``target``."""
    pins = await pins_for([DNS]) if approved else None
    await settings(ctx, level_2_allowed_artifacts=[DNS] if approved else None, level_2_definition_hashes=pins)
    await set_policy(ctx, level_1=level_1, level_2_mode=mode, level_2_target_mode=target, level_2_artifacts=[DNS] if listed else [])


async def read_row(ctx, job_id=JOB):
    async with ctx.db.session() as session:
        return await session.get(TalonJobCardRead, job_id)


async def mirrored(ctx):
    async with ctx.db.session() as session:
        return (await session.execute(select(TalonActionRequest).order_by(TalonActionRequest.created_at))).scalars().all()


async def policy_row(ctx, customer=ACME):
    async with ctx.db.session() as session:
        return await session.get(TalonAutomationPolicy, customer)


async def settings_row(ctx):
    async with ctx.db.session() as session:
        return (await session.execute(select(TalonConnectorSettings))).scalars().first()


def job_reads(talon):
    return [r for r in talon.requests if r.url.path.startswith("/v2/jobs/")]


def tamper(ctx, *, answer=None, item=None):
    """talon-analyst's job answer, changed on the way: ``answer(data)`` and ``item(card)`` edit it."""

    async def intercept(request):
        if not request.url.path.startswith("/v2/jobs/"):
            return None
        data = json.loads((await ctx.talon.default(request)).content)
        for card in data.get("actions", []):
            if item is not None:
                item(card)
        if answer is not None:
            answer(data)
        return httpx.Response(200, json=data)

    ctx.talon.intercept = intercept


def unavailable(ctx, job_ids=None):
    """talon-analyst answers 503 for these jobs' cards (every job's by default)."""

    async def intercept(request):
        path = request.url.path
        if path.startswith("/v2/jobs/") and (job_ids is None or path.split("/")[3] in job_ids):
            return httpx.Response(503, json={"detail": "the database is unavailable"})
        return None

    ctx.talon.intercept = intercept


async def read_and_card(ctx, **card):
    """The usual case: an ACME job that just ended, one card at talon-analyst, read once."""
    await add_job(ctx)
    rid = ctx.talon.card(**card)
    outcome = await cards.read_job(JOB)
    return rid, outcome


async def deny_with(client, name, action_id, payload):
    return await client.post(f"/talon/actions/{action_id}/deny", json=payload, headers=as_user(name))


def message(response):
    return response.json()["message"]


# ── the read ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["completed", "failed"])
def test_a_jobs_cards_are_read_when_it_ends_and_shown_to_those_who_decide_them(status):
    async def scenario(client, ctx):
        await add_job(ctx, status="running")
        rid = ctx.talon.card()
        async with ctx.db.session() as session:
            await ai_analyst_routes.update_job_route(JOB, UpdateJobRequest(status="running"), session)
        await sync.wait_for_background()
        while_running = (len(job_reads(ctx.talon)), await read_row(ctx))
        async with ctx.db.session() as session:
            await ai_analyst_routes.update_job_route(JOB, UpdateJobRequest(status=status), session)
        await sync.wait_for_background()
        lists = {
            name: (await client.get(f"/talon/actions?scope=alert&alert_id={ALERT}", headers=as_user(name))).json()["actions"]
            for name in ("resp", "admin", "ana", "globex_resp")
        }
        pending = (await client.get("/talon/actions?scope=pending", headers=as_user("resp"))).json()["actions"]
        mine = (await client.get("/talon/actions?scope=mine", headers=as_user("resp"))).json()["actions"]
        reads = {name: (await client.get(f"/talon/actions/{rid}", headers=as_user(name))).status_code for name in ("resp", "ana")}
        return rid, while_running, await read_row(ctx), await mirrored(ctx), job_reads(ctx.talon), lists, pending, mine, reads

    rid, while_running, read, rows, requests, lists, pending, mine, reads = run(scenario)
    assert while_running == (0, None)  # a running job is never read
    assert (read.state, read.cards, read.refused, read.attempts) == ("done", 1, 0, 1) and read.read_at is not None
    (row,) = rows
    assert (row.id, row.job_id, row.thread_id, row.alert_id, row.level, row.model) == (rid, JOB, None, ALERT, 1, MODEL)
    assert (row.requester_user_id, row.action, row.state, row.customer_code) == (cards.REQUESTER, "collect_artifact", "pending", ACME)
    # Read once, as CoPilot's job mirror: an admin for the job's customer only, no person's id.
    (request,) = requests
    assert request.method == "GET" and request.url.path == f"/v2/jobs/{JOB}/actions"
    headers = {k: request.headers[k] for k in ("x-talon-user", "x-talon-role", "x-talon-customers", "x-talon-tags", "x-talon-untagged")}
    assert headers == {
        "x-talon-user": "copilot-job-mirror",
        "x-talon-role": "admin",
        "x-talon-customers": ACME,
        "x-talon-tags": "*",
        "x-talon-untagged": "true",
    }
    # Shown to a D47 approver (a responder with the customer, an admin), never to an analyst or another customer's.
    assert [a["id"] for a in lists["resp"]] == [rid] and [a["id"] for a in lists["admin"]] == [rid]
    assert lists["ana"] == [] and lists["globex_resp"] == []
    (shown,) = lists["resp"]
    assert (shown["job_id"], shown["thread_id"], shown["alert_id"], shown["level"], shown["model"]) == (JOB, None, ALERT, 1, MODEL)
    assert shown["can_decide"] is True and shown["is_requester"] is False and shown["deny_reason"] is None
    assert [a["id"] for a in pending] == [rid] and mine == []
    assert reads == {"resp": 200, "ana": 404}


def test_an_alerts_cards_list_needs_its_alert_id_and_only_with_it():
    async def scenario(client, ctx):
        return [
            (await client.get(f"/talon/actions{query}", headers=as_user("resp"))).status_code
            for query in ("?scope=alert", "?scope=pending&alert_id=1", "?scope=mine&alert_id=1", "?scope=alert&alert_id=0")
        ]

    assert run(scenario) == [400, 400, 400, 422]


@pytest.mark.parametrize("off", ["v2", "switch"])
def test_nothing_is_read_while_talon_v2_or_the_automation_switch_is_off(off):
    async def scenario(client, ctx):
        if off == "switch":
            await set_policy(ctx, level_1="propose", automation=False)
        await add_job(ctx, ended_age=timedelta(minutes=5))
        ctx.talon.card()
        outcome = await cards.read_job(JOB)
        counts = await cards.run_catch_up()
        return outcome, counts, job_reads(ctx.talon), await read_row(ctx), await mirrored(ctx)

    outcome, counts, requests, read, rows = run(scenario, enabled=off != "v2")
    assert outcome == "off" and not any(counts.values())
    assert requests == [] and read is None and rows == []


def test_a_job_is_read_once_and_again_only_when_it_is_marked_ended_again():
    async def scenario(client, ctx):
        await add_job(ctx)
        rid = ctx.talon.card()
        t0 = utcnow()
        first = await cards.read_job(JOB, now=t0)
        again = await cards.read_job(JOB, now=t0 + timedelta(seconds=30))
        # talon-analyst (or a person) marks the job ended again: the read after it reads it again.
        async with ctx.db.session() as session:
            await session.execute(update(AiAnalystJob).values(completed_at=t0 + timedelta(minutes=1)))
            await session.commit()
        ctx.talon.records[rid]["args"]["artifact_name"] = "Windows.Network.Netstat"  # a changed proposal
        reread = await cards.read_job(JOB, now=t0 + timedelta(minutes=2))
        after = await cards.read_job(JOB, now=t0 + timedelta(minutes=3))
        return (first, again, reread, after), len(job_reads(ctx.talon)), await read_row(ctx), await row_of(ctx, rid)

    outcomes, requests, read, row = run(scenario)
    assert outcomes == ("done", "skipped", "done", "skipped") and requests == 2
    assert (read.state, read.cards, read.attempts) == ("done", 1, 2)
    # A card already mirrored is refreshed, never bound again; talon-analyst never changes a proposal.
    assert row.state == "refused" and row.state_reason == "the record changed after it was mirrored"


def test_talon_analysts_404_is_no_cards():
    async def scenario(client, ctx):
        await add_job(ctx, talon=False)  # a job talon-analyst doesn't know (or a talon-analyst without cards)
        return await cards.read_job(JOB), await read_row(ctx), len(job_reads(ctx.talon))

    outcome, read, requests = run(scenario)
    assert outcome == "done" and (read.state, read.cards, read.refused, read.last_error) == ("done", 0, 0, None) and requests == 1


def test_a_read_without_a_usable_answer_is_retried_by_the_catch_up_with_its_back_off():
    async def scenario(client, ctx):
        await add_job(ctx)
        rid = ctx.talon.card()
        unavailable(ctx)
        t0 = utcnow()
        steps = [await cards.read_job(JOB, now=t0)]
        first = await read_row(ctx)
        steps.append(await cards.run_catch_up(now=t0 + timedelta(seconds=30)))  # not due yet
        steps.append(await cards.run_catch_up(now=t0 + timedelta(seconds=61)))  # due: fails again
        second = await read_row(ctx)
        ctx.talon.intercept = None
        steps.append(await cards.run_catch_up(now=t0 + timedelta(minutes=4)))
        return t0, steps, first, second, await read_row(ctx), await mirrored(ctx), rid

    t0, steps, first, second, last, rows, rid = run(scenario)
    assert steps[0] == "failed"
    assert (first.state, first.attempts, first.next_attempt_at, first.last_error) == (
        "failed",
        1,
        t0 + timedelta(minutes=1),
        "no usable answer (503)",
    )
    assert not any(steps[1].values())
    assert steps[2]["failed"] == 1 and (second.attempts, second.next_attempt_at) == (2, t0 + timedelta(seconds=61) + timedelta(minutes=2))
    assert steps[3]["done"] == 1 and (last.state, last.cards, last.last_error, last.next_attempt_at) == ("done", 1, None, None)
    assert [r.id for r in rows] == [rid]


def test_the_back_off_doubles_to_every_30_minutes():
    assert [cards.backoff(n) for n in (1, 2, 3, 4, 5, 6, 7, 50)] == [timedelta(minutes=m) for m in (1, 2, 4, 8, 16, 30, 30, 30)]


def test_the_catch_up_reads_an_ended_job_the_hook_missed():
    async def scenario(client, ctx):
        await trigger(ctx, ago=timedelta(minutes=30))
        await add_job(ctx, age=timedelta(minutes=10), ended_age=timedelta(minutes=3))
        rid = ctx.talon.card()
        await add_job(ctx, "copilot-inv-1-recent", ended_age=timedelta(minutes=1))  # the hook's still
        await add_job(ctx, "copilot-inv-1-old", age=timedelta(hours=25), ended_age=timedelta(hours=24, minutes=50))
        await add_job(ctx, "copilot-inv-1-running", status="running", age=timedelta(minutes=5))
        counts = await cards.run_catch_up()
        return counts, [r.url.path for r in job_reads(ctx.talon)], await mirrored(ctx), rid

    counts, paths, rows, rid = run(scenario)
    assert counts["done"] == 1 and paths == [f"/v2/jobs/{JOB}/actions"] and [r.id for r in rows] == [rid]


def test_the_catch_up_takes_over_a_read_left_half_done_and_abandons_one_past_the_cards_lifetime():
    stale, expired, gone = "copilot-inv-1-stale", "copilot-inv-1-expired", "copilot-inv-1-gone"

    async def scenario(client, ctx):
        now = utcnow()
        await trigger(ctx, ago=timedelta(minutes=50))
        await add_job(ctx, stale, age=timedelta(minutes=40), ended_age=timedelta(minutes=30))
        rid = ctx.talon.card(stale)
        await add_job(ctx, expired, age=timedelta(hours=25), ended_age=timedelta(hours=25))
        async with ctx.db.session() as session:
            session.add_all(
                [
                    TalonJobCardRead(job_id=stale, state="reading", attempts=1, created_at=now, updated_at=now - timedelta(minutes=20)),
                    TalonJobCardRead(
                        job_id=expired,
                        state="failed",
                        attempts=9,
                        next_attempt_at=now - timedelta(minutes=1),
                        created_at=now,
                        updated_at=now,
                    ),
                    TalonJobCardRead(job_id=gone, state="failed", attempts=1, next_attempt_at=now, created_at=now, updated_at=now),
                ],
            )
            await session.commit()
        counts = await cards.run_catch_up()
        paths = [r.url.path for r in job_reads(ctx.talon)]
        return counts, {j: await read_row(ctx, j) for j in (stale, expired, gone)}, await mirrored(ctx), rid, paths

    counts, reads, rows, rid, paths = run(scenario)
    assert (counts["done"], counts["abandoned"], counts["skipped"]) == (1, 1, 1)
    assert (reads[stale].state, reads[stale].cards, reads[stale].attempts) == ("done", 1, 2) and [r.id for r in rows] == [rid]
    # Its cards have expired: talon-analyst isn't even asked.
    assert (reads[expired].state, reads[expired].next_attempt_at, reads[expired].last_error) == (
        "abandoned",
        None,
        "the job's cards have expired",
    )
    assert (reads[gone].state, reads[gone].last_error) == ("abandoned", "the job is gone, or not ended")
    assert paths == [f"/v2/jobs/{stale}/actions"]


def test_a_failing_read_is_abandoned_when_its_next_try_would_come_after_the_cards_lifetime():
    async def scenario(client, ctx):
        await trigger(ctx, ago=timedelta(hours=24))
        await add_job(ctx, age=timedelta(hours=23, minutes=59, seconds=30), ended_age=timedelta(hours=23))
        ctx.talon.card()
        unavailable(ctx)
        return await cards.read_job(JOB), await read_row(ctx)

    outcome, read = run(scenario)
    assert outcome == "abandoned" and (read.state, read.next_attempt_at, read.last_error) == ("abandoned", None, "no usable answer (503)")


def test_marking_an_old_job_ended_again_reads_nothing():
    """A PATCH to an ended status sets ``completed_at`` to now, whoever sends it: a job created more
    than a day ago is never read again, so its cards can't come back and its model isn't recorded."""

    async def scenario(client, ctx):
        await trigger(ctx, ago=timedelta(hours=25, minutes=5))
        await add_job(ctx, status="running", age=timedelta(hours=25))
        ctx.talon.card(created_at=harness.now() - timedelta(hours=25), model=OTHER_MODEL)
        async with ctx.db.session() as session:
            await ai_analyst_routes.update_job_route(JOB, UpdateJobRequest(status="completed"), session)
        await sync.wait_for_background()
        return job_reads(ctx.talon), await read_row(ctx), await mirrored(ctx), (await settings_row(ctx)).automation_model

    requests, read, rows, model = run(scenario)
    assert requests == [] and read is None and rows == [] and model is None


@pytest.mark.parametrize(
    "change",
    [
        {"customer_code": GLOBEX},
        {"alert_id": 2},
        {"alert_id": "1"},
        {"job_id": OTHER_JOB},
        {"actions": {"not": "a list"}},
    ],
    ids=["customer", "alert", "alert-as-text", "job", "actions"],
)
def test_an_answer_that_is_not_coPilots_own_job_mirrors_nothing(change):
    async def scenario(client, ctx):
        await add_job(ctx)
        ctx.talon.card()
        tamper(ctx, answer=lambda data: data.update(change))
        return await cards.read_job(JOB), await read_row(ctx), await mirrored(ctx)

    outcome, read, rows = run(scenario)
    assert (
        outcome == "failed" and (read.state, read.last_error) == ("failed", "talon-analyst's answer is not this job's cards") and rows == []
    )


# ── the binding ───────────────────────────────────────────────────────────────


async def _two_agents(ctx):
    async with ctx.db.session() as session:
        session.add(agent_row(vid=OTHER_VID, agent_id="022"))
        await session.commit()


async def _agent(ctx, **values):
    async with ctx.db.session() as session:
        await session.execute(update(harness.Agents).values(**values))
        await session.commit()


def _item(**values):
    def edit(card):
        card.update(values)

    return lambda ctx: tamper(ctx, item=edit)


def _args(**values):
    return lambda ctx: tamper(ctx, item=lambda card: card["args"].update(values))


def _provenance(**values):
    return lambda ctx: tamper(ctx, item=lambda card: card["provenance"].update(values))


def _sync(fn):
    async def setup(ctx):
        fn(ctx)

    return setup


NO_AGENT = "its host is not on exactly one root-org agent carrying its client"
BINDINGS = {
    "another job": (_sync(_item(job_id=OTHER_JOB)), "it is another job's"),
    "another customer": (_sync(_item(customer_code=GLOBEX)), "it is another customer's"),
    "another alert": (_sync(_item(alert_id=2)), "it is another alert's"),
    "another alert in its provenance": (_sync(_provenance(alert_id=2)), "it is another alert's"),
    "requested by a person": (_sync(_item(user_id="5")), "the investigation didn't request it"),
    "not a collection": (_sync(_item(action="endpoint_command")), "it isn't an action an investigation proposes"),
    "not in the catalogue": (_sync(_args(artifact_name="Windows.System.CmdShell")), "CoPilot can't run it as proposed"),
    "another host in its arguments": (_sync(_args(hostname="WIN-ACME-02")), "CoPilot can't run it as proposed"),
    "another level": (_sync(_item(level=2)), "CoPilot doesn't classify it at its automation level"),
    "level off": (lambda ctx: set_policy(ctx, level_1="off"), cards.LEVEL_OFF),
    "level on shadow": (lambda ctx: set_policy(ctx, level_1="shadow"), cards.LEVEL_OFF),
    "no policy": (lambda ctx: set_policy(ctx, level_1=None), cards.LEVEL_OFF),
    "two agents for the host": (_two_agents, NO_AGENT),
    "another client": (lambda ctx: _agent(ctx, velociraptor_id=OTHER_VID), NO_AGENT),
    "another org": (lambda ctx: _agent(ctx, velociraptor_org="acme"), NO_AGENT),
    "no trigger": (lambda ctx: _delete_triggers(ctx), talon_triggers.NO_TRIGGER),
    "a trigger sent after the job began": (lambda ctx: trigger(ctx, at=utcnow() + timedelta(seconds=5)), talon_triggers.NO_TRIGGER),
    "a trigger too long before the job": (lambda ctx: trigger(ctx, ago=timedelta(hours=2, minutes=1)), talon_triggers.NO_TRIGGER),
    "a portal trigger": (lambda ctx: trigger(ctx, source="portal"), talon_triggers.PORTAL_TRIGGER),
    "a replay": (lambda ctx: trigger(ctx, source="replay"), talon_triggers.REPLAY_TRIGGER),
    "a host the alert didn't name": (
        lambda ctx: trigger(ctx, assets=[{"asset_name": "WIN-ACME-02", "velociraptor_id": OTHER_VID}]),
        talon_triggers.NOT_ALERT_HOST,
    ),
}


async def _delete_triggers(ctx):
    async with ctx.db.session() as session:
        await session.execute(delete(TalonInvestigationTrigger))
        await session.commit()


@pytest.mark.parametrize("case", list(BINDINGS))
def test_a_card_that_does_not_bind_is_never_mirrored(case):
    setup, reason = BINDINGS[case]
    lines = []

    async def scenario(client, ctx):
        await add_job(ctx)
        rid = ctx.talon.card()
        await setup(ctx)
        sink = logger.add(lambda m: lines.append(str(m)), level="WARNING")
        try:
            outcome = await cards.read_job(JOB)
        finally:
            logger.remove(sink)
        listed = (await client.get(f"/talon/actions?scope=alert&alert_id={ALERT}", headers=as_user("admin"))).json()["actions"]
        return rid, outcome, await read_row(ctx), await mirrored(ctx), listed

    rid, outcome, read, rows, listed = run(scenario)
    assert outcome == "done" and (read.state, read.cards, read.refused) == ("done", 0, 1)
    assert rows == [] and listed == []
    (refusal,) = [line for line in lines if f"card {rid} not mirrored" in line]
    assert refusal.rstrip().endswith(reason) and f"Talon job {JOB}" in refusal and HOST not in refusal


def test_the_alert_of_another_customer_never_binds():
    async def scenario(client, ctx):
        await add_job(ctx, alert_id=ctx.globex_alert_id)
        ctx.talon.card(alert_id=ctx.globex_alert_id)
        return await cards.read_job(JOB), await read_row(ctx), await mirrored(ctx)

    outcome, read, rows = run(scenario)
    assert outcome == "done" and (read.cards, read.refused) == (0, 1) and rows == []


def test_a_card_is_never_mirrored_by_its_own_get():
    async def scenario(client, ctx):
        await add_job(ctx)
        rid = ctx.talon.card()
        before = (await client.get(f"/talon/actions/{rid}", headers=as_user("resp"))).status_code
        unbound = await mirrored(ctx)
        await cards.read_job(JOB)
        after = (await client.get(f"/talon/actions/{rid}", headers=as_user("resp"))).status_code
        return before, unbound, after

    assert run(scenario) == (404, [], 200)


def test_a_job_id_that_is_not_talon_analysts_is_never_read():
    async def scenario(client, ctx):
        outcomes = [await cards.read_job(job_id) for job_id in ("..", "a/b", "x" * 65, "")]
        cards.read_later("../threads")
        await sync.wait_for_background()
        return outcomes, ctx.talon.requests

    outcomes, requests = run(scenario)
    assert outcomes == ["skipped"] * 4 and requests == []


# ── approving ─────────────────────────────────────────────────────────────────


def test_an_approved_card_runs_with_the_limits_and_its_audit_names_the_alert_job_and_card():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        response = await approve(client, "resp", rid)
        return rid, response, ctx

    rid, response, ctx = run(scenario)
    assert response.status_code == 200 and response.json()["action"]["state"] == "executed"
    ((kind, body, kwargs),) = ctx.vr.starts
    assert kind == "collect" and (body["hostname"], body["velociraptor_id"], body["artifact_name"]) == (HOST, VID, PSLIST)
    # The automated starts' resource limits, values as written (chat's run sets none).
    assert kwargs == {"literal_values": True, "limits": talon_collections.collect_start_limits()}
    (route_audit,) = ctx.quarantine_audit.await_args_list
    assert route_audit.kwargs["action"] == AuditAction.ARTIFACT_COLLECT and route_audit.kwargs["actor_username"] == "resp"
    assert route_audit.kwargs["new_value"] == {
        "artifact_name": PSLIST,
        "velociraptor_id": VID,
        "alert_id": ALERT,
        "job_id": JOB,
        "talon_action_id": rid,
        "automation_level": 1,
    }
    # The claim and the result name the job, never a thread.
    (claim,) = claims(ctx.talon, rid)
    (result,) = results(ctx.talon, rid)
    assert claim["job_id"] == JOB and "thread_id" not in claim and claim["outcome"] == "approved"
    assert result["job_id"] == JOB and "thread_id" not in result and result["result"]["flow_id"] == FLOW
    assert ctx.talon.records[rid]["status"] == "executed"
    assert audit_actions(ctx) == [(AuditAction.TALON_ACTION_APPROVE, "success"), (AuditAction.TALON_ACTION_EXECUTE, "success")]


def test_a_card_on_auto_runs_too():
    """talon-analyst turns an ``auto`` call it downgrades (an injection flag, a cap) into a card."""

    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        return await approve(client, "resp", rid)

    response = run(scenario, level_1="auto")
    assert response.status_code == 200 and response.json()["action"]["state"] == "executed"


@pytest.mark.parametrize("lenient", [False, True], ids=["talon refuses", "copilot refuses"])
def test_only_a_d47_approver_decides_a_card(lenient):
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        ctx.talon.lenient = lenient  # even if talon-analyst answered them, CoPilot refuses
        refused = {name: await approve(client, name, rid) for name in ("ana", "demoted", "globex_resp", "portal")}
        return {name: r.status_code for name, r in refused.items()}, claims(ctx.talon), await row_of(ctx, rid), ctx.vr.starts

    statuses, posted, row, starts = run(scenario)
    refusal = 403 if lenient else 404
    assert statuses == {"ana": refusal, "demoted": refusal, "globex_resp": refusal, "portal": 403}
    assert posted == [] and starts == [] and row.state == "pending"


def test_d47_sees_the_cards_alert():
    async def scenario(client, ctx):
        row = TalonActionRequest(
            id=str(uuid.uuid4()),
            job_id=JOB,
            alert_id=ctx.globex_alert_id,
            level=1,
            customer_code=ACME,
            action="collect_artifact",
            target=dict(TARGET),
            args=card_args(),
        )
        outcomes = {}
        async with ctx.db.session() as session:
            for name, alert_id in (("resp", ctx.globex_alert_id), ("admin", ctx.globex_alert_id), ("admin", None), ("resp", ALERT)):
                row.alert_id = alert_id
                try:
                    await execution.check_d47(user_ns(name), row, session)
                    outcomes[(name, alert_id)] = "ok"
                except HTTPException as e:
                    outcomes[(name, alert_id)] = (e.status_code, e.detail)
        return outcomes, ctx.globex_alert_id

    outcomes, globex = run(scenario)
    assert outcomes[("resp", globex)][0] in (403, 404)  # a responder without GLOBEX can't see its alert
    assert outcomes[("admin", globex)] == (403, "the alert is not this proposal's customer's")
    assert outcomes[("admin", None)] == (409, "this proposal names no alert")
    assert outcomes[("resp", ALERT)] == "ok"


async def _definitions_unreadable(ctx):
    ctx.stack_patch = patch.object(talon_collections, "current_hashes", AsyncMock(side_effect=HTTPException(status_code=502, detail="x")))
    ctx.stack_patch.start()


BEFORE_THE_CLAIM = {
    "the switch off": (lambda ctx: set_policy(ctx, level_1="propose", automation=False), cards.AUTOMATION_OFF),
    "no policy": (lambda ctx: set_policy(ctx, level_1=None), cards.NO_POLICY),
    "the level off": (lambda ctx: set_policy(ctx, level_1="off"), cards.LEVEL_OFF),
    "the level on shadow": (lambda ctx: set_policy(ctx, level_1="shadow"), cards.LEVEL_OFF),
    "off the allowlist": (lambda ctx: settings(ctx, collect_allowed_artifacts=["Linux.Sys.Pslist"]), cards.NOT_ALLOWED),
    "no allowlist": (lambda ctx: settings(ctx, collect_allowed_artifacts=None), cards.NOT_ALLOWED),
    "a changed definition": (lambda ctx: settings(ctx, collect_definition_hashes={PSLIST: {PSLIST: "0" * 64}}), cards.DEFINITION_CHANGED),
    "no pin": (lambda ctx: settings(ctx, collect_definition_hashes=None), cards.DEFINITION_CHANGED),
    "unreadable definitions": (_definitions_unreadable, cards.DEFINITIONS_UNREADABLE + cards.TRY_AGAIN),
}


@pytest.mark.parametrize("case", list(BEFORE_THE_CLAIM))
def test_the_levels_policy_is_checked_before_the_claim(case):
    setup, reason = BEFORE_THE_CLAIM[case]

    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        await setup(ctx)
        try:
            response = await approve(client, "resp", rid)
        finally:
            if getattr(ctx, "stack_patch", None) is not None:
                ctx.stack_patch.stop()
        return response, claims(ctx.talon), await row_of(ctx, rid), ctx.vr.starts, ctx.talon.records[rid]["status"]

    response, posted, row, starts, status = run(scenario)
    assert response.status_code == 409 and message(response) == f"not run: {reason}"
    assert posted == [] and starts == [] and row.state == "pending" and row.decision is None and status == "pending"


def test_the_levels_policy_is_checked_again_after_the_claim():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)

        async def lower_the_level(request):
            if request.method == "POST" and request.url.path.endswith("/outcome") and json.loads(request.content)["outcome"] == "approved":
                await set_policy(ctx, level_1="off")  # an admin lowers it while the approval waits for its claim
            return None

        ctx.talon.intercept = lower_the_level
        response = await approve(client, "resp", rid)
        return response, await row_of(ctx, rid), results(ctx.talon, rid), ctx.vr.starts, ctx

    response, row, posted, starts, ctx = run(scenario)
    assert response.status_code == 200 and response.json()["action"]["state"] == "failed"
    assert starts == [] and row.state == "failed" and row.execution_result["message"] == f"not run: {cards.LEVEL_OFF}"
    assert [p["outcome"] for p in posted] == ["failed"] and posted[0]["job_id"] == JOB
    assert audit_actions(ctx) == [(AuditAction.TALON_ACTION_APPROVE, "success"), (AuditAction.TALON_ACTION_EXECUTE, "failure")]


def test_a_level_2_card_runs_on_the_customers_list_and_the_deployments_approval():
    async def scenario(client, ctx):
        await level_2(ctx)
        rid, outcome = await read_and_card(ctx, artifact=DNS, level=2)
        response = await approve(client, "resp", rid)
        return outcome, response, ctx

    outcome, response, ctx = run(scenario)
    assert outcome == "done" and response.status_code == 200 and response.json()["action"]["state"] == "executed"
    ((_, body, kwargs),) = ctx.vr.starts
    assert body["artifact_name"] == DNS and kwargs["limits"] == talon_collections.collect_start_limits()
    (route_audit,) = ctx.quarantine_audit.await_args_list
    assert route_audit.kwargs["new_value"]["automation_level"] == 2


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"listed": False}, cards.NOT_ON_LIST),
        ({"approved": False}, cards.NOT_APPROVED),
        ({"mode": "shadow", "target": "shadow"}, cards.LEVEL_OFF),
        ("changed", cards.DEFINITION_CHANGED),
    ],
    ids=["not-listed", "not-approved", "shadow", "changed-definition"],
)
def test_a_level_2_card_is_held_to_level_2s_own_policy(change, reason):
    async def scenario(client, ctx):
        await level_2(ctx)
        rid, _ = await read_and_card(ctx, artifact=DNS, level=2)
        if change == "changed":
            await settings(ctx, level_2_definition_hashes={DNS: {DNS: "0" * 64}})
        else:
            await level_2(ctx, **change)
        return await approve(client, "resp", rid), claims(ctx.talon), ctx.vr.starts

    response, posted, starts = run(scenario)
    assert response.status_code == 409 and message(response) == f"not run: {reason}" and posted == [] and starts == []


# ── denying, withdrawing ──────────────────────────────────────────────────────


def test_denying_a_card_needs_a_reason_from_the_gates_list():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        missing = await client.post(f"/talon/actions/{rid}/deny", headers=as_user("resp"))
        empty = await deny_with(client, "resp", rid, {})
        bogus = await deny_with(client, "resp", rid, {"reason": "BORED"})
        extra = await deny_with(client, "resp", rid, {"reason": "NOT_NEEDED", "comment": "x"})
        before = (claims(ctx.talon), (await row_of(ctx, rid)).state)
        denied = await deny_with(client, "resp", rid, {"reason": "NOT_NEEDED"})
        return [r.status_code for r in (missing, empty, bogus, extra)], message(missing), before, denied, claims(ctx.talon), ctx, rid

    statuses, text, before, denied, posted, ctx, rid = run(scenario)
    assert statuses == [400, 400, 422, 422] and text == cards.REASON_REQUIRED and before == ([], "pending")
    assert denied.status_code == 200
    out = denied.json()["action"]
    assert (out["state"], out["decision"], out["deny_reason"]) == ("denied", "deny", "NOT_NEEDED")
    (claim,) = posted
    assert claim == {"job_id": JOB, "outcome": "denied", "decided_by": "5", "copilot_ref": claim["copilot_ref"]}
    assert ctx.talon.records[rid]["status"] == "denied"
    assert audit_actions(ctx) == [(AuditAction.TALON_ACTION_DENY, "success")]


def test_a_chat_proposals_reason_stays_optional_and_its_claim_names_the_thread():
    async def scenario(client, ctx):
        first = ctx.talon.add("set_alert_status", alert_id=ctx.alert_id)
        second = ctx.talon.add("set_alert_status", alert_id=ctx.alert_id)
        for rid in (first, second):
            await client.get(f"/talon/actions/{rid}", headers=as_user("ana"))
        plain = await client.post(f"/talon/actions/{first}/deny", headers=as_user("ana"))
        reasoned = await deny_with(client, "ana", second, {"reason": "DUPLICATE"})
        return plain, reasoned, claims(ctx.talon)

    plain, reasoned, posted = run(scenario)
    assert plain.status_code == 200 and plain.json()["action"]["deny_reason"] is None
    assert reasoned.status_code == 200 and reasoned.json()["action"]["deny_reason"] == "DUPLICATE"
    assert [set(p) - {"copilot_ref"} for p in posted] == [{"thread_id", "outcome", "decided_by"}] * 2
    assert all(p["thread_id"] == THREAD for p in posted)


def test_a_card_cannot_be_withdrawn():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        response = await client.post(f"/talon/actions/{rid}/withdraw", headers=as_user("resp"))
        return response, [r for r in ctx.talon.requests if r.url.path.endswith("/withdraw")], await row_of(ctx, rid)

    response, sent, row = run(scenario)
    assert response.status_code == 404 and sent == [] and row.state == "pending"


# ── the gate ──────────────────────────────────────────────────────────────────


async def seed_cards(ctx, specs):
    """Mirror rows of decided cards, one per spec (``state``, ``decision``, ``deny_reason``, and
    ``level``, ``model``, ``customer``, ``age``, ``chat`` overrides); their ids, in order."""
    now, rows = utcnow(), []
    for i, spec in enumerate(specs):
        spec = dict(spec)
        age, chat = spec.pop("age", timedelta(0)), spec.pop("chat", False)
        rows.append(
            TalonActionRequest(
                id=str(uuid.uuid4()),
                thread_id=THREAD if chat else None,
                job_id=None if chat else JOB,
                alert_id=None if chat else ALERT,
                level=None if chat else spec.pop("level", 2),
                model=None if chat else spec.pop("model", MODEL),
                tool_call_id=f"talon-slot-{i}",
                customer_code=spec.pop("customer", ACME),
                requester_user_id="5" if chat else cards.REQUESTER,
                action="collect_artifact",
                side_effect="endpoint-action",
                target=dict(TARGET),
                args=card_args(DNS),
                reason="",
                links=False,
                provenance={},
                talon_status="pending",
                expires_at=now + timedelta(hours=24),
                decided_at=now - age + timedelta(seconds=i),
                synced_at=now,
                created_at=now - age,
                updated_at=now,
                state_changed_at=now,
                **spec,
            ),
        )
    async with ctx.db.session() as session:
        session.add_all(rows)
        await session.commit()
    return [row.id for row in rows]


def approved(state="executed", **over):
    return {"decision": "approve", "state": state, **over}


def denied(reason, state="denied", **over):
    return {"decision": "deny", "state": state, "deny_reason": reason, **over}


def test_decided_cards_are_the_gates_evidence():
    specs = [
        approved(),  # agrees
        approved("failed"),  # agrees: approved, whatever the run did
        approved("claim_lost"),  # agrees until talon-analyst says otherwise
        approved("claiming"),  # in flight: neither
        denied("NOT_NEEDED"),  # disagrees
        denied("UNSAFE"),  # disagrees
        denied("DUPLICATE"),  # a neutral reason: neither
        denied("NOT_NEEDED", state="refused"),  # talon-analyst refused the denial: neither
        {"state": "expired"},  # nobody decided: neither
        {"state": "pending"},
        approved(model=OTHER_MODEL),  # another epoch
        approved(level=3),  # another level
        approved(customer=GLOBEX),  # another customer
        approved(age=timedelta(days=91)),  # out of the window
        approved(chat=True),  # a chat proposal is never the gate's
    ]

    async def scenario(client, ctx):
        ids = await seed_cards(ctx, specs)
        start_ids = await add_starts(ctx, agrees(1), level=2, model=MODEL)
        async with ctx.db.session() as session:
            now = utcnow()
            card_only = await gate.card_evidence(session, ACME, 2, MODEL, now)
            both = await gate.evidence(session, ACME, 2, MODEL, now)
            newest = await gate._newest_evidence(session, ACME, 2, MODEL, now)
        return ids, start_ids, card_only, both, newest

    ids, start_ids, card_only, both, newest = run(scenario)
    assert card_only == (3, 5) and both == (4, 6)
    assert newest == (start_ids[0], ids[5])  # the newest counted card by its decision (UNSAFE's)


def test_deciding_a_card_reviews_the_gate_at_once_and_an_earned_is_named_by_it():
    async def scenario(client, ctx):
        await level_2(ctx, target="auto")
        await set_model(ctx, MODEL)
        start_ids = await add_starts(ctx, agrees(10), level=2, model=MODEL)
        rid, _ = await read_and_card(ctx, artifact=DNS, level=2)
        response = await approve(client, "resp", rid)
        async with ctx.db.session() as session:
            queued = (await session.execute(select(NotificationOutbox))).scalars().all()
        return response, rid, start_ids, await policy_row(ctx), queued, ctx

    response, rid, start_ids, policy, queued, ctx = run(scenario)
    assert response.status_code == 200 and response.json()["action"]["state"] == "executed"
    # The card's own "waiting" notification (AP-5-6) when it was mirrored, then the gate's news.
    waiting, key = f"talon_card:waiting:{rid}", f"automation:earned:{ACME}:2:{start_ids[-1]}:{rid}"
    assert [row.dedupe_key for row in queued] == [waiting, key] and ctx.kicked == [waiting, key]
    earned = policy.gate["2"]["earned"]
    assert (earned["agreed"], earned["decided"], earned["start_id"], earned["card_id"]) == (11, 11, start_ids[-1], rid)
    assert policy.level_2_mode == "propose"  # earned, never raised: only an admin promotes it


@pytest.mark.parametrize("reason, kept", [("NOT_NEEDED", False), ("DUPLICATE", True)])
def test_a_quality_denial_counts_against_talon_and_a_neutral_one_neither_way(reason, kept):
    async def scenario(client, ctx):
        await level_2(ctx, target="auto")
        await set_model(ctx, MODEL)
        await add_starts(ctx, agrees(11), level=2, model=MODEL)
        await gate.review_customer(ACME)  # 11 of 11: earned, marked
        marked = "earned" in (await policy_row(ctx)).gate["2"]
        rid, _ = await read_and_card(ctx, artifact=DNS, level=2)
        response = await deny_with(client, "resp", rid, {"reason": reason})
        return marked, response, await policy_row(ctx)

    marked, response, policy = run(scenario)
    assert marked and response.status_code == 200 and response.json()["action"]["deny_reason"] == reason
    # 11 of 12 is under level 2's floor: the mark goes, so earning it again is news again.
    assert ("earned" in (policy.gate or {}).get("2", {})) is kept


def test_a_demotion_that_leaves_the_level_earned_names_the_newest_card_too():
    async def scenario(client, ctx):
        await level_2(ctx, mode="auto", target="auto")
        await set_model(ctx, MODEL)
        start_ids = await add_starts(ctx, agrees(30), level=2, model=MODEL)
        (card,) = await seed_cards(ctx, [approved()])
        async with ctx.db.session() as session:
            row = await session.get(TalonAutomationPolicy, ACME)
            news = await gate.demote(session, row, 2, "MARKS", "two marks", utcnow(), MODEL)
            await session.commit()
        return start_ids, card, news, await policy_row(ctx)

    start_ids, card, news, policy = run(scenario)
    assert news is not None and policy.level_2_mode == "propose"
    earned = policy.gate["2"]["earned"]
    assert (earned["agreed"], earned["decided"], earned["start_id"], earned["card_id"]) == (31, 31, start_ids[-1], card)


def test_the_read_of_a_job_that_just_ended_records_its_investigation_model():
    async def scenario(client, ctx):
        before = (await settings_row(ctx)).automation_model
        await read_and_card(ctx)
        return before, (await settings_row(ctx)).automation_model

    assert run(scenario) == (None, MODEL)


@pytest.mark.parametrize("case", ["an old card", "a card without its time", "two models", "one card of two old"])
def test_old_cards_or_two_models_record_no_model(case):
    """The model is recorded by when talon-analyst proposed the cards, never by when the job was last
    marked ended: here every job ended just now (as a repeated PATCH would leave it)."""

    async def scenario(client, ctx):
        old = harness.now() - timedelta(hours=2, minutes=1)
        await trigger(ctx, ago=timedelta(hours=3))
        await add_job(ctx, age=timedelta(hours=2, minutes=30))
        if case == "an old card":
            ctx.talon.card(created_at=old)
        elif case == "a card without its time":
            ctx.talon.card(created_at=None)
        elif case == "two models":
            ctx.talon.card(slot=1)
            ctx.talon.card(slot=2, model=OTHER_MODEL)
        else:
            ctx.talon.card(slot=1, created_at=old)
            ctx.talon.card(slot=2)
        outcome = await cards.read_job(JOB)
        return outcome, await read_row(ctx), (await settings_row(ctx)).automation_model

    outcome, read, model = run(scenario)
    assert outcome == "done" and read.refused == 0 and read.cards >= 1 and model is None


def test_fresh_model_is_the_one_model_of_recent_cards():
    now = utcnow()

    def body(model, age):
        return TalonActionBody.model_validate(
            {
                "id": str(uuid.uuid4()),
                "job_id": JOB,
                "tool_call_id": "talon-slot-1",
                "customer_code": ACME,
                "user_id": cards.REQUESTER,
                "action": "collect_artifact",
                "target": TARGET,
                "args": card_args(),
                "status": "pending",
                "model": model,
                "created_at": None if age is None else (now - age).isoformat() + "+00:00",
                "expires_at": (now + timedelta(hours=1)).isoformat() + "+00:00",
            },
        )

    minute = timedelta(minutes=1)
    assert cards.fresh_model([body(MODEL, minute), body(MODEL, 2 * minute), body(None, minute)], now) == MODEL
    assert cards.fresh_model([], now) is None
    assert cards.fresh_model([body(None, minute)], now) is None
    assert cards.fresh_model([body(MODEL, minute), body(OTHER_MODEL, minute)], now) is None
    assert cards.fresh_model([body(MODEL, minute), body(MODEL, timedelta(hours=2, seconds=1))], now) is None
    assert cards.fresh_model([body(MODEL, None)], now) is None


# ── the migration and the job ─────────────────────────────────────────────────


def test_the_migration_binds_cards_to_jobs_and_downgrades():
    import sqlalchemy as sa

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    base, migration = _migration("m5_11a_for_ap5", M5_11A_MIGRATION), _migration("ap5_migration", MIGRATION)
    assert (migration.revision, migration.down_revision) == ("d106c5a2e7b4", "d105a6e3c2b8")
    assert set(migration.COLUMNS) <= set(TalonActionRequest.__table__.columns.keys())
    assert {f"ix_talon_action_request_{c}" for c in migration.INDEXED} <= {i.name for i in TalonActionRequest.__table__.indexes}
    assert {i.name for i in TalonJobCardRead.__table__.indexes} == {
        "ix_talon_job_card_read_state",
        "ix_talon_job_card_read_next_attempt_at",
    }
    insert = (
        "INSERT INTO talon_action_request (id, thread_id, tool_call_id, customer_code, requester_user_id, action, side_effect, "
        "target, args, reason, provenance, talon_status, expires_at) VALUES (:id, :thread, 'call', 'ACME', :user, "
        "'collect_artifact', 'endpoint-action', '{}', '{}', '', '{}', 'pending', '2026-12-03')"
    )
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        operations = Operations(MigrationContext.configure(conn))
        with patch.object(base, "op", operations), patch.object(migration, "op", operations):
            base.upgrade()
            before = {c["name"] for c in sa.inspect(conn).get_columns("talon_action_request")}
            conn.execute(sa.text(insert), {"id": "chat", "thread": THREAD, "user": "5"})
            migration.upgrade()
            inspector = sa.inspect(conn)
            columns = {c["name"]: c for c in inspector.get_columns("talon_action_request")}
            assert set(columns) == before | set(migration.COLUMNS) and columns["thread_id"]["nullable"] is True
            assert set(TalonActionRequest.__table__.columns.keys()) == set(columns) | {
                "state_changed_at",
                "reminded_at",
            }  # d5b11a2b3c4d's, d106f2a9c4e1's
            assert {c["name"] for c in inspector.get_columns("talon_job_card_read")} == set(TalonJobCardRead.__table__.columns.keys())
            indexes = {i["name"] for i in inspector.get_indexes("talon_action_request")}
            assert {"ix_talon_action_request_job_id", "ix_talon_action_request_alert_id", "ix_talon_action_request_thread_id"} <= indexes
            conn.execute(sa.text(insert.replace(":thread", "NULL")), {"id": "card", "user": cards.REQUESTER})
            conn.execute(sa.text("UPDATE talon_action_request SET job_id = :job WHERE id = 'card'"), {"job": JOB})
            migration.downgrade()
            inspector = sa.inspect(conn)
            columns = {c["name"]: c for c in inspector.get_columns("talon_action_request")}
            assert set(columns) == before and columns["thread_id"]["nullable"] is False
            assert "talon_job_card_read" not in inspector.get_table_names()
            # A card can't outlive its job id; the chat proposal stays.
            assert [r[0] for r in conn.execute(sa.text("SELECT id FROM talon_action_request"))] == ["chat"]


def test_the_catch_up_job_is_registered_and_admin_only():
    from app.schedulers import scheduler
    from app.schedulers.routes.scheduler import ADMIN_ONLY_JOBS
    from app.schedulers.services.invoke_talon_job_card_reads import JOB_ID
    from app.schedulers.services.invoke_talon_job_card_reads import (
        invoke_talon_job_card_reads,
    )
    from tests.test_scheduler_job_registration import _known_job_ids

    assert JOB_ID in _known_job_ids() and JOB_ID in ADMIN_ONLY_JOBS
    assert scheduler.get_function_by_name(JOB_ID) is invoke_talon_job_card_reads


def test_a_failed_catch_up_tick_raises_nothing():
    from app.schedulers.services import invoke_talon_job_card_reads as job

    with patch.object(job, "run_catch_up", AsyncMock(side_effect=RuntimeError("database gone"))):
        asyncio.run(job.invoke_talon_job_card_reads())
