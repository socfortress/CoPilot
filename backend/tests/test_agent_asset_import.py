"""Importing an asset list (#1430): one customer's agents described in a CSV, under
``/api/agents/asset-context/import``.

Real routers, a real in-memory database and real request parsing, on test_agent_asset_context's harness.

Pinned here:
- the separators and encodings Excel writes read alike, and lines are numbered as the file counts them;
- an empty cell changes nothing, services and tags are only added, and a level is never cleared;
- the template is the customer's agents as recorded, without tags or notes, its cells guarded against
  running as formulas; sent back unchanged, it changes nothing, a level a rule gave included;
- a row is matched among the customer's agents by host name, ignoring case, and by agent ID when two
  share the name; rows that match none or several, name an agent another row names, or hold a bad value
  are listed by line number and left out;
- the import writes what the review said, all of it or nothing, with the bulk edit's audit rows;
- only the SOC imports, for its own customers; the number of statements doesn't grow with the rows.

MySQL's locks: tests/e2e/agent_bulk_edit_mysql_e2e.py.

Run with: cd backend && python -m pytest tests/test_agent_asset_import.py
"""

import codecs
import csv
import io
from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import OperationalError

import app.audit.models.audit  # noqa: F401 — registers audit_log
from app.agents.asset_context.services import asset_context as svc
from app.agents.asset_context.services import asset_import as service
from app.agents.asset_context.services import bulk
from app.agents.asset_context.utils import asset_import
from app.agents.asset_context.utils import text
from app.agents.asset_context.utils.asset_import import ListProblem
from app.agents.asset_context.utils.asset_import import match_rows
from app.agents.asset_context.utils.asset_import import read_asset_list
from app.agents.asset_context.utils.asset_import import same_agent_id
from app.agents.asset_context.utils.bulk import Held
from app.agents.asset_context.utils.bulk import plan
from app.audit.models.audit import AuditLog
from app.db.universal_models import AgentAssetContext
from app.db.universal_models import AgentAssetTag
from app.db.universal_models import Agents
from tests import test_agent_asset_context as single
from tests import test_criticality_rules as rules
from tests.test_agent_asset_context import as_user
from tests.test_agent_asset_context import describe_fleet
from tests.test_agent_asset_context import level
from tests.test_agent_asset_context import move
from tests.test_agent_asset_context import read
from tests.test_agent_asset_context import rows
from tests.test_agent_asset_context import save
from tests.test_agent_asset_context import stored_agent
from tests.test_agent_asset_context import tag
from tests.test_agent_bulk_edit import _database_error
from tests.test_agent_bulk_edit import _delete_web
from tests.test_agent_bulk_edit import _enrol_the_missing_one
from tests.test_agent_bulk_edit import _rename_web
from tests.test_agent_bulk_edit import everything

URL = "/agents/asset-context/import"


def call(scenario):
    with patch.object(single, "TABLES", (*single.TABLES, "audit_log")):
        return single.call(scenario)


def sheet(*rows, separator=",", newline="\r\n", encoding="utf-8-sig") -> bytes:
    """A file as a spreadsheet writes it: every row through ``csv``, quoting what needs it."""
    out = io.StringIO()
    csv.writer(out, delimiter=separator, lineterminator=newline).writerows(rows)
    return out.getvalue().encode(encoding)


def options(only_missing):
    return {"only_missing": "true" if only_missing else "false"}


async def preview(client, data, customer="ACME", who="ana", only_missing=False):
    files = {"file": ("assets.csv", data, "text/csv")}
    params = {"customer_code": customer}
    return await client.post(f"{URL}/preview", params=params, files=files, data=options(only_missing), headers=as_user(who))


async def apply(client, data, review, customer="ACME", who="ana", only_missing=False):
    files = {"file": ("assets.csv", data, "text/csv")}
    params = {"customer_code": customer}
    form = {**options(only_missing), "review": review}
    return await client.post(URL, params=params, files=files, data=form, headers=as_user(who))


async def imported(client, data, customer="ACME", who="ana", only_missing=False):
    """The review, then the import it stands for."""
    response = await preview(client, data, customer, who, only_missing)
    assert response.status_code == 200, response.text
    review = response.json()["review"]
    applied = await apply(client, data, review["review"], customer, who, only_missing)
    assert applied.status_code == 200, applied.text
    return review, applied.json()


async def template(client, customer="ACME", who="ana"):
    return await client.get(f"{URL}/template", params={"customer_code": customer}, headers=as_user(who))


def problems(body):
    return [(problem["line"], problem["hostname"], problem["reason"]) for problem in body["problems"]]


def changes_of(data, **more):
    """Each row's line, host name and what it asks, or its problem's reason."""
    found = read_asset_list(data, **more)
    return [
        (
            row.line,
            row.hostname,
            row.problem.reason if row.problem else (row.changes.fields, row.changes.add_services, row.changes.add_tags),
        )
        for row in found.rows
    ]


# --- reading a file -------------------------------------------------------------------------------

