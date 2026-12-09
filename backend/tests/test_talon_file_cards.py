"""A single file an automatic investigation's card asks for (talon-analyst plan AP-6b; SPEC D85 e, D106,
D107): ``collect_endpoint_file`` through ``talon_job_cards``, ``talon_actions``,
``talon_action_execution``, ``talon_automation`` and ``talon_file_collections``.

The harness is ``test_talon_job_cards``' (real routers, a real in-memory database, ACME's alert 1 with
HOST, a Windows 11 agent, as its asset, and a ``CardTalon``) with ``test_talon_file_collections``'
files: the deployment's approval, ACME's globs, the alert's context naming PATH, Velociraptor's
``Generic.Collectors.File`` definition, and the flow's start recorded.

Pinned here:
- **only a card carries it**: a chat record naming the action is never mirrored, planned or run;
- **the binding**: files on ``propose`` or ``auto`` (the stricter of level 2's mode and ``file_mode``),
  a Windows or Linux host, a path already canonical, not denied, allowed by the customer's globs, and
  one the alert or a level-1 flow of the job named; otherwise never mirrored, and logged without the
  path. When a level-1 result can't be read the card is neither mirrored nor refused: the job's other
  cards are, and it is read again. The deployment's approval and its pin are the approval's to check:
  a card that lacks them waits for an admin to put them right;
- **approving** needs a D47 approver; every check, those two included, before the claim (a 409, still
  pending), after the host's lock and under the policy's lock (``failed``, nothing started), each with
  the policy as it is then; the run collects exactly the path as the approver, with the file's pins
  and limits, its start row and audit row written first, then the finisher; a lost flow id or another
  client's is ``unknown``, never finished;
- **the caps**: an approved card meets none, and counts in nothing but the customer's files and bytes
  of the day, which the next automated file meets;
- **its row** is in no list of automated actions, can't be judged and adds nothing to the gate's
  evidence, which counts the decision once;
- a path a level-1 flow named is still a candidate hours later, by the job's own window;
- the stored zip is the approver's, and says who approved it; the card shows where the file is;
- the notifications say what it is, never the path.

Run with: cd backend && python -m pytest tests/test_talon_file_cards.py
"""
import json
import os
from contextlib import ExitStack
from datetime import timedelta
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from loguru import logger  # noqa: E402
from sqlalchemy import delete  # noqa: E402
from sqlalchemy import update  # noqa: E402

import app.connectors.velociraptor.services.artifacts as artifacts_service  # noqa: E402
import tests.test_talon_collect_start as collect_start  # noqa: E402
from app.audit.models.audit import AuditAction  # noqa: E402
from app.connectors.talon.models.talon_v2 import START_VERDICTS  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonActionRequest  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonAutomationStart  # noqa: E402
from app.connectors.talon.services import talon_action_execution as execution  # noqa: E402
from app.connectors.talon.services import talon_action_sync as sync  # noqa: E402
from app.connectors.talon.services import talon_automation as automation  # noqa: E402
from app.connectors.talon.services import talon_automation_gate as gate  # noqa: E402
from app.connectors.talon.services import talon_card_notices as notices  # noqa: E402
from app.connectors.talon.services import talon_collections  # noqa: E402
from app.connectors.talon.services import talon_file_collections as files  # noqa: E402
from app.connectors.talon.services import talon_file_paths as paths  # noqa: E402
from app.connectors.talon.services import talon_job_cards as cards  # noqa: E402
from app.connectors.talon.services import talon_triggers  # noqa: E402
from app.connectors.velociraptor.routes import artifacts as velociraptor_routes  # noqa: E402
from app.connectors.velociraptor.services import collection_policy  # noqa: E402
from app.db.universal_models import AgentDataStore  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import AiAnalystJob  # noqa: E402
from app.notifications.services import outbox  # noqa: E402
from tests.test_talon_actions import ACME  # noqa: E402
from tests.test_talon_actions import GLOBEX  # noqa: E402
from tests.test_talon_actions import HOST  # noqa: E402
from tests.test_talon_actions import VID  # noqa: E402
from tests.test_talon_actions import approve  # noqa: E402
from tests.test_talon_actions import as_user  # noqa: E402
from tests.test_talon_actions import audit_actions  # noqa: E402
from tests.test_talon_actions import claims  # noqa: E402
from tests.test_talon_actions import results  # noqa: E402
from tests.test_talon_actions import row_of  # noqa: E402
from tests.test_talon_automation_policy import audit_rows  # noqa: E402
from tests.test_talon_automation_policy import starts_of  # noqa: E402
from tests.test_talon_collect_start import HOST_ARTIFACTS  # noqa: E402
from tests.test_talon_collect_start import ROUTE  # noqa: E402
from tests.test_talon_collect_start import SERVICE  # noqa: E402
from tests.test_talon_collect_start import (  # noqa: E402,F401 - autouse
    built_in_velociraptor_definitions,
)
from tests.test_talon_collect_start import call  # noqa: E402
from tests.test_talon_collect_start import collect_audits  # noqa: E402
from tests.test_talon_collect_start import configure  # noqa: E402
from tests.test_talon_collect_start import set_policy  # noqa: E402
from tests.test_talon_endpoint_actions import FLOW  # noqa: E402
from tests.test_talon_endpoint_actions import Velociraptor  # noqa: E402
from tests.test_talon_file_collections import FILE  # noqa: E402
from tests.test_talon_file_collections import FILE_DEFINITION  # noqa: E402
from tests.test_talon_file_collections import GLOBS  # noqa: E402
from tests.test_talon_file_collections import PATH  # noqa: E402
from tests.test_talon_file_collections import SHA  # noqa: E402
from tests.test_talon_file_collections import FakeFlow  # noqa: E402
from tests.test_talon_file_collections import FileStarts  # noqa: E402
from tests.test_talon_file_collections import add_start  # noqa: E402
from tests.test_talon_file_collections import column_reader  # noqa: E402
from tests.test_talon_file_collections import definitions  # noqa: E402
from tests.test_talon_file_collections import file_body  # noqa: E402
from tests.test_talon_file_collections import files_on  # noqa: E402
from tests.test_talon_file_collections import set_context  # noqa: E402
from tests.test_talon_file_collections import stored_rows  # noqa: E402
from tests.test_talon_job_cards import ALERT  # noqa: E402
from tests.test_talon_job_cards import JOB  # noqa: E402
from tests.test_talon_job_cards import MODEL  # noqa: E402
from tests.test_talon_job_cards import OTHER_VID  # noqa: E402
from tests.test_talon_job_cards import PSLIST  # noqa: E402
from tests.test_talon_job_cards import TABLES  # noqa: E402
from tests.test_talon_job_cards import TARGET  # noqa: E402
from tests.test_talon_job_cards import CardTalon  # noqa: E402
from tests.test_talon_job_cards import add_job  # noqa: E402
from tests.test_talon_job_cards import message  # noqa: E402
from tests.test_talon_job_cards import mirrored  # noqa: E402
from tests.test_talon_job_cards import read_row  # noqa: E402
from tests.test_talon_job_cards import settings  # noqa: E402
from tests.test_talon_job_cards import settings_row  # noqa: E402
from tests.test_talon_job_cards import tamper  # noqa: E402
from tests.test_talon_job_cards import trigger  # noqa: E402

