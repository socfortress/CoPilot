"""Automation level 2's artifact collections (talon-analyst plan AP-6a; SPEC D105): what the Talon
service account may start, or record as would-have-run, at level 2, and how an admin approves level
2's artifacts and lists them per customer (``services/talon_collections.py``,
``services/talon_automation.py``, ``talon_catalogue.LEVEL_2_ARTIFACTS``).

The harness is ``test_talon_automation_policy``'s (real routers, a real in-memory database, the ACME
alert sent by the pipeline with HOST as its asset, ACME at level 1 ``auto`` and the switch on).

Pinned here:
- level 2's artifacts are the catalogue's entries outside the auto-run subset, as talon-analyst has
  them, ``NetstatEnriched`` included with its pins (D105 b); by name only: the pins, never a
  settable value (D105 a);
- a level-2 start runs only with level 2 effectively on ``auto``, the artifact on the customer's
  list, approved for the deployment and pinned, and its definitions unchanged; each refusal is its
  fixed text and starts nothing;
- one level-2 start per alert, apart from level 1's two slots (Q9), on starts and dry runs alike;
- a dry run on ``shadow``, and until AP-5 on ``propose`` (D105 d), records ``would_start``;
- the policy ``PUT`` adds only approved level-2 artifacts, and keeps names already stored;
- the approval (``level_2_artifacts`` on the collections setting) is an admin's, pinned afresh when
  saved, left alone when not sent, never touching level 1's pins, audited;
- the migration adds and drops the two columns on AP-2b's head.

Run with: cd backend && python -m pytest tests/test_talon_automation_level_2.py
"""

import os
from contextlib import ExitStack
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from sqlalchemy import update  # noqa: E402

import app.connectors.velociraptor.services.artifacts as artifacts_service  # noqa: E402
from app.audit.models.audit import AuditAction  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonAutomationPolicy  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonConnectorSettings  # noqa: E402
from app.connectors.talon.services import talon_automation as automation  # noqa: E402
from app.connectors.talon.services import talon_collections  # noqa: E402
from app.connectors.talon.services import talon_triggers  # noqa: E402
from app.connectors.velociraptor.services import collection_policy  # noqa: E402
from app.connectors.velociraptor.services import talon_catalogue  # noqa: E402
from tests.test_talon_actions import ACME  # noqa: E402
from tests.test_talon_actions import as_user  # noqa: E402
from tests.test_talon_automation_policy import JOB  # noqa: E402
from tests.test_talon_automation_policy import MIGRATION  # noqa: E402
from tests.test_talon_automation_policy import SERVICES_BOUND  # noqa: E402
from tests.test_talon_automation_policy import _migration  # noqa: E402
from tests.test_talon_automation_policy import dry_runs  # noqa: E402
from tests.test_talon_automation_policy import message  # noqa: E402
from tests.test_talon_automation_policy import policy_audits  # noqa: E402
from tests.test_talon_automation_policy import policy_url  # noqa: E402
from tests.test_talon_automation_policy import put_body  # noqa: E402
from tests.test_talon_automation_policy import refusal_audits  # noqa: E402
from tests.test_talon_automation_policy import run  # noqa: E402
from tests.test_talon_automation_policy import starts  # noqa: E402
from tests.test_talon_collect_start import SETTINGS  # noqa: E402
from tests.test_talon_collect_start import body  # noqa: E402
from tests.test_talon_collect_start import (  # noqa: E402,F401 - autouse
    built_in_velociraptor_definitions,
)
from tests.test_talon_collect_start import call  # noqa: E402
from tests.test_talon_collect_start import collect_audits  # noqa: E402
from tests.test_talon_collect_start import pins_for  # noqa: E402
from tests.test_talon_collect_start import set_policy  # noqa: E402
from tests.test_talon_endpoint_actions import FLOW  # noqa: E402

