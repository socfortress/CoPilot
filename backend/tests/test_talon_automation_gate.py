"""The agreement gate for Talon automation levels 2-4 (talon-analyst plan AP-2b; SPEC D104;
``services/talon_automation_gate.py``, ``services/talon_automation.py``).

The harness is ``test_talon_automation_policy``'s (real routers, a real in-memory database, ACME's
level 1 on ``auto`` and the switch on), with rows of ``talon_automation_start`` seeded directly
where a test needs evidence.

Pinned here:
- the numbers: the Wilson bounds give D104's table (11, 16 and 25 agreeing decisions with none
  against; 20, 28 and 42 with one);
- the PUT stores ``auto`` at levels 2-4 as the target and runs it as ``propose``; level 1 is set
  directly; CoPilot enforces the effective mode; a re-saved ``auto`` keeps a level already on it, and
  a target other than ``auto`` clears the level's gate entry;
- promotion: only a level whose target is ``auto``; on evidence (no override), or with
  ``acknowledge_no_evidence`` (an override recorded with the admin); the version, the audit, an
  admin only, the service account refused;
- judgments: an admin or a responder with the customer (another customer's row is a 404), never an
  analyst, a demoted admin or the service account; the reason rules; only a dry run or a start that
  started (or may have); audited ``talon_automation.judgment``; behind "Talon v2";
- the evidence: neutral reasons, other models and rows older than 90 days count neither way;
- demotion, always to ``propose`` with the target kept: one "should not have run" mark at level 4,
  two at level 2, the upper bound under the floor; audited with the gate as actor;
- the model: recorded on the start's and dry run's rows; the first one seen starts the epoch without
  demoting; another demotes every level 2-4 on ``auto``, for every customer; a malformed one is a
  422; an unrecorded change refuses a gated level's dry run but not level 1's start;
- the starts list: the customer's own, newest first, filtered and paged, ``can_judge`` by role;
- the migration: on the current head, its columns the models', the backfill, the downgrade.

Run with: cd backend && python -m pytest tests/test_talon_automation_gate.py
"""
import os
from contextlib import ExitStack
from datetime import timedelta
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import update  # noqa: E402

from app.audit.models.audit import AuditAction  # noqa: E402
from app.audit.models.audit import AuditLog  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonAutomationPolicy  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonAutomationStart  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonConnectorSettings  # noqa: E402
from app.connectors.talon.services import talon_automation as automation  # noqa: E402
from app.connectors.talon.services import talon_automation_gate as gate  # noqa: E402
from app.connectors.talon.services import talon_triggers  # noqa: E402
from tests.test_talon_actions import ACME  # noqa: E402
from tests.test_talon_actions import GLOBEX  # noqa: E402
from tests.test_talon_actions import HOST  # noqa: E402
from tests.test_talon_actions import VID  # noqa: E402
from tests.test_talon_actions import as_user  # noqa: E402
from tests.test_talon_automation_policy import AP2B_MIGRATION  # noqa: E402
from tests.test_talon_automation_policy import AP6F  # noqa: E402
from tests.test_talon_automation_policy import DRY_RUN  # noqa: E402
from tests.test_talon_automation_policy import MIGRATION  # noqa: E402
from tests.test_talon_automation_policy import SERVICES_BOUND  # noqa: E402
from tests.test_talon_automation_policy import _migration  # noqa: E402
from tests.test_talon_automation_policy import policy_url  # noqa: E402
from tests.test_talon_automation_policy import put_body  # noqa: E402
from tests.test_talon_collect_start import HOST_ARTIFACTS  # noqa: E402
from tests.test_talon_collect_start import ROUTE  # noqa: E402
from tests.test_talon_collect_start import SERVICE  # noqa: E402
from tests.test_talon_collect_start import body  # noqa: E402
from tests.test_talon_collect_start import (  # noqa: E402,F401 - autouse
    built_in_velociraptor_definitions,
)
from tests.test_talon_collect_start import call  # noqa: E402
from tests.test_talon_collect_start import configure  # noqa: E402
from tests.test_talon_collect_start import pins_for  # noqa: E402
from tests.test_talon_collect_start import set_policy  # noqa: E402
from tests.test_talon_endpoint_actions import Velociraptor  # noqa: E402

LEVEL_2_ARTIFACT = "Windows.System.DNSCache"  # a catalogue artifact outside the auto-run subset: level 2
MODEL, NEW_MODEL = "claude-sonnet-5-5", "claude-sonnet-6"
OVERRIDE = {"override": {"user_id": 1, "username": "admin", "at": "2026-11-29T12:00:00"}}


def promote_url(code=ACME):
    return f"/talon/v2/automation/{code}/promote"