ACTION = "collect_endpoint_file"
OTHER_PATH = "C:\\Users\\bob\\Downloads\\other.exe"
ARGS = {"hostname": HOST, "velociraptor_id": VID, "file_path": PATH}
REASON = "the alert's dropped file"


def text(refusal):
    """A start refusal's fixed text as a card's reason."""
    return refusal.removeprefix("not started: ")


class FileTalon(CardTalon):
    """``CardTalon`` plus a file's card, as talon-analyst writes it (``workflows.automation._card``,
    AP-6b): the host, its client and the candidate's canonical path; no artifact, no parameters."""

    def file_card(self, job_id=JOB, *, path=PATH, level=2, **over):
        rid = self.card(job_id, level=level, **over)
        record = self.records[rid]
        record.update(action=ACTION, args={**ARGS, "file_path": path}, reason=REASON)
        record["provenance"].pop("catalogue_note")
        record["provenance"]["file_source"] = "data_win_eventdata_image"
        return rid


def proposed(**changes):
    """Files as a customer on ``propose`` has them: level 2 and ``file_mode`` on ``propose``."""
    return files_on(**{"mode": "propose", "file_mode": "propose", **changes})


def run(scenario, *, setup=None, flow_column=None):
    """``test_talon_job_cards``' harness with files: ACME configured, ``setup(ctx)`` (default
    ``proposed()``), the file's start recorded (``ctx.files``) and the finisher's hand-off
    (``ctx.finish_later``); then ``scenario(client, ctx)``."""

    async def outer(client, ctx):
        with ExitStack() as stack:
            ctx.vr = Velociraptor(stack, host_artifacts=HOST_ARTIFACTS)
            ctx.stack = stack
            stack.enter_context(patch.object(artifacts_service, "get_artifact_policy_definitions", definitions(FILE_DEFINITION)))
            if flow_column is not None:
                stack.enter_context(patch.object(artifacts_service, "flow_column", flow_column))
            ctx.files = FileStarts(stack)
            ctx.finish_later = stack.enter_context(patch.object(files, "finish_later", MagicMock()))
            ctx.kicked = []
            stack.enter_context(patch.object(outbox, "kick", ctx.kicked.append))
            stack.enter_context(patch.object(gate, "emit", MagicMock()))
            await configure(ctx)
            await (setup or proposed())(ctx)
            return await scenario(client, ctx)

    with patch.object(collect_start, "AUTOMATION_TABLES", [*TABLES, AgentDataStore.__table__]):
        return call(outer, talon=FileTalon())


async def read_and_card(ctx, **card):
    """An ACME job that just ended, one file card at talon-analyst, read once."""
    await add_job(ctx)
    rid = ctx.talon.file_card(**card)
    return rid, await cards.read_job(JOB)


async def agent(ctx, **values):
    async with ctx.db.session() as session:
        await session.execute(update(Agents).where(Agents.hostname == HOST).values(**values))
        await session.commit()


async def file_starts(ctx):
    return [start for start in await starts_of(ctx) if start.artifact == FILE]


def nothing_started(ctx):
    return ctx.files.calls == [] and ctx.vr.starts == [] and ctx.finish_later.call_count == 0 and collect_audits(ctx) == []


# ── only a card carries it ────────────────────────────────────────────────────


def test_a_file_card_is_shown_to_those_who_decide_it_with_its_path():
    async def scenario(client, ctx):
        rid, outcome = await read_and_card(ctx)
        lists = {
            name: (await client.get(f"/talon/actions?scope=alert&alert_id={ALERT}", headers=as_user(name))).json()["actions"]
            for name in ("resp", "admin", "ana", "globex_resp")
        }
        return rid, outcome, await read_row(ctx), lists

    rid, outcome, read, lists = run(scenario)
    assert outcome == "done" and (read.cards, read.refused) == (1, 0)
    assert lists["ana"] == [] and lists["globex_resp"] == [] and [a["id"] for a in lists["admin"]] == [rid]
    (shown,) = lists["resp"]
    assert (shown["action"], shown["side_effect"], shown["level"], shown["job_id"]) == (ACTION, "endpoint-action", 2, JOB)
    assert shown["args"] == ARGS and shown["can_decide"] is True and shown["file"] is None


