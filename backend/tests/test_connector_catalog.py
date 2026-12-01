"""The Connectors page's catalog keeps up with the connectors CoPilot seeds (#1392).

The page groups connectors into Core SIEM, SOCFortress and Third-party from one frontend file,
`frontend/src/components/connectors/catalog.ts`, keyed by `connector_name`. A connector seeded here
but missing there would still show (under "Other", with its long description), so nothing breaks
loudly: this test is what notices. It also fails on a catalog row for a connector no longer seeded,
and on a logo file that isn't shipped.

No database, no network. Run with: cd backend && python -m pytest tests/test_connector_catalog.py
"""

import os
import re
from pathlib import Path

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

from app.db.db_populate import delete_connectors_list  # noqa: E402
from app.db.db_populate import get_connectors_list  # noqa: E402

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
CATALOG = FRONTEND / "src" / "components" / "connectors" / "catalog.ts"
LOGOS = FRONTEND / "public" / "images" / "connectors"
SECTIONS = {"core", "socfortress", "third-party"}


def _catalog_entries():
    """`(name, section, logo)` for every row of CONNECTOR_CATALOG, in order."""
    source = CATALOG.read_text(encoding="utf-8")
    block = source[source.index("export const CONNECTOR_CATALOG") :]
    block = block[: block.index("\n]\n")]
    return re.findall(r'name:\s*"([^"]+)",\s*section:\s*"([^"]+)",\s*summary:\s*"[^"]*",\s*logo:\s*"([^"]+)"', block)


def _seeded_names():
    return [connector["connector_name"] for connector in get_connectors_list()]


def test_the_catalog_is_read_whole():
    """A row the pattern can't read would make every other check here pass on fewer rows."""
    source = CATALOG.read_text(encoding="utf-8")
    block = source[source.index("export const CONNECTOR_CATALOG") :]
    block = block[: block.index("\n]\n")]
    assert len(_catalog_entries()) == block.count("name:")


def test_every_seeded_connector_has_a_section_and_nothing_else_does():
    names = [name for name, _section, _logo in _catalog_entries()]

    assert len(names) == len(set(names)), "a connector is listed twice"
    assert set(names) == set(_seeded_names())


def test_sections_are_the_pages_own():
    assert {section for _name, section, _logo in _catalog_entries()} <= SECTIONS


def test_a_retired_connector_is_not_placed():
    """Retired rows are deleted at startup; one that survives belongs under Other, not in a section."""
    names = {name for name, _section, _logo in _catalog_entries()}
    assert not names & set(delete_connectors_list())


def test_every_logo_is_shipped():
    missing = [logo for _name, _section, logo in _catalog_entries() if not (LOGOS / logo).is_file()]
    assert not missing


def test_the_agreed_sections():
    """The split agreed in #1392 (OpenCTI under Core SIEM); changing it is a decision, not a refactor."""
    by_name = {name: section for name, section, _logo in _catalog_entries()}

    assert {name for name, section in by_name.items() if section == "socfortress"} == {
        "Talon",
        "Talon Phoenix",
        "SOCFortress UBA",
        "Wazuh Worker Provisioning",
        "HAProxy Provisioning",
    }
    assert {name for name, section in by_name.items() if section == "third-party"} == {
        "VirusTotal",
        "Sublime",
        "Resend",
    }
    assert by_name["Wazuh-Indexer"] == by_name["Wazuh-Manager"] == by_name["Graylog"] == by_name["OpenCTI"] == "core"