def starts_url(code=ACME, query=""):
    return f"/talon/v2/automation/{code}/starts{query}"


def judgment_url(start_id):
    return f"/talon/v2/automation/starts/{start_id}/judgment"


def promote_body(level=2, v=1, ack=False):
    return {"level": level, "acknowledge_no_evidence": ack, "expected_version": v}


def agrees(n):
    return [("agree", None)] * n


def disagrees(n, reason="NOT_NEEDED"):
    return [("disagree", reason)] * n


async def add_starts(
    ctx,
    judgments=((None, None),),
    *,
    level=2,
    mode="shadow",
    verdict="would_start",
    customer=ACME,
    model=None,
    age=timedelta(0),
):
    """Rows of ``talon_automation_start``, one per ``(judgment, reason)``; their ids."""
    now = talon_triggers.utcnow()
    rows = [
        TalonAutomationStart(
            customer_code=customer,
            alert_id=1,
            hostname=HOST,
            velociraptor_id=VID,
            level=level,
            mode=mode,
            artifact=LEVEL_2_ARTIFACT,
            parameters=[],
            verdict=verdict,
            created_at=now - age,
            model=model,
            judgment=judgment,
            judgment_reason=reason,
            judged_by_user_id=1 if judgment else None,
            judged_by_username="admin" if judgment else None,
            judged_at=now - age if judgment else None,
        )
        for judgment, reason in judgments
    ]
    async with ctx.db.session() as session:
        session.add_all(rows)
        await session.commit()
        return [row.id for row in rows]


async def set_model(ctx, model):
    async with ctx.db.session() as session:
        row = (await session.execute(select(TalonConnectorSettings))).scalars().first()
        row.automation_model = model
        await session.commit()


def gated_policy(levels, customer=ACME, version=1):
    """A setup: ``customer``'s row with ``levels`` as ``{level: (target, effective, gate entry)}``."""

    async def setup(ctx):
        modes, entries = {}, {}
        for level, (target, effective, entry) in levels.items():
            modes[f"level_{level}_mode"], modes[f"level_{level}_target_mode"] = effective, target
            if entry:
                entries[str(level)] = entry
        await set_policy(ctx, customer=customer, version=version, gate=entries or None, **modes)

    return setup


def chain(*setups):
    async def setup(ctx):
        for one in setups:
            if one is not None:
                await one(ctx)

    return setup


def run(calls, *, setup=None):
    """Configure ACME (level 1 on ``auto``, the switch on), seed with ``setup(ctx)``, send each
    ``(name, method, route, payload)``. Answers the responses and ctx with the policies, the
    settings row, the start rows and the audit rows as they ended."""

    async def scenario(client, ctx):
        with ExitStack() as stack:
            Velociraptor(stack, host_artifacts=HOST_ARTIFACTS)
            stack.enter_context(patch.object(automation, "record_audit_event", ctx.audit))
            await configure(ctx)
            ctx.seeded = await setup(ctx) if setup is not None else None
            responses = [await client.request(method, route, json=payload, headers=as_user(name)) for name, method, route, payload in calls]
            async with ctx.db.session() as session:
                ctx.policies = {p.customer_code: p for p in (await session.execute(select(TalonAutomationPolicy))).scalars().all()}
                ctx.settings = (await session.execute(select(TalonConnectorSettings))).scalars().first()
                ctx.starts_after = (await session.execute(select(TalonAutomationStart).order_by(TalonAutomationStart.id))).scalars().all()
                ctx.audit_rows = (await session.execute(select(AuditLog).order_by(AuditLog.id))).scalars().all()
        return responses, ctx

    return call(scenario)


def level_gate(response, level):
    (entry,) = [g for g in response.json()["level_gates"] if g["level"] == level]
    return entry


def gate_audits(ctx):
    return [a for a in ctx.audit_rows if a.actor_username == gate.GATE_ACTOR]


# ── the numbers ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("level, none_against, one_against", [(2, 11, 20), (3, 16, 28), (4, 25, 42)])
def test_the_bounds_give_d104s_table(level, none_against, one_against):
    floor = gate.FLOORS[level]
    assert gate.agreements_needed(0, 0, floor) == none_against
    assert 1 + gate.agreements_needed(0, 1, floor) == one_against  # the one disagreement plus the agreements
    lower, _ = gate.wilson(none_against, none_against)
    assert lower >= floor > gate.wilson(none_against - 1, none_against - 1)[0]