SAME = [
    ["Host Name", "Criticality", "Owner", "Hosted services"],
    ["web-01", "high", "Jürgen", "IIS; SQL Server"],
    ["dc01", "", "Zoë", ""],
]
READ = [
    (2, "web-01", ({"criticality": "High", "owner": "Jürgen"}, ("IIS", "SQL Server"), ())),
    (3, "dc01", ({"owner": "Zoë"}, (), ())),
]


@pytest.mark.parametrize(
    "data",
    [
        sheet(*SAME),  # Excel's "CSV UTF-8": a byte order mark, commas, CRLF
        sheet(*SAME, newline="\n", encoding="utf-8"),
        sheet(*SAME, separator=";", encoding="cp1252"),  # "CSV" where the comma is the decimal separator
        sheet(*SAME, separator="\t", encoding="utf-16"),  # "Unicode Text"
        sheet(*SAME, separator="|", newline="\r", encoding="cp1252"),  # old Mac line breaks
    ],
    ids=["csv-utf8", "unix", "semicolons-cp1252", "unicode-text", "bars-cr"],
)
def test_the_separators_and_encodings_excel_writes_read_alike(data):
    assert changes_of(data) == READ


def test_a_sep_line_names_the_separator_and_counts_as_a_line():
    data = b"sep=;\r\n" + sheet(*SAME, separator=";", encoding="utf-8")
    assert changes_of(data) == [(line + 1, *rest) for line, *rest in READ]
    # A tab is a separator too, even written after "sep=".
    assert changes_of(b"sep=\t\n" + sheet(*SAME, separator="\t", newline="\n", encoding="utf-8"))[0][0] == 3


def test_lines_are_counted_as_the_file_counts_them():
    data = sheet(
        ["hostname", "services", "role"],
        ["web-01", "IIS\nSQL Server", ""],  # one row on lines 2 and 3
        [],
        ["dc01", "", "Domain controller"],
        ["", "", ""],
        ["web-01 ", "", "<b>"],
    )
    found = changes_of(data)
    assert [(line, hostname) for line, hostname, _ in found] == [(2, "web-01"), (5, "dc01"), (7, "web-01")]
    assert found[0][2][1] == ("IIS", "SQL Server")
    assert found[2][2] == "bad_value"


def test_columns_are_known_by_name_and_the_rest_left_alone():
    data = sheet(
        ["Agent ID", "HOSTNAME", "Business Unit", "Hosted Services", "Tag", "Notes", "", "Last seen"],
        ["001", "web-01", "Sales", "IIS", "env=prod", "secret", "", "today"],
    )
    found = read_asset_list(data)
    assert found.columns == ("agent_id", "hostname", "business_unit", "services", "tags")
    assert found.ignored == ("Notes", "Last seen")  # notes are never imported
    (row,) = found.rows
    assert (row.agent_id, row.changes.fields, row.changes.add_services, row.changes.add_tags) == (
        "001",
        {"business_unit": "Sales"},
        ("IIS",),
        (("env", "prod"),),
    )


@pytest.mark.parametrize(
    ("data", "refusal"),
    [
        (b"", asset_import.NO_HEADER),
        (b"name,role\nweb-01,Web\n", asset_import.NO_HEADER),
        (b"Host;Hostname\nweb-01;web-01\n", asset_import.TWICE.format(column="hostname")),
        (b'hostname,role\nweb-01,"Web server\ndc01,DC\n', asset_import.NOT_CSV.format(line=2)),  # a quote left open
        (b'hostname,role\nweb-01,"Web" server\n', asset_import.NOT_CSV.format(line=2)),
        ("hostname,role\nweb-01,Web\n".encode("utf-16-le"), asset_import.NOT_TEXT),  # UTF-16 without its mark
        (b"\x89PNG\r\n\x1a\n\x00\x00", asset_import.NOT_TEXT),
        (b"hostname\n" + b"web-01\n" * (asset_import.MAX_ROWS + 1), asset_import.TOO_MANY_ROWS),
        (b"hostname\n" + b"x" * asset_import.MAX_BYTES, asset_import.TOO_BIG),
    ],
    ids=["empty", "no-hostname", "twice", "open-quote", "after-quote", "utf16-no-bom", "binary", "rows", "bytes"],
)
def test_a_file_that_can_t_be_read_is_refused_whole(data, refusal):
    with pytest.raises(ListProblem) as refused:
        read_asset_list(data)
    assert str(refused.value) == refusal


