"""Level 2's single files (talon-analyst plan AP-6f, SPEC D107): what the Talon service account may
collect as one file, how CoPilot finishes the collection, and when it deletes it
(``services/talon_file_collections.py``, ``services/talon_collections.py``,
``services/talon_automation.py``, ``velociraptor/routes/artifacts.py`` and the scheduled job
``invoke_talon_file_collections``). The path rules themselves are ``test_talon_file_paths``'.

The harness is ``test_talon_automation_policy``'s (real routers, a real in-memory database, the ACME
alert sent by the pipeline with HOST, a Windows 11 agent, as its asset), with the data store's table
added, Velociraptor's ``Generic.Collectors.File`` definition faked with its parameters and sources,
the flow's start recorded, and the finisher's Velociraptor and MinIO calls faked.

Pinned here:
- the approval: an admin's, pinned afresh, refused for a definition without the parameters and
  sources the pins and the finisher rely on, left alone when not sent, withdrawn with its pin,
  audited;
- a file start: the service account's only, ``Generic.Collectors.File`` with no parameters; level 2
  in the stricter of its mode and ``file_mode``; approved and pinned; a Windows or Linux host; the
  path rules, the deny list and the customer's globs; a path the alert named for this host, or that
  a level-1 flow CoPilot started for the alert found; each refusal its fixed text, nothing started;
- the recommended Wazuh source keeps every field a path may come from, and the event's computer;
- what starts: the spec and root built literally (one row: the path), the pins for the host's OS
  (``Accessor`` ``ntfs`` on Windows, ``auto`` on Linux), the file's limits, ``ARTIFACT_COLLECT``
  and the start's row with the canonical path, then the finisher;
- the caps: one file per alert, the customer's files and bytes over a rolling day, apart from level
  2's artifacts;
- dry runs record their verdict with the canonical path (escaped when the rules refuse it);
- the policy: ``file_mode`` saved, audited and answered, raised only for a customer the service user
  is assigned to; new globs checked, stored invalid ones kept and listed;
- the finisher: nothing fetched unless the one upload is the request and the server stored it at
  the size listed for it; a mismatch, an error, an invalid row and a timeout delete the flow; no
  row is "not found", or "too large" by the artifact's own log line for the request (an empty one
  on Velociraptor 0.76); the zip stored once, password-protected, refused over its cap; claims
  guarded;
- turned off (AP-10, D108): whatever would refuse the file now (the switch, "Talon v2", the approval,
  files or level 2 off or in shadow, its globs, no policy) cancels and deletes a flow still under way,
  also while the background task polls and right before the fetch; a stop that fails is tried again;
  settings that can't be read, ``auto`` lowered to ``propose`` and a zip already stored stop nothing;
- retention after 30 days: MinIO, the data store row and the flow, then ``deleted``, audited; a
  failing step is tried again later;
- the scheduled job: registered, admin-only, never raising;
- the migration adds and drops the columns and the index on AP-5-6's head.

Run with: cd backend && python -m pytest tests/test_talon_file_collections.py
"""

import asyncio
import os
import re
from contextlib import ExitStack
from datetime import timedelta
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import delete  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import update  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.connectors.velociraptor.services.artifacts as artifacts_service  # noqa: E402
import tests.test_talon_collect_start as collect_start_tests  # noqa: E402
from app.audit.models.audit import AuditAction  # noqa: E402
from app.connectors.talon.models.talon_v2 import FILE_STATES  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonAutomationPolicy  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonAutomationStart  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonConnectorSettings  # noqa: E402
from app.connectors.talon.services import talon_automation as automation  # noqa: E402
from app.connectors.talon.services import talon_collections  # noqa: E402
from app.connectors.talon.services import talon_file_collections as files  # noqa: E402
from app.connectors.talon.services import talon_file_paths as paths  # noqa: E402
from app.connectors.talon.services import talon_triggers  # noqa: E402
from app.connectors.velociraptor.routes import artifacts as velociraptor_routes  # noqa: E402
from app.connectors.velociraptor.schema.artifacts import CollectFileBody  # noqa: E402
from app.connectors.velociraptor.services import collection_policy  # noqa: E402
from app.connectors.velociraptor.services.artifacts import FlowLimits  # noqa: E402
from app.db.universal_models import AgentDataStore  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.incidents.models import AlertContext  # noqa: E402
from app.incidents.models import Asset  # noqa: E402
from app.incidents.routes.db_operations import (  # noqa: E402
    get_socfortress_recommends_wazuh,
)
from app.incidents.services.incident_alert import (  # noqa: E402
    build_alert_context_payload,
)
from tests.test_talon_actions import ACME  # noqa: E402
from tests.test_talon_actions import GLOBEX  # noqa: E402
from tests.test_talon_actions import HOST  # noqa: E402
from tests.test_talon_actions import VID  # noqa: E402
from tests.test_talon_actions import as_user  # noqa: E402
from tests.test_talon_automation_level_2 import DNS  # noqa: E402
from tests.test_talon_automation_level_2 import approve as approve_level_2  # noqa: E402
from tests.test_talon_automation_policy import AP6F_MIGRATION  # noqa: E402
from tests.test_talon_automation_policy import DRY_RUN  # noqa: E402
from tests.test_talon_automation_policy import JOB  # noqa: E402
from tests.test_talon_automation_policy import _migration  # noqa: E402
from tests.test_talon_automation_policy import audit_rows  # noqa: E402
from tests.test_talon_automation_policy import message  # noqa: E402
from tests.test_talon_automation_policy import policy_audits  # noqa: E402
from tests.test_talon_automation_policy import policy_url  # noqa: E402
from tests.test_talon_automation_policy import put_body  # noqa: E402
from tests.test_talon_automation_policy import starts_of  # noqa: E402
from tests.test_talon_collect_start import HOST_ARTIFACTS  # noqa: E402
from tests.test_talon_collect_start import ROUTE  # noqa: E402
from tests.test_talon_collect_start import SERVICE  # noqa: E402
from tests.test_talon_collect_start import SETTINGS  # noqa: E402
from tests.test_talon_collect_start import body  # noqa: E402
from tests.test_talon_collect_start import (  # noqa: E402,F401 - autouse
    built_in_velociraptor_definitions,
)
from tests.test_talon_collect_start import call  # noqa: E402
from tests.test_talon_collect_start import collect_audits  # noqa: E402
from tests.test_talon_collect_start import configure  # noqa: E402
from tests.test_talon_collect_start import set_policy  # noqa: E402
from tests.test_talon_endpoint_actions import FLOW  # noqa: E402
from tests.test_talon_endpoint_actions import Velociraptor  # noqa: E402
from tests.test_velociraptor_query_variables import CLIENT  # noqa: E402
from tests.test_velociraptor_query_variables import ORG  # noqa: E402
from tests.test_velociraptor_query_variables import stub  # noqa: E402,F401 - a fixture

FILE = files.FILE_ARTIFACT
PATH = "C:\\Users\\bob\\Downloads\\invoice.exe"
GLOBS = {"windows": ["C:\\Users\\*\\Downloads\\*"], "linux": ["/tmp/**"]}
SHA = "ab" * 32
SERVICE_ID = 20  # the service account's user id in the harness
#: ``Generic.Collectors.File`` as Velociraptor ships it, with the parameters and sources CoPilot relies on.
FILE_DEFINITION = {
    "name": FILE,
    "compiled_in": True,
    "parameters": [
        {"name": "collectionSpec", "type": "csv", "default": "Glob\nUsers\\*\\NTUser.dat\n"},
        {"name": "Root", "default": "C:"},
        {"name": "Accessor", "default": "auto"},
        {"name": "NTFS_CACHE_TIME", "type": "int", "default": "1000000"},
        {"name": "UPLOAD_IS_RESUMABLE", "type": "bool", "default": "N"},
        {"name": "MaxFileSize", "type": "int", "default": "18446744073709551615"},
    ],
    "sources": [
        {"name": "All Matches Metadata", "query": "SELECT * FROM all_results"},
        {"name": "Uploads", "query": "SELECT * FROM uploaded_files"},
    ],
}
STORED = {
    "success": True,
    "bucket_name": "velociraptor-artifacts",
    "object_key": "021/F.CQMNTHE1CSPKC/WIN-ACME-01.zip",
    "file_name": "WIN-ACME-01.zip",
    "file_size": 4321,
    "file_hash": "cd" * 32,
}


def utcnow():
    return talon_triggers.utcnow()


def tick():
    return utcnow().replace(microsecond=0)


def file_body(path=PATH, **extra):
    return {**body(FILE), "file_path": path, "job_id": JOB, **extra}


# ── the harness ───────────────────────────────────────────────────────────────


class _FilesDb(collect_start_tests._Db):
    """The start harness's tables, and the data store's (the finisher writes it)."""

    async def create(self):
        await super().create()
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=[AgentDataStore.__table__]))
        return self


def file_call(scenario):
    with patch.object(collect_start_tests, "_Db", _FilesDb):
        return call(scenario)


def definitions(file_definition=FILE_DEFINITION):
    """Velociraptor's definitions: ``file_definition`` for ``Generic.Collectors.File`` (None: not
    found), any other artifact built in."""

    async def lookup(artifact_name, org_id):
        if artifact_name == FILE:
            return [dict(file_definition)] if file_definition is not None else []
        return [{"name": artifact_name, "compiled_in": True}]

    return lookup


class FileStarts:
    """``start_file_collection`` as the start route calls it, recorded; answers ``flow_id``."""

    def __init__(self, stack, flow_id=FLOW):
        self.calls = []
        self.flow_id = flow_id
        stack.enter_context(patch.object(velociraptor_routes, "start_file_collection", self._start))

    async def _start(self, body, **kwargs):
        self.calls.append((body, kwargs))
        return self.flow_id