def test_the_bounds_with_no_decisions_and_the_defaults():
    assert gate.wilson(0, 0) == (0.0, 1.0)
    assert dict(gate.FLOORS) == {2: 0.80, 3: 0.85, 4: 0.90} and gate.Z == 1.645
    assert dict(gate.MARKS_TO_DEMOTE) == {2: 2, 3: 2, 4: 1} and gate.WINDOW == timedelta(days=90)
    assert gate.MIN_DECIDED_TO_DEMOTE == 5 and gate.wilson(0, 1)[1] < min(gate.FLOORS.values())
    assert gate.JUDGMENT_REASONS == gate.QUALITY_REASONS | gate.NEUTRAL_REASONS


# ── the PUT: the target, and the effective mode ───────────────────────────────


async def _level_2_approved(ctx):
    """LEVEL_2_ARTIFACT approved for the deployment, with its pins (talon-analyst plan AP-6a)."""
    async with ctx.db.session() as session:
        await session.execute(
            update(TalonConnectorSettings)
            .where(TalonConnectorSettings.connector_name == "Talon")
            .values(level_2_allowed_artifacts=[LEVEL_2_ARTIFACT], level_2_definition_hashes=await pins_for([LEVEL_2_ARTIFACT])),
        )
        await session.commit()


def test_auto_at_level_2_is_the_target_and_runs_as_propose():
    (put, dry), ctx = run(
        [
            ("admin", "PUT", policy_url(), put_body(level_1="auto", level_2="auto", v=1, level_2_artifacts=[LEVEL_2_ARTIFACT])),
            (SERVICE, "POST", DRY_RUN, {**body(LEVEL_2_ARTIFACT), "job_id": "j-1"}),
        ],
        setup=_level_2_approved,
    )
    assert put.status_code == 200 and put.json()["level_1_mode"] == "auto" and put.json()["level_2_mode"] == "auto"
    entry = level_gate(put, 2)
    assert (entry["target_mode"], entry["effective_mode"], entry["state"]) == ("auto", "propose", "unearned")
    assert entry["agreements_needed"] == 11 and entry["decided"] == 0 and entry["earned"] is False
    row = ctx.policies[ACME]
    assert (row.level_1_mode, row.level_2_mode, row.level_2_target_mode) == ("auto", "propose", "auto")
    # CoPilot enforces the effective mode, propose; until AP-5 a dry run on propose records like shadow
    # (talon-analyst SPEC D105 d), so a level whose target is auto gathers its evidence.
    assert dry.json()["verdict"] == "would_start" and dry.json()["level"] == 2 and dry.json()["mode"] == "propose"
    (audit,) = [a for a in ctx.audit_rows if a.action == AuditAction.TALON_AUTOMATION_POLICY_UPDATE.value]
    assert "level 2 runs as propose until it is promoted" in audit.details and audit.new_value["level_2_target_mode"] == "auto"


def test_a_resaved_auto_keeps_a_level_on_it_and_another_mode_clears_its_entry():
    calls = [
        ("admin", "PUT", policy_url(), put_body(level_1="auto", level_2="auto", v=1, caps={"per_host_hour": 3})),
        ("admin", "PUT", policy_url(), put_body(level_1="auto", level_2="shadow", v=2)),
        ("admin", "PUT", policy_url(), put_body(level_1="auto", level_2="auto", v=3)),
    ]
    (keep, lower, again), ctx = run(calls, setup=gated_policy({2: ("auto", "auto", OVERRIDE)}))
    assert level_gate(keep, 2)["state"] == "override" and level_gate(keep, 2)["effective_mode"] == "auto"
    assert (level_gate(lower, 2)["effective_mode"], level_gate(lower, 2)["state"]) == ("shadow", "not_auto")
    assert level_gate(lower, 2)["override_by_username"] is None
    assert (level_gate(again, 2)["effective_mode"], level_gate(again, 2)["state"]) == ("propose", "unearned")
    assert ctx.policies[ACME].gate is None


def test_a_demoted_level_resaved_as_auto_isnt_raised_again():
    """The risk acknowledgement and the service user's assignment look at the admin's choices: a
    demoted level 4 re-saved as auto needs no new acknowledgement, and stays on propose."""
    demoted = {"demoted": {"at": "2026-11-29T12:00:00", "code": "SHOULD_NOT_HAVE_RUN", "reason": "1 mark", "model": None}}
    (put,), ctx = run(
        [("admin", "PUT", policy_url(), put_body(level_1="auto", level_4="auto", v=1))],
        setup=gated_policy({4: ("auto", "propose", demoted)}),
    )
    assert put.status_code == 200 and level_gate(put, 4)["state"] == "demoted" and level_gate(put, 4)["effective_mode"] == "propose"


# ── promotion ─────────────────────────────────────────────────────────────────