@pytest.mark.parametrize(
    ("cells", "reason", "message"),
    [
        (["web-01", "urgent", "", ""], "bad_value", "criticality: " + asset_import.BAD_LEVEL_TEXT),
        (["web-01", "Not set", "", ""], "bad_value", "criticality: " + asset_import.CLEARS_TEXT),
        (["web-01", "", "<script>", ""], "bad_value", "role: " + text.UNSAFE),
        (["web-01", "", "x" * (text.ROLE_MAX + 1), ""], "bad_value", "role: " + text.too_long(text.ROLE_MAX)),
        (["web-01", "", "", "=prod"], "bad_value", "tags: " + text.EMPTY_KEY),
        (["web-01", "", "", ";".join(f"t{n}" for n in range(text.TAGS_MAX + 1))], "bad_value", "tags: " + asset_import.TOO_MANY_TAGS_TEXT),
        (["", "High", "", ""], "no_hostname", asset_import.NO_HOSTNAME_TEXT),
        (["web-01", "High", "", "", "Web, IIS"], "extra_cells", asset_import.EXTRA_CELLS_TEXT),
    ],
    ids=["level", "not-set", "unsafe", "long", "tag-key", "tags", "no-host", "extra"],
)
def test_a_row_that_can_t_be_saved_is_left_out_by_its_line(cells, reason, message):
    found = read_asset_list(sheet(["hostname", "criticality", "role", "tags"], cells))
    (row,) = found.rows
    assert (row.problem.line, row.problem.reason, row.problem.message) == (2, reason, message)
    assert row.changes.fields == {}  # nothing of it is kept
    for cell in cells[1:]:  # a refusal never repeats the value
        assert len(cell) < 2 or cell not in row.problem.message


def test_an_empty_cell_changes_nothing_and_lists_are_only_added():
    found = read_asset_list(sheet(["hostname", "criticality", "role", "owner", "services", "tags"], ["web-01", "", "", "IT", "", ""]))
    (row,) = found.rows
    assert (row.changes.fields, row.changes.add_services, row.changes.remove_services, row.changes.remove_tags) == (
        {"owner": "IT"},
        (),
        (),
        (),
    )
    assert row.changes.keep_rule_level and not row.changes.only_missing
    assert read_asset_list(sheet(["hostname", "role"], ["web-01", "Web"]), only_missing=True).rows[0].changes.only_missing


def test_services_and_tags_are_one_per_line_or_separated_by_semicolons():
    data = sheet(
        ["hostname", "services", "tags"],
        ["web-01", "IIS; SQL Server;; iis", "env=prod; PCI; ENV=PROD; owner=a=b"],
        ["dc01", "Backup; nightly\nDNS", "note=one; two"],
    )
    web, dc = read_asset_list(data).rows
    assert web.changes.add_services == ("IIS", "SQL Server")  # each once, ignoring case
    assert web.changes.add_tags == (("env", "prod"), ("PCI", ""), ("owner", "a=b"))
    # With line breaks, only they separate: a name can hold a semicolon.
    assert (dc.changes.add_services, dc.changes.add_tags) == (("Backup; nightly", "DNS"), (("note", "one"), ("two", "")))


@pytest.mark.parametrize("value", ["=1+1", "+44 20 7946 0000", "-Infra", "@finance"])
def test_a_cell_guarded_against_running_as_a_formula_reads_back_as_written(value):
    held = Held(1, "001", value, "ACME", criticality="High", role="Web", owner=value, services=(value, "IIS"))
    written = asset_import.template([held])
    cells = [cell for row in csv.reader(io.StringIO(written.decode("utf-8-sig"), newline="")) for cell in row]
    assert not [cell for cell in cells if cell[:1] in ("=", "+", "-", "@")]
    (row,) = read_asset_list(written).rows
    assert (row.hostname, row.changes.fields["owner"], row.changes.add_services) == (value, value, (value, "IIS"))
    assert not plan(held, row.changes).changes


def test_an_apostrophe_before_anything_else_is_part_of_the_value():
    (row,) = read_asset_list(sheet(["hostname", "owner"], ["web-01", "'Connor"])).rows
    assert row.changes.fields == {"owner": "'Connor"}


@pytest.mark.parametrize(
    ("written", "stored", "same"),
    [
        ("001", "001", True),
        ("1", "001", True),  # Excel's reading of 001
        ("14", "014", True),
        ("abc", "ABC", False),
        ("٣", "3", False),  # digits, but not ASCII ones
        ("1", "10", False),
    ],
)
def test_an_agent_id_excel_turned_into_a_number_still_names_its_agent(written, stored, same):
    assert same_agent_id(written, stored) == same


# --- matching -------------------------------------------------------------------------------------


class Agent:
    def __init__(self, id, agent_id, hostname):  # noqa: A002 - the column's name
        self.id, self.agent_id, self.hostname = id, agent_id, hostname


FLEET = [Agent(1, "001", "web-01"), Agent(2, "002", "DC01"), Agent(4, "004", "dup-host"), Agent(5, "005", "DUP-HOST")]


