"""The Agents page's export (#1440), read back by an import of an asset list (#1430).

The export is written in the browser (frontend/src/components/agents/agentsExport/agentsExport.ts). Its
fixture holds agents as the page lists them, their asset context and tags, and the CSV the page writes for
them, which the frontend's test pins byte for byte. Pinned here: imported back into the same agents, that CSV
changes nothing. Its columns carry the names the import reads, Not set is an empty cell, and the automatic
tags are in a column the import leaves alone, so they never come back as tags a person added.

Run with: cd backend && python -m pytest tests/test_agents_export.py
"""

import json
from collections import namedtuple
from pathlib import Path

import pytest

from app.agents.asset_context.utils import asset_import
from app.agents.asset_context.utils.asset_import import match_rows
from app.agents.asset_context.utils.asset_import import read_asset_list
from app.agents.asset_context.utils.bulk import Held
from app.agents.asset_context.utils.bulk import HeldTag
from app.agents.asset_context.utils.bulk import plan

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
CASES_PATH = BACKEND / "tests" / "fixtures" / "agents_export_cases.json"
FRONTEND_COPY = REPO / "frontend" / "src" / "components" / "agents" / "agentsExport" / "__tests__" / "fixtures" / "agents-export-cases.json"

CASES = json.loads(CASES_PATH.read_text())
#: What ``match_rows`` reads of an agent.
Stored = namedtuple("Stored", "id agent_id hostname")


def _summary_key(agent: dict) -> tuple:
    """The page's ``summaryKey``: customer, agent id and host name, ignoring case."""
    return agent["customer_code"], agent["agent_id"], agent["hostname"].lower()


def held_agents():
    """The fixture's agents as CoPilot holds them: their context and the tags people added, never the
    automatic ones."""
    summaries = {_summary_key(summary): summary for summary in CASES["summaries"]}
    agents = []
    for row_id, agent in enumerate(CASES["agents"], start=1):
        summary = summaries.get(_summary_key(agent), {})
        tags = summary.get("tags", [])
        agents.append(
            Held(
                row_id,
                agent["agent_id"],
                agent["hostname"],
                agent["customer_code"],
                criticality=agent["criticality"],
                rule=CASES["rules"].get(agent["hostname"]),
                role=summary.get("role"),
                owner=summary.get("owner"),
                business_unit=summary.get("business_unit"),
                services=tuple(summary.get("services", [])),
                tags=tuple(HeldTag(tag_id, tag["key"], tag["value"]) for tag_id, tag in enumerate(tags, start=1)),
            ),
        )
    return agents


def test_the_frontend_copy_is_the_same_fixture():
    if not FRONTEND_COPY.exists():
        pytest.skip(f"{FRONTEND_COPY} not in this checkout")
    assert json.loads(FRONTEND_COPY.read_text()) == CASES


def test_the_export_s_columns_are_read_or_left_alone_by_their_names():
    found = read_asset_list(CASES["csv"].encode("utf-8"))
    assert found.columns == asset_import.COLUMNS
    assert found.ignored == ("Customer Code", "IP Address", "Operating System", "Wazuh Status", "Wazuh Last Seen", "Automatic Tags")
    assert [row.problem for row in found.rows] == [None] * len(CASES["agents"])


def test_an_export_of_one_customer_imports_back_unchanged():
    held = held_agents()
    found = read_asset_list(CASES["csv"].encode("utf-8"))
    matched, left_out = match_rows(found.rows, [Stored(agent.row_id, agent.agent_id, agent.hostname) for agent in held])
    by_row = {agent.row_id: agent for agent in held}
    assert left_out == []
    # dup-host has nothing recorded, so its row sets nothing; the others name their agent, by its ID too
    # where two share a host name, and through the apostrophe that keeps a formula from running.
    assert [by_row[agent.id].hostname for _row, agent in matched] == ["web-01", "dc01", "DUP-HOST", '=HYPERLINK("http://x")']
    assert not any(plan(by_row[agent.id], row.changes).changes for row, agent in matched)


def test_the_automatic_tags_never_come_back_as_a_person_s():
    found = read_asset_list(CASES["csv"].encode("utf-8"))
    asked = {row.hostname: row.changes.add_tags for row in found.rows}
    assert asked["dc01"] == ()
    assert asked["web-01"] == (("env", "prod"), ("PCI", ""))