def test_promotion_needs_evidence_or_the_acknowledgement():
    calls = [
        ("admin", "POST", promote_url(), promote_body(2, v=1)),
        ("admin", "POST", promote_url(), promote_body(2, v=1, ack=True)),
    ]
    (refused, promoted), ctx = run(calls, setup=gated_policy({2: ("auto", "propose", None)}))
    assert refused.status_code == 409 and "isn't earned yet: 0 of 0" in refused.json()["message"]
    assert promoted.status_code == 200 and promoted.json()["version"] == 2
    entry = level_gate(promoted, 2)
    assert (entry["effective_mode"], entry["state"], entry["override_by_username"]) == ("auto", "override", "admin")
    assert ctx.policies[ACME].level_2_mode == "auto" and ctx.policies[ACME].gate["2"]["override"]["user_id"] == 1
    (audit,) = [a for a in ctx.audit_rows if a.action == AuditAction.TALON_AUTOMATION_POLICY_UPDATE.value]
    assert audit.new_value["promoted_level"] == 2 and audit.new_value["acknowledge_no_evidence"] is True
    assert audit.old_value["level_2_mode"] == "propose" and audit.new_value["level_2_mode"] == "auto"
    (failure,) = [c.kwargs for c in ctx.audit.await_args_list]  # the refused promotion, audited as a failure
    assert failure["result"].value == "failure" and failure["customer_code"] == ACME


def test_promotion_on_evidence_records_no_override():
    async def evidence(ctx):
        await add_starts(ctx, agrees(11))

    calls = [("admin", "GET", policy_url(), None), ("admin", "POST", promote_url(), promote_body(2, v=1))]
    (get, promoted), ctx = run(calls, setup=chain(gated_policy({2: ("auto", "propose", None)}), evidence))
    assert level_gate(get, 2)["state"] == "earned" and level_gate(get, 2)["agreements_needed"] == 0
    entry = level_gate(promoted, 2)
    assert (entry["state"], entry["effective_mode"], entry["override_by_username"]) == ("auto", "auto", None)
    (audit,) = [a for a in ctx.audit_rows if a.action == AuditAction.TALON_AUTOMATION_POLICY_UPDATE.value]
    assert audit.new_value["acknowledge_no_evidence"] is False and (audit.new_value["agreed"], audit.new_value["decided"]) == (11, 11)


@pytest.mark.parametrize(
    "name, payload, status, text",
    [
        ("admin", promote_body(3, v=1), 409, automation.NOT_TARGET_AUTO),  # level 3's target is off
        ("admin", promote_body(2, v=7), 409, automation.VERSION_CHANGED),
        ("demoted", promote_body(2, v=1), 403, automation.ADMIN_ONLY),
    ],
)
def test_promotion_refusals(name, payload, status, text):
    (response,), ctx = run([(name, "POST", promote_url(), payload)], setup=gated_policy({2: ("auto", "propose", None)}))
    assert response.status_code == status and response.json()["message"] == text
    assert ctx.policies[ACME].level_2_mode == "propose"


def test_promotion_of_a_level_already_on_auto_changes_nothing():
    (response,), ctx = run(
        [("admin", "POST", promote_url(), promote_body(2, v=1))],
        setup=gated_policy({2: ("auto", "auto", OVERRIDE)}),
    )
    assert response.status_code == 200 and response.json()["message"] == "Level 2 is already on auto"
    assert ctx.policies[ACME].version == 1


def test_a_malformed_promotion_is_a_422():
    (one, two), ctx = run(
        [
            ("admin", "POST", promote_url(), promote_body(1, v=1)),  # level 1 isn't gated
            ("admin", "POST", promote_url(), {**promote_body(2, v=1), "extra": True}),
        ],
    )
    assert one.status_code == two.status_code == 422


# ── judgments ─────────────────────────────────────────────────────────────────


def test_an_admin_and_an_assigned_responder_may_judge():
    async def seed(ctx):
        return await add_starts(ctx, [(None, None), (None, None)])

    responses, ctx = run(
        [
            ("admin", "PUT", judgment_url(1), {"judgment": "agree"}),
            ("resp", "PUT", judgment_url(2), {"judgment": "disagree", "reason": "TOO_INTRUSIVE"}),
        ],
        setup=seed,
    )
    assert [r.status_code for r in responses] == [200, 200] and responses[0].headers["cache-control"] == "no-store"
    first, second = ctx.starts_after
    assert (first.judgment, first.judgment_reason, first.judged_by_username) == ("agree", None, "admin")
    assert (second.judgment, second.judgment_reason, second.judged_by_username) == ("disagree", "TOO_INTRUSIVE", "resp")
    assert responses[1].json()["level_gate"]["decided"] == 2 and responses[1].json()["level_gate"]["agreed"] == 1
    audits = [a for a in ctx.audit_rows if a.action == AuditAction.TALON_AUTOMATION_JUDGMENT.value]
    assert [(a.entity_id, a.new_value["judgment"], a.actor_username) for a in audits] == [
        ("1", "agree", "admin"),
        ("2", "disagree", "resp"),
    ]
    assert audits[0].old_value == {"judgment": None, "judgment_reason": None, "judged_by_username": None}