def test_a_row_names_one_agent_by_host_name_and_agent_id():
    data = sheet(
        ["hostname", "agent_id", "role"],
        ["WEB-01", "", "Web"],  # case aside
        [" dc01 ", "2", "DC"],  # spacing aside, and Excel's reading of 002
        ["dup-host", "", "Twin"],  # two agents answer to it
        ["dup-host", "005", "Twin"],
        ["dup-host", "006", "Twin"],
        ["nowhere", "", "Gone"],
        ["dc01", "", ""],  # sets nothing: names no one
    )
    matched, left_out = match_rows(read_asset_list(data).rows, FLEET)
    assert [(row.line, agent.id) for row, agent in matched] == [(2, 1), (3, 2), (5, 5)]
    assert [(problem.line, problem.reason, problem.message) for problem in left_out] == [
        (4, "ambiguous", asset_import.AMBIGUOUS_TEXT),
        (6, "not_found", asset_import.NOT_FOUND_ID_TEXT),
        (7, "not_found", asset_import.NOT_FOUND_TEXT),
    ]


def test_rows_naming_the_same_agent_are_all_left_out():
    data = sheet(["hostname", "role"], *(["web-01", f"Web {n}"] for n in range(7)), ["dc01", "DC"])
    matched, left_out = match_rows(read_asset_list(data).rows, FLEET)
    assert [agent.id for _row, agent in matched] == [2]
    assert [(problem.line, problem.reason) for problem in left_out] == [(line, "duplicate") for line in range(2, 9)]
    assert {problem.message for problem in left_out} == {asset_import.DUPLICATE_TEXT.format(lines="2, 3, 4, 5, 6 and 2 more")}


def test_the_template_sent_back_unchanged_changes_nothing():
    agents = [
        Held(1, "001", "web-01", "ACME", criticality="High", rule="Web servers", role="Web", services=("IIS", "a;b")),
        Held(2, "002", "dc01", "ACME", criticality="Critical", owner="IT", business_unit="Corp", services=("AD DS", "DNS")),
        Held(4, "004", "dup-host", "ACME"),
        Held(5, "005", "DUP-HOST", "ACME", criticality="Low"),
    ]
    written = asset_import.template(agents)
    assert written.startswith(codecs.BOM_UTF8) and b"\r\n" in written
    found = read_asset_list(written)
    assert found.columns == asset_import.TEMPLATE_COLUMNS and found.ignored == ()
    matched, left_out = match_rows(found.rows, [Agent(held.row_id, held.agent_id, held.hostname) for held in agents])
    assert left_out == [] and len(matched) == 3  # dup-host sets nothing
    by_row = {held.row_id: held for held in agents}
    assert not any(plan(by_row[agent.id], row.changes).changes for row, agent in matched)


# --- the template ---------------------------------------------------------------------------------


def test_the_template_is_the_customer_s_agents_without_tags_or_notes():
    async def scenario(client, db):
        await describe_fleet(client)
        answer = await template(client)
        return answer.status_code, answer.headers, answer.content

    status, headers, content = call(scenario)
    assert status == 200
    assert headers["content-type"].startswith("text/csv")
    assert headers["content-disposition"] == 'attachment; filename="asset-list-ACME.csv"'
    assert headers["cache-control"] == "no-store"
    assert content.startswith(codecs.BOM_UTF8)
    assert list(csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""))) == [
        list(asset_import.TEMPLATE_COLUMNS),
        ["dc01", "002", "Critical", "Domain controller", "AD DS; DNS", "IT Infrastructure", "Corporate IT"],
        ["dup-host", "004", "", "", "", "", ""],
        ["DUP-HOST", "005", "", "", "", "", ""],
        ["web-01", "001", "High", "Web server", "IIS", "Web team", "Sales"],
    ]
    for private in (b"secret note", b"Tier 0", b"env", b"PCI", b"globex"):
        assert private not in content


def test_the_template_sent_back_unchanged_writes_nothing():
    async def scenario(client, db):
        await describe_fleet(client)
        await save(client, agent_id="004", role="=1+1", owner="-Infra", business_unit="@finance", services=["+svc", "a;b"])
        data = (await template(client)).content
        before = await everything(db)
        review, applied = await imported(client, data)
        return review, applied, before == await everything(db)

    review, applied, unchanged = call(scenario)
    assert (review["rows"], review["empty_rows"], review["agents"], review["changing"], review["problems"]) == (4, 1, 3, 0, [])
    assert {f["field"]: f["unchanged"] for f in review["fields"]} == {"criticality": 2, "role": 3, "owner": 3, "business_unit": 3}
    assert [(item["value"], item["changed"]) for item in review["items"]] == [(name, 0) for name in ("+svc", "a;b", "AD DS", "DNS", "IIS")]
    assert (applied["updated"], applied["edit_id"], unchanged) == (0, None, True)


# --- the review and the import --------------------------------------------------------------------