async def set_context(ctx, context):
    """The stored context of the alert's asset on HOST."""
    async with ctx.db.session() as session:
        (asset,) = (await session.execute(select(Asset).where(Asset.alert_linked == ctx.alert_id))).scalars().all()
        await session.execute(update(AlertContext).where(AlertContext.id == asset.alert_context_id).values(context=context))
        await session.commit()


def files_on(*, mode="auto", file_mode="auto", globs=GLOBS, approved=True, pin=None, context=None, os_name=None, **policy):
    """The deployment's approval of files (pinned as Velociraptor has the definition now, or ``pin``),
    ACME's level 1 and level 2 on ``mode`` with ``file_mode`` and ``globs``, the alert's context
    naming PATH (or ``context``), and the agent's OS (``os_name``)."""

    async def setup(ctx):
        hashes = pin if pin is not None else (await talon_collections.current_hashes(FILE, fresh=True) if approved else None)
        async with ctx.db.session() as session:
            await session.execute(
                update(TalonConnectorSettings)
                .where(TalonConnectorSettings.connector_name == "Talon")
                .values(file_collection_approved=approved, file_definition_hash=hashes),
            )
            if os_name is not None:
                await session.execute(update(Agents).where(Agents.hostname == HOST).values(os=os_name))
            await session.commit()
        await set_policy(ctx, level_1="auto", level_2_mode=mode, file_mode=file_mode, file_allow_globs=globs, **policy)
        await set_context(ctx, context if context is not None else {"data_win_eventdata_image": PATH})

    return setup


def run_files(posts, *, setup=None, file_definition=FILE_DEFINITION, flow_column=None):
    """Configure EA-4b's allowlist and ACME's level 1 (``configure``), seed with ``setup(ctx)``, then
    send each ``(name, method, route, payload)``. Answers the responses, the recorders and ctx."""

    async def scenario(client, ctx):
        with ExitStack() as stack:
            vr = Velociraptor(stack, host_artifacts=HOST_ARTIFACTS)
            stack.enter_context(patch.object(artifacts_service, "get_artifact_policy_definitions", definitions(file_definition)))
            if flow_column is not None:
                stack.enter_context(patch.object(artifacts_service, "flow_column", flow_column))
            vr.files = FileStarts(stack)
            ctx.finish_later = stack.enter_context(patch.object(files, "finish_later", MagicMock()))
            stack.enter_context(patch.object(automation, "record_audit_event", ctx.audit))
            stack.enter_context(patch.object(talon_collections, "record_audit_event", ctx.audit))
            await configure(ctx)
            if setup is not None:
                await setup(ctx)
            responses = []
            for name, method, route, payload in posts:
                responses.append(await client.request(method, route, json=payload, headers=as_user(name)))
            ctx.starts_after = await starts_of(ctx)
            ctx.audit_rows = await audit_rows(ctx)
        return responses, vr, ctx

    return file_call(scenario)


# ── the approval (the collections setting) ────────────────────────────────────

BASE_SETTING = {"service_username": None, "allowed_artifacts": None}


def settings_puts(*puts, file_definition=FILE_DEFINITION):
    """Each ``(name, body)`` PUT to the collections setting; the responses, the row and ctx."""

    async def scenario(client, ctx):
        with ExitStack() as stack:
            stack.enter_context(patch.object(artifacts_service, "get_artifact_policy_definitions", definitions(file_definition)))
            stack.enter_context(patch.object(talon_collections, "record_audit_event", ctx.audit))
            responses = [await client.put(SETTINGS, json=payload, headers=as_user(name)) for name, payload in puts]
            async with ctx.db.session() as session:
                row = await session.get(TalonConnectorSettings, 1)
        return responses, row, ctx

    return file_call(scenario)


def test_files_are_approved_by_an_admin_pinned_afresh_kept_when_not_sent_and_withdrawn_with_their_pin():
    approve = {**BASE_SETTING, "file_collection_approved": True}
    (refused, approved, kept, withdrawn), row, ctx = settings_puts(
        ("ana", approve),
        ("admin", approve),
        ("admin", BASE_SETTING),
        ("admin", {**BASE_SETTING, "file_collection_approved": False}),
    )
    pin = collection_policy.definition_hashes([FILE_DEFINITION])
    assert refused.status_code == 403
    assert approved.status_code == 200 and approved.json()["file_collection_approved"] is True
    assert approved.json()["file_definition_hash"] == pin and approved.json()["file_definition_matches"] is True
    assert approved.json()["file_pins"] == {
        "windows": {"Accessor": "ntfs", "MaxFileSize": "52428800", "UPLOAD_IS_RESUMABLE": "N"},
        "linux": {"Accessor": "auto", "MaxFileSize": "52428800", "UPLOAD_IS_RESUMABLE": "N"},
    }
    assert kept.json()["file_collection_approved"] is True and kept.json()["file_definition_hash"] == pin
    assert withdrawn.json()["file_collection_approved"] is False and withdrawn.json()["file_definition_hash"] is None
    assert withdrawn.json()["file_definition_matches"] is None
    assert (row.file_collection_approved, row.file_definition_hash) == (False, None)
    events = [c.kwargs for c in ctx.audit.await_args_list if c.kwargs["action"] == AuditAction.CONNECTOR_UPDATE]
    assert [(e["old_value"]["file_collection_approved"], e["new_value"]["file_collection_approved"]) for e in events] == [
        (False, True),
        (True, True),
        (True, False),
    ]
    assert events[0]["new_value"]["file_definition_hash"] == pin and events[2]["new_value"]["file_definition_hash"] is None


def _without(field, name):
    return [entry for entry in FILE_DEFINITION[field] if entry["name"] != name]


@pytest.mark.parametrize(
    "definition",
    [
        None,  # not found
        {**FILE_DEFINITION, "compiled_in": False},  # a custom definition
        {**FILE_DEFINITION, "tools": [{"name": "tool"}]},
        {**FILE_DEFINITION, "parameters": _without("parameters", "MaxFileSize")},
        {**FILE_DEFINITION, "parameters": _without("parameters", "UPLOAD_IS_RESUMABLE")},
        {
            **FILE_DEFINITION,
            "parameters": [{**p, "type": "string"} if p["name"] == "collectionSpec" else p for p in FILE_DEFINITION["parameters"]],
        },
        {**FILE_DEFINITION, "sources": _without("sources", "Uploads")},
    ],
)
def test_a_definition_the_pins_and_the_finisher_cant_rely_on_is_never_approved(definition):
    (response,), row, ctx = settings_puts(("admin", {**BASE_SETTING, "file_collection_approved": True}), file_definition=definition)
    assert (response.status_code, message(response)) == (400, talon_collections.FILE_DEFINITION_REFUSED)
    assert (row.file_collection_approved, row.file_definition_hash) == (False, None)


# ── the start ─────────────────────────────────────────────────────────────────


def test_a_file_start_sends_the_spec_literally_with_the_pins_and_hands_the_flow_to_the_finisher():
    # The path as an alert may write it (a lower-case drive, forward slashes): its canonical form is collected.
    (response,), vr, ctx = run_files([(SERVICE, "POST", ROUTE, file_body("c:/Users/bob/Downloads/invoice.exe"))], setup=files_on())
    assert response.status_code == 200, response.json()
    assert (response.json()["flow_id"], response.json()["client_id"], response.json()["artifact"]) == (FLOW, VID, FILE)
    ((sent, kwargs),) = vr.files.calls
    assert (sent.file, sent.root_disk, sent.velociraptor_id, sent.velociraptor_org) == (
        "Glob\nUsers\\bob\\Downloads\\invoice.exe\n",
        "C:",
        VID,
        "root",
    )
    assert kwargs["literal_values"] is True and kwargs["pins"] == {
        "Accessor": "ntfs",
        "MaxFileSize": "52428800",
        "UPLOAD_IS_RESUMABLE": "N",
    }
    assert kwargs["limits"] == FlowLimits(timeout=300, cpu_limit=25, max_rows=files.FILE_FLOW_ROWS, max_bytes=files.FILE_FLOW_BYTES)
    assert vr.starts == []  # never the artifact start
    (row,) = ctx.starts_after
    assert (row.level, row.mode, row.verdict, row.artifact, row.flow_id) == (2, "auto", "started", FILE, FLOW)
    assert (row.file_path, row.file_state, row.file_bytes, row.file_sha256) == (PATH, "pending", None, None)
    assert row.file_checked_at is not None and not row.parameters
    ctx.finish_later.assert_called_once_with(row.id)
    (collect,) = collect_audits(ctx)
    assert collect["new_value"]["file_path"] == PATH and collect["new_value"]["artifact_name"] == FILE
    assert collect["new_value"]["automation_start_id"] == row.id
    (audit,) = [a for a in ctx.audit_rows if a.action == AuditAction.TALON_AUTOMATION_START.value]
    assert audit.new_value["file_path"] == PATH and audit.new_value["level"] == 2


def test_a_linux_file_start_reads_the_file_through_the_os():
    # Linux has no raw reader: ``auto`` (the OS's API), which follows a link (the plan's "Links on the endpoint").
    setup = files_on(os_name="Ubuntu 22.04.4 LTS", context={"data_audit_exe": "/tmp/x.sh"})
    (response,), vr, ctx = run_files([(SERVICE, "POST", ROUTE, file_body("/tmp/x.sh"))], setup=setup)
    assert response.status_code == 200, response.json()
    ((sent, kwargs),) = vr.files.calls
    assert (sent.file, sent.root_disk) == ("Glob\ntmp/x.sh\n", "/")
    assert kwargs["pins"] == {"Accessor": "auto", "MaxFileSize": "52428800", "UPLOAD_IS_RESUMABLE": "N"}
    (row,) = ctx.starts_after
    assert (row.file_path, row.file_state) == ("/tmp/x.sh", "pending")


PATH_REFUSED = automation.FILE_PATH_TEXTS[paths.FILE_PATH_REFUSED]
DENIED = automation.FILE_PATH_TEXTS[paths.FILE_DENIED]
NOT_ALLOWED = automation.FILE_PATH_TEXTS[paths.FILE_NOT_ALLOWED]