DNS = "Windows.System.DNSCache"  # on the fake host's artifact list
PREFETCH = "Windows.Forensics.Prefetch"
NETSTAT_ENRICHED = "Windows.Network.NetstatEnriched"
NETSTAT_PINS = [{"key": "DumpProcess", "value": "N"}, {"key": "KillProcess", "value": "N"}]
DNS_BOUND = {**body(DNS), "job_id": JOB}
# talon-analyst's `talon.endpoint_catalogue.CATALOGUE` outside `AUTO_RUN` at `6b785ff`: artifact → pins.
TALON_ANALYST_LEVEL_2 = {
    "Windows.Network.NetstatEnriched": {"DumpProcess": "N", "KillProcess": "N"},
    "Windows.Persistence.PermanentWMIEvents": {},
    "Windows.System.DNSCache": {},
    "Windows.Sys.Users": {},
    "Windows.Forensics.Prefetch": {},
    "Windows.EventLogs.EvtxHunter": {},
    "Linux.Sys.Users": {},
    "Linux.Sys.LastUserLogin": {},
    "Linux.Ssh.AuthorizedKeys": {"AlsoUpload": "N"},
    "Linux.Syslog.SSHLogin": {},
}
AP6A_MIGRATION = MIGRATION.with_name("d105a6e3c2b8_add_talon_level_2_approval.py")


async def approve(ctx, approved, pins=None):
    """The deployment's level-2 approval: ``approved`` with their pins (or ``pins`` as given)."""
    hashes = pins if pins is not None else (await pins_for(approved) if approved is not None else None)
    async with ctx.db.session() as session:
        await session.execute(
            update(TalonConnectorSettings)
            .where(TalonConnectorSettings.connector_name == "Talon")
            .values(level_2_allowed_artifacts=approved, level_2_definition_hashes=hashes),
        )
        await session.commit()


def level_2(mode="auto", listed=(DNS,), approved=(DNS,), pins=None):
    """ACME's level 2 on ``mode`` (the effective mode) with ``listed`` on its list, and ``approved``
    approved for the deployment."""

    async def setup(ctx):
        await approve(ctx, list(approved) if approved is not None else None, pins)
        await set_policy(ctx, level_1="auto", level_2_mode=mode, level_2_artifacts=list(listed) if listed is not None else None)

    return setup


# ── the catalogue ─────────────────────────────────────────────────────────────


def test_level_2_artifacts_are_the_catalogue_outside_auto_run_as_talon_analyst_has_them():
    assert talon_catalogue.LEVEL_2_ARTIFACTS == set(talon_catalogue.TALON_CATALOGUE) - set(talon_catalogue.TALON_AUTO_RUN)
    assert {name: dict(talon_catalogue.TALON_CATALOGUE[name].pinned) for name in talon_catalogue.LEVEL_2_ARTIFACTS} == TALON_ANALYST_LEVEL_2
    assert all(automation.classify(name) == 2 for name in talon_catalogue.LEVEL_2_ARTIFACTS)


@pytest.mark.parametrize(
    "name, parameters, refused",
    [
        (DNS, [], False),
        (NETSTAT_ENRICHED, [("DumpProcess", "N"), ("KillProcess", "N")], False),
        (NETSTAT_ENRICHED, [], True),  # its pins are always sent
        (NETSTAT_ENRICHED, [("DumpProcess", "Y"), ("KillProcess", "N")], True),
        (NETSTAT_ENRICHED, [("DumpProcess", "N"), ("KillProcess", "N"), ("IPRegex", "10.0.0.1")], True),  # settable: a person's
        (PREFETCH, [("binaryRegex", "evil")], True),
        ("Windows.System.Pslist", [], True),  # level 1's
        ("Generic.Collectors.File", [], True),  # not in the catalogue
    ],
)
def test_level_2_is_by_name_only_at_the_catalogues_pins(name, parameters, refused):
    assert (talon_catalogue.level_2_violation(name, parameters) is not None) is refused


# ── the start ─────────────────────────────────────────────────────────────────


def test_a_listed_approved_level_2_artifact_starts_on_auto_and_is_recorded():
    (response,), vr, ctx = starts(DNS_BOUND, setup=level_2())
    assert response.status_code == 200 and response.json()["flow_id"] == FLOW and len(vr.starts) == 1
    (row,) = ctx.starts_after
    assert (row.level, row.mode, row.verdict, row.artifact, row.flow_id) == (2, "auto", "started", DNS, FLOW)
    assert len(collect_audits(ctx)) == 1
    (audit,) = [a for a in ctx.audit_rows if a.action == AuditAction.TALON_AUTOMATION_START.value]
    assert audit.new_value["level"] == 2 and audit.new_value["artifact"] == DNS
    # Level 2 never takes one of level 1's per-alert slots.
    assert ctx.cap is None or ctx.cap.starts == 0