def test_a_chat_record_can_never_ask_for_a_file():
    async def scenario(client, ctx):
        rid = ctx.talon.add(ACTION, user="5", target=dict(TARGET), args=dict(ARGS))
        answers = {name: await client.get(f"/talon/actions/{rid}", headers=as_user(name)) for name in ("resp", "admin")}
        approved = await approve(client, "admin", rid)
        return {name: r.status_code for name, r in answers.items()}, approved.status_code, await mirrored(ctx), claims(ctx.talon), ctx

    read, approved, rows, posted, ctx = run(scenario)
    assert set(read.values()) == {502} and approved == 502  # not a record CoPilot can mirror
    assert rows == [] and posted == [] and nothing_started(ctx)


def test_a_file_is_planned_only_for_a_card_and_run_only_with_its_start_row():
    chat = TalonActionRequest(id="a", thread_id="t", action=ACTION, customer_code=ACME, target=dict(TARGET), args=dict(ARGS))
    with pytest.raises(execution.ProposalShape):
        execution.plan_for(chat)
    card = TalonActionRequest(id="a", job_id=JOB, action=ACTION, customer_code=ACME, target=dict(TARGET), args=dict(ARGS))
    plan = execution.plan_for(card)
    assert (plan.file_path, plan.artifact_name, plan.velociraptor_id, plan.card) == (PATH, FILE, VID, None)
    # What the card shows is what the audit keeps.
    assert execution.audited_args(ACTION, ARGS) == ARGS

    async def scenario(client, ctx):
        async with ctx.db.session() as session:
            result = await execution.run(plan, None, session, None)  # never through ``bound_plan``
        return result, await starts_of(ctx), ctx

    result, starts, ctx = run(scenario)
    assert result == {"success": False, "message": "the action failed in CoPilot", "status_code": 500}
    assert starts == [] and nothing_started(ctx)


# ── the binding ───────────────────────────────────────────────────────────────

NOT_AS_PROPOSED = "CoPilot can't run it as proposed"


def _args(**values):
    async def change(ctx):
        tamper(ctx, item=lambda card: card["args"].update(values))

    return change


BINDINGS = {
    "files off": (proposed(file_mode="off"), {}, text(automation.FILE_OFF)),
    "files on shadow": (proposed(file_mode="shadow"), {}, text(automation.FILE_SHADOW)),
    "level 2 off": (proposed(mode="off"), {}, cards.LEVEL_OFF),
    "level 2 on shadow": (proposed(mode="shadow", file_mode="auto"), {}, cards.LEVEL_OFF),
    "a Mac": (proposed(os_name="macOS 14.5"), {}, text(automation.FILE_HOST_OS)),
    # The path: already canonical, for the host's OS, not denied, allowed, and the alert's.
    "not canonical": (proposed(), {"path": "c:/Users/bob/Downloads/invoice.exe"}, NOT_AS_PROPOSED),
    "not a whole path": (proposed(), {"path": "Users\\bob\\Downloads\\invoice.exe"}, NOT_AS_PROPOSED),
    "a wildcard": (proposed(), {"path": "C:\\Users\\bob\\Downloads\\*.exe"}, NOT_AS_PROPOSED),
    "not text": (proposed(), {"path": 7}, NOT_AS_PROPOSED),
    "another OS's path": (proposed(), {"path": "/tmp/x.sh"}, text(automation.FILE_PATH_TEXTS[paths.FILE_PATH_REFUSED])),
    "denied": (proposed(), {"path": "C:\\Users\\bob\\Downloads\\id_rsa"}, text(automation.FILE_PATH_TEXTS[paths.FILE_DENIED])),
    "outside the globs": (
        proposed(),
        {"path": "C:\\Users\\bob\\Desktop\\invoice.exe"},
        text(automation.FILE_PATH_TEXTS[paths.FILE_NOT_ALLOWED]),
    ),
    "no globs for its OS": (proposed(globs={"linux": ["/tmp/**"]}), {}, text(automation.FILE_PATH_TEXTS[paths.FILE_NOT_ALLOWED])),
    "never a candidate": (proposed(), {"path": OTHER_PATH}, text(files.NOT_A_CANDIDATE)),
    # The record.
    "another level": (proposed(), {"level": 1}, "CoPilot doesn't classify it at its automation level"),
}


@pytest.mark.parametrize("case", list(BINDINGS))
def test_a_file_card_that_does_not_bind_is_never_mirrored(case):
    setup, card, reason = BINDINGS[case]
    lines = []

    async def scenario(client, ctx):
        await add_job(ctx)
        rid = ctx.talon.file_card(**card)
        sink = logger.add(lambda m: lines.append(str(m)), level="INFO")
        try:
            outcome = await cards.read_job(JOB)
        finally:
            logger.remove(sink)
        return rid, outcome, await read_row(ctx), await mirrored(ctx)

    rid, outcome, read, rows = run(scenario, setup=setup)
    assert outcome == "done" and (read.cards, read.refused) == (0, 1) and rows == []
    (refusal,) = [line for line in lines if f"card {rid} not mirrored" in line]
    assert refusal.rstrip().endswith(reason)
    assert not any("invoice" in line or "Downloads" in line or HOST in line for line in lines)  # never the path, nor the host