@pytest.mark.parametrize(
    "name, payload, setup, status, text",
    [
        # The body: Generic.Collectors.File, no parameters, a path of sane length.
        (SERVICE, file_body(artifact_name="Windows.System.Pslist"), files_on(), 400, talon_collections.FILE_BODY),
        (SERVICE, file_body(parameters={"env": [{"key": "Root", "value": "D:"}]}), files_on(), 400, talon_collections.FILE_BODY),
        (SERVICE, file_body("C:\\" + "a" * 9000), files_on(), 400, talon_collections.FILE_BODY),
        # The service account's only; an analyst has the manual file route.
        ("ana", file_body(), files_on(), 403, talon_collections.FILE_SERVICE_ONLY),
        # Bound to an alert, as every start of the service account.
        (SERVICE, file_body(alert_id=None), files_on(), 403, talon_triggers.ALERT_REQUIRED),
        # Level 2 in the stricter of its mode and file_mode.
        (SERVICE, file_body(), files_on(file_mode="off"), 403, automation.FILE_OFF),
        (SERVICE, file_body(), files_on(mode="off"), 403, automation.FILE_OFF),
        (SERVICE, file_body(), files_on(file_mode="shadow"), 403, automation.FILE_SHADOW),
        (SERVICE, file_body(), files_on(mode="shadow"), 403, automation.FILE_SHADOW),
        (SERVICE, file_body(), files_on(file_mode="propose"), 403, automation.FILE_PROPOSE),
        (SERVICE, file_body(), files_on(mode="propose"), 403, automation.FILE_PROPOSE),
        # The deployment's approval, and its pin.
        (SERVICE, file_body(), files_on(approved=False), 403, automation.FILE_NOT_APPROVED),
        (SERVICE, file_body(), files_on(pin={FILE: "0" * 64}), 403, talon_collections.FILE_DEFINITION_CHANGED),
        (SERVICE, file_body(), files_on(pin={}), 403, talon_collections.FILE_DEFINITION_CHANGED),
        # A Windows or Linux host.
        (SERVICE, file_body(), files_on(os_name="macOS 14.5"), 403, automation.FILE_HOST_OS),
        # The path rules, the deny list, then the customer's globs for the host's OS.
        (SERVICE, file_body("C:\\Users\\bob\\Downloads\\*.exe"), files_on(), 403, PATH_REFUSED),
        (SERVICE, file_body("Users\\bob\\Downloads\\invoice.exe"), files_on(), 403, PATH_REFUSED),
        (SERVICE, file_body("C:\\Users\\bob\\Downloads\\invoice.exe:payload"), files_on(), 403, PATH_REFUSED),
        (SERVICE, file_body("C:\\Users\\bob\\Downloads\\id_rsa"), files_on(), 403, DENIED),
        (SERVICE, file_body("C:\\Users\\bob\\Desktop\\invoice.exe"), files_on(), 403, NOT_ALLOWED),
        (SERVICE, file_body(), files_on(globs={"linux": ["/tmp/**"]}), 403, NOT_ALLOWED),
        (SERVICE, file_body(), files_on(globs={"windows": ["C:\\Users\\*\\Downloads\\[ab]*"]}), 403, NOT_ALLOWED),  # invalid: ignored
        # Where the path came from.
        (SERVICE, file_body("C:\\Users\\bob\\Downloads\\other.exe"), files_on(), 403, files.NOT_A_CANDIDATE),
    ],
)
def test_a_file_start_is_refused_with_its_fixed_text_and_starts_nothing(name, payload, setup, status, text):
    if payload.get("alert_id", 1) is None:
        payload = {k: v for k, v in payload.items() if k != "alert_id"}
    (response,), vr, ctx = run_files([(name, "POST", ROUTE, payload)], setup=setup)
    assert (response.status_code, message(response)) == (status, text)
    assert vr.files.calls == [] and vr.starts == [] and collect_audits(ctx) == []
    assert ctx.starts_after == [] and ctx.finish_later.call_count == 0


@pytest.mark.parametrize(
    "context, named",
    [
        ({"data_win_eventdata_targetFilename": PATH}, True),
        ({"data_win_eventdata_parentImage": PATH}, True),
        ({"syscheck_path": "c:/users/BOB/downloads/INVOICE.EXE"}, True),  # its canonical form, compared casefolded
        ({"data_win_eventdata_path": f"containerfile:_C:\\x.zip; file:_{PATH}; webfile:_https://x.invalid/"}, True),  # Defender
        ({"data_win_eventdata_path": f"webfile:_{PATH}"}, False),
        ({"data_win_eventdata_image": PATH, "data_win_system_computer": f"{HOST.lower()}.acme.local"}, True),
        ({"data_win_eventdata_image": PATH, "data_win_system_computer": "WIN-COLLECTOR-07.acme.local"}, False),  # forwarded
        ({"data_win_eventdata_commandLine": f"{PATH} --run"}, False),  # not a field a path comes from
        ({"data_audit_exe": PATH}, False),  # Linux's field, on a Windows host
        ({"data_win_eventdata_image": PATH + " "}, False),  # not the same path
        ({}, False),
    ],
)
def test_the_path_must_be_one_the_alerts_context_named_for_this_host(context, named):
    (response,), vr, ctx = run_files([(SERVICE, "POST", ROUTE, file_body())], setup=files_on(context=context))
    if named:
        assert response.status_code == 200, response.json()
    else:
        assert (response.status_code, message(response)) == (403, files.NOT_A_CANDIDATE) and vr.files.calls == []


def test_another_hosts_asset_of_the_alert_names_nothing_for_this_host():
    async def setup(ctx):
        await files_on(context={})(ctx)
        async with ctx.db.session() as session:
            other = AlertContext(source="wazuh", context={"data_win_eventdata_image": PATH})
            session.add(other)
            await session.commit()
            session.add(
                Asset(
                    alert_linked=ctx.alert_id,
                    asset_name="WIN-ACME-02",
                    alert_context_id=other.id,
                    velociraptor_id="C.00000000000000b2",
                    customer_code=ACME,
                    index_name="wazuh-alerts",
                    index_id="2",
                ),
            )
            await session.commit()

    (response,), vr, ctx = run_files([(SERVICE, "POST", ROUTE, file_body())], setup=setup)
    assert (response.status_code, message(response)) == (403, files.NOT_A_CANDIDATE)


def recommended_source():
    return asyncio.run(get_socfortress_recommends_wazuh(session=None))


def test_the_recommended_wazuh_source_keeps_every_field_a_path_may_come_from():
    read = {field for fields in files.CONTEXT_FIELDS.values() for field in fields} | {files.DEFENDER_FIELD, files.COMPUTER_FIELD}
    assert read <= set(recommended_source().field_names)


@pytest.mark.parametrize("computer, status", [(f"{HOST}.acme.local", 200), ("WIN-ACME-02.acme.local", 403)])
def test_an_event_stored_by_the_recommended_source_names_the_file_it_dropped(computer, status):
    event = {
        "agent_name": HOST,
        "data_win_system_computer": computer,  # another one: an event forwarded to HOST's agent
        "data_win_eventdata_image": "C:\\Windows\\System32\\curl.exe",
        "data_win_eventdata_targetFilename": PATH,
    }
    context = asyncio.run(build_alert_context_payload(event, recommended_source()))
    (response,), vr, ctx = run_files([(SERVICE, "POST", ROUTE, file_body())], setup=files_on(context=context))
    assert response.status_code == status, response.json()


async def add_level_1_flow(ctx, *, artifact="Windows.System.Pslist", alert_id=None, mode="auto", verdict="started", flow_id="F.LEVEL1"):
    async with ctx.db.session() as session:
        session.add(
            TalonAutomationStart(
                customer_code=ACME,
                alert_id=alert_id or ctx.alert_id,
                hostname=HOST,
                velociraptor_id=VID,
                level=1,
                mode=mode,
                artifact=artifact,
                verdict=verdict,
                flow_id=flow_id,
                created_at=utcnow(),
            ),
        )
        await session.commit()


def column_reader(values, fail=False):
    reads = []

    async def flow_column(client, flow_id, artifact, column, limit, org_id="root"):
        reads.append((client, flow_id, artifact, column, limit, org_id))
        if fail:
            raise HTTPException(status_code=502, detail="Velociraptor could not read the flow's results")
        return list(values)

    flow_column.reads = reads
    return flow_column


@pytest.mark.parametrize(
    "flow, values, status",
    [
        ({}, ["C:\\Windows\\system32\\svchost.exe", "c:\\users\\bob\\downloads\\invoice.exe"], 200),
        ({}, ["C:\\Windows\\system32\\svchost.exe"], 403),
        ({"artifact": "Windows.System.Services"}, [PATH], 200),  # its AbsoluteExePath
        ({"artifact": "Windows.System.DNSCache"}, [PATH], 403),  # no column a path comes from
        ({"alert_id": 99}, [PATH], 403),  # another alert's flow
        ({"mode": "shadow", "verdict": "would_start"}, [PATH], 403),  # a dry run started nothing
    ],
)
def test_a_level_1_flow_copilot_started_for_the_alert_can_name_the_path(flow, values, status):
    reader = column_reader(values)

    async def setup(ctx):
        await files_on(context={})(ctx)
        await add_level_1_flow(ctx, **flow)

    (response,), vr, ctx = run_files([(SERVICE, "POST", ROUTE, file_body())], setup=setup, flow_column=reader)
    assert response.status_code == status, response.json()
    if status == 200:
        ((client, flow_id, artifact, column, limit, org_id),) = reader.reads
        assert (client, flow_id, org_id, limit) == (VID, "F.LEVEL1", "root", files.LEVEL_1_ROWS)
        assert (artifact, column) in {(source, col) for _, source, col in files.LEVEL_1_COLUMNS["windows"]}