@pytest.mark.parametrize(
    "setup, payload, text",
    [
        (level_2(listed=()), DNS_BOUND, automation.NOT_ON_LIST),
        (level_2(listed=None), DNS_BOUND, automation.NOT_ON_LIST),
        (level_2(approved=()), DNS_BOUND, talon_collections.LEVEL_2_NOT_APPROVED),
        (level_2(approved=None), DNS_BOUND, talon_collections.LEVEL_2_NOT_APPROVED),
        # By name only: a settable value is refused, and so is a pin left out.
        (
            level_2(listed=(PREFETCH,), approved=(PREFETCH,)),
            body(PREFETCH, [{"key": "binaryRegex", "value": "x"}]),
            talon_collections.SERVICE_REFUSED,
        ),
        (level_2(listed=(NETSTAT_ENRICHED,), approved=(NETSTAT_ENRICHED,)), body(NETSTAT_ENRICHED), talon_collections.SERVICE_REFUSED),
        # The definition approved isn't Velociraptor's now.
        (level_2(pins={DNS: {DNS: "0" * 64}}), DNS_BOUND, talon_collections.LEVEL_2_DEFINITION_CHANGED),
        (level_2(pins={}), DNS_BOUND, talon_collections.LEVEL_2_DEFINITION_CHANGED),
        # Anything not effectively on auto starts nothing.
        (level_2(mode="off"), DNS_BOUND, automation.LEVEL_OFF),
        (level_2(mode="shadow"), DNS_BOUND, automation.LEVEL_SHADOW),
        (level_2(mode="propose"), DNS_BOUND, automation.LEVEL_PROPOSE),
    ],
)
def test_a_level_2_start_is_refused_with_its_fixed_text(setup, payload, text):
    (response,), vr, ctx = starts(payload, setup=setup)
    assert response.status_code == 403 and message(response) == text
    assert vr.starts == [] and collect_audits(ctx) == [] and ctx.starts_after == []


def test_one_level_2_start_per_alert_apart_from_level_1s_slots():
    (a, b), vr, ctx = starts(DNS_BOUND, DNS_BOUND, setup=level_2())
    assert a.status_code == 200 and b.status_code == 429 and message(b) == automation.LEVEL_2_ALERT_CAP
    assert len(vr.starts) == 1 and len(ctx.starts_after) == 1
    # One level-2 start leaves level 1 its two slots; the third level-1 start is level 1's cap.
    responses, vr, ctx = starts(DNS_BOUND, SERVICES_BOUND, SERVICES_BOUND, SERVICES_BOUND, setup=level_2())
    assert [r.status_code for r in responses] == [200, 200, 200, 429] and message(responses[3]) == talon_triggers.ALERT_CAP
    assert [(r.level, r.verdict) for r in ctx.starts_after] == [(2, "started"), (1, "started"), (1, "started")]


def test_the_reservation_reads_the_customers_list_again():
    """An artifact taken off the customer's list between the first checks and the reservation is not
    started (CoPilot enforces its current policy)."""
    real_check = talon_triggers.check
    seen = {}

    async def check(*args, **kwargs):
        binding = await real_check(*args, **kwargs)
        async with seen["ctx"].db.session() as session:
            await session.execute(
                update(TalonAutomationPolicy).where(TalonAutomationPolicy.customer_code == ACME).values(level_2_artifacts=[]),
            )
            await session.commit()
        return binding

    async def setup(ctx):
        seen["ctx"] = ctx
        await level_2()(ctx)

    with patch.object(talon_triggers, "check", check):
        (response,), vr, ctx = starts(DNS_BOUND, setup=setup)
    assert response.status_code == 403 and message(response) == automation.NOT_ON_LIST
    assert vr.starts == [] and ctx.starts_after == []


# ── the dry run ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("mode", ["shadow", "auto", "propose"])
def test_a_level_2_dry_run_records_would_start_on_shadow_auto_and_until_ap_5_propose(mode):
    (response,), vr, ctx = dry_runs(DNS_BOUND, setup=level_2(mode=mode))
    out = response.json()
    assert response.status_code == 200 and (out["verdict"], out["level"], out["mode"]) == ("would_start", 2, mode)
    (row,) = ctx.starts_after
    assert (row.level, row.mode, row.verdict) == (2, "shadow", "would_start") and vr.starts == []


def test_level_1_on_propose_is_still_refused_on_a_dry_run():
    async def setup(ctx):
        await set_policy(ctx, level_1="propose")

    (response,), vr, ctx = dry_runs(SERVICES_BOUND, setup=setup)
    assert response.json()["verdict"] == "refused" and response.json()["code"] == "LEVEL_PROPOSE"