@pytest.mark.parametrize(
    "name, status, text",
    [
        ("ana", 403, None),  # an analyst: not a scope the route takes
        ("demoted", 403, automation.JUDGE_ROLES),  # admin scope in the token, analyst in the database
        (SERVICE, 403, None),
        ("globex_resp", 404, automation.NO_START),  # another customer's row reads as missing
    ],
)
def test_others_may_not_judge(name, status, text):
    async def seed(ctx):
        await add_starts(ctx)

    (response,), ctx = run([(name, "PUT", judgment_url(1), {"judgment": "agree"})], setup=seed)
    assert response.status_code == status and ctx.starts_after[0].judgment is None
    if text is not None:
        assert response.json()["message"] == text


def test_the_reason_rules_and_clearing():
    async def seed(ctx):
        await add_starts(ctx)

    responses, ctx = run(
        [
            ("admin", "PUT", judgment_url(1), {"judgment": "disagree"}),
            ("admin", "PUT", judgment_url(1), {"judgment": "agree", "reason": "OTHER"}),
            ("admin", "PUT", judgment_url(1), {"judgment": "disagree", "reason": "BECAUSE"}),
            ("admin", "PUT", judgment_url(1), {"judgment": "disagree", "reason": "WRONG_TARGET"}),
            ("admin", "PUT", judgment_url(1), {"judgment": None}),
        ],
        setup=seed,
    )
    assert [r.status_code for r in responses] == [400, 400, 422, 200, 200]
    assert responses[0].json()["message"] == automation.REASON_REQUIRED and responses[1].json()["message"] == automation.REASON_NOT_ALLOWED
    (row,) = ctx.starts_after
    assert (row.judgment, row.judgment_reason, row.judged_by_user_id, row.judged_at) == (None, None, None, None)


@pytest.mark.parametrize("mode, verdict, level", [("auto", "failed", 2), ("auto", "reserved", 2), ("shadow", "refused", None)])
def test_only_dry_runs_and_starts_that_may_have_run_are_judged(mode, verdict, level):
    async def seed(ctx):
        await add_starts(ctx, mode=mode, verdict=verdict, level=level)

    (response,), ctx = run([("admin", "PUT", judgment_url(1), {"judgment": "agree"})], setup=seed)
    assert response.status_code == 409 and response.json()["message"] == automation.NOT_JUDGEABLE


def test_the_judgment_and_starts_routes_are_behind_talon_v2():
    async def scenario(client, ctx):
        return [
            await client.put(judgment_url(1), json={"judgment": "agree"}, headers=as_user("admin")),
            await client.get(starts_url(), headers=as_user("admin")),
        ]

    assert [r.status_code for r in call(scenario, enabled=False)] == [404, 404]


# ── the evidence ──────────────────────────────────────────────────────────────


def test_neutral_reasons_other_models_and_old_rows_count_neither_way():
    async def seed(ctx):
        await set_model(ctx, MODEL)
        await add_starts(ctx, agrees(11), model=MODEL)
        await add_starts(ctx, disagrees(5, "DUPLICATE") + disagrees(3, "HOST_UNAVAILABLE"), model=MODEL)
        await add_starts(ctx, disagrees(9), model="claude-sonnet-4")  # another model's runs
        await add_starts(ctx, disagrees(9), model=MODEL, age=timedelta(days=91))  # past the window
        await add_starts(ctx, disagrees(9), model=MODEL, level=3)  # another level
        await add_starts(ctx, disagrees(9), model=MODEL, customer=GLOBEX)  # another customer

    (get,), ctx = run([("admin", "GET", policy_url(), None)], setup=chain(gated_policy({2: ("auto", "propose", None)}), seed))
    entry = level_gate(get, 2)
    assert (entry["agreed"], entry["decided"], entry["state"]) == (11, 11, "earned") and get.json()["automation_model"] == MODEL


# ── demotion ──────────────────────────────────────────────────────────────────