def test_level_1_results_that_cant_be_read_are_a_502_not_a_refusal():
    async def setup(ctx):
        await files_on(context={})(ctx)
        await add_level_1_flow(ctx)

    (response,), vr, ctx = run_files([(SERVICE, "POST", ROUTE, file_body())], setup=setup, flow_column=column_reader([], fail=True))
    assert (response.status_code, message(response)) == (502, files.CANDIDATES_UNREADABLE) and vr.files.calls == []


def test_a_program_linux_reports_deleted_is_no_candidate():
    assert not files.same_path("linux", "/tmp/x.sh (deleted)", "/tmp/x.sh")
    assert files.same_path("linux", "//tmp//x.sh", "/tmp/x.sh")
    assert not files.same_path("linux", "/tmp/X.sh", "/tmp/x.sh")  # Linux is case-sensitive
    assert files.same_path("windows", "c:/TMP/x.sh", "C:\\tmp\\X.SH")
    assert not files.same_path("windows", None, PATH)


@pytest.mark.parametrize(
    "os_name, expected",
    [
        ("Windows 11", "windows"),
        ("Microsoft Windows Server 2022 Datacenter", "windows"),
        ("Ubuntu 22.04.4 LTS", "linux"),
        ("CentOS Linux 7", "linux"),
        ("Debian GNU/Linux 12", "linux"),
        ("macOS 14.5", None),
        ("Darwin", None),
        ("FreeBSD 14", None),
        ("", None),
        (None, None),
    ],
)
def test_files_come_from_windows_and_linux_hosts_only(os_name, expected):
    assert files.file_os(os_name) == expected


# ── the caps ──────────────────────────────────────────────────────────────────


def test_one_file_per_alert():
    posts = [(SERVICE, "POST", ROUTE, file_body()), (SERVICE, "POST", ROUTE, file_body())]
    (first, second), vr, ctx = run_files(posts, setup=files_on())
    assert first.status_code == 200 and (second.status_code, message(second)) == (429, automation.FILE_ALERT_CAP)
    assert len(vr.files.calls) == 1 and len(ctx.starts_after) == 1


async def add_file_start(ctx, *, hours_ago, file_bytes=None, alert_id=99, verdict="started", file_state="collected"):
    """An earlier file start, ``hours_ago``; another ACME alert's unless ``alert_id`` says otherwise."""
    async with ctx.db.session() as session:
        session.add(
            TalonAutomationStart(
                customer_code=ACME,
                alert_id=alert_id,
                hostname=HOST,
                velociraptor_id=VID,
                level=2,
                mode="auto",
                artifact=FILE,
                verdict=verdict,
                flow_id="F.EARLIER",
                file_path=PATH,
                file_state=file_state,
                file_bytes=file_bytes,
                created_at=utcnow() - timedelta(hours=hours_ago),
            ),
        )
        await session.commit()


@pytest.mark.parametrize(
    "verdict, states, accepted",
    [
        ("started", ["not_found"], True),
        ("started", ["too_large"], True),
        ("started", ["not_found", "too_large"], True),
        ("started", ["not_found"] * automation.FILE_TRIES_PER_ALERT, False),
        ("started", ["not_found", "collected"], False),
        *[("started", [state], False) for state in FILE_STATES if state not in automation.FILE_STATES_NOTHING],
        ("unknown", [None], False),  # its answer was lost: it may have run
    ],
)
def test_a_file_that_wasnt_there_doesnt_use_up_the_alerts_one_file(verdict, states, accepted):
    """talon-analyst SPEC D109: only a start that collected nothing leaves room for another."""

    async def setup(ctx):
        await files_on()(ctx)
        for state in states:
            await add_file_start(ctx, hours_ago=1, alert_id=ctx.alert_id, verdict=verdict, file_state=state)

    (response,), vr, ctx = run_files([(SERVICE, "POST", ROUTE, file_body())], setup=setup)
    if accepted:
        assert response.status_code == 200 and len(vr.files.calls) == 1, response.json()
    else:
        assert (response.status_code, message(response)) == (429, automation.FILE_ALERT_CAP) and vr.files.calls == []


@pytest.mark.parametrize(
    "hours_ago, file_bytes, state, caps, refused",
    [
        (3, None, "collected", {"files_per_customer_day": 1}, True),
        (3, None, "not_found", {"files_per_customer_day": 1}, True),  # every start counts in the day
        (25, None, "collected", {"files_per_customer_day": 1}, False),  # a rolling day
        (3, 1000, "collected", {"file_bytes_per_customer_day": 1000}, True),
        (3, 999, "collected", {"file_bytes_per_customer_day": 1000}, False),
    ],
)
def test_the_customers_files_and_bytes_are_capped_over_a_rolling_day(hours_ago, file_bytes, state, caps, refused):
    async def setup(ctx):
        await files_on(caps=caps)(ctx)
        await add_file_start(ctx, hours_ago=hours_ago, file_bytes=file_bytes, file_state=state)

    (response,), vr, ctx = run_files([(SERVICE, "POST", ROUTE, file_body())], setup=setup)
    if refused:
        assert (response.status_code, message(response)) == (429, automation.FILE_DAY_CAP) and vr.files.calls == []
    else:
        assert response.status_code == 200, response.json()


def test_files_and_level_2_artifacts_keep_their_own_per_alert_slots():
    async def setup(ctx):
        await files_on(level_2_artifacts=[DNS])(ctx)
        await approve_level_2(ctx, [DNS])

    posts = [(SERVICE, "POST", ROUTE, file_body()), (SERVICE, "POST", ROUTE, {**body(DNS), "job_id": JOB})]
    (file_start, artifact_start), vr, ctx = run_files(posts, setup=setup)
    assert file_start.status_code == 200, file_start.json()
    assert artifact_start.status_code == 200, artifact_start.json()
    assert len(vr.files.calls) == 1 and len(vr.starts) == 1


# ── dry runs ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "mode, file_mode, effective",
    [("auto", "shadow", "shadow"), ("shadow", "auto", "shadow"), ("propose", "auto", "propose"), ("auto", "auto", "auto")],
)
def test_a_file_dry_run_records_would_start_with_the_canonical_path(mode, file_mode, effective):
    payload = file_body("c:/Users/bob/Downloads/invoice.exe")
    (response,), vr, ctx = run_files([(SERVICE, "POST", DRY_RUN, payload)], setup=files_on(mode=mode, file_mode=file_mode))
    out = response.json()
    assert response.status_code == 200 and out["verdict"] == "would_start", out
    assert (out["level"], out["mode"]) == (2, effective)
    (row,) = ctx.starts_after
    assert (row.mode, row.verdict, row.artifact, row.file_path, row.file_state) == ("shadow", "would_start", FILE, PATH, None)
    assert vr.files.calls == [] and ctx.finish_later.call_count == 0 and collect_audits(ctx) == []


@pytest.mark.parametrize(
    "path, code, stored",
    [
        ("C:\\Users\\bob\\Downloads\\other.exe", "FILE_NOT_A_CANDIDATE", "C:\\Users\\bob\\Downloads\\other.exe"),
        ("C:\\Users\\bob\\Downloads\\id_rsa", "FILE_DENIED", "C:\\Users\\bob\\Downloads\\id_rsa"),
        ("C:/Users/bob/Desktop/x.exe", "FILE_NOT_ALLOWED", "C:\\Users\\bob\\Desktop\\x.exe"),
        ("C:\\Users\\bob\\x\n\u202e.exe", "FILE_PATH_REFUSED", "C:\\Users\\bob\\x<U+000A><U+202E>.exe"),
    ],
)
def test_a_refused_file_dry_run_records_its_code_and_the_path(path, code, stored):
    (response,), vr, ctx = run_files([(SERVICE, "POST", DRY_RUN, file_body(path))], setup=files_on(file_mode="shadow"))
    out = response.json()
    assert response.status_code == 200 and (out["verdict"], out["code"], out["status_code"]) == ("refused", code, 403), out
    (row,) = ctx.starts_after
    assert (row.verdict, row.code, row.file_path) == ("refused", code, stored)


def test_file_dry_runs_count_their_own_rows_for_the_per_alert_cap():
    posts = [(SERVICE, "POST", DRY_RUN, file_body()), (SERVICE, "POST", DRY_RUN, file_body())]
    (first, second), vr, ctx = run_files(posts, setup=files_on(file_mode="shadow"))
    assert first.json()["verdict"] == "would_start"
    assert (second.json()["verdict"], second.json()["code"], second.json()["status_code"]) == ("refused", "FILE_ALERT_CAP", 429)


def test_a_refused_path_is_stored_escaped_and_cut():
    assert automation.stored_file_path("windows", "c:/x/y.exe") == "C:\\x\\y.exe"
    assert automation.stored_file_path("windows", "C:\\x\n\u202e.exe") == "C:\\x<U+000A><U+202E>.exe"
    long = "C:\\" + "a" * 2000
    assert automation.stored_file_path("windows", long) == long[: paths.MAX_PATH] + "<...>"
    assert automation.stored_file_path(None, "/tmp/\u00e9") == "/tmp/<U+00E9>"  # no OS: never canonical
    assert automation.stored_file_path("linux", None) is None


# ── the policy ────────────────────────────────────────────────────────────────


def test_file_mode_is_saved_audited_and_answered():
    calls = [
        ("admin", "PUT", policy_url(), put_body(level_1="auto", level_2="shadow", file_mode="auto", file_allow_globs=GLOBS)),
        ("admin", "GET", policy_url(), None),
    ]
    (put, read), vr, ctx = run_files(calls, setup=files_on(file_mode="off"))
    assert put.status_code == 200, put.json()
    out = read.json()
    assert (out["file_mode"], out["file_effective_mode"], out["file_collection_approved"]) == ("auto", "shadow", True)
    assert out["file_invalid_globs"] == {} and out["file_allow_globs"] == GLOBS
    (audit,) = policy_audits(ctx)
    assert (audit.old_value["file_mode"], audit.new_value["file_mode"]) == ("off", "auto")