@pytest.mark.parametrize(
    "setup, code",
    [
        (level_2(listed=()), "NOT_ON_LIST"),
        (level_2(approved=()), "LEVEL_2_NOT_APPROVED"),
        (level_2(pins={}), "DEFINITION_CHANGED"),
        (level_2(mode="off"), "LEVEL_OFF"),
    ],
)
def test_a_refused_level_2_dry_run_records_its_code(setup, code):
    (response,), vr, ctx = dry_runs(DNS_BOUND, setup=setup)
    assert response.json()["verdict"] == "refused" and response.json()["code"] == code and response.json()["level"] == 2
    (row,) = ctx.starts_after
    assert (row.level, row.verdict, row.code) == (2, "refused", code) and vr.starts == []


def test_dry_runs_cap_level_2_per_alert_apart_from_level_1():
    responses, vr, ctx = dry_runs(DNS_BOUND, DNS_BOUND, SERVICES_BOUND, SERVICES_BOUND, SERVICES_BOUND, setup=level_2(mode="shadow"))
    out = [r.json() for r in responses]
    assert [o["verdict"] for o in out] == ["would_start", "refused", "would_start", "would_start", "refused"]
    assert out[1]["code"] == "LEVEL_2_ALERT_CAP" and out[4]["code"] == "ALERT_CAP" and vr.starts == []


# ── the policy's list ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "listed, approved, text",
    [
        ([DNS], [], automation.NOT_APPROVED_ARTIFACTS),
        ([DNS, PREFETCH], [DNS], automation.NOT_APPROVED_ARTIFACTS),
        (["Windows.System.Pslist"], ["Windows.System.Pslist"], automation.BAD_ARTIFACTS),  # level 1's, whatever is stored
        (["Not.An.Artifact"], [], automation.BAD_ARTIFACTS),
    ],
)
def test_the_put_adds_only_approved_level_2_artifacts(listed, approved, text):
    async def setup(ctx):
        await approve(ctx, approved)

    (response,), vr, ctx = run([("admin", "PUT", policy_url(), put_body(level_1="auto", level_2_artifacts=listed))], setup=setup)
    assert response.status_code == 400 and message(response) == text
    assert [a["details"] for a in refusal_audits(ctx)] == [f"Refused (HTTP 400): {text}"] and policy_audits(ctx) == []


def test_the_put_stores_approved_artifacts_and_keeps_names_already_stored():
    async def setup(ctx):
        await approve(ctx, [DNS, NETSTAT_ENRICHED])
        # A name stored before AP-6a (or approved, then withdrawn) stays on a re-save.
        await set_policy(ctx, level_1="auto", level_2_artifacts=["Linux.Sys.Users"])

    calls = [
        ("admin", "PUT", policy_url(), put_body(level_1="auto", level_2_artifacts=["Linux.Sys.Users", NETSTAT_ENRICHED, DNS])),
        ("admin", "GET", policy_url(), None),
    ]
    (put, read), vr, ctx = run(calls, setup=setup)
    assert put.status_code == 200, put.json()
    assert read.json()["level_2_artifacts"] == ["Linux.Sys.Users", NETSTAT_ENRICHED, DNS]  # sorted
    assert read.json()["level_2_approved_artifacts"] == [NETSTAT_ENRICHED, DNS]


# ── the approval (the collections setting) ────────────────────────────────────


def settings_put(level_2=..., allowed=None):
    out = {"service_username": None, "allowed_artifacts": allowed}
    if level_2 is not ...:
        out["level_2_artifacts"] = level_2
    return out