def test_the_import_writes_what_the_review_said(audit_rows):
    data = sheet(
        ["hostname", "agent_id", "criticality", "role", "services", "owner", "business_unit", "tags", "notes"],
        ["DC01", "", "High", "Domain controller", "DNS; Print Spooler", "", "", "env=prod\nPCI", "ignored"],
        ["web-01", "", "", "", "", "Web team", "", "", ""],
        ["nowhere", "", "Low", "", "", "", "", "", ""],
        ["dup-host", "", "Low", "", "", "", "", "", ""],
        ["dup-host", "005", "Medium", "", "", "", "", "", ""],
        ["web-01 ", "", "urgent", "", "", "", "", "", ""],
        ["globex-db", "", "Low", "", "", "", "", "", ""],  # another customer's
        ["", "", "", "", "", "", "", "", ""],
        ["dc01", "", "", "", "", "", "", "", ""],
    )

    async def scenario(client, db):
        await save(client)
        await level(client, "Critical")
        await tag(client, "env", "test")
        before = (await read(client)).json()["asset_context"]
        audit_rows.clear()
        review, applied = await imported(client, data)
        dc, web = [(await read(client, agent_id)).json()["asset_context"] for agent_id in ("002", "001")]
        twins = [(await stored_agent(db, row_id)).criticality for row_id in (4, 5)]
        return review, applied, before, dc, web, twins, await rows(db, AuditLog)

    review, applied, before, dc, web, twins, written = call(scenario)
    assert (review["customer_code"], review["rows"], review["empty_rows"], review["agents"], review["changing"]) == ("ACME", 8, 1, 3, 3)
    assert (review["ignored_columns"], review["problems_total"]) == (["notes"], 4)
    assert (
        problems(review)
        == problems(applied)
        == [
            (5, "nowhere", "not_found"),
            (6, "dup-host", "ambiguous"),
            (8, "web-01", "bad_value"),
            (9, "globex-db", "not_found"),
        ]
    )
    fields = {
        f["field"]: (
            f["filled"],
            f["replaced"],
            f["unchanged"],
            f["kept"],
            f["from_rule"],
            [(v["value"], v["agents"]) for v in f["values"]],
            [(v["value"], v["agents"]) for v in f["replaced_values"]],
        )
        for f in review["fields"]
    }
    assert fields == {
        "criticality": (1, 1, 0, 0, 0, [("High", 1), ("Medium", 1)], [("Critical", 1)]),
        "role": (0, 0, 1, 0, 0, [], []),
        "owner": (1, 0, 0, 0, 0, [("Web team", 1)], []),
        "business_unit": (0, 0, 0, 0, 0, [], []),
    }
    assert [(i["field"], i["action"], i["value"], i["changed"], i["unchanged"]) for i in review["items"]] == [
        ("services", "add", "Print Spooler", 1, 0),
        ("tags", "add", "env=prod", 1, 0),
        ("tags", "add", "PCI", 1, 0),
        ("services", "add", "DNS", 0, 1),
    ]
    assert [(agent["hostname"], agent["criticality"]) for agent in review["lowered"]] == [("dc01", "Critical")]
    assert (applied["updated"], applied["problems_total"]) == (3, 4)

    assert (dc["criticality"], dc["critical_asset"], dc["role"], dc["owner"]) == ("High", False, "Domain controller", "IT Infrastructure")
    assert dc["services"] == ["AD DS", "DNS", "Print Spooler"]  # only added
    assert sorted((t["key"], t["value"]) for t in dc["tags"]) == [("PCI", ""), ("env", "prod"), ("env", "test")]
    assert (dc["notes"], dc["business_unit"], dc["version"]) == (before["notes"], before["business_unit"], 2)
    assert (web["criticality"], web["owner"], web["role"], web["version"]) == (None, "Web team", None, 1)
    assert twins == [None, "Medium"]

    # Audited as one edit, in its transaction: the bulk edit's rows, saying they came from an import.
    edit_id = applied["edit_id"]
    assert {(row.entity_id, row.details) for row in written if edit_id in (row.details or "")} == {
        ("002", f"Import {edit_id} of 3 agent(s): dc01"),
        ("001", f"Import {edit_id} of 3 agent(s): web-01"),
        ("005", f"Import {edit_id} of 3 agent(s): DUP-HOST"),
    }
    imported_rows = [row for row in written if edit_id in (row.details or "")]
    assert {row.new_value["via"] for row in imported_rows} == {"import"}
    assert [(row.action, row.old_value, row.new_value) for row in imported_rows if row.entity_id == "002"] == [
        (
            "agent.criticality_change",
            {"criticality": "Critical", "critical_asset": True},
            {"criticality": "High", "critical_asset": False, "via": "import"},
        ),
        ("agent.asset_context_update", {"services": ["AD DS", "DNS"]}, {"services": ["AD DS", "DNS", "Print Spooler"], "via": "import"}),
        ("agent.asset_tag_add", None, {"tags": ["env=prod", "PCI"], "via": "import"}),
    ]
    assert audit_rows == []  # none through the best-effort writer