def test_a_put_without_file_mode_keeps_it():
    calls = [("admin", "PUT", policy_url(), put_body(level_1="auto", level_2="auto")), ("admin", "GET", policy_url(), None)]
    (put, read), vr, ctx = run_files(calls, setup=files_on(file_mode="shadow"))
    assert put.status_code == 200 and read.json()["file_mode"] == "shadow"


def test_raising_file_mode_needs_the_service_user_assigned_to_the_customer():
    # The service account is assigned to ACME only: raising GLOBEX's files would be a level 2 nobody can run.
    raise_files = put_body(level_1="off", v=0, file_mode="shadow")
    (refused,), vr, ctx = run_files([("admin", "PUT", policy_url(GLOBEX), raise_files)], setup=files_on())
    assert (refused.status_code, message(refused)) == (409, automation.SERVICE_USER_UNASSIGNED)


def test_new_globs_are_checked_and_stored_invalid_ones_may_stay():
    stored = {"windows": ["C:\\Temp\\[ab]*", "C:\\Users\\*\\Downloads\\*"]}  # the first predates the check
    calls = [
        ("admin", "GET", policy_url(), None),
        ("admin", "PUT", policy_url(), put_body(level_1="auto", level_2="auto", file_mode="auto", file_allow_globs=stored)),
        ("admin", "PUT", policy_url(), put_body(level_1="auto", v=2, file_allow_globs={"windows": ["C:\\Temp\\{a,b}"]})),
    ]
    (read, kept, refused), vr, ctx = run_files(calls, setup=files_on(globs=stored))
    assert read.json()["file_invalid_globs"] == {"windows": ["C:\\Temp\\[ab]*"]}
    assert kept.status_code == 200, kept.json()
    assert (refused.status_code, message(refused)) == (400, automation.BAD_GLOBS)


# ── the flow's query ──────────────────────────────────────────────────────────


def test_the_file_query_sends_the_spec_as_written_and_the_pins_and_limits_as_variables(stub):  # noqa: F811 - the fixture imported above
    spec, root = paths.collection_spec("windows", "C:\\Users\\x0a\\x27q.exe")
    collect = CollectFileBody(
        hostname="WIN-HOST",
        velociraptor_id=CLIENT,
        velociraptor_org=ORG,
        artifact_name=FILE,
        file=spec,
        root_disk=root,
    )
    limits = files.file_limits(FlowLimits(timeout=300, cpu_limit=25, max_rows=10000, max_bytes=1048576))
    flow_id = asyncio.run(
        artifacts_service.start_file_collection(collect, literal_values=True, pins=files.file_pins("windows"), limits=limits),
    )
    vql, env, org_id = stub.call_with("collect_client(")
    assert flow_id == FLOW and org_id == ORG
    assert vql == (
        "SELECT collect_client(org_id=OrgId, client_id=ClientId, artifacts=[ArtifactName], env=dict(collectionSpec=CollectionSpec, "
        "Root=Root, Accessor=PinAccessor, MaxFileSize=PinMaxFileSize, UPLOAD_IS_RESUMABLE=PinUploadIsResumable), timeout=300, "
        "cpu_limit=25.0, max_rows=100, max_bytes=53477376) AS Flow FROM scope()"
    )
    # Single backslashes, nothing unescaped: the manual route's unescaping read \x0a as a new line (a second glob row).
    assert (env["CollectionSpec"], env["Root"]) == ("Glob\nUsers\\x0a\\x27q.exe\n", "C:")
    assert (env["PinAccessor"], env["PinMaxFileSize"], env["PinUploadIsResumable"]) == ("ntfs", "52428800", "N")


def test_windows_files_are_read_from_the_raw_ntfs_and_linux_files_through_the_os():
    # The lab (Velociraptor 0.76.3, 2026-12-04): ntfs followed no link, and auto read a Windows file
    # symbolic link's target; neither reached a file through a junction or a directory link.
    assert files.file_pins("windows") == {"Accessor": "ntfs", "MaxFileSize": "52428800", "UPLOAD_IS_RESUMABLE": "N"}
    assert files.file_pins("linux") == {"Accessor": "auto", "MaxFileSize": "52428800", "UPLOAD_IS_RESUMABLE": "N"}
    with pytest.raises(KeyError):
        files.file_pins("macos")


def test_only_the_known_pins_can_be_sent(stub):  # noqa: F811 - the fixture imported above
    collect = CollectFileBody(
        hostname="WIN-HOST",
        velociraptor_id=CLIENT,
        velociraptor_org=ORG,
        artifact_name=FILE,
        file="Glob\nx\n",
        root_disk="C:",
    )
    with pytest.raises(ValueError):
        asyncio.run(artifacts_service.start_file_collection(collect, literal_values=True, pins={"NTFS_CACHE_TIME": "1"}))
    assert stub.requests == []


def test_the_flow_helpers_send_constant_queries_with_the_ids_as_variables(stub):  # noqa: F811 - the fixture imported above
    asyncio.run(artifacts_service.flow_state(CLIENT, FLOW, ORG))
    asyncio.run(artifacts_service.flow_rows(CLIENT, FLOW, files.UPLOADS, 11, ORG))
    asyncio.run(artifacts_service.flow_column(CLIENT, FLOW, "Windows.System.Pslist", "Exe", 10000, ORG))
    asyncio.run(artifacts_service.flow_log_messages(CLIENT, FLOW, 200, ORG))
    asyncio.run(artifacts_service.flow_uploads(CLIENT, FLOW, 11, ORG))
    asyncio.run(artifacts_service.cancel_flow(CLIENT, FLOW, ORG))
    asyncio.run(artifacts_service.delete_flow(CLIENT, FLOW, ORG))
    assert [vql for vql, _, _ in stub.calls()] == [
        artifacts_service.VQL_FLOW_STATE,
        artifacts_service.VQL_FLOW_ROWS.format(limit=11),
        artifacts_service.VQL_FLOW_COLUMN.format(column="Exe", limit=10000),
        artifacts_service.VQL_FLOW_LOGS.format(limit=200),
        artifacts_service.VQL_FLOW_UPLOADS.format(limit=11),
        artifacts_service.VQL_CANCEL_FLOW,
        artifacts_service.VQL_DELETE_EXPORT_RECORDS,
        artifacts_service.VQL_DELETE_FLOW,
        artifacts_service.VQL_SWEEP_FILES,
        artifacts_service.VQL_FILES_LEFT,
        artifacts_service.VQL_SWEEP_FILES,
        artifacts_service.VQL_FILES_LEFT,
    ]
    assert all(env["ClientId"] == CLIENT and env["FlowId"] == FLOW and org_id == ORG for _, env, org_id in stub.calls()[:-4])
    flow_files, exports = f"/clients/{CLIENT}/collections/{FLOW}", f"/downloads/{CLIENT}/{FLOW}"
    assert [(env, org_id) for _, env, org_id in stub.calls()[-4:]] == [
        ({"Root": root}, ORG) for root in (flow_files, flow_files, exports, exports)
    ]
    assert stub.calls()[1][1]["ArtifactName"] == files.UPLOADS
    with pytest.raises(ValueError):
        asyncio.run(artifacts_service.flow_column(CLIENT, FLOW, "Windows.System.Pslist", "Exe` AS x FROM info() --", 1, ORG))
    with pytest.raises(HTTPException):
        asyncio.run(artifacts_service.delete_flow("C.1' OR 1=1", FLOW, ORG))


@pytest.mark.parametrize("answer", [{"Readable": 1, "Left": 1}, {"Readable": None, "Left": None}, {}])
def test_a_flow_is_deleted_only_once_nothing_of_it_is_left(stub, answer):  # noqa: F811 - the fixture imported above
    # Velociraptor answers a deletion it refused or missed with success, so what is left is read back:
    # a failed flow's partial upload (its delete_flow only lists it), the flow's exports, or a file
    # store this API user can't read.
    stub.files_left = answer
    with pytest.raises(HTTPException) as refused:
        asyncio.run(artifacts_service.delete_flow(CLIENT, FLOW, ORG))
    assert refused.value.status_code == 502


def test_file_store_paths_are_deleted_as_strings():
    # A string's names are encoded as Velociraptor stored them; an OSPath's (the endpoint's own) are
    # used as they are.
    queries = (
        artifacts_service.VQL_SWEEP_FILES,
        artifacts_service.VQL_DELETE_EXPORT_RECORDS,
        artifacts_service.VQL_DELETE_EXPORT_RECORD,
        artifacts_service.VQL_DELETE_EXPORT,
    )
    for query in queries:
        assert query.count("file_store_delete(path=") == 1
        assert re.search(r"file_store_delete\(path=(str\(str=OSPath\)|'[fd]s:/downloads/' \+ ClientId)", query), query


# ── the finisher ──────────────────────────────────────────────────────────────


def upload(source=PATH, size=1234, sha=SHA):
    return {"SourceFile": source, "FileSize": size, "SourceFileSha256": sha, "DestinationFile": "uploads/auto/x"}