@pytest.mark.parametrize(
    "extra",
    [
        {"parameters": {"env": []}},
        {"artifact_name": FILE},
        {"command": "whoami"},
        {"hostname": "WIN-ACME-02"},
        {"velociraptor_id": OTHER_VID},
    ],
    ids=["parameters", "artifact", "command", "another host", "another client"],
)
def test_a_file_card_takes_exactly_its_host_client_and_path(extra):
    async def scenario(client, ctx):
        await add_job(ctx)
        ctx.talon.file_card()
        await _args(**extra)(ctx)
        return await cards.read_job(JOB), await read_row(ctx), await mirrored(ctx)

    outcome, read, rows = run(scenario)
    assert outcome == "done" and (read.cards, read.refused) == (0, 1) and rows == []


@pytest.mark.parametrize("mode, file_mode", [("auto", "propose"), ("propose", "auto"), ("auto", "auto")])
def test_a_file_card_binds_and_runs_on_propose_or_auto(mode, file_mode):
    """``auto`` too: talon-analyst turns a call it downgrades (a flagged run) into a card."""

    async def scenario(client, ctx):
        rid, outcome = await read_and_card(ctx)
        return outcome, await approve(client, "resp", rid)

    outcome, response = run(scenario, setup=proposed(mode=mode, file_mode=file_mode))
    assert outcome == "done" and response.json()["action"]["state"] == "executed", response.json()


def unreadable_definitions(error):
    """Reading Velociraptor's definition of ``Generic.Collectors.File`` fails with ``error``."""
    real = talon_collections.current_hashes

    async def current_hashes(artifact, fresh=False):
        if artifact == FILE:
            raise error
        return await real(artifact, fresh)

    return patch.object(talon_collections, "current_hashes", current_hashes)


UNAVAILABLE = HTTPException(status_code=502, detail="Velociraptor is unavailable")


def unreadable_results():
    """A level-1 flow's results can't be read."""
    return patch.object(artifacts_service, "flow_column", column_reader([], fail=True))


async def level_1_flow(ctx):
    """Only a level-1 flow of the job can have named the path, not the alert."""
    await set_context(ctx, {})
    await add_start(ctx, level=1, artifact=PSLIST, file_path=None, file_state=None, flow_id="F.LEVEL1")


def test_a_file_card_whose_level_1_results_cant_be_read_is_read_again_and_the_others_are_mirrored():
    async def scenario(client, ctx):
        await add_job(ctx)
        await level_1_flow(ctx)
        file_card, other = ctx.talon.file_card(slot=1), ctx.talon.card(slot=2)
        with unreadable_results():
            first = await cards.read_job(JOB)
        rows, read, model = await mirrored(ctx), await read_row(ctx), (await settings_row(ctx)).automation_model
        counts = await cards.run_catch_up(now=read.next_attempt_at + timedelta(seconds=1))
        return file_card, other, first, rows, read, model, counts, await mirrored(ctx), await read_row(ctx)

    file_card, other, first, rows, read, model, counts, after, reread = run(scenario, flow_column=column_reader([PATH]))
    assert first == "failed" and read.last_error == f"a card could not be checked: {cards.CANDIDATES_UNREADABLE}"
    assert read.next_attempt_at is not None and [row.id for row in rows] == [other] and model == MODEL
    assert counts["done"] == 1 and {row.id for row in after} == {file_card, other}
    assert (reread.state, reread.cards, reread.refused) == ("done", 2, 0)


async def _put_right(ctx):
    """An admin approves single files, pinned as Velociraptor has the definition now."""
    hashes = await talon_collections.current_hashes(FILE, fresh=True)
    await settings(ctx, file_collection_approved=True, file_definition_hash=hashes)


@pytest.mark.parametrize(
    "setup, reason",
    [
        (proposed(approved=False), text(automation.FILE_NOT_APPROVED)),
        (proposed(pin={FILE: "0" * 64}), cards.FILE_DEFINITION_CHANGED),
        (proposed(pin={}), cards.FILE_DEFINITION_CHANGED),
    ],
    ids=["not approved", "a changed definition", "no pin"],
)
def test_a_file_card_waits_for_an_admin_to_put_the_deployments_approval_right(setup, reason):
    """Refused at the binding it would be lost unseen; its approver's 409 names what is missing."""

    async def scenario(client, ctx):
        with unreadable_definitions(UNAVAILABLE):  # the binding never asks for them
            rid, outcome = await read_and_card(ctx)
        refused = await approve(client, "resp", rid)
        before = (claims(ctx.talon), await starts_of(ctx), (await row_of(ctx, rid)).state, nothing_started(ctx))
        await _put_right(ctx)
        return outcome, refused, before, await approve(client, "resp", rid)

    outcome, refused, before, approved = run(scenario, setup=setup)
    assert outcome == "done" and (refused.status_code, message(refused)) == (409, f"not run: {reason}")
    assert before == ([], [], "pending", True)
    assert approved.json()["action"]["state"] == "executed", approved.json()


# ── approving ─────────────────────────────────────────────────────────────────