def test_an_import_never_adds_an_agent():
    """Only the Wazuh sync adds agents. A row naming an agent the customer doesn't have in CoPilot is left
    out, and nothing is written for it: no agent, no context, no tag."""
    data = sheet(
        ["hostname", "agent_id", "criticality", "role", "services", "owner", "tags"],
        ["ghost-01", "", "Critical", "Rogue", "SSH", "Mallory", "pci"],  # no agent has this host name
        ["web-01", "999", "Critical", "Rogue", "SSH", "Mallory", "pci"],  # one has, with another agent ID
        ["globex-db", "", "Critical", "Rogue", "SSH", "Mallory", "pci"],  # another customer's agent
        ["orphan", "", "Critical", "Rogue", "SSH", "Mallory", "pci"],  # an agent without a customer
        ["dc01", "", "High", "", "", "", ""],
    )

    async def scenario(client, db):
        agents = [(agent.id, agent.agent_id, agent.hostname, agent.customer_code) for agent in await rows(db, Agents)]
        review, applied = await imported(client, data)
        after = [(agent.id, agent.agent_id, agent.hostname, agent.customer_code) for agent in await rows(db, Agents)]
        return agents, after, review, applied, await everything(db)

    before, after, review, applied, (levels, contexts, tags, _audit) = call(scenario)
    assert after == before
    assert problems(review) == [
        (2, "ghost-01", "not_found"),
        (3, "web-01", "not_found"),
        (4, "globex-db", "not_found"),
        (5, "orphan", "not_found"),
    ]
    assert (review["agents"], review["changing"], applied["updated"]) == (1, 1, 1)
    assert levels == {
        1: (None, False),
        2: ("High", False),
        3: (None, False),
        4: (None, False),
        5: (None, False),
        6: (None, False),
        7: (None, False),
    }
    assert (contexts, tags) == ({}, [])


def test_only_missing_keeps_what_is_set():
    data = sheet(
        ["hostname", "criticality", "role", "owner", "services"],
        ["dc01", "Low", "Workstation", "", "RDP"],
        ["web-01", "Low", "Kiosk", "", ""],
    )

    async def scenario(client, db):
        await save(client)
        await level(client, "High")
        review, applied = await imported(client, data, only_missing=True)
        dc, web = [(await read(client, agent_id)).json()["asset_context"] for agent_id in ("002", "001")]
        return review, applied, dc, web

    review, applied, dc, web = call(scenario)
    assert {f["field"]: (f["filled"], f["replaced"], f["kept"]) for f in review["fields"]} == {
        "criticality": (1, 0, 1),
        "role": (1, 0, 1),
        "owner": (0, 0, 0),
    }
    assert (review["lowered"], applied["updated"]) == ([], 2)
    assert (dc["criticality"], dc["role"], dc["services"]) == ("High", "Domain controller", ["AD DS", "DNS", "RDP"])
    assert (web["criticality"], web["role"]) == ("Low", "Kiosk")


def test_an_agent_that_would_hold_too_much_is_left_out_by_its_line():
    data = sheet(["hostname", "criticality", "services"], ["web-01", "High", ""], ["dc01", "High", "one more"])

    async def scenario(client, db):
        await save(client, services=[f"svc{n}" for n in range(text.SERVICES_MAX)])
        review, applied = await imported(client, data)
        return review, applied, (await stored_agent(db, 2)).criticality

    review, applied, dc_level = call(scenario)
    assert (review["agents"], problems(review), applied["updated"]) == (1, [(3, "dc01", "too_many_services")], 1)
    assert dc_level is None  # its whole row is left out


def test_a_tag_is_counted_once_however_the_rows_spell_it():
    data = sheet(["hostname", "tags"], ["web-01", "PCI"], ["dc01", "pci"], ["dup-host", ""])

    async def scenario(client, db):
        await tag(client, "Pci")  # dc01 has it already
        review, applied = await imported(client, data)
        return review, applied, sorted((row.agent_row_id, row.tag_key) for row in await rows(db, AgentAssetTag))

    review, applied, tags = call(scenario)
    assert [(i["value"], i["changed"], i["unchanged"]) for i in review["items"]] == [("PCI", 1, 1)]
    assert (applied["updated"], tags) == (1, [(1, "PCI"), (2, "Pci")])


# --- criticality rules ----------------------------------------------------------------------------


def test_a_level_a_rule_gave_stays_the_rule_s_unless_another_is_asked():
    async def scenario(world):
        await world.rule("Web servers", "High", "web-server")
        await world.found("web-01", "web-server=IIS")
        await world.run()
        sent_back = (await template(world.client)).content
        review, applied = await imported(world.client, sent_back)
        kept = (review["fields"][0], applied["updated"], await world.levels())

        data = sheet(["hostname", "criticality", "tags"], ["web-01", "Critical", ""], ["dc01", "Low", ""], ["sql-02", "", "web-server"])
        review, applied = await imported(world.client, data)
        rule_effects = [(rule["criticality"], rule["rule"], rule["agents"]) for rule in review["rules"]]
        return kept, review["fields"][0], rule_effects, applied["updated"], await world.levels()

    kept, changed, rule_effects, updated, levels = rules.call(scenario)
    field, nothing, before = kept
    assert (field["unchanged"], field["from_rule"], nothing, before) == (1, 0, 0, {"web-01": ("High", "Web servers")})
    assert (changed["from_rule"], changed["filled"], changed["values"]) == (
        1,
        1,
        [{"value": "Critical", "agents": 1}, {"value": "Low", "agents": 1}],
    )
    # A tag an import adds counts at once, as a person's does.
    assert (rule_effects, updated) == ([("High", "Web servers", 1)], 3)
    assert levels == {"web-01": ("Critical", None), "dc01": ("Low", None), "sql-02": ("High", "Web servers")}