class FakeFlow:
    """The finisher's Velociraptor calls: the flow's state (one value, or a list consumed in turn),
    its ``Uploads`` rows and log lines, the server's record of what it stored (``stored_uploads``; by
    default each row's file at the size listed for it), cancel (recorded; a running flow is ``ERROR``
    from then on) and delete (recorded; ``cancel_error`` and ``delete_error`` raise, ``cancel_works``
    False leaves it running), and the download (recorded; ``fetched`` answers it, or is raised).
    ``at``: what to await during the nth call of one, ``{("flow_state", 2): a function}``."""

    def __init__(
        self,
        stack,
        state="FINISHED",
        uploads=None,
        logs=(),
        fetched=None,
        delete_error=None,
        stored_uploads=None,
        cancel_error=None,
        cancel_works=True,
    ):
        self.state, self.uploads, self.logs = state, [upload()] if uploads is None else uploads, list(logs)
        if stored_uploads is None:
            stored_uploads = [{"file_size": row.get("FileSize"), "uploaded_size": row.get("FileSize")} for row in self.uploads]
        self.stored_uploads = stored_uploads
        self.fetched, self.delete_error = STORED if fetched is None else fetched, delete_error
        self.cancel_error, self.cancel_works = cancel_error, cancel_works
        self.cancelled, self.deleted, self.fetches, self.at, self.calls = [], [], [], {}, []
        names = ("flow_state", "flow_rows", "flow_log_messages", "flow_uploads", "cancel_flow", "delete_flow", "fetch_file_from_filestore")
        for name in names:
            stack.enter_context(patch.object(artifacts_service, name, getattr(self, f"_{name}")))

    async def _called(self, name):
        self.calls.append(name)
        during = self.at.get((name, self.calls.count(name)))
        if during is not None:
            await during()

    async def _flow_state(self, client, flow_id, org_id="root"):
        await self._called("flow_state")
        return self.state.pop(0) if isinstance(self.state, list) else self.state

    async def _flow_rows(self, client, flow_id, artifact, limit, org_id="root"):
        assert artifact == files.UPLOADS and org_id == "root"
        return self.uploads[:limit]

    async def _flow_log_messages(self, client, flow_id, limit, org_id="root"):
        return self.logs

    async def _flow_uploads(self, client, flow_id, limit, org_id="root"):
        assert org_id == "root"
        await self._called("flow_uploads")
        return self.stored_uploads[:limit]

    async def _cancel_flow(self, client, flow_id, org_id="root"):
        if self.cancel_error is not None:
            raise self.cancel_error
        self.cancelled.append(flow_id)
        if self.cancel_works:
            self.state = "ERROR"

    async def _delete_flow(self, client, flow_id, org_id="root"):
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append(flow_id)

    async def _fetch_file_from_filestore(self, **kwargs):
        self.fetches.append(kwargs)
        if isinstance(self.fetched, Exception):
            raise self.fetched
        return dict(self.fetched)


async def add_start(ctx, **values):
    """A started file collection of the ACME alert on HOST, ``pending``; ``values`` override."""
    row = TalonAutomationStart(
        **{
            "customer_code": ACME,
            "alert_id": ctx.alert_id,
            "hostname": HOST,
            "velociraptor_id": VID,
            "level": 2,
            "mode": "auto",
            "artifact": FILE,
            "verdict": "started",
            "flow_id": FLOW,
            "file_path": PATH,
            "file_state": "pending",
            "file_checked_at": tick(),
            "user_id": SERVICE_ID,
            "username": SERVICE,
            "created_at": utcnow(),
            **values,
        },
    )
    async with ctx.db.session() as session:
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row.id


async def add_stored(ctx, flow_id=FLOW, object_key=STORED["object_key"]):
    async with ctx.db.session() as session:
        session.add(
            AgentDataStore(
                agent_id="021",
                velociraptor_id=VID,
                artifact_name=FILE,
                flow_id=flow_id,
                object_key=object_key,
                file_name="x.zip",
                file_size=1,
                file_hash="h",
            ),
        )
        await session.commit()


async def stored_rows(ctx):
    async with ctx.db.session() as session:
        return (await session.execute(select(AgentDataStore).order_by(AgentDataStore.id))).scalars().all()


def finished(*, start=None, before=None, wait=False, **flow):
    """One ``finish`` of a started file collection (``start`` overrides its row) against ``FakeFlow(**flow)``,
    ACME's files on ``auto`` unless ``before`` changes it. Answers the state it returned and ctx (the
    flow, the row after, the data store, the audit calls)."""

    async def scenario(client, ctx):
        with ExitStack() as stack:
            ctx.flow = FakeFlow(stack, **flow)
            ctx.file_audit = stack.enter_context(patch.object(files, "record_audit_event", AsyncMock()))
            stack.enter_context(patch.object(files, "FLOW_POLL_SECONDS", 0))
            await files_on()(ctx)
            if before is not None:
                await before(ctx)
            record_id = await add_start(ctx, **(start or {}))
            state = await files.finish(record_id, wait=wait)
            async with ctx.db.session() as session:
                ctx.row = await session.get(TalonAutomationStart, record_id)
                ctx.agent = (await session.execute(select(Agents).where(Agents.hostname == HOST))).scalar_one()
            ctx.stored = await stored_rows(ctx)
        return state, ctx

    return file_call(scenario)


@pytest.mark.parametrize(
    "state, source",
    [
        ("FINISHED", PATH),
        (2, PATH),  # flows() as a number
        ("FINISHED", "\\\\.\\C:\\Users\\BOB\\Downloads\\invoice.exe"),  # the ntfs accessor's form, another case
    ],
)
def test_the_one_upload_that_is_the_request_is_stored_password_protected(state, source):
    result, ctx = finished(state=state, uploads=[upload(source=source)])
    assert result == "collected"
    (fetch,) = ctx.flow.fetches
    assert (fetch["client_id"], fetch["flow_id"], fetch["org_id"], fetch["agent_id"]) == (VID, FLOW, "root", "021")
    assert (fetch["password"], fetch["max_bytes"]) == ("infected", files.MAX_ZIP_BYTES)
    row = ctx.row
    assert (row.file_state, row.code, row.file_bytes, row.file_sha256) == ("collected", None, 1234, SHA)
    (stored,) = ctx.stored
    assert (stored.flow_id, stored.artifact_name, stored.uploaded_by, stored.object_key) == (FLOW, FILE, SERVICE_ID, STORED["object_key"])
    assert (stored.agent_row_id, stored.customer_code, stored.agent_id) == (ctx.agent.id, ACME, "021")
    assert (stored.file_size, stored.file_hash) == (STORED["file_size"], STORED["file_hash"])
    assert "infected" in stored.notes and f"automation start {row.id}" in stored.notes
    assert ctx.flow.deleted == [] and ctx.flow.cancelled == []
    (event,) = [c.kwargs for c in ctx.file_audit.await_args_list]
    assert event["action"] == AuditAction.DATASTORE_FILE_CREATE and event["customer_code"] == ACME
    assert (event["new_value"]["file_path"], event["new_value"]["file_sha256"], event["new_value"]["automation_start_id"]) == (
        PATH,
        SHA,
        row.id,
    )


@pytest.mark.parametrize(
    "start, uploads, state, code",
    [
        ({}, [upload(source="C:\\Users\\bob\\Downloads\\other.exe")], "mismatch", files.FILE_PATH_MISMATCH),
        ({}, [upload(), upload(source="C:\\Users\\bob\\Downloads\\INVOICE.exe")], "mismatch", files.FILE_PATH_MISMATCH),
        ({}, [upload(source="C:\\Users\\bob\\Downloads\\invoice.exe:payload")], "mismatch", files.FILE_PATH_MISMATCH),
        # Velociraptor matches a path component case-insensitively on Linux too: another file.
        ({"file_path": "/tmp/x.sh"}, [upload(source="/tmp/X.sh")], "mismatch", files.FILE_PATH_MISMATCH),
        ({}, [upload(size=None)], "failed", files.FILE_RESULT_INVALID),
        ({}, [upload(size=True)], "failed", files.FILE_RESULT_INVALID),
        ({}, [upload(size=files.MAX_FILE_BYTES + 1)], "failed", files.FILE_RESULT_INVALID),
        ({}, [upload(sha=None)], "failed", files.FILE_RESULT_INVALID),
        ({}, [upload(sha="not-a-sha256")], "failed", files.FILE_RESULT_INVALID),
    ],
)
def test_nothing_is_fetched_unless_the_one_upload_is_the_request_and_the_flow_is_deleted(start, uploads, state, code):
    result, ctx = finished(start=start, uploads=uploads)
    assert result == state and (ctx.row.file_state, ctx.row.code) == (state, code)
    assert ctx.flow.fetches == [] and ctx.flow.deleted == [FLOW] and ctx.stored == []
    assert (ctx.row.file_bytes, ctx.row.file_sha256) == (None, None) and ctx.file_audit.await_count == 0


EMPTY_SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


@pytest.mark.parametrize(
    "uploads, stored_uploads",
    [
        # The lab (2026-12-04): a Windows file symbolic link read with auto, listed at 0 bytes, stored its target's 39.
        ([upload(size=0)], [{"file_size": 0, "uploaded_size": 39}]),
        ([upload()], [{"file_size": 1234, "uploaded_size": 1000}]),  # stored smaller: sparse, or changed while read
        ([upload()], [{"file_size": 99, "uploaded_size": 99}]),  # not the size the row listed
        ([upload()], []),  # nothing stored
        ([upload()], [{"file_size": 1234, "uploaded_size": 1234}] * 2),  # two files stored
        ([upload()], [{"file_size": 1234}]),  # no stored size
        ([upload()], [{"file_size": True, "uploaded_size": True}]),
    ],
)
def test_nothing_is_kept_unless_the_server_stored_the_size_listed_for_the_request(uploads, stored_uploads):
    result, ctx = finished(uploads=uploads, stored_uploads=stored_uploads)
    assert (result, ctx.row.file_state, ctx.row.code) == ("mismatch", "mismatch", files.FILE_SIZE_MISMATCH)
    assert ctx.flow.fetches == [] and ctx.flow.deleted == [FLOW] and ctx.stored == []
    assert (ctx.row.file_bytes, ctx.row.file_sha256) == (None, None) and ctx.file_audit.await_count == 0


def test_an_empty_file_is_kept_at_its_size():
    # The ntfs accessor reads a Windows file symbolic link as its own empty data (the lab, 2026-12-04).
    result, ctx = finished(uploads=[upload(size=0, sha=EMPTY_SHA)])
    assert (result, ctx.row.file_bytes, ctx.row.file_sha256) == ("collected", 0, EMPTY_SHA)