def test_an_approved_file_card_collects_exactly_its_path_as_the_approver():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        response = await approve(client, "resp", rid)
        return rid, response, await starts_of(ctx), await audit_rows(ctx), ctx

    rid, response, starts, rows, ctx = run(scenario)
    assert response.status_code == 200 and response.json()["action"]["state"] == "executed", response.json()
    ((sent, kwargs),) = ctx.files.calls
    assert (sent.file, sent.root_disk, sent.velociraptor_id, sent.velociraptor_org) == (
        "Glob\nUsers\\bob\\Downloads\\invoice.exe\n",
        "C:",
        VID,
        "root",
    )
    assert kwargs["literal_values"] is True and kwargs["pins"] == files.file_pins("windows")
    assert kwargs["limits"] == files.file_limits(talon_collections.collect_start_limits())
    assert ctx.vr.starts == []  # never the artifact start
    # The start's row: the approver's, written before the flow, then handed to the finisher.
    (start,) = starts
    assert (start.level, start.mode, start.verdict, start.artifact, start.flow_id) == (2, "propose", "card_started", FILE, FLOW)
    assert (start.customer_code, start.alert_id, start.job_id, start.hostname, start.velociraptor_id) == (ACME, ALERT, JOB, HOST, VID)
    assert (start.user_id, start.username, start.model, start.policy_version) == (5, "resp", MODEL, 1)
    assert (start.file_path, start.file_state, start.trigger_id) == (PATH, "pending", None) and start.verdict in START_VERDICTS
    ctx.finish_later.assert_called_once_with(start.id)
    (reserved,) = [a for a in rows if a.action == AuditAction.TALON_AUTOMATION_START.value]
    assert (reserved.actor_user_id, reserved.actor_username, reserved.customer_code, reserved.entity_id) == (5, "resp", ACME, str(start.id))
    named = {key: reserved.new_value[key] for key in ("talon_action_id", "alert_id", "job_id", "file_path", "mode", "level")}
    assert named == {"talon_action_id": rid, "alert_id": ALERT, "job_id": JOB, "file_path": PATH, "mode": "propose", "level": 2}
    (collect,) = collect_audits(ctx)
    assert collect["actor_username"] == "resp" and collect["new_value"] == {
        "artifact_name": FILE,
        "velociraptor_id": VID,
        "file_path": PATH,
        "alert_id": ALERT,
        "job_id": JOB,
        "talon_action_id": rid,
        "automation_level": 2,
        "automation_start_id": start.id,
    }
    # The outcome names the job and the flow; the card shows the file on its way.
    (result,) = results(ctx.talon, rid)
    assert result["job_id"] == JOB and "thread_id" not in result
    assert result["result"] == {
        "success": True,
        "message": execution.STARTED,
        "status_code": 200,
        "flow_id": FLOW,
        "client_id": VID,
        "artifact": FILE,
    }
    assert response.json()["action"]["file"] == {
        "start_id": start.id,
        "file_state": "pending",
        "file_bytes": None,
        "file_sha256": None,
        "code": None,
    }
    assert audit_actions(ctx) == [(AuditAction.TALON_ACTION_APPROVE, "success"), (AuditAction.TALON_ACTION_EXECUTE, "success")]
    assert ctx.audit.await_args_list[-1].kwargs["new_value"]["args"] == ARGS


def test_a_linux_file_card_reads_the_file_through_the_os():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx, path="/tmp/x.sh")
        return await approve(client, "admin", rid), ctx

    response, ctx = run(scenario, setup=proposed(os_name="Ubuntu 22.04.4 LTS", context={"data_audit_exe": "/tmp/x.sh"}))
    assert response.json()["action"]["state"] == "executed", response.json()
    ((sent, kwargs),) = ctx.files.calls
    assert (sent.file, sent.root_disk, kwargs["pins"]) == ("Glob\ntmp/x.sh\n", "/", files.file_pins("linux"))


@pytest.mark.parametrize("lenient", [False, True], ids=["talon refuses", "copilot refuses"])
def test_only_a_d47_approver_decides_a_file_card(lenient):
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        ctx.talon.lenient = lenient  # even if talon-analyst answered them, CoPilot refuses
        names = ("ana", "demoted", "globex_resp", "portal", SERVICE)
        refused = {name: (await approve(client, name, rid)).status_code for name in names}
        return refused, claims(ctx.talon), await row_of(ctx, rid), await starts_of(ctx), ctx

    statuses, posted, row, starts, ctx = run(scenario)
    refusal = 403 if lenient else 404
    assert statuses == {"ana": refusal, "demoted": refusal, "globex_resp": refusal, "portal": 403, SERVICE: refusal}
    assert posted == [] and starts == [] and row.state == "pending" and nothing_started(ctx)


def _policy(**changes):
    """ACME's policy, changed after the card arrived."""
    values = {"level_2_mode": "propose", "file_mode": "propose", "file_allow_globs": GLOBS, **changes}
    return lambda ctx: set_policy(ctx, **values)


async def _denied_now(ctx):
    """The deny list has grown since the card arrived: the path is on it now."""
    ctx.stack.enter_context(patch.object(paths, "check", lambda *_: (paths.FILE_DENIED, None)))


def _definitions_unreadable(error):
    async def change(ctx):
        ctx.stack.enter_context(unreadable_definitions(error))

    return change


async def _results_unreadable(ctx):
    await level_1_flow(ctx)
    ctx.stack.enter_context(unreadable_results())


async def _definition_changed(ctx):
    changed = {**FILE_DEFINITION, "description": "another definition"}
    collection_policy.clear_auto_run_definitions_cache()
    ctx.stack.enter_context(patch.object(artifacts_service, "get_artifact_policy_definitions", definitions(changed)))


async def _no_job(ctx):
    async with ctx.db.session() as session:
        await session.execute(delete(AiAnalystJob))
        await session.commit()


async def _other_jobs_alert(ctx):
    async with ctx.db.session() as session:
        await session.execute(update(AiAnalystJob).values(alert_id=ctx.globex_alert_id))
        await session.commit()