# --- all or nothing -------------------------------------------------------------------------------

CHANGING = sheet(
    ["hostname", "criticality", "role", "tags"],
    ["dc01", "Low", "Workstation", "site=denver"],
    ["web-01", "Low", "", ""],  # web-01 is Low already
    ["new-host", "High", "", ""],
)


async def _enrol_a_twin(client, db):
    async with db.factory() as s:
        s.add(single._agent(98, "098", "DC01", "ACME", None))
        await s.commit()


@pytest.mark.parametrize(
    "meanwhile",
    [
        lambda client, db: level(client, "Critical"),
        lambda client, db: save(client, version=1, owner="Somebody else"),
        lambda client, db: tag(client, "PCI"),
        lambda client, db: level(client, "High", agent_id="001"),
        lambda client, db: move(db, 1, "GLOBEX"),
        _delete_web,
        _rename_web,
        _enrol_the_missing_one,
        _enrol_a_twin,
    ],
    ids=["criticality", "context", "tag", "unchanged-agent", "customer", "deleted", "renamed", "enrolled", "twin"],
)
def test_an_agent_that_changed_since_the_review_stops_the_import(meanwhile):
    async def scenario(client, db):
        await save(client)
        await level(client, "Low", agent_id="001")
        review = (await preview(client, CHANGING)).json()["review"]
        assert (review["changing"], problems(review)) == (1, [(4, "new-host", "not_found")])
        await meanwhile(client, db)
        before = await everything(db)
        refused = await apply(client, CHANGING, review["review"])
        assert (refused.status_code, refused.json()["detail"]) == (409, bulk.CHANGED)
        assert await everything(db) == before

    call(scenario)


def test_the_review_covers_the_file_and_the_option():
    async def scenario(client, db):
        await save(client)
        review = (await preview(client, CHANGING)).json()["review"]["review"]
        before = await everything(db)
        other = CHANGING.replace(b"dc01,Low", b"dc01,High")
        assert (await apply(client, other, review)).status_code == 409
        assert (await apply(client, CHANGING, review, only_missing=True)).status_code == 409
        assert await everything(db) == before
        assert (await apply(client, CHANGING, review)).status_code == 200

    call(scenario)


async def _set_level_of_dc(db):
    async with db.factory() as s:
        (await s.get(Agents, 2)).criticality = "Critical"
        await s.commit()


@pytest.mark.parametrize(
    ("meanwhile", "level_after"),
    [(lambda db: move(db, 2, "GLOBEX"), None), (_set_level_of_dc, "Critical")],
    ids=["moved", "changed"],
)
def test_an_agent_that_changes_as_the_import_starts_is_refused(meanwhile, level_after):
    """Between reading the list and locking the agents that change: under the lock they are read again."""

    async def scenario(client, db):
        await save(client)
        review = (await preview(client, CHANGING)).json()["review"]["review"]

        @asynccontextmanager
        async def lock_wait(session, seconds):
            await meanwhile(db)
            yield

        with patch.object(bulk, "lock_wait", lock_wait):
            refused = await apply(client, CHANGING, review)
        assert (refused.status_code, refused.json()["detail"]) == (409, bulk.CHANGED)
        (context,) = await rows(db, AgentAssetContext)
        assert ((await stored_agent(db, 2)).criticality, context.role) == (level_after, "Domain controller")

    call(scenario)


def test_an_agent_the_import_leaves_unchanged_is_not_locked():
    """It was read as the review read it; a change to it once the import starts is not undone."""

    async def scenario(client, db):
        await save(client)
        await level(client, "Low", agent_id="001")
        review = (await preview(client, CHANGING)).json()["review"]["review"]

        @asynccontextmanager
        async def lock_wait(session, seconds):
            async with db.factory() as s:
                (await s.get(Agents, 1)).criticality = "High"
                await s.commit()
            yield

        with patch.object(bulk, "lock_wait", lock_wait):
            applied = await apply(client, CHANGING, review)
        assert (applied.status_code, applied.json()["updated"]) == (200, 1)
        assert [(await stored_agent(db, row_id)).criticality for row_id in (1, 2)] == ["High", "Low"]

    call(scenario)


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (_database_error(IntegrityError, 1062), bulk.TAG_CLASH),
        (_database_error(OperationalError, 1205), bulk.BUSY),
        (_database_error(OperationalError, 1213), bulk.BUSY),
        (_database_error(OperationalError, 1114), None),
    ],
)
def test_a_failure_halfway_writes_nothing(error, detail):
    async def scenario(client, db):
        await save(client)
        review = (await preview(client, CHANGING)).json()["review"]["review"]
        before = await everything(db)

        async def fail(*_args):  # the last write, after every agent's
            raise error

        with patch.object(bulk, "add_audit_events", fail):
            if detail is None:
                with pytest.raises(OperationalError):
                    await apply(client, CHANGING, review)
            else:
                refused = await apply(client, CHANGING, review)
                assert (refused.status_code, refused.json()["detail"]) == (409, detail)
        assert await everything(db) == before

    call(scenario)