def test_an_admin_approves_level_2_artifacts_pinned_afresh_and_audited():
    async def scenario(client, ctx):
        with patch.object(talon_collections, "record_audit_event", ctx.audit):
            before = await client.get(SETTINGS, headers=as_user("admin"))
            refused = await client.put(SETTINGS, json=settings_put([DNS]), headers=as_user("ana"))
            put = await client.put(SETTINGS, json=settings_put([PREFETCH, DNS, PREFETCH]), headers=as_user("admin"))
            kept = await client.put(SETTINGS, json=settings_put(allowed=["Windows.System.Pslist"]), headers=as_user("admin"))
            cleared = await client.put(SETTINGS, json=settings_put(None), headers=as_user("admin"))
        return before, refused, put, kept, cleared, ctx

    before, refused, put, kept, cleared, ctx = call(scenario)
    assert before.json()["level_2_artifacts"] is None and before.json()["level_2_catalogue"] == TALON_ANALYST_LEVEL_2
    assert refused.status_code == 403
    pins = {a: collection_policy.definition_hashes([{"name": a, "compiled_in": True}]) for a in [DNS, PREFETCH]}
    assert put.status_code == 200 and put.json()["level_2_artifacts"] == [PREFETCH, DNS]  # sorted, each once
    assert put.json()["level_2_definition_hashes"] == pins and put.json()["level_2_definitions_match"] == {DNS: True, PREFETCH: True}
    # Not sent: level 2's approval and pins stay, and level 1's save never touches them.
    assert kept.json()["level_2_artifacts"] == [PREFETCH, DNS] and kept.json()["level_2_definition_hashes"] == pins
    assert kept.json()["allowed_artifacts"] == ["Windows.System.Pslist"]
    assert cleared.json()["level_2_artifacts"] is None and cleared.json()["level_2_definition_hashes"] == {}
    assert cleared.json()["allowed_artifacts"] is None
    events = [c.kwargs for c in ctx.audit.await_args_list]
    assert [e["action"] for e in events] == [AuditAction.CONNECTOR_UPDATE] * 3
    assert events[0]["new_value"]["level_2_allowed_artifacts"] == [PREFETCH, DNS]
    assert events[0]["new_value"]["level_2_definition_hashes"] == pins
    assert events[1]["old_value"]["level_2_allowed_artifacts"] == events[1]["new_value"]["level_2_allowed_artifacts"] == [PREFETCH, DNS]


@pytest.mark.parametrize("names", [["Windows.System.Pslist"], ["Not.An.Artifact"], [DNS, "Windows.System.CmdShell"]])
def test_only_level_2_artifacts_can_be_approved(names):
    async def scenario(client, ctx):
        response = await client.put(SETTINGS, json=settings_put(names), headers=as_user("admin"))
        after = await client.get(SETTINGS, headers=as_user("admin"))
        return response, after

    response, after = call(scenario)
    assert response.status_code == 400 and message(response) == talon_collections.BAD_LEVEL_2
    assert after.json()["level_2_artifacts"] is None


def test_a_level_2_definition_that_cant_be_pinned_saves_nothing():
    async def lookup(artifact_name, org_id):
        return [{"name": artifact_name, "compiled_in": artifact_name != PREFETCH}]

    async def scenario(client, ctx):
        with ExitStack() as stack:
            collection_policy.clear_auto_run_definitions_cache()
            stack.enter_context(patch.object(artifacts_service, "get_artifact_policy_definitions", lookup))
            response = await client.put(SETTINGS, json=settings_put([DNS, PREFETCH]), headers=as_user("admin"))
            after = await client.get(SETTINGS, headers=as_user("admin"))
        return response, after

    response, after = call(scenario)
    assert response.status_code == 400 and message(response) == talon_collections.LEVEL_2_DEFINITION_REFUSED
    assert after.json()["level_2_artifacts"] is None


# ── the migration ─────────────────────────────────────────────────────────────


def test_the_migration_adds_the_approval_on_ap_2bs_head_and_downgrades():
    import sqlalchemy as sa

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    migration = _migration("ap6a_migration", AP6A_MIGRATION)
    assert (migration.revision, migration.down_revision) == ("d105a6e3c2b8", "b104a2e9c7d1")
    assert set(migration.COLUMNS) <= set(TalonConnectorSettings.__table__.columns.keys())
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE talon_connector_settings (id INTEGER PRIMARY KEY, connector_name VARCHAR(256))"))
        conn.execute(sa.text("INSERT INTO talon_connector_settings (connector_name) VALUES ('Talon')"))

        def columns():
            return {c["name"] for c in sa.inspect(conn).get_columns("talon_connector_settings")}

        with patch.object(migration, "op", Operations(MigrationContext.configure(conn))):
            migration.upgrade()
            assert columns() == {"id", "connector_name", "level_2_allowed_artifacts", "level_2_definition_hashes"}
            row = conn.execute(sa.text("SELECT level_2_allowed_artifacts, level_2_definition_hashes FROM talon_connector_settings")).one()
            assert tuple(row) == (None, None)  # nothing approved until an admin approves it
            migration.downgrade()
            assert columns() == {"id", "connector_name"}