def test_one_should_not_have_run_mark_demotes_level_4():
    async def seed(ctx):
        return await add_starts(ctx, level=4, mode="auto", verdict="started")

    (response,), ctx = run(
        [("resp", "PUT", judgment_url(1), {"judgment": "disagree", "reason": "UNSAFE"})],
        setup=chain(gated_policy({4: ("auto", "auto", OVERRIDE)}, version=3), seed),
    )
    assert response.status_code == 200 and response.json()["message"].endswith("level 4 was demoted to propose")
    entry = response.json()["level_gate"]
    assert (entry["state"], entry["effective_mode"], entry["target_mode"], entry["demoted_code"]) == (
        "demoted",
        "propose",
        "auto",
        gate.SHOULD_NOT_HAVE_RUN,
    )
    row = ctx.policies[ACME]
    assert (row.level_4_mode, row.level_4_target_mode, row.version, row.updated_by_username) == ("propose", "auto", 4, gate.GATE_ACTOR)
    assert "override" not in row.gate["4"] and row.gate["4"]["demoted"]["reason"] == "1 'should not have run' mark in the last 30 days"
    (audit,) = gate_audits(ctx)
    assert audit.action == AuditAction.TALON_AUTOMATION_POLICY_UPDATE.value and audit.actor_user_id is None
    assert audit.old_value == {"level_4_mode": "auto", "override": True, "version": 3}
    assert audit.new_value["level_4_mode"] == "propose" and audit.new_value["demoted_code"] == gate.SHOULD_NOT_HAVE_RUN


def test_level_2_needs_two_marks():
    async def seed(ctx):
        await add_starts(ctx, agrees(11))  # earned
        return await add_starts(ctx, [(None, None), (None, None)], mode="auto", verdict="started")

    responses, ctx = run(
        [
            ("admin", "PUT", judgment_url(12), {"judgment": "disagree", "reason": "NOT_NEEDED"}),
            ("admin", "PUT", judgment_url(13), {"judgment": "disagree", "reason": "NOT_NEEDED"}),
        ],
        setup=chain(gated_policy({2: ("auto", "auto", None)}), seed),
    )
    assert responses[0].json()["level_gate"]["state"] == "auto"
    assert responses[1].json()["level_gate"]["state"] == "demoted" and ctx.policies[ACME].level_2_mode == "propose"


def test_neutral_marks_dont_demote():
    async def seed(ctx):
        return await add_starts(ctx, level=4, mode="auto", verdict="started")

    (response,), ctx = run(
        [("resp", "PUT", judgment_url(1), {"judgment": "disagree", "reason": "HOST_UNAVAILABLE"})],
        setup=chain(gated_policy({4: ("auto", "auto", OVERRIDE)}), seed),
    )
    assert response.json()["level_gate"]["state"] == "override" and ctx.policies[ACME].level_4_mode == "auto"


def test_falling_agreement_demotes():
    async def seed(ctx):
        await add_starts(ctx, agrees(3) + disagrees(6))
        return await add_starts(ctx)

    (response,), ctx = run(
        [("admin", "PUT", judgment_url(10), {"judgment": "disagree", "reason": "WRONG_TARGET"})],
        setup=chain(gated_policy({2: ("auto", "auto", OVERRIDE)}), seed),
    )
    entry = response.json()["level_gate"]
    assert (entry["agreed"], entry["decided"], entry["state"], entry["demoted_code"]) == (3, 10, "demoted", gate.AGREEMENT_FELL)
    assert entry["upper_bound"] < gate.FLOORS[2] and "3 of 10 decisions agreed" in entry["demoted_reason"]


def test_a_thin_record_keeps_an_override():
    """With no agreement, one disagreement already puts the upper bound under every floor (0.73): the
    bound demotes only from ``MIN_DECIDED_TO_DEMOTE`` decisions, so the fifth "would not run" does."""

    async def seed(ctx):
        return await add_starts(ctx, [(None, None)] * 5)

    disagree = {"judgment": "disagree", "reason": "NOT_NEEDED"}  # dry runs: no marks
    responses, ctx = run(
        [("admin", "PUT", judgment_url(n), disagree) for n in range(1, 6)],
        setup=chain(gated_policy({2: ("auto", "auto", OVERRIDE)}), seed),
    )
    first, fifth = responses[0].json()["level_gate"], responses[4].json()["level_gate"]
    assert (first["agreed"], first["decided"], first["state"]) == (0, 1, "override") and first["upper_bound"] < gate.FLOORS[2]
    assert [r.json()["level_gate"]["state"] for r in responses[:4]] == ["override"] * 4
    assert (fifth["decided"], fifth["state"], fifth["demoted_code"]) == (5, "demoted", gate.AGREEMENT_FELL)


# ── the model ─────────────────────────────────────────────────────────────────