def test_a_list_that_changes_too_many_agents_is_refused():
    data = sheet(["hostname", "criticality"], ["web-01", "High"], ["dc01", "High"])

    async def scenario(client, db):
        with patch.object(service, "MAX_CHANGING", 1):
            return [
                (answer.status_code, answer.json()["detail"]) for answer in (await preview(client, data), await apply(client, data, "any"))
            ]

    assert call(scenario) == [(400, service.TOO_MANY_CHANGING)] * 2


@pytest.mark.parametrize(
    ("data", "detail"),
    [
        (b"hostname,role\n" + b"x" * 64, asset_import.TOO_BIG),
        (b"name,role\nweb-01,Web\n", asset_import.NO_HEADER),
    ],
)
def test_a_file_that_can_t_be_read_is_a_400(data, detail):
    async def scenario(client, db):
        with patch.object(asset_import, "MAX_BYTES", 64):
            return [
                (answer.status_code, answer.json()["detail"]) for answer in (await preview(client, data), await apply(client, data, "any"))
            ]

    assert call(scenario) == [(400, detail)] * 2


# --- tenancy --------------------------------------------------------------------------------------


def test_only_the_soc_imports_for_its_own_customers():
    data = sheet(["hostname", "criticality"], ["web-01", "High"])

    async def scenario(client, db):
        answers = {}
        for who, customer in (
            ("gina", "ACME"),
            ("nobody", "ACME"),
            ("jane", "ACME"),
            ("talon-analyst", "ACME"),
            ("admin", "acme"),
            ("admin", "NOPE"),
            ("ana", "GLOBEX"),
        ):
            listed = await template(client, customer, who)
            reviewed = await preview(client, data, customer, who)
            refused = await apply(client, data, "any", customer, who)
            detail = refused.json()["detail"] if who != "jane" else None  # refused by the token's scope
            answers[(who, customer)] = (listed.status_code, reviewed.status_code, refused.status_code, detail)
        await imported(client, data, who="ron")
        levels = [(await stored_agent(db, row_id)).criticality for row_id in (1, 3)]
        await imported(client, sheet(["hostname", "criticality"], ["web-01", "Low"]), "GLOBEX", who="admin")
        return answers, levels, [(await stored_agent(db, row_id)).criticality for row_id in (1, 3)]

    answers, levels, after = call(scenario)
    assert answers == {
        ("gina", "ACME"): (403, 403, 403, "Access denied to customer ACME"),
        ("nobody", "ACME"): (403, 403, 403, "Access denied to customer ACME"),
        ("jane", "ACME"): (403, 403, 403, None),
        ("talon-analyst", "ACME"): (200, 403, 403, svc.TALON_REFUSED),  # the template is a read
        ("admin", "acme"): (404, 404, 404, service.NO_CUSTOMER),
        ("admin", "NOPE"): (404, 404, 404, service.NO_CUSTOMER),
        ("ana", "GLOBEX"): (403, 403, 403, "Access denied to customer GLOBEX"),
    }
    # A host name another customer's agent also has names only the customer's own.
    assert (levels, after) == (["High", None], ["High", "Low"])


# --- size -----------------------------------------------------------------------------------------


def test_the_number_of_statements_doesn_t_grow_with_the_rows():
    async def scenario(client, db):
        async with db.factory() as s:
            s.add_all(single._agent(n, f"{n}", f"ws-{n}", "ACME", None) for n in range(1000, 2010))
            await s.commit()
        statements = []
        event.listen(db.engine.sync_engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
        counts = []
        for first, number in ((1000, 10), (1010, 1000)):
            hosts = [f"ws-{n}" for n in range(first, first + number)]
            for header, values in (  # everything added, then every kind of write at once
                (["hostname", "role", "tags"], ["Workstation", "new"]),
                (["hostname", "criticality", "role", "services", "tags"], ["Low", "Laptop", "RDP", "a; b"]),
            ):
                statements.clear()
                _, applied = await imported(client, sheet(header, *([host, *values] for host in hosts)))
                assert applied["updated"] == number
                counts.append(len(statements))
        assert counts[:2] == counts[2:]

    call(scenario)


def test_rows_add_up():
    """Every row read is empty, an agent's, or left out."""
    data = sheet(["hostname", "criticality"], ["web-01", "High"], ["dc01", ""], ["nowhere", "Low"], ["dup-host", "Low"], ["web-01", "x"])

    async def scenario(client, db):
        return (await preview(client, data)).json()["review"]

    review = call(scenario)
    assert (review["rows"], review["empty_rows"], review["agents"], review["problems_total"]) == (5, 1, 1, 3)
    assert review["rows"] == review["empty_rows"] + review["agents"] + review["problems_total"]