NOW = {
    "the switch off": (_policy(automation=False), text(automation.AUTOMATION_OFF)),
    "no policy": (_policy(level_1=None), text(automation.NO_POLICY)),
    "files off": (_policy(file_mode="off"), text(automation.FILE_OFF)),
    "files on shadow": (_policy(file_mode="shadow"), text(automation.FILE_SHADOW)),
    "level 2 off": (_policy(level_2_mode="off"), text(automation.FILE_OFF)),
    "the approval withdrawn": (
        lambda ctx: settings(ctx, file_collection_approved=False, file_definition_hash=None),
        text(automation.FILE_NOT_APPROVED),
    ),
    "a changed definition": (_definition_changed, cards.FILE_DEFINITION_CHANGED),
    "unreadable definitions": (_definitions_unreadable(UNAVAILABLE), cards.DEFINITIONS_UNREADABLE),
    "a crashed definition read": (_definitions_unreadable(RuntimeError("x")), cards.DEFINITIONS_UNREADABLE),
    "unreadable level-1 results": (_results_unreadable, cards.CANDIDATES_UNREADABLE),
    "now a Mac": (lambda ctx: agent(ctx, os="macOS 14.5"), text(automation.FILE_HOST_OS)),
    "now denied": (_denied_now, text(automation.FILE_PATH_TEXTS[paths.FILE_DENIED])),
    "outside the current globs": (
        _policy(file_allow_globs={"windows": ["C:\\Users\\*\\Desktop\\*"]}),
        text(automation.FILE_PATH_TEXTS[paths.FILE_NOT_ALLOWED]),
    ),
    "no longer a candidate": (lambda ctx: set_context(ctx, {}), text(files.NOT_A_CANDIDATE)),
    "its job gone": (_no_job, cards.NO_JOB),
    "its job another alert's": (_other_jobs_alert, cards.NO_JOB),
}


@pytest.mark.parametrize("case", list(NOW))
def test_the_whole_file_branch_is_checked_before_the_claim(case):
    change, reason = NOW[case]

    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        await change(ctx)
        response = await approve(client, "resp", rid)
        return response, claims(ctx.talon), await row_of(ctx, rid), await file_starts(ctx), ctx

    response, posted, row, starts, ctx = run(scenario)
    again = cards.TRY_AGAIN if reason in (cards.DEFINITIONS_UNREADABLE, cards.CANDIDATES_UNREADABLE) else ""
    assert (response.status_code, message(response)) == (409, f"not run: {reason}{again}")
    assert posted == [] and starts == [] and nothing_started(ctx) and (row.state, row.decision) == ("pending", None)


@pytest.mark.parametrize("case", list(NOW))
def test_the_whole_file_branch_is_checked_again_after_the_claim(case):
    """The card is spent by then, so nothing tells its approver to try again."""
    change, reason = NOW[case]

    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)

        async def meanwhile(request):
            if request.method == "POST" and json.loads(request.content)["outcome"] == "approved":
                await change(ctx)  # while the approval waits for its claim
            return None

        ctx.talon.intercept = meanwhile
        response = await approve(client, "resp", rid)
        return response, await row_of(ctx, rid), results(ctx.talon, rid), await file_starts(ctx), ctx

    response, row, posted, starts, ctx = run(scenario)
    assert response.status_code == 200 and response.json()["action"]["state"] == "failed"
    assert row.execution_result["message"] == f"not run: {reason}" and [p["outcome"] for p in posted] == ["failed"]
    assert starts == [] and nothing_started(ctx)


def test_the_policy_is_read_once_more_under_its_lock():
    """Files are turned off between the re-check and the start's reservation."""

    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        real = cards.recheck

        async def recheck(*args):
            await real(*args)
            await _policy(file_mode="off")(ctx)

        ctx.stack.enter_context(patch.object(cards, "recheck", recheck))
        response = await approve(client, "resp", rid)
        return response, await row_of(ctx, rid), await starts_of(ctx), ctx

    response, row, starts, ctx = run(scenario)
    assert response.json()["action"]["state"] == "failed"
    assert (row.execution_result["message"], row.execution_result["status_code"]) == (automation.FILE_OFF, 403)
    assert starts == [] and nothing_started(ctx)


def test_no_start_row_no_start():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        ctx.stack.enter_context(patch.object(automation, "_audit_row", MagicMock(side_effect=RuntimeError("the database is down"))))
        return await approve(client, "resp", rid), await row_of(ctx, rid), await starts_of(ctx), ctx

    response, row, starts, ctx = run(scenario)
    assert response.json()["action"]["state"] == "failed"
    assert (row.execution_result["message"], row.execution_result["status_code"]) == (execution.START_FAILED, 500)
    assert starts == [] and nothing_started(ctx)


def _start_as(**started):
    """``start_file_collection_as`` answering a flow that isn't the plan's, or failing."""

    async def start(*args, **kwargs):
        if "error" in started:
            raise started["error"]
        return velociraptor_routes.StartedFlow(**{"flow_id": FLOW, "client_id": VID, "org_id": "root", "artifact": FILE, **started})

    return start