def test_a_start_and_a_dry_run_record_their_model():
    (start, dry), ctx = run(
        [
            (SERVICE, "POST", ROUTE, {**SERVICES_BOUND, "model": MODEL}),
            (SERVICE, "POST", DRY_RUN, {**SERVICES_BOUND, "model": MODEL}),
        ],
    )
    assert start.status_code == 200 and dry.status_code == 200
    assert [(r.mode, r.model) for r in ctx.starts_after] == [("auto", MODEL), ("shadow", MODEL)]
    assert ctx.settings.automation_model == MODEL and ctx.settings.automation_model_since is not None


def test_the_first_model_seen_starts_the_epoch_without_demoting():
    (dry,), ctx = run(
        [(SERVICE, "POST", DRY_RUN, {**SERVICES_BOUND, "model": MODEL})],
        setup=gated_policy({2: ("auto", "auto", OVERRIDE)}),
    )
    assert ctx.policies[ACME].level_2_mode == "auto" and gate_audits(ctx)[0].entity_type == "connector"
    assert gate_audits(ctx)[0].new_value == {"automation_model": MODEL} and len(gate_audits(ctx)) == 1


def test_a_new_model_demotes_every_level_2_to_4_on_auto():
    async def seed(ctx):
        await set_model(ctx, MODEL)

    setup = chain(
        gated_policy({2: ("auto", "auto", OVERRIDE), 3: ("auto", "propose", None)}),
        gated_policy({4: ("auto", "auto", OVERRIDE)}, customer=GLOBEX),
        seed,
    )
    (dry,), ctx = run([(SERVICE, "POST", DRY_RUN, {**SERVICES_BOUND, "model": NEW_MODEL})], setup=setup)
    assert dry.status_code == 200 and ctx.settings.automation_model == NEW_MODEL
    acme, globex = ctx.policies[ACME], ctx.policies[GLOBEX]
    assert (acme.level_2_mode, acme.level_3_mode, globex.level_4_mode) == ("propose", "propose", "propose")
    assert acme.gate["2"]["demoted"]["code"] == gate.MODEL_CHANGED and globex.gate["4"]["demoted"]["model"] == NEW_MODEL
    assert acme.level_1_mode == "auto"  # level 1 isn't gated
    epoch, *demotions = gate_audits(ctx)
    assert epoch.old_value == {"automation_model": MODEL} and epoch.new_value == {"automation_model": NEW_MODEL}
    assert sorted(a.customer_code for a in demotions) == [ACME, GLOBEX]


def test_a_malformed_model_is_a_422():
    responses, ctx = run(
        [
            (SERVICE, "POST", ROUTE, {**SERVICES_BOUND, "model": "two words"}),
            (SERVICE, "POST", DRY_RUN, {**SERVICES_BOUND, "model": "x" * 81}),
        ],
    )
    assert [r.status_code for r in responses] == [422, 422] and ctx.starts_after == []


def test_an_unrecorded_model_change_refuses_a_gated_dry_run_but_not_level_1():
    async def broken(session):
        raise RuntimeError("database gone")

    with patch.object(gate, "settings_row", broken):
        (start, dry), ctx = run(
            [
                (SERVICE, "POST", ROUTE, {**SERVICES_BOUND, "model": MODEL}),
                (SERVICE, "POST", DRY_RUN, {**body(LEVEL_2_ARTIFACT), "model": MODEL}),
            ],
        )
    assert start.status_code == 200
    assert dry.status_code == 500 and dry.json()["message"] == gate.MODEL_UNRECORDED


# ── the starts list ───────────────────────────────────────────────────────────


def test_the_starts_list():
    async def seed(ctx):
        await add_starts(ctx, agrees(2) + [(None, None)])
        await add_starts(ctx, level=4, mode="auto", verdict="started")
        await add_starts(ctx, customer=GLOBEX)

    responses, ctx = run(
        [
            ("ana", "GET", starts_url(), None),
            ("admin", "GET", starts_url(query="?level=2&judged=true"), None),
            ("resp", "GET", starts_url(query="?mode=auto"), None),
            ("admin", "GET", starts_url(query="?limit=2"), None),
            ("admin", "GET", starts_url(query="?limit=2&before_id=3"), None),
            ("globex_ana", "GET", starts_url(), None),
            (SERVICE, "GET", starts_url(), None),
        ],
        setup=seed,
    )
    every, judged, auto, first, second, other, service = responses
    assert [s["id"] for s in every.json()["starts"]] == [4, 3, 2, 1] and every.json()["can_judge"] is False
    assert every.json()["starts"][0]["judgeable"] is True and every.json()["starts"][1]["judgment"] is None
    assert [s["id"] for s in judged.json()["starts"]] == [2, 1] and judged.json()["can_judge"] is True
    assert [s["id"] for s in auto.json()["starts"]] == [4] and auto.json()["can_judge"] is True
    assert [s["id"] for s in first.json()["starts"]] == [4, 3] and first.json()["next_before_id"] == 3
    assert [s["id"] for s in second.json()["starts"]] == [2, 1] and second.json()["next_before_id"] == 1
    assert other.status_code == 403 and service.status_code == 403