SKIPPED = f"Generic.Collectors.File/All Matches Metadata: Skipping file {PATH} Due to MaxFileSize"
LISTING = f"Processing Device C: with ntfs: glob is \\\\.\\{PATH}\n"
DONE = "Collection Generic.Collectors.File/All Matches Metadata is done after 10.0359027s\n"


@pytest.mark.parametrize(
    "logs, state, code",
    [
        ([], "not_found", files.FILE_NOT_FOUND),
        ([f"Processing Device C: with auto: glob is {PATH}", SKIPPED], "too_large", files.FILE_TOO_LARGE),
        (["Skipping file C:\\Users\\bob\\Downloads\\other.exe Due to MaxFileSize"], "not_found", files.FILE_NOT_FOUND),
        # Velociraptor 0.76 (the lab, 2026-12-04): the artifact's "Found" and "Skipping" lines arrive empty,
        # and a flow that found nothing logs neither.
        ([LISTING, "\n", DONE], "too_large", files.FILE_TOO_LARGE),
        ([LISTING, DONE], "not_found", files.FILE_NOT_FOUND),
    ],
)
def test_no_upload_row_is_not_found_or_too_large_by_the_artifacts_own_line(logs, state, code):
    result, ctx = finished(uploads=[], logs=logs)
    assert (result, ctx.row.file_state, ctx.row.code) == (state, state, code)
    assert ctx.flow.deleted == [] and ctx.flow.fetches == []  # the flow stays until retention


def test_only_the_artifacts_line_for_the_request_says_too_large():
    # A path may hold the line's words: only "Skipping file <the request> Due to MaxFileSize" counts.
    crafted = "/tmp/Skipping file /tmp/x Due to MaxFileSize"
    assert paths.canonical_path("linux", crafted) == crafted
    assert not files.skipped_for_size([f"Processing Device / with auto: glob is {crafted}", f"Found {crafted}"], "linux", crafted)
    assert files.skipped_for_size([f"Skipping file {crafted} Due to MaxFileSize\n"], "linux", crafted)
    assert not files.skipped_for_size(["Skipping file /tmp/X Due to MaxFileSize"], "linux", "/tmp/x")


def test_a_flow_that_errored_is_deleted_and_failed():
    result, ctx = finished(state="ERROR")
    assert (result, ctx.row.code) == ("failed", files.FILE_FLOW_FAILED)
    assert ctx.flow.deleted == [FLOW] and ctx.flow.cancelled == [] and ctx.flow.fetches == []


def test_a_flow_still_running_waits_and_is_given_up_after_a_day():
    result, ctx = finished(state="RUNNING")
    assert (result, ctx.row.file_state) == ("pending", "pending") and ctx.flow.deleted == []
    given_up = {"created_at": utcnow() - files.GIVE_UP - timedelta(minutes=1)}
    result, ctx = finished(state="RUNNING", start=given_up)
    assert (result, ctx.row.file_state, ctx.row.code) == ("failed", "failed", files.FILE_TIMED_OUT)
    assert ctx.flow.cancelled == [FLOW] and ctx.flow.deleted == [FLOW]


def test_the_background_task_polls_until_the_flow_ends():
    result, ctx = finished(state=["RUNNING", "IN_PROGRESS", "FINISHED"], wait=True)
    assert result == "collected" and ctx.flow.state == []


def test_a_download_over_the_cap_is_refused_and_the_flow_deleted():
    result, ctx = finished(fetched=HTTPException(status_code=413, detail="too large"))
    assert (result, ctx.row.code) == ("failed", files.FILE_TOO_LARGE)
    assert ctx.flow.deleted == [FLOW] and ctx.stored == [] and ctx.row.file_sha256 is None


def test_a_failed_download_is_tried_again_until_given_up():
    result, ctx = finished(fetched=HTTPException(status_code=502, detail="unavailable"))
    assert (result, ctx.row.file_state) == ("pending", "pending") and ctx.flow.deleted == []
    given_up = {"created_at": utcnow() - files.GIVE_UP - timedelta(minutes=1)}
    result, ctx = finished(fetched=RuntimeError("MinIO is down"), start=given_up)
    assert (result, ctx.row.code) == ("failed", files.FILE_FETCH_FAILED) and ctx.flow.deleted == [FLOW]


def test_a_zip_already_stored_for_the_flow_is_not_fetched_again():
    result, ctx = finished(before=add_stored)
    assert result == "collected" and ctx.flow.fetches == [] and len(ctx.stored) == 1


def test_a_start_without_its_host_is_failed_and_the_flow_deleted():
    async def no_agent(ctx):
        async with ctx.db.session() as session:
            await session.execute(update(Agents).where(Agents.hostname == HOST).values(velociraptor_id="C.fedcba9876543210"))
            await session.commit()

    result, ctx = finished(before=no_agent)
    assert (result, ctx.row.code) == ("failed", files.FILE_FETCH_FAILED) and ctx.flow.deleted == [FLOW] and ctx.flow.fetches == []


def test_a_start_another_finisher_holds_is_left_alone_until_its_claim_is_stale():
    result, ctx = finished(start={"file_state": "finishing", "file_checked_at": tick()})
    assert result is None and ctx.row.file_state == "finishing" and ctx.flow.fetches == []
    stale = {"file_state": "finishing", "file_checked_at": tick() - files.STALE_FINISH - timedelta(seconds=1)}
    result, ctx = finished(start=stale)
    assert result == "collected"


@pytest.mark.parametrize("state", ["collected", "mismatch", "deleted", None])
def test_a_start_with_nothing_to_finish_is_left_alone(state):
    result, ctx = finished(start={"file_state": state})
    assert result is None and ctx.row.file_state == state and ctx.flow.fetches == [] and ctx.flow.deleted == []


# ── turned off before it is kept (talon-analyst plan AP-10, SPEC D108) ────────


def setting(**values):
    """Change the Talon connector's settings."""

    async def change(ctx):
        async with ctx.db.session() as session:
            await session.execute(update(TalonConnectorSettings).where(TalonConnectorSettings.connector_name == "Talon").values(**values))
            await session.commit()

    return change


def policy(**values):
    """Change ACME's automation policy (nothing given: delete it)."""

    async def change(ctx):
        table = TalonAutomationPolicy
        query = (update(table).values(**values) if values else delete(table)).where(table.customer_code == ACME)
        async with ctx.db.session() as session:
            await session.execute(query)
            await session.commit()

    return change


SWITCH_OFF = setting(automation_enabled=False)
TURNED_OFF = {
    "the switch": SWITCH_OFF,
    "Talon v2": setting(v2_enabled=False),
    "the approval": setting(file_collection_approved=False),
    "files": policy(file_mode="off"),
    "files to shadow": policy(file_mode="shadow"),
    "level 2": policy(level_2_mode="off"),
    "its glob": policy(file_allow_globs={"windows": ["C:\\Tools\\*"], "linux": ["/tmp/**"]}),
    "the policy": policy(),
}
CARD_START = {"mode": "propose", "verdict": "card_started", "user_id": 5, "username": "resp"}


def nothing_kept(ctx):
    row = ctx.row
    return (row.file_bytes, row.file_sha256, ctx.stored, ctx.flow.fetches, ctx.file_audit.await_count) == (None, None, [], [], 0)


@pytest.mark.parametrize("start", [{}, CARD_START], ids=["automated", "approved on a card"])
@pytest.mark.parametrize("off", TURNED_OFF.values(), ids=TURNED_OFF)
def test_a_waiting_file_is_cancelled_and_deleted_once_it_is_turned_off(off, start):
    result, ctx = finished(state="RUNNING", before=off, start=start)
    assert (result, ctx.row.file_state, ctx.row.code) == ("failed", "failed", files.FILE_STOPPED)
    assert ctx.flow.cancelled == [FLOW] and ctx.flow.deleted == [FLOW] and nothing_kept(ctx)


def test_a_file_velociraptor_already_has_is_deleted_there_and_not_fetched():
    result, ctx = finished(before=SWITCH_OFF)
    assert (result, ctx.row.code) == ("failed", files.FILE_STOPPED)
    assert ctx.flow.cancelled == [] and ctx.flow.deleted == [FLOW] and nothing_kept(ctx)  # it had ended: nothing to cancel


@pytest.mark.parametrize(
    "state, call, cancelled",
    [
        ("RUNNING", ("flow_state", 2), [FLOW]),  # while the background task polls
        ("FINISHED", ("flow_uploads", 1), []),  # between the flow's end and the fetch
    ],
)
def test_turning_it_off_while_copilot_works_on_it_stops_it_too(state, call, cancelled):
    async def later(ctx):
        ctx.flow.at = {call: lambda: SWITCH_OFF(ctx)}

    result, ctx = finished(state=state, before=later, wait=True)
    assert (result, ctx.row.code) == ("failed", files.FILE_STOPPED) and call[0] in ctx.flow.calls
    assert ctx.flow.cancelled == cancelled and ctx.flow.deleted == [FLOW] and nothing_kept(ctx)


def test_auto_lowered_to_propose_stops_nothing():
    # What the agreement gate does by itself (``demote``), and an admin may.
    result, ctx = finished(before=policy(level_2_mode="propose", file_mode="propose"))
    assert (result, ctx.row.code) == ("collected", None) and ctx.flow.deleted == []


def test_a_zip_already_stored_stays_collected():
    async def stored_then_off(ctx):  # a finisher that stopped between the zip's row and the start's
        await add_stored(ctx)
        await SWITCH_OFF(ctx)

    result, ctx = finished(before=stored_then_off)
    assert (result, ctx.row.file_state, ctx.row.file_sha256) == ("collected", "collected", SHA)
    assert ctx.flow.deleted == [] and ctx.flow.fetches == [] and len(ctx.stored) == 1