@pytest.mark.parametrize(
    "started, verdict, code, result",
    [
        ({"flow_id": "not a flow"}, "unknown", "NO_FLOW_ID", execution.NO_FLOW_ID),
        ({"flow_id": None}, "unknown", "NO_FLOW_ID", execution.NO_FLOW_ID),
        ({"client_id": OTHER_VID}, "unknown", "NO_FLOW_ID", execution.OTHER_CLIENT),
        ({"error": HTTPException(status_code=403, detail="refused")}, "failed", "HTTP_403", "refused"),
        ({"error": HTTPException(status_code=502, detail="a long text naming the path")}, "unknown", "HTTP_502", execution.START_FAILED),
        ({"error": RuntimeError("a lost connection")}, "unknown", "HTTP_500", "the action failed in CoPilot"),
    ],
    ids=["a bad flow id", "no flow id", "another client", "refused", "a server error", "a crash"],
)
def test_a_start_without_its_own_flow_is_never_finished(started, verdict, code, result):
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        ctx.stack.enter_context(patch.object(velociraptor_routes, "start_file_collection_as", _start_as(**started)))
        response = await approve(client, "resp", rid)
        return response, await row_of(ctx, rid), await starts_of(ctx), ctx

    response, row, (start,), ctx = run(scenario)
    assert response.json()["action"]["state"] == "failed" and row.execution_result["message"] == result
    assert (start.verdict, start.code, start.flow_id, start.file_state) == (verdict, code, None, None)
    assert ctx.finish_later.call_count == 0 and response.json()["action"]["file"] is None


# ── a level-1 path, hours later ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "after_the_job_began, candidate",
    [
        (timedelta(minutes=3), True),
        (timedelta(hours=2), True),
        (timedelta(hours=2, minutes=1), False),  # another run's
        (-timedelta(minutes=1), False),  # an earlier run's
    ],
)
def test_a_path_a_level_1_flow_named_is_held_to_the_jobs_own_window(after_the_job_began, candidate):
    """A card may wait a day: the flows count from when its job began, not from now."""

    async def scenario(client, ctx):
        await set_context(ctx, {})
        began = timedelta(hours=10)
        await trigger(ctx, ago=began + timedelta(minutes=1))
        await add_job(ctx, age=began, ended_age=began - timedelta(minutes=5))
        created = talon_triggers.utcnow() - began + after_the_job_began
        # A hair inside the window's end, which is counted from the job's own stored time.
        created -= timedelta(seconds=5) if after_the_job_began == timedelta(hours=2) else timedelta(0)
        await add_start(ctx, level=1, artifact=PSLIST, file_path=None, file_state=None, flow_id="F.LEVEL1", created_at=created)
        rid = ctx.talon.file_card()
        outcome = await cards.read_job(JOB)
        response = await approve(client, "resp", rid) if candidate else None
        return outcome, await read_row(ctx), response

    outcome, read, response = run(scenario, flow_column=column_reader([PATH]))
    assert outcome == "done" and (read.cards, read.refused) == ((1, 0) if candidate else (0, 1))
    if candidate:
        assert response.json()["action"]["state"] == "executed", response.json()


# ── the caps ──────────────────────────────────────────────────────────────────


def test_an_approved_card_meets_no_cap():
    async def scenario(client, ctx):
        for flow in ("F.A", "F.B"):  # this alert's file, the customer's day and the host's hour all spent
            await add_start(ctx, flow_id=flow, file_state="collected", file_bytes=1000)
        rid, _ = await read_and_card(ctx)
        return await approve(client, "resp", rid)

    caps = {"files_per_alert": 1, "files_per_customer_day": 1, "file_bytes_per_customer_day": 1, "per_host_hour": 1, "per_customer_hour": 1}
    response = run(scenario, setup=proposed(caps=caps))
    assert response.json()["action"]["state"] == "executed", response.json()


CARD = {"mode": "propose", "verdict": "card_started", "file_state": "collected", "user_id": 5, "username": "resp"}


@pytest.mark.parametrize(
    "card, caps, status",
    [
        ({"file_bytes": 10}, {"files_per_customer_day": 1}, 429),
        ({"file_bytes": 1000}, {"file_bytes_per_customer_day": 1000}, 429),
        ({"file_bytes": 999}, {"file_bytes_per_customer_day": 1000}, 200),
        ({"verdict": "reserved", "file_state": None}, {"files_per_customer_day": 1}, 429),  # it may have started
        ({"verdict": "unknown", "file_state": None}, {"files_per_customer_day": 1}, 429),
        ({"verdict": "failed", "file_state": None}, {"files_per_customer_day": 1}, 200),  # nothing started
        ({"created_at": timedelta(hours=25)}, {"files_per_customer_day": 1}, 200),  # a rolling day
        ({"customer_code": GLOBEX}, {"files_per_customer_day": 1}, 200),
        # Nothing but the day's files and bytes: not the alert's file, nor the hourly caps.
        ({}, {"files_per_alert": 1, "per_host_hour": 1, "per_customer_hour": 1}, 200),
    ],
)
def test_an_approved_cards_file_counts_in_the_customers_day_and_nowhere_else(card, caps, status):
    async def scenario(client, ctx):
        values = {**CARD, **card}
        if "created_at" in values:
            values["created_at"] = talon_triggers.utcnow() - values["created_at"]
        await add_start(ctx, **values)
        return await client.post(ROUTE, json=file_body(), headers=as_user(SERVICE))

    response = run(scenario, setup=files_on(caps=caps))
    assert response.status_code == status, response.json()
    if status == 429:
        assert message(response) == automation.FILE_DAY_CAP


def test_a_dry_run_never_counts_an_approved_cards_file():
    async def scenario(client, ctx):
        await add_start(ctx, **CARD)
        return (await client.post("/talon/v2/automation/dry-run", json=file_body(), headers=as_user(SERVICE))).json()

    out = run(scenario, setup=files_on(file_mode="shadow", caps={"files_per_customer_day": 1}))
    assert out["verdict"] == "would_start", out


# ── its row and the gate ──────────────────────────────────────────────────────