# ── the policy's answer ───────────────────────────────────────────────────────


def test_the_policy_answers_the_gate():
    (get,), ctx = run([("admin", "GET", policy_url(), None)])
    out = get.json()
    assert [(g["level"], g["floor"], g["marks_to_demote"], g["state"]) for g in out["level_gates"]] == [
        (2, 0.8, 2, "not_auto"),
        (3, 0.85, 2, "not_auto"),
        (4, 0.9, 1, "not_auto"),
    ]
    assert out["no_evidence_acknowledgement_text"] == gate.NO_EVIDENCE_TEXT and out["automation_model"] is None


# ── the migration ─────────────────────────────────────────────────────────────


def test_the_migration_is_on_the_current_head():
    migration = _migration("ap2b_migration", AP2B_MIGRATION)
    assert migration.down_revision == "d7a4c2e91b3f" and migration.revision == "b104a2e9c7d1"
    assert set(migration.POLICY_COLUMNS) | set(migration.STARTS_COLUMNS) | set(migration.SETTINGS_COLUMNS) <= (
        set(TalonAutomationPolicy.__table__.columns.keys())
        | set(TalonAutomationStart.__table__.columns.keys())
        | set(TalonConnectorSettings.__table__.columns.keys())
    )


def test_the_migration_backfills_demotes_and_downgrades():
    import sqlalchemy as sa

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    ap2, ap2b = _migration("ap2_for_ap2b", MIGRATION), _migration("ap2b_ops", AP2B_MIGRATION)
    engine = sa.create_engine("sqlite://")
    insert = (
        "INSERT INTO talon_automation_policy (customer_code, level_1_mode, level_2_mode, level_3_mode, level_4_mode, version, "
        "updated_at, created_at) VALUES (:code, 'auto', :l2, :l3, 'off', 3, '2026-11-01', '2026-11-01')"
    )
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE talon_connector_settings (id INTEGER PRIMARY KEY, connector_name VARCHAR(256))"))
        operations = Operations(MigrationContext.configure(conn))
        with patch.object(ap2, "op", operations), patch.object(ap2b, "op", operations):
            ap2.upgrade()
            conn.execute(sa.text(insert), [{"code": ACME, "l2": "auto", "l3": "shadow"}, {"code": GLOBEX, "l2": "propose", "l3": "off"}])
            ap2b.upgrade()
            inspector = sa.inspect(conn)
            # The models' columns, less AP-6f's (tests/test_talon_file_collections.py).
            for model, table in ((TalonAutomationPolicy, AP6F.POLICY), (TalonAutomationStart, AP6F.STARTS)):
                expected = set(model.__table__.columns.keys()) - set(AP6F.COLUMNS[table])
                assert {c["name"] for c in inspector.get_columns(model.__tablename__)} == expected
            assert set(ap2b.SETTINGS_COLUMNS) <= {c["name"] for c in inspector.get_columns("talon_connector_settings")}
            rows = {
                r.customer_code: r
                for r in conn.execute(
                    sa.text(
                        "SELECT customer_code, level_2_mode, level_2_target_mode, level_3_target_mode, version FROM talon_automation_policy",
                    ),
                )
            }
            assert tuple(rows[ACME])[1:] == ("propose", "auto", "shadow", 4)  # stored auto runs as propose; the version grew
            assert tuple(rows[GLOBEX])[1:] == ("propose", "propose", "off", 3)  # nothing to demote, the version kept
            ap2b.downgrade()
            inspector = sa.inspect(conn)
            assert not set(ap2b.POLICY_COLUMNS) & {c["name"] for c in inspector.get_columns("talon_automation_policy")}
            assert not set(ap2b.STARTS_COLUMNS) & {c["name"] for c in inspector.get_columns("talon_automation_start")}
            assert not set(ap2b.SETTINGS_COLUMNS) & {c["name"] for c in inspector.get_columns("talon_connector_settings")}
            restored = conn.execute(
                sa.text("SELECT level_2_mode FROM talon_automation_policy WHERE customer_code = :c"),
                {"c": ACME},
            ).scalar_one()
            assert restored == "auto"  # the admin's choice, as before D104