def test_settings_that_cant_be_read_stop_nothing():
    with patch.object(files, "settings_row", AsyncMock(side_effect=RuntimeError("database gone"))):
        result, ctx = finished(state="RUNNING")
    assert (result, ctx.row.file_state, ctx.row.code) == ("pending", "pending", None)
    assert ctx.flow.cancelled == [] and ctx.flow.deleted == []


@pytest.mark.parametrize(
    "broken",
    [
        {"cancel_error": HTTPException(status_code=502, detail="Velociraptor could not cancel the flow")},
        {"cancel_works": False},  # cancel_flow() answers the same when it did nothing
        {"delete_error": HTTPException(status_code=502, detail="Velociraptor could not delete the flow")},
    ],
)
def test_a_stop_that_fails_is_tried_again_until_it_works(broken):
    async def scenario(client, ctx):
        with ExitStack() as stack:
            flow = FakeFlow(stack, state="RUNNING", **broken)
            await files_on()(ctx)
            await SWITCH_OFF(ctx)
            record_id = await add_start(ctx)
            states = [await files.finish(record_id, wait=False)]
            (row,) = await starts_of(ctx)
            first = (row.file_state, row.code, list(flow.deleted))
            flow.cancel_error, flow.cancel_works, flow.delete_error = None, True, None
            states.append(await files.finish(record_id, wait=False))
            (row,) = await starts_of(ctx)
        return states, first, (row.file_state, row.code, flow.deleted, flow.fetches)

    states, first, after = file_call(scenario)
    assert states == ["pending", "failed"] and first == ("pending", None, [])
    assert after == ("failed", files.FILE_STOPPED, [FLOW], [])


def test_a_tick_stops_what_waits_for_an_offline_host():
    async def scenario(client, ctx):
        with ExitStack() as stack:
            flow = FakeFlow(stack, state="RUNNING")
            await files_on()(ctx)
            await add_start(ctx, file_checked_at=tick() - files.DUE_AFTER - timedelta(seconds=1))
            await SWITCH_OFF(ctx)
            counts = await files.run_due()
            (row,) = await starts_of(ctx)
        return counts, row, flow

    counts, row, flow = file_call(scenario)
    assert counts == {"failed": 1, "deleted": 0} and (row.file_state, row.code) == ("failed", files.FILE_STOPPED)
    assert flow.cancelled == [FLOW] and flow.deleted == [FLOW]


def test_the_states_are_the_models():
    assert set(files.FINAL_STATES) | {"pending", "finishing", "deleted"} == set(FILE_STATES)


# ── the scheduled job and retention ───────────────────────────────────────────


def test_a_tick_takes_up_due_and_stale_starts_and_leaves_fresh_ones_to_their_task():
    async def scenario(client, ctx):
        with ExitStack() as stack:
            FakeFlow(stack)
            stack.enter_context(patch.object(files, "record_audit_event", AsyncMock()))
            await files_on()(ctx)
            due = await add_start(ctx, flow_id="F.DUE", file_checked_at=tick() - files.DUE_AFTER - timedelta(seconds=1))
            fresh = await add_start(ctx, flow_id="F.FRESH", file_checked_at=tick())
            stale = await add_start(
                ctx,
                flow_id="F.STALE",
                file_state="finishing",
                file_checked_at=tick() - files.STALE_FINISH - timedelta(seconds=1),
            )
            counts = await files.run_due()
            states = {row.id: row.file_state for row in await starts_of(ctx)}
        return counts, states, (due, fresh, stale)

    counts, states, (due, fresh, stale) = file_call(scenario)
    assert counts == {"collected": 2, "deleted": 0}
    assert (states[due], states[fresh], states[stale]) == ("collected", "pending", "collected")


def retention(*, delete_error=None):
    old = utcnow() - files.RETENTION - timedelta(minutes=1)

    async def scenario(client, ctx):
        with ExitStack() as stack:
            ctx.flow = FakeFlow(stack, delete_error=delete_error)
            ctx.removed = stack.enter_context(patch.object(files, "_delete_object", AsyncMock()))
            ctx.file_audit = stack.enter_context(patch.object(files, "record_audit_event", AsyncMock()))
            ids = {
                "old": await add_start(ctx, file_state="collected", created_at=old, file_checked_at=tick()),
                "young": await add_start(ctx, flow_id="F.YOUNG", file_state="collected", created_at=utcnow() - timedelta(days=29)),
                "unfinished": await add_start(ctx, flow_id="F.PENDING", file_state="pending", created_at=old),
                "mismatch": await add_start(ctx, flow_id="F.MISMATCH", file_state="mismatch", created_at=old),
            }
            await add_stored(ctx)
            await add_stored(ctx, flow_id="F.YOUNG", object_key="021/F.YOUNG/x.zip")
            ctx.deleted = await files.run_retention()
            ctx.rows = {name: row for row in await starts_of(ctx) for name, rid in ids.items() if row.id == rid}
            ctx.stored = await stored_rows(ctx)
        return ctx

    return file_call(scenario)


def test_retention_deletes_the_zip_its_row_and_the_flow_after_30_days_and_audits_it():
    ctx = retention()
    assert ctx.deleted == 2
    ctx.removed.assert_awaited_once_with("velociraptor-artifacts", STORED["object_key"])
    assert sorted(ctx.flow.deleted) == sorted([FLOW, "F.MISMATCH"])  # a mismatch's flow, deleted again: no harm
    assert {name: row.file_state for name, row in ctx.rows.items()} == {
        "old": "deleted",
        "young": "collected",
        "unfinished": "pending",
        "mismatch": "deleted",
    }
    assert [row.flow_id for row in ctx.stored] == ["F.YOUNG"]
    events = [c.kwargs for c in ctx.file_audit.await_args_list]
    assert {(e["action"], e["entity_type"], e["actor_username"]) for e in events} == {
        (AuditAction.DATASTORE_FILE_DELETE, "talon_automation_start", files.RETENTION_ACTOR),
    }
    (old_event,) = [e for e in events if e["entity_id"] == str(ctx.rows["old"].id)]
    assert old_event["old_value"]["object_keys"] == [STORED["object_key"]] and old_event["old_value"]["file_state"] == "collected"


def test_a_retention_step_that_fails_marks_nothing_and_is_tried_again_later():
    ctx = retention(delete_error=HTTPException(status_code=502, detail="Velociraptor could not delete the flow"))
    assert ctx.deleted == 0 and ctx.file_audit.await_count == 0
    assert ctx.rows["old"].file_state == "collected" and ctx.rows["mismatch"].file_state == "mismatch"
    assert sorted(row.flow_id for row in ctx.stored) == [FLOW, "F.YOUNG"]  # nothing of it deleted from the database


def test_the_job_is_registered_and_admin_only():
    from app.schedulers import scheduler
    from app.schedulers.routes.scheduler import ADMIN_ONLY_JOBS
    from app.schedulers.services.invoke_talon_file_collections import JOB_ID
    from app.schedulers.services.invoke_talon_file_collections import (
        invoke_talon_file_collections,
    )
    from tests.test_scheduler_job_registration import _known_job_ids

    assert JOB_ID in _known_job_ids() and JOB_ID in ADMIN_ONLY_JOBS
    assert scheduler.get_function_by_name(JOB_ID) is invoke_talon_file_collections


def test_a_failed_tick_raises_nothing():
    from app.schedulers.services import invoke_talon_file_collections as job

    with patch.object(job, "run_due", AsyncMock(side_effect=RuntimeError("database gone"))):
        asyncio.run(job.invoke_talon_file_collections())


# ── the migration ─────────────────────────────────────────────────────────────


def test_the_migration_adds_and_drops_the_file_columns_on_ap_5_6s_head():
    import sqlalchemy as sa

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    migration = _migration("ap6f_migration_ops", AP6F_MIGRATION)
    assert (migration.revision, migration.down_revision) == ("d107e4b1a9c3", "d106f2a9c4e1")
    models = {migration.SETTINGS: TalonConnectorSettings, migration.POLICY: TalonAutomationPolicy, migration.STARTS: TalonAutomationStart}
    for table, columns in migration.COLUMNS.items():
        assert set(columns) <= set(models[table].__table__.columns.keys())
    assert migration.INDEX in {index.name for index in TalonAutomationStart.__table__.indexes}
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE talon_connector_settings (id INTEGER PRIMARY KEY, connector_name VARCHAR(256))"))
        conn.execute(sa.text("CREATE TABLE talon_automation_policy (id INTEGER PRIMARY KEY, customer_code VARCHAR(64))"))
        conn.execute(sa.text("CREATE TABLE talon_automation_start (id INTEGER PRIMARY KEY, file_bytes BIGINT)"))
        conn.execute(sa.text("INSERT INTO talon_connector_settings (connector_name) VALUES ('Talon')"))
        conn.execute(sa.text("INSERT INTO talon_automation_policy (customer_code) VALUES ('ACME')"))

        def columns(table):
            return {c["name"] for c in sa.inspect(conn).get_columns(table)}

        with patch.object(migration, "op", Operations(MigrationContext.configure(conn))):
            migration.upgrade()
            for table, added in migration.COLUMNS.items():
                assert set(added) <= columns(table)
            assert migration.INDEX in {index["name"] for index in sa.inspect(conn).get_indexes(migration.STARTS)}
            # Nothing is approved until an admin approves it, and every existing policy has files off.
            approved = conn.execute(sa.text("SELECT file_collection_approved, file_definition_hash FROM talon_connector_settings")).one()
            assert tuple(approved) in ((0, None), (False, None))
            assert conn.execute(sa.text("SELECT file_mode FROM talon_automation_policy")).scalar_one() == "off"
            migration.downgrade()
            assert columns(migration.SETTINGS) == {"id", "connector_name"}
            assert columns(migration.POLICY) == {"id", "customer_code"}
            assert columns(migration.STARTS) == {"id", "file_bytes"}