def test_the_cards_row_is_listed_nowhere_judged_by_nobody_and_counted_once():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        await approve(client, "resp", rid)
        (start,) = await starts_of(ctx)
        listed = [
            (await client.get(f"/talon/v2/automation/{ACME}/starts{query}", headers=as_user("admin"))).json()["starts"]
            for query in ("", f"?alert_id={ALERT}", "?level=2", "?judged=false")
        ]
        judged = await client.put(
            f"/talon/v2/automation/starts/{start.id}/judgment",
            json={"judgment": "agree"},
            headers=as_user("resp"),
        )
        async with ctx.db.session() as session:
            evidence = await gate.evidence(session, ACME, 2, MODEL, talon_triggers.utcnow())
        return listed, judged, evidence

    listed, judged, evidence = run(scenario)
    assert listed == [[], [], [], []]
    assert (judged.status_code, message(judged)) == (409, automation.NOT_JUDGEABLE)
    assert evidence == (1, 1)  # the decision on the card, once


# ── the file ──────────────────────────────────────────────────────────────────


def test_the_stored_zip_is_the_approvers_and_the_card_shows_it_until_retention():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        plain = ctx.talon.card(slot=2)  # an artifact's card of the same job
        await add_start(ctx, flow_id="F.OTHER", **{**CARD, "file_state": "failed"})  # another card's file, same alert
        await approve(client, "resp", rid)
        (start,) = [s for s in await starts_of(ctx) if s.flow_id == FLOW]
        flow = FakeFlow(ctx.stack)
        audit = ctx.stack.enter_context(patch.object(files, "record_audit_event", AsyncMock()))
        ctx.stack.enter_context(patch.object(files, "_delete_object", AsyncMock()))
        state = await files.finish(start.id, wait=False)
        stored = await stored_rows(ctx)
        one = (await client.get(f"/talon/actions/{rid}", headers=as_user("resp"))).json()["action"]
        listed = (await client.get(f"/talon/actions?scope=alert&alert_id={ALERT}", headers=as_user("resp"))).json()["actions"]
        async with ctx.db.session() as session:
            old = talon_triggers.utcnow() - files.RETENTION - timedelta(minutes=1)
            await session.execute(update(TalonAutomationStart).where(TalonAutomationStart.id == start.id).values(created_at=old))
            await session.commit()
        await files.run_retention()
        later = (await client.get(f"/talon/actions/{rid}", headers=as_user("resp"))).json()["action"]
        return rid, plain, start, flow, state, stored, one, listed, later, [c.kwargs for c in audit.await_args_list], await stored_rows(ctx)

    rid, plain, start, flow, state, (stored,), one, listed, later, audits, after = run(scenario)
    assert state == "collected" and stored.uploaded_by == 5
    assert stored.notes.startswith(f"Talon single-file collection approved by resp (automation start {start.id}, alert {ALERT}): a zip")
    collected = {"start_id": start.id, "file_state": "collected", "file_bytes": 1234, "file_sha256": SHA, "code": None}
    assert one["file"] == collected and {a["id"]: a["file"] for a in listed} == {rid: collected}
    assert plain not in {a["id"] for a in listed}  # proposed after the read: not mirrored
    assert later["file"]["file_state"] == "deleted" and flow.deleted == [FLOW] and after == []
    created, deleted = audits
    assert (created["action"], created["actor_username"]) == (AuditAction.DATASTORE_FILE_CREATE, "resp")
    assert created["details"].startswith(f"Talon file collection {start.id} approved by resp: stored")
    assert (deleted["action"], deleted["actor_username"]) == (AuditAction.DATASTORE_FILE_DELETE, files.RETENTION_ACTOR)
    assert deleted["details"].startswith(f"Talon file collection {start.id} approved by resp: deleted after 30 days")


def test_a_cards_file_is_its_own_flows_client_and_customer():
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        await approve(client, "resp", rid)
        row = await row_of(ctx, rid)
        seen = []
        async with ctx.db.session() as session:
            t = TalonAutomationStart
            for values in ({}, {"flow_id": "F.X"}, {"velociraptor_id": OTHER_VID}, {"customer_code": GLOBEX}, {"mode": "auto"}):
                await session.execute(
                    update(t).values(**{"flow_id": FLOW, "velociraptor_id": VID, "customer_code": ACME, "mode": "propose", **values}),
                )
                seen.append(list(await cards.file_outcomes(session, [row])))
            none = await cards.file_outcomes(session, [])
        return rid, seen, none

    rid, seen, none = run(scenario)
    assert seen == [[rid], [], [], [], []] and none == {}


# ── the notifications ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("expiring", [False, True])
def test_a_file_cards_notifications_say_what_it_is_never_its_path(expiring):
    async def scenario(client, ctx):
        rid, _ = await read_and_card(ctx)
        row = await row_of(ctx, rid)
        return row, ctx.kicked, notices.card_event(row, expiring=expiring, now=sync.utcnow())

    row, kicked, event = run(scenario)
    assert [e.dedupe_key for e in kicked] == [f"talon_card:waiting:{row.id}"]  # queued with the mirror
    for sent in (*kicked, event):
        assert "level 2 single-file collection" in sent.summary and sent.context["talon_card"]["artifact"] == FILE
        assert sent.subject.endswith(f"{FILE} on {HOST} ({ACME}, alert {ALERT})")
        everything = sent.model_dump_json()
        assert "invoice" not in everything and "Downloads" not in everything and REASON not in everything


def test_the_file_action_is_one_name_everywhere():
    assert sync.CARD_ONLY_ACTIONS == {ACTION} == {notices.FILE_ACTION}
    assert ACTION in cards.CARD_ACTIONS and ACTION in sync.FLOW_ACTIONS and ACTION in sync.HOST_ACTIONS
    assert velociraptor_routes.FILE_COLLECTOR == automation.FILE_ARTIFACT == FILE
