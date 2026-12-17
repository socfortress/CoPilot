"""
The SOCFortress Wazuh rule pack deploy (#1447, PR D): what a preview finds, the deploy and its checks, the history and a
rollback, and the routes.

No network, MinIO or Wazuh: releases are signed here with a throwaway key (``tests/wazuh_rule_packs_support.py``), the
manager is ``tests/wazuh_ruleset_support.FakeWazuh`` (its files in memory, its rules listed as the deploy's own parser
reads them, beside the stock rules a test gives), MinIO a dict, the clock a second further at every read, and the waits
between polls take no time.

Run with: cd backend && python -m pytest tests/test_wazuh_rule_packs_deploy.py
"""

import asyncio
import json
import os
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("JWT_SECRET", "unit-test-jwt-secret-0123456789abcdef0123456789abcdef")

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.connectors.talon.models.talon_v2  # noqa: E402,F401 - registers talon_connector_settings
from app.auth.utils import AuthHandler  # noqa: E402
from app.connectors.wazuh_manager.services import ruleset_transaction as tx  # noqa: E402
from app.db.db_session import get_db  # noqa: E402
from app.wazuh_rule_packs.domain import load_messages  # noqa: E402
from app.wazuh_rule_packs.domain.preview import UnknownSelection  # noqa: E402
from app.wazuh_rule_packs.domain.preview import build_preview  # noqa: E402
from app.wazuh_rule_packs.domain.rules_xml import RuleFileError  # noqa: E402
from app.wazuh_rule_packs.domain.rules_xml import group_string  # noqa: E402
from app.wazuh_rule_packs.domain.rules_xml import matches_group  # noqa: E402
from app.wazuh_rule_packs.domain.rules_xml import parse_ids  # noqa: E402
from app.wazuh_rule_packs.domain.rules_xml import parse_rules  # noqa: E402
from app.wazuh_rule_packs.schema.deploy import Deployment  # noqa: E402
from app.wazuh_rule_packs.schema.deploy import DeploymentFile  # noqa: E402
from app.wazuh_rule_packs.schema.deploy import DeploymentState  # noqa: E402
from app.wazuh_rule_packs.schema.deploy import DeployRequest  # noqa: E402
from app.wazuh_rule_packs.schema.deploy import DeploySelection  # noqa: E402
from app.wazuh_rule_packs.schema.deploy import FileAction  # noqa: E402
from app.wazuh_rule_packs.schema.deploy import SkipReason  # noqa: E402
from app.wazuh_rule_packs.schema.packs import FileState  # noqa: E402
from app.wazuh_rule_packs.schema.packs import PackState  # noqa: E402
from app.wazuh_rule_packs.services import deploy  # noqa: E402
from app.wazuh_rule_packs.services import inventory  # noqa: E402
from app.wazuh_rule_packs.services import packs as packs_service  # noqa: E402
from app.wazuh_rule_packs.services import store  # noqa: E402
from tests.wazuh_rule_packs_support import File  # noqa: E402
from tests.wazuh_rule_packs_support import Signer  # noqa: E402
from tests.wazuh_rule_packs_support import make_release  # noqa: E402
from tests.wazuh_rule_packs_support import rule  # noqa: E402
from tests.wazuh_rule_packs_support import rules_file  # noqa: E402
from tests.wazuh_ruleset_support import FakeWazuh  # noqa: E402
from tests.wazuh_ruleset_support import no_named_lock  # noqa: E402
from tests.wazuh_ruleset_support import no_sleep  # noqa: E402
from tests.wazuh_ruleset_support import sha  # noqa: E402
from tests.wazuh_ruleset_support import stock_rule  # noqa: E402

SIGNER = Signer()
SSHD = "0095-sshd_rules.xml"
STOCK = [
    stock_rule(5700, 0, filename=SSHD, groups=("syslog", "sshd")),
    stock_rule(5715, 3, filename=SSHD, groups=("syslog", "sshd", "authentication_success"), if_sid="5700"),
]

OLD_AUTH = rules_file("auth,", rule(100100, 5, if_sid="5700", match="old"))
AUTH = rules_file("auth,", rule(100100, 5, if_sid="5700"), rule(100101, 10, if_sid="100100"))
NET = rules_file("net,", rule(100200, 3, if_group="authentication_success"))
AUTH_FILE = "etc/rules/100100-auth.xml"
NET_FILE = "etc/rules/100200-net.xml"

SESSION = "INFO: (7202): Session initialized with token 'abc'"
STOCK_NOISE = "WARNING: (7617): Signature ID '1002' was not found and will be ignored in the 'if_sid' option of rule '5000'."
DUPLICATED = "WARNING: (7612): Rule ID '100200' is duplicated. Only the first occurrence will be considered."
GROUP_LOST = "WARNING: (7610): Group 'authentication_success' was not found. Invalid 'if_group'. Rule '100200' will be ignored."

ADMIN = SimpleNamespace(id=1, username="admin")


def base_files():
    return [File("100100-auth.xml", "auth", AUTH, previous=[OLD_AUTH]), File("100200-net.xml", "net", NET)]


def release(*files, sequence=742, tested=("4.14.7",)):
    titles = {}
    for f in files:
        titles.setdefault(f.pack, f.pack.capitalize())
    return make_release(SIGNER, sequence, files, titles, tested=tested)[1]


def manager(files=None, **kwargs) -> FakeWazuh:
    return FakeWazuh(files or {}, stock=STOCK, **kwargs)


def with_ruleset(fake: FakeWazuh, config) -> FakeWazuh:
    async def ruleset_config():
        return config

    fake.ruleset_config = ruleset_config
    return fake


def plan_of(rel, fake, chosen=(), files=()):
    view = asyncio.run(deploy.read_view(rel, fake))
    return build_preview(rel, DeploySelection(packs=list(chosen), files=list(files)), view)


@pytest.fixture(autouse=True)
def disabled(monkeypatch):
    """The rules CoPilot's "disable rule" recorded (none unless a test adds some), without a database."""
    ids = set()

    async def read():
        return frozenset(ids)

    monkeypatch.setattr(inventory, "_disabled_rule_ids", read)
    return ids


# --------------------------------------------------------------------------------------------------------------------
# The rule files and the load messages
# --------------------------------------------------------------------------------------------------------------------


def test_rule_files_are_read_as_wazuh_writes_them():
    content = b"""<!-- <rule id="1" level="1"></rule> -->
<group name="windows,sysmon,">
  <rule id="100010" level="0" overwrite="yes">
    <if_sid>61600, 61601</if_sid>
    <field name="win.eventdata.image">\\\\a&b<c.exe</field>
    <group>tuned,</group>
    <description>Quiet   the
      lab</description>
  </rule>
  <rule id='100011' level='12'>
    <if_matched_sid>100010</if_matched_sid>
    <if_group>authentication_success|authentication_failed</if_group>
    <if_matched_group>^sysmon</if_matched_group>
    <list field="data.ip" lookup="address_match_key">etc/lists/bad-ips</list>
    <description>Loud</description>
  </rule>
</group>
"""
    first, second = parse_rules(content)
    assert (first.id, first.level, first.position, first.overwrite, first.if_sid) == (100010, 0, 0, True, [61600, 61601])
    assert (first.groups, first.description) == ({"windows", "sysmon", "tuned"}, "Quiet the lab")
    assert (second.id, second.level, second.position, second.overwrite, second.if_matched_sid) == (100011, 12, 1, False, [100010])
    assert (second.if_group, second.if_matched_group, second.lists) == (
        ["authentication_success|authentication_failed"],
        ["^sysmon"],
        ["etc/lists/bad-ips"],
    )
    with pytest.raises(RuleFileError):
        parse_rules(b'<group name="x,"><rule id="abc" level="3"></rule></group>')


def test_if_group_matches_as_wazuhs_os_match_does():
    text = group_string(["sysmon", "windows"])
    assert text == "sysmon,windows,"
    assert matches_group("authentication_success|windows", text) and matches_group("WINDOWS", text)
    assert matches_group("^sysmon", text) and not matches_group("^windows", text)
    assert matches_group("windows,$", text) and not matches_group("linux", text)
    assert parse_ids("60009, 60010") == [60009, 60010] and parse_ids(5700) == [5700] and parse_ids(None) == parse_ids(True) == []


def test_what_a_deploy_fails_on():
    baseline = [SESSION, "WARNING: (7612): Rule ID '5715' is duplicated. Only the first occurrence will be considered."]
    after = baseline + [
        "WARNING: (7612): Rule ID '100100' is duplicated. Only the first occurrence will be considered.",
        "WARNING: (7617): Signature ID '999' was not found and will be ignored in the 'if_sid' option of rule '100101'.",
        "WARNING: (7613): Rule ID '100102' does not exist but 'overwrite' is set to 'yes'. Still, the rule will be loaded.",
        "WARNING: (7620): Signature ID '999999' was not found. Invalid 'if_matched_sid'.Rule '100103' will be ignored.",
        "INFO: (7202): Session initialized with token 'def'",
        "WARNING: something without a code",
    ]
    recorded, failing = load_messages.problems(after, baseline, set())
    assert recorded == after[2:6] and failing == [after[2], after[5]]
    # Without a baseline only a message naming a watched rule counts
    assert load_messages.problems(after, None, {100103}) == ([after[5]], [after[5]])
    assert load_messages.parse(after[2]) == load_messages.LoadMessage(text=after[2], code=7612, rules=(100100,))
    # logtest's copy and the log's copy of one message compare equal
    assert load_messages.key("WARNING: (7612): Rule ID '1' is  duplicated.") == load_messages.key(
        "ERROR:(7612): Rule ID '1' is duplicated.",
    )


# --------------------------------------------------------------------------------------------------------------------
# The preview
# --------------------------------------------------------------------------------------------------------------------


def test_a_new_pack_and_an_update_are_written_and_nothing_else():
    plan = plan_of(release(*base_files()), manager({AUTH_FILE: OLD_AUTH}), ["auth", "net"])
    preview = plan.preview
    assert [(f.name, f.state, f.action) for f in preview.files] == [
        ("100100-auth.xml", FileState.OUTDATED, FileAction.UPDATE),
        ("100200-net.xml", FileState.NEW, FileAction.ADD),
    ]
    assert [(c.dir, c.name, c.content, c.expected_sha256, c.pack) for c in plan.changes] == [
        ("etc/rules", "100100-auth.xml", AUTH, sha(OLD_AUTH), "auth"),
        ("etc/rules", "100200-net.xml", NET, None, "net"),
    ]
    assert (preview.writes, preview.deletes, preview.blockers, preview.can_deploy) == (2, 0, [], True)
    assert (preview.conflicts, preview.parents, preview.silences, preview.high_level, preview.lists) == ([], [], [], [], [])
    assert preview.level_counts == {"3": 1, "5": 1, "10": 1}
    update = preview.files[0]
    assert (update.before_sha256, update.after_sha256, update.rule_count) == (sha(OLD_AUTH), sha(AUTH), 2)
    assert update.diff.startswith("--- manager/etc/rules/100100-auth.xml\n+++ release 742/etc/rules/100100-auth.xml\n")
    assert "-    <match>old</match>\n" in update.diff and "+    <match>probe</match>\n" in update.diff and not update.diff_truncated
    assert preview.files[1].diff is None
    assert [(p.id, p.state) for p in preview.packs] == [("auth", PackState.UPDATE_AVAILABLE), ("net", PackState.NOT_INSTALLED)]
    assert preview.compatibility.tested_here and preview.compatibility.supported
    assert (preview.clustered, preview.nodes, preview.release_sequence) == (False, ["manager"], 742)


@pytest.mark.parametrize("disabled_ids, reason", [((), "edited"), ((100100,), "rules_disabled")])
def test_a_file_changed_on_the_manager_is_never_replaced(disabled, disabled_ids, reason):
    disabled.update(disabled_ids)
    tuned = OLD_AUTH.replace(b"old", b"tuned")
    preview = plan_of(release(*base_files()), manager({AUTH_FILE: tuned}), ["auth"]).preview
    (auth,) = preview.files
    assert (auth.state, auth.reason, auth.action, auth.skip_reason) == (
        FileState.CHANGED_HERE,
        reason,
        FileAction.SKIP,
        SkipReason.CHANGED_HERE,
    )
    assert auth.disabled_rules == list(disabled_ids) and "-    <match>tuned</match>\n" in auth.diff
    assert (preview.writes, preview.deletes, preview.can_deploy) == (0, 0, False)
    assert preview.blockers == ["Nothing to deploy: every chosen file is up to date or left as it is."]


def test_a_renamed_file_is_written_under_its_new_name_and_the_old_one_deleted():
    rel = release(File("100100-auth.xml", "auth", AUTH, replaces=[("auth_rules.xml", [OLD_AUTH])]))
    plan = plan_of(rel, manager({"etc/rules/auth_rules.xml": OLD_AUTH}), ["auth"])
    (auth,) = plan.preview.files
    assert (auth.state, auth.action, auth.installed_as, auth.before_sha256) == (
        FileState.RENAMED,
        FileAction.RENAME,
        "auth_rules.xml",
        None,
    )
    assert [(c.name, c.content is not None, c.expected_sha256) for c in plan.changes] == [
        ("100100-auth.xml", True, None),
        ("auth_rules.xml", False, sha(OLD_AUTH)),
    ]
    # The old file's rules leave with it: the same IDs under the new name are no conflict
    assert (plan.preview.writes, plan.preview.deletes, plan.preview.conflicts, plan.preview.can_deploy) == (1, 1, [], True)
    assert auth.diff.startswith("--- manager/etc/rules/auth_rules.xml\n+++ release 742/etc/rules/100100-auth.xml\n")


def test_an_earlier_name_beside_the_current_file_is_deleted_unless_it_was_changed_here():
    tuned = OLD_AUTH.replace(b"old", b"tuned")
    rel = release(File("100100-auth.xml", "auth", AUTH, replaces=[("auth_rules.xml", [OLD_AUTH]), ("auth_v0.xml", [OLD_AUTH])]))
    fake = manager({AUTH_FILE: AUTH, "etc/rules/auth_rules.xml": OLD_AUTH, "etc/rules/auth_v0.xml": tuned})
    plan = plan_of(rel, fake, ["auth"])
    (auth,) = plan.preview.files
    assert (auth.state, auth.action, auth.skip_reason) == (FileState.CURRENT, FileAction.SKIP, SkipReason.CURRENT)
    assert [(o.name, o.delete) for o in auth.old_names] == [("auth_rules.xml", True), ("auth_v0.xml", False)]
    assert [(c.name, c.content, c.expected_sha256) for c in plan.changes] == [("auth_rules.xml", None, sha(OLD_AUTH))]
    assert "etc/rules/auth_v0.xml, an earlier name of 100100-auth.xml, was changed on this manager and stays." in plan.preview.warnings
    assert plan.preview.can_deploy and (plan.preview.writes, plan.preview.deletes) == (0, 1)


def test_a_rule_id_another_file_defines_is_a_conflict_that_blocks():
    dup = File("100300-dup.xml", "dup", rules_file("dup,", rule(5715, 3, if_sid="5700"), rule(100300, 3, if_sid="5700")))
    local = rules_file("local,", rule(100300, 7, match="mine"))
    preview = plan_of(release(dup), manager({"etc/rules/local_rules.xml": local}), ["dup"]).preview
    # Wazuh keeps the first definition it loads: the stock directory first, then files by name
    assert [(c.rule_id, c.kept, c.dropped, c.other_is_stock) for c in preview.conflicts] == [
        (5715, "ruleset/rules/0095-sshd_rules.xml", "etc/rules/100300-dup.xml", True),
        (100300, "etc/rules/100300-dup.xml", "etc/rules/local_rules.xml", False),
    ]
    assert not preview.can_deploy and preview.blockers[0].startswith(
        "2 deployed rule IDs are also defined in a file staying on the manager",
    )


def test_what_silences_events_is_named():
    tune = File(
        "100400-tune.xml",
        "tune",
        rules_file(
            "tune,",
            rule(5715, 1, if_sid="5700", overwrite=True, description="Quieter logins"),
            rule(100401, 0, if_sid="5715", description="Ignore the lab"),
            rule(100402, 3, overwrite=True),
        ),
    )
    preview = plan_of(release(tune), manager(), ["tune"]).preview
    assert [(s.rule_id, s.kind, s.level, s.target_file, s.target_level, s.new) for s in preview.silences] == [
        (5715, "override", 1, "ruleset/rules/0095-sshd_rules.xml", 3, True),
        (100401, "level0", 0, None, None, True),
    ]
    # A replacement is no conflict; a replacement of nothing loads as a new rule (7613), which only warns
    assert preview.conflicts == [] and preview.can_deploy
    assert (
        "Rule 100402 in etc/rules/100400-tune.xml replaces a rule (overwrite) that isn't loaded before it: Wazuh loads it as a new rule (7613)."
        in preview.warnings
    )


PARENTS = File(
    "100500-parents.xml",
    "parents",
    rules_file(
        "parents,",
        rule(100500, 5, if_sid="999999"),
        rule(100501, 5, if_sid="5700, 999998"),
        rule(100502, 5, if_matched_sid="999997"),
        rule(100503, 5, if_group="no_such_group"),
    ),
)


def provider(name):
    return File(name, "extra", rules_file("no_such_group,extra,", rule(999999, 3)))


def test_a_rule_whose_parents_wont_be_loaded_blocks_and_names_the_pack_that_has_them():
    preview = plan_of(release(PARENTS, provider("100900-extra.xml")), manager(), ["parents"]).preview
    assert [(p.rule_id, p.kind, p.missing, p.code, p.blocks, p.provided_by) for p in preview.parents] == [
        (100500, "if_sid", ["999999"], 7619, True, ["extra"]),
        (100501, "if_sid", ["999998"], 7617, False, []),
        (100502, "if_matched_sid", ["999997"], 7620, True, []),
        (100503, "if_group", ["no_such_group"], 7610, True, ["extra"]),
    ]
    assert all(p.owner == "deployed" and p.file == "etc/rules/100500-parents.xml" for p in preview.parents)
    assert not preview.can_deploy
    assert preview.blockers[0].startswith("3 deployed rules hang on a rule or group that wouldn't be loaded before it")
    assert "1 rule keeps only some of its parents: Wazuh ignores the missing ones (7617)." in preview.warnings


def test_a_parent_must_load_before_the_rule_that_hangs_on_it():
    later = plan_of(release(PARENTS, provider("100900-extra.xml")), manager(), ["parents", "extra"]).preview
    assert [(p.rule_id, p.code, p.provided_by) for p in later.parents if p.blocks] == [
        (100500, 7619, []),
        (100502, 7620, []),
        (100503, 7610, []),
    ]
    earlier = plan_of(release(PARENTS, provider("100050-extra.xml")), manager(), ["parents", "extra"]).preview
    assert [(p.rule_id, p.code) for p in earlier.parents if p.blocks] == [(100502, 7620)]


def test_rules_staying_on_the_manager_that_lose_every_parent_block():
    old = rules_file("auth,legacy_auth,", rule(100100, 5, if_sid="5700", match="old"))
    new = rules_file("auth,", rule(100101, 10, if_sid="5700"))
    local = rules_file(
        "local,",
        rule(100900, 5, if_sid="100100"),
        rule(100901, 5, if_group="legacy_auth"),
        rule(100902, 5, if_sid="100100, 5700"),
    )
    rel = release(File("100100-auth.xml", "auth", new, previous=[old]))
    preview = plan_of(rel, manager({AUTH_FILE: old, "etc/rules/local_rules.xml": local}), ["auth"]).preview
    assert [(p.rule_id, p.owner, p.kind, p.missing, p.code, p.blocks) for p in preview.parents] == [
        (100900, "manager", "if_sid", ["100100"], 7619, True),
        (100901, "manager", "if_group", ["legacy_auth"], 7610, True),
        (100902, "manager", "if_sid", ["100100"], 7617, False),
    ]
    assert "2 rules staying on the manager would lose every parent to this deploy: Wazuh would ignore them." in preview.blockers


IOC = File("100700-ioc.xml", "ioc", rules_file("ioc,", rule(100700, 10, if_sid="5700", lists=("etc/lists/malicious-ioc",))))


@pytest.mark.parametrize(
    "lists, declared, expected",
    [
        (("etc/lists/audit-keys", "etc/lists/malicious-ioc"), None, (True, True, None)),
        (("etc/lists/audit-keys",), ("etc/lists/audit-keys",), (False, False, "isn't declared in ossec.conf's <ruleset>")),
        (("etc/lists/audit-keys",), ("etc/lists/audit-keys", "etc/lists/malicious-ioc"), (True, False, "isn't on the manager")),
    ],
)
def test_a_rule_whose_cdb_list_isnt_loaded_blocks(lists, declared, expected):
    preview = plan_of(release(IOC), manager(lists=lists, ruleset_lists=declared), ["ioc"]).preview
    (check,) = preview.lists
    assert (check.path, check.declared, check.present, check.rules) == ("etc/lists/malicious-ioc", expected[0], expected[1], [100700])
    if expected[2] is None:
        assert preview.can_deploy
    else:
        assert preview.blockers == [
            f"The CDB list etc/lists/malicious-ioc {expected[2]}: rules 100700 would be ignored (7616). Add the list first.",
        ]


@pytest.mark.parametrize(
    "version, tested, supported, tested_here",
    [
        ("4.14.7", ("4.14.7",), True, True),
        ("v4.14.7", ("4.14",), True, True),
        ("4.13.1", ("4.14.7",), True, False),
        ("4.5.4", ("4.14.7",), False, False),
        (None, ("4.14.7",), True, None),
    ],
)
def test_the_managers_version(version, tested, supported, tested_here):
    preview = plan_of(release(*base_files(), tested=tested), manager(version=version), ["net"]).preview
    assert (preview.compatibility.supported, preview.compatibility.tested_here, preview.can_deploy) == (supported, tested_here, supported)
    if tested_here is not True:
        assert preview.compatibility.note in (preview.warnings if supported else preview.blockers)


def test_ossec_confs_ruleset_is_read():
    rel = release(*base_files())
    no_etc = with_ruleset(manager(), {"rule_dir": ["ruleset/rules"], "rule_exclude": [], "list": []})
    assert plan_of(rel, no_etc, ["net"]).preview.blockers[0].startswith("ossec.conf's <ruleset> doesn't load etc/rules")
    excluded = with_ruleset(
        manager(),
        {"rule_dir": ["/var/ossec/ruleset/rules/", "etc/rules"], "rule_exclude": ["100200-net.xml"], "list": []},
    )
    preview = plan_of(rel, excluded, ["net"]).preview
    assert (
        "etc/rules/100200-net.xml is in ossec.conf's <rule_exclude>: it is written but doesn't load, so its rules stay off."
        in preview.warnings
    )
    unread = plan_of(rel, with_ruleset(manager(), None), ["net"]).preview
    assert unread.warnings[0].startswith("ossec.conf's <ruleset> couldn't be read") and unread.can_deploy


def test_a_file_the_manager_cant_serve_and_the_sysmon_health_file_are_left_alone():
    sysmon = File("sysmon_sensor_health_rules.xml", "sysmon", rules_file("sysmon,", rule(100800, 3)))
    fake = manager({AUTH_FILE: OLD_AUTH})
    fake.unreadable.add(AUTH_FILE)
    preview = plan_of(release(*base_files(), sysmon), fake, ["auth", "sysmon"]).preview
    assert [(f.name, f.action, f.skip_reason) for f in preview.files] == [
        ("100100-auth.xml", FileAction.SKIP, SkipReason.UNREADABLE),
        ("sysmon_sensor_health_rules.xml", FileAction.SKIP, SkipReason.OWNED_ELSEWHERE),
    ]
    assert f"{AUTH_FILE} couldn't be read on the manager: it is left as it is." in preview.warnings and not preview.can_deploy


def test_a_rule_at_level_12_or_more_is_named_unless_it_loads_at_that_level_now():
    old = rules_file("loud,", rule(100250, 13, if_sid="5700", match="old"))
    new = rules_file("loud,", rule(100250, 13, if_sid="5700"), rule(100251, 14, if_sid="5700"))
    rel = release(File("100250-loud.xml", "loud", new, previous=[old]))
    preview = plan_of(rel, manager({"etc/rules/100250-loud.xml": old}), ["loud"]).preview
    assert [(h.rule_id, h.level) for h in preview.high_level] == [(100251, 14)]


def test_a_single_file_can_be_chosen_and_a_selection_must_name_what_the_release_holds():
    rel = release(*base_files())
    preview = plan_of(rel, manager(), files=["100200-net.xml"]).preview
    assert (preview.selection.packs, preview.selection.files, [p.id for p in preview.packs]) == ([], ["100200-net.xml"], ["net"])
    for chosen, files, words in (
        (["nope"], [], "no pack nope"),
        ([], ["nope.xml"], "no file nope.xml"),
        ([], [], "Choose at least one pack or file."),
    ):
        with pytest.raises(UnknownSelection, match=words):
            plan_of(rel, manager(), chosen, files)


def test_the_review_token_covers_what_was_reviewed():
    rel = release(*base_files())
    fake = manager({AUTH_FILE: OLD_AUTH})
    first = plan_of(rel, fake, ["auth", "net"]).preview.review_token
    assert plan_of(rel, fake, ["net", "auth"]).preview.review_token == first  # the same review, read again
    assert plan_of(rel, fake, ["net"]).preview.review_token != first
    fake.files[AUTH_FILE] = OLD_AUTH + b"<!-- tuned -->\n"
    assert plan_of(rel, fake, ["auth", "net"]).preview.review_token != first
    fake.files[AUTH_FILE] = OLD_AUTH
    fake.clustered, fake.node_names = True, ["master", "worker1"]
    assert plan_of(rel, fake, ["auth", "net"]).preview.review_token != first
    assert plan_of(release(*base_files(), sequence=743), manager({AUTH_FILE: OLD_AUTH}), ["auth", "net"]).preview.review_token != first


# --------------------------------------------------------------------------------------------------------------------
# The deploy, its history and a rollback
# --------------------------------------------------------------------------------------------------------------------


class Env:
    def __init__(self, audit_rows):
        self.objects = {}
        self.release = None
        self.fake = None
        self.refreshes = 0
        self.audit = audit_rows
        self.clock = datetime(2026, 12, 14, 10, 0, 0, tzinfo=timezone.utc)

    def now(self):
        self.clock += timedelta(seconds=1)
        return self.clock


@pytest.fixture
def env(monkeypatch, audit_rows):
    """MinIO as a dict, the stored release and the manager a test sets, the ruleset lock without MySQL, instant waits."""
    e = Env(audit_rows)

    async def read_object(name):
        return e.objects.get(name)

    async def write_object(name, content, content_type="application/json"):
        e.objects[name] = content

    async def delete_object(name):
        e.objects.pop(name, None)

    async def list_ids():
        return sorted({n.split("/")[1] for n in e.objects if n.startswith(store.DEPLOYMENTS_PREFIX)})

    async def stored():
        if e.release is None:
            raise HTTPException(status_code=404, detail="No release is stored yet.")
        return e.release

    async def refresh():
        e.refreshes += 1

    monkeypatch.setattr(store, "read_object", read_object)
    monkeypatch.setattr(store, "write_object", write_object)
    monkeypatch.setattr(store, "delete_object", delete_object)
    monkeypatch.setattr(store, "list_deployment_ids", list_ids)
    monkeypatch.setattr(packs_service, "_release_or_409", stored)
    monkeypatch.setattr(packs_service, "manager_api", lambda: e.fake)
    monkeypatch.setattr(deploy, "_refresh_catalog", refresh)
    monkeypatch.setattr(deploy, "_sleep", no_sleep)
    monkeypatch.setattr(deploy, "_now", e.now)
    no_named_lock(monkeypatch)
    return e


async def settle():
    """Every deploy or rollback started, run to its end."""
    while deploy._tasks:
        await asyncio.gather(*list(deploy._tasks))


def run(scenario):
    async def inner():
        try:
            return await scenario()
        finally:
            await settle()

    return asyncio.run(inner())


async def deployed(chosen=("auth", "net")):
    preview = await deploy.preview(DeploySelection(packs=list(chosen)))
    started = await deploy.start_deploy(DeployRequest(packs=list(chosen), review_token=preview.review_token), ADMIN, None)
    await settle()
    return await deploy.get_deployment(started.deployment_id)


def test_a_deploy_writes_checks_restarts_and_records(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})

    async def scenario():
        preview = await deploy.preview(DeploySelection(packs=["auth", "net"]))
        started = await deploy.start_deploy(DeployRequest(packs=["auth", "net"], review_token=preview.review_token), ADMIN, None)
        held = tx.ruleset_busy()  # the lock goes with the deploy into the background
        await settle()
        return started, held, await deploy.get_deployment(started.deployment_id)

    started, held, deployment = run(scenario)
    assert started.message == "Deploying 2 file changes; the manager restarts on manager." and held == "a deploy by admin"
    assert (
        deployment.state == DeploymentState.SUCCEEDED
        and deployment.message == "Deployed: 2 written, 0 deleted; analysisd restarted on manager."
    )
    assert env.fake.files == {AUTH_FILE: AUTH, NET_FILE: NET}
    assert [c[0] for c in env.fake.calls] == ["logtest", "write", "write", "validate", "logtest", "restart"]
    assert [(f.name, f.action, f.pack, f.before_sha256, f.after_sha256) for f in deployment.files] == [
        ("100100-auth.xml", "write", "auth", sha(OLD_AUTH), sha(AUTH)),
        ("100200-net.xml", "write", "net", None, sha(NET)),
    ]
    assert [(s.name, s.status) for s in deployment.steps] == [
        ("review", "done"),
        ("snapshot", "done"),
        ("write", "done"),
        ("sync", "skipped"),
        ("validate", "done"),
        ("gate", "done"),
        ("restart", "done"),
        ("confirm", "done"),
        ("check", "done"),
    ]
    assert deployment.can_roll_back and deployment.finished_at and (deployment.requested_by, deployment.release_sequence) == ("admin", 742)
    assert (deployment.load_messages, deployment.log_warnings, deployment.rollback) == ([], [], None)
    # What the files held before is kept for a rollback; a file that wasn't there has no copy
    assert env.objects[store.before_object(deployment.id, "etc/rules", "100100-auth.xml")] == OLD_AUTH
    assert store.before_object(deployment.id, "etc/rules", "100200-net.xml") not in env.objects
    assert env.refreshes == 1 and tx.ruleset_busy() is None
    (row,) = env.audit
    assert (row.action, row.result, row.entity_id) == ("wazuh_rules.deploy", "success", deployment.id)
    assert [f["action"] for f in row.new_value["files"]] == ["write", "write"]


def test_a_review_the_manager_no_longer_matches_is_refused_with_the_new_preview(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})

    async def scenario():
        preview = await deploy.preview(DeploySelection(packs=["auth", "net"]))
        env.fake.files[AUTH_FILE] = OLD_AUTH + b"<!-- tuned here -->\n"  # someone edits it meanwhile
        return preview, await deploy.start_deploy(DeployRequest(packs=["auth", "net"], review_token=preview.review_token), ADMIN, None)

    reviewed, refused = run(scenario)
    body = json.loads(refused.body)
    assert refused.status_code == 409 and body["message"].startswith(
        "The manager or the release changed since this review: nothing was deployed.",
    )
    assert body["preview"]["review_token"] != reviewed.review_token and [f["action"] for f in body["preview"]["files"]] == ["skip", "add"]
    assert not [c for c in env.fake.calls if c[0] in ("write", "delete", "restart")]
    assert not [n for n in env.objects if n.startswith(store.DEPLOYMENTS_PREFIX)]
    assert [(r.action, r.result) for r in env.audit] == [("wazuh_rules.deploy", "failure")] and tx.ruleset_busy() is None


def test_a_blocked_deploy_is_refused_even_with_its_own_token(env):
    env.release, env.fake = release(File("100300-dup.xml", "dup", rules_file("dup,", rule(5715, 3, if_sid="5700")))), manager()

    async def scenario():
        preview = await deploy.preview(DeploySelection(packs=["dup"]))
        return await deploy.start_deploy(DeployRequest(packs=["dup"], review_token=preview.review_token), ADMIN, None)

    refused = run(scenario)
    assert refused.status_code == 409 and json.loads(refused.body)["message"].startswith(
        "This deploy is blocked: 1 deployed rule ID is also defined",
    )
    assert env.fake.calls == [] and env.audit[-1].result == "failure"


def test_one_ruleset_change_at_a_time(env):
    env.release, env.fake = release(*base_files()), manager()

    async def scenario():
        async with tx.ruleset_lock("rule 5715 disabled"):
            with pytest.raises(HTTPException) as busy:
                await deploy.start_deploy(DeployRequest(packs=["net"], review_token="0" * 64), ADMIN, None)
        return busy.value

    busy = run(scenario)
    assert busy.status_code == 409 and "rule 5715 disabled" in busy.detail and env.fake.calls == []


def test_a_load_message_the_deploy_brings_puts_everything_back_before_any_restart(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})
    env.fake.logtest = lambda fake: [SESSION, STOCK_NOISE] + ([DUPLICATED] if NET_FILE in fake.files else [])
    deployment = run(deployed)
    assert deployment.state == DeploymentState.ROLLED_BACK
    assert deployment.message.startswith(f"The deploy failed at gate (Wazuh would not load the new ruleset as reviewed: {DUPLICATED})")
    assert deployment.message.endswith("Every file was put back as it was.")
    assert deployment.load_messages == [DUPLICATED]  # the stock warning was there before the deploy
    assert env.fake.files == {AUTH_FILE: OLD_AUTH} and env.fake.restarts == 0
    assert deployment.rollback.ok and not deployment.rollback.restarted and not deployment.can_roll_back
    assert env.audit[-1].result == "failure" and tx.ruleset_busy() is None


def test_a_load_problem_after_the_restart_puts_everything_back_and_restarts_again(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})
    env.fake.warnings_after_restart = [GROUP_LOST, STOCK_NOISE]
    deployment = run(deployed)
    assert deployment.state == DeploymentState.ROLLED_BACK
    assert f"(analysisd reported loading problems after the restart: manager: {GROUP_LOST})" in deployment.message
    assert deployment.log_warnings == [f"manager: {GROUP_LOST}", f"manager: {STOCK_NOISE}"]
    assert env.fake.files == {AUTH_FILE: OLD_AUTH} and env.fake.restarts == 2
    assert deployment.rollback.ok and deployment.rollback.restarted


@pytest.mark.parametrize(
    "after_the_write, state",
    [
        ("WARNING: (7612): Rule ID '5715' is duplicated. Only the first occurrence will be considered.", DeploymentState.SUCCEEDED),
        ("WARNING: (7619): Empty 'if_sid' value. Rule '100101' will be ignored.", DeploymentState.ROLLED_BACK),
    ],
)
def test_without_a_logtest_baseline_only_messages_naming_the_deploys_rules_count(env, after_the_write, state):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})
    calls = []

    def logtest(fake):
        calls.append(fake)
        return None if len(calls) == 1 else [SESSION, after_the_write]  # logtest couldn't run before the write

    env.fake.logtest = logtest
    assert run(deployed).state == state


def test_a_gate_that_cant_run_puts_everything_back(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})
    env.fake.logtest = lambda fake: None if NET_FILE in fake.files else [SESSION]
    deployment = run(deployed)
    assert deployment.state == DeploymentState.ROLLED_BACK and "(the logtest check couldn't run (logtest is off))" in deployment.message
    assert env.fake.files == {AUTH_FILE: OLD_AUTH} and env.fake.restarts == 0


def test_without_the_earlier_copies_nothing_is_changed(env, monkeypatch):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})

    async def broken(*args):
        raise OSError("MinIO is down")

    monkeypatch.setattr(store, "write_before", broken)
    deployment = run(deployed)
    assert deployment.state == DeploymentState.FAILED and not deployment.can_roll_back
    assert deployment.message == "The deploy stopped: the files' current content couldn't be kept (OSError); nothing was changed."
    assert env.fake.files == {AUTH_FILE: OLD_AUTH} and [c[0] for c in env.fake.calls] == ["logtest"]


def test_a_deploy_that_cant_be_recorded_doesnt_start(env, monkeypatch):
    env.release, env.fake = release(*base_files()), manager()

    async def broken(deployment):
        raise OSError("MinIO is down")

    monkeypatch.setattr(store, "write_deployment", broken)

    async def scenario():
        preview = await deploy.preview(DeploySelection(packs=["net"]))
        with pytest.raises(HTTPException) as refused:
            await deploy.start_deploy(DeployRequest(packs=["net"], review_token=preview.review_token), ADMIN, None)
        return refused.value

    refused = run(scenario)
    assert refused.status_code == 502 and refused.detail.endswith("nothing was deployed.")
    assert env.fake.calls == [] and tx.ruleset_busy() is None


def test_an_unexpected_failure_is_recorded_never_left_running(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})

    async def broken():
        raise RuntimeError("boom")

    env.fake.logtest_load_messages = broken
    deployment = run(deployed)
    assert deployment.state == DeploymentState.ROLLBACK_FAILED and deployment.can_roll_back and deployment.finished_at
    assert "stopped unexpectedly" in deployment.message and env.audit[-1].result == "failure" and tx.ruleset_busy() is None


def test_a_deployment_rolls_back_to_what_it_found(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})

    async def scenario():
        original = await deployed()
        started = await deploy.start_rollback(original.id, ADMIN, None)
        await settle()
        return await deploy.get_deployment(original.id), await deploy.get_deployment(started.deployment_id), await deploy.list_deployments()

    original, rollback, history = run(scenario)
    assert rollback.state == DeploymentState.SUCCEEDED, rollback.message
    assert (rollback.kind, rollback.rollback_of, rollback.can_roll_back) == ("rollback", original.id, False)
    assert rollback.message == "Rolled back: 1 written, 1 deleted; analysisd restarted on manager."
    assert [(f.name, f.action, f.before_sha256, f.after_sha256) for f in rollback.files] == [
        ("100100-auth.xml", "write", sha(AUTH), sha(OLD_AUTH)),
        ("100200-net.xml", "delete", sha(NET), None),
    ]
    assert env.fake.files == {AUTH_FILE: OLD_AUTH}
    assert (original.rolled_back_by, original.can_roll_back) == (rollback.id, False)
    assert [(s.id, s.kind, s.state, s.writes, s.deletes, s.can_roll_back) for s in history] == [
        (rollback.id, "rollback", DeploymentState.SUCCEEDED, 1, 1, False),
        (original.id, "deploy", DeploymentState.SUCCEEDED, 2, 0, False),
    ]
    assert [(r.action, r.result) for r in env.audit] == [("wazuh_rules.deploy", "success"), ("wazuh_rules.rollback", "success")]


STOCK_DUPLICATE = "WARNING: (7612): Rule ID '5715' is duplicated. Only the first occurrence will be considered."
AUTH_IGNORED = "WARNING: (7619): Empty 'if_sid' value. Rule '100100' will be ignored."


def test_a_rollback_brings_back_the_messages_its_deployment_found(env):
    # The earlier auth file duplicated a stock rule's ID (as a renamed file's earlier name can): the deploy clears the
    # warning, and the rollback brings it back with the file. That's the manager as it was: no failure.
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})
    env.fake.logtest = lambda fake: [SESSION, STOCK_NOISE] + ([STOCK_DUPLICATE] if fake.files.get(AUTH_FILE) == OLD_AUTH else [])

    async def scenario():
        original = await deployed()
        started = await deploy.start_rollback(original.id, ADMIN, None)
        await settle()
        return original, await deploy.get_deployment(started.deployment_id)

    original, rollback = run(scenario)
    assert original.state == DeploymentState.SUCCEEDED and original.messages_before == [STOCK_NOISE, STOCK_DUPLICATE]
    assert rollback.state == DeploymentState.SUCCEEDED, rollback.message
    assert rollback.load_messages == [] and env.fake.files == {AUTH_FILE: OLD_AUTH}
    assert rollback.messages_before == [STOCK_NOISE]


def test_a_rollback_fails_on_a_message_its_deployment_didnt_find_either(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})
    since = {"deployed": False}
    env.fake.logtest = lambda fake: [SESSION] + ([AUTH_IGNORED] if since["deployed"] and fake.files.get(AUTH_FILE) == OLD_AUTH else [])

    async def scenario():
        original = await deployed()
        since["deployed"] = True  # something else on the manager changed since: the earlier file no longer loads
        started = await deploy.start_rollback(original.id, ADMIN, None)
        await settle()
        return await deploy.get_deployment(started.deployment_id)

    rollback = run(scenario)
    assert rollback.state == DeploymentState.ROLLED_BACK
    assert f"(Wazuh would not load the new ruleset as reviewed: {AUTH_IGNORED})" in rollback.message
    assert env.fake.files == {AUTH_FILE: AUTH, NET_FILE: NET} and rollback.rollback.ok


def test_a_rollback_never_writes_over_a_later_change(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})

    async def scenario():
        original = await deployed()
        env.fake.files[NET_FILE] = NET + b"<!-- tuned since -->\n"
        seen = len(env.fake.calls)
        with pytest.raises(HTTPException) as refused:
            await deploy.start_rollback(original.id, ADMIN, None)
        return refused.value, env.fake.calls[seen:]

    refused, calls = run(scenario)
    assert refused.status_code == 409
    assert refused.detail == "etc/rules/100200-net.xml changed on the manager since this deployment: it isn't rolled back over that change."
    assert calls == [] and tx.ruleset_busy() is None


def test_only_a_deployment_that_changed_the_manager_can_be_rolled_back(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})
    env.fake.validation = lambda fake: (False, "rules invalid")

    async def scenario():
        failed = await deployed()
        refusals = []
        for deployment_id in (failed.id, "20261214T000000Z-00000000"):
            with pytest.raises(HTTPException) as refused:
                await deploy.start_rollback(deployment_id, ADMIN, None)
            refusals.append(refused.value.status_code)
        return failed, refusals

    failed, refusals = run(scenario)
    assert failed.state == DeploymentState.ROLLED_BACK and not failed.can_roll_back and refusals == [409, 404]


def interrupted_record(heartbeat):
    return Deployment(
        id="20261214T080000Z-0a1b2c3d",
        kind="deploy",
        state=DeploymentState.RUNNING,
        started_at="2026-12-14T08:00:00Z",
        heartbeat_at=heartbeat,
        files=[
            DeploymentFile(dir="etc/rules", name="100100-auth.xml", action="write", before_sha256=sha(OLD_AUTH), after_sha256=sha(AUTH)),
            DeploymentFile(dir="etc/rules", name="100200-net.xml", action="write", before_sha256=None, after_sha256=sha(NET)),
        ],
        nodes=["manager"],
    )


def test_a_deployment_copilot_stopped_in_reads_as_interrupted_and_can_be_rolled_back(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: AUTH})  # the first file was written, then CoPilot stopped
    record = interrupted_record("2026-12-14T08:00:30Z")
    env.objects[store.deployment_object(record.id)] = store.json_bytes(record)
    env.objects[store.before_object(record.id, "etc/rules", "100100-auth.xml")] = OLD_AUTH

    async def scenario():
        shown = await deploy.get_deployment(record.id)
        started = await deploy.start_rollback(record.id, ADMIN, None)
        await settle()
        return shown, await deploy.get_deployment(started.deployment_id)

    shown, rollback = run(scenario)
    assert (shown.state, shown.can_roll_back) == (DeploymentState.INTERRUPTED, True) and "CoPilot stopped while this ran" in shown.message
    assert rollback.state == DeploymentState.SUCCEEDED and [(f.name, f.action) for f in rollback.files] == [("100100-auth.xml", "write")]
    assert env.fake.files == {AUTH_FILE: OLD_AUTH}


def test_a_deployment_still_beating_on_another_replica_reads_as_running(env):
    env.release, env.fake = release(*base_files()), manager()
    record = interrupted_record("2026-12-14T10:00:00Z")
    env.objects[store.deployment_object(record.id)] = store.json_bytes(record)
    env.objects[store.deployment_object("20261214T070000Z-ffffffff")] = b"not json"

    async def scenario():
        with pytest.raises(HTTPException) as refused:
            await deploy.start_rollback(record.id, ADMIN, None)
        return await deploy.get_deployment(record.id), await deploy.list_deployments(), refused.value

    shown, history, refused = run(scenario)
    assert shown.state == DeploymentState.RUNNING and refused.status_code == 409
    assert [s.id for s in history] == [record.id]  # a record that can't be read is left out


# --------------------------------------------------------------------------------------------------------------------
# The routes
# --------------------------------------------------------------------------------------------------------------------

USERS = {
    "admin": SimpleNamespace(id=1, username="admin", role_id=1),
    "ana": SimpleNamespace(id=2, username="ana", role_id=2),
    "demoted": SimpleNamespace(id=3, username="demoted", role_id=2),  # an admin's token issued before the demotion
    "talon": SimpleNamespace(id=9, username="talon-analyst", role_id=1),
}
SCOPES = {"admin": ["admin"], "ana": ["analyst"], "demoted": ["admin"], "talon": ["admin"]}
BASE = "/wazuh_rule_packs"


def as_user(name):
    return {"Authorization": f"Bearer {name}"}


def serve(scenario):
    async def inner():
        engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=[SQLModel.metadata.tables["talon_connector_settings"]]))
        from app.routers import wazuh_rule_packs

        api = FastAPI()
        api.include_router(wazuh_rule_packs.router)

        async def session():
            async with factory() as s:
                yield s

        api.dependency_overrides[get_db] = session

        async def resolve_user(self, request, username):
            return USERS.get(username)

        try:
            with patch.object(AuthHandler, "decode_token", lambda self, token: (token, SCOPES.get(token, []))), patch.object(
                AuthHandler,
                "_resolve_user",
                resolve_user,
            ):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://test") as client:
                    try:
                        return await scenario(client)
                    finally:
                        await settle()
        finally:
            await engine.dispose()

    return asyncio.run(inner())


def test_the_routes_are_an_admins_and_never_the_talon_service_accounts(env):
    env.release, env.fake = release(*base_files()), manager({AUTH_FILE: OLD_AUTH})
    selection = {"packs": ["auth", "net"]}

    async def scenario(client):
        refused = {
            who: (await client.post(f"{BASE}/preview", json=selection, headers=as_user(who))).status_code
            for who in ("ana", "demoted", "talon")
        }
        preview = (await client.post(f"{BASE}/preview", json=selection, headers=as_user("admin"))).json()
        stale = await client.post(f"{BASE}/deploy", json={**selection, "review_token": "0" * 64}, headers=as_user("admin"))
        unknown = await client.post(f"{BASE}/deploy", json={**selection, "review_token": "0" * 64, "force": True}, headers=as_user("admin"))
        started = await client.post(f"{BASE}/deploy", json={**selection, "review_token": preview["review_token"]}, headers=as_user("admin"))
        await settle()
        deployment_id = started.json()["deployment_id"]
        one = await client.get(f"{BASE}/deployments/{deployment_id}", headers=as_user("admin"))
        history = await client.get(f"{BASE}/deployments", headers=as_user("admin"))
        bad_id = await client.get(f"{BASE}/deployments/not-an-id", headers=as_user("admin"))
        talon_rollback = await client.post(f"{BASE}/deployments/{deployment_id}/rollback", headers=as_user("talon"))
        rollback = await client.post(f"{BASE}/deployments/{deployment_id}/rollback", headers=as_user("admin"))
        await settle()
        return refused, stale, unknown, started, one, history, bad_id, talon_rollback, rollback

    refused, stale, unknown, started, one, history, bad_id, talon_rollback, rollback = serve(scenario)
    assert refused == {"ana": 403, "demoted": 403, "talon": 403}
    assert stale.status_code == 409 and stale.json()["preview"]["can_deploy"] is True
    assert unknown.status_code == 422  # a deploy takes nothing it doesn't name
    assert started.status_code == 202 and one.status_code == 200 and one.json()["state"] == "succeeded"
    assert history.status_code == 200 and [d["kind"] for d in history.json()] == ["deploy"]
    assert bad_id.status_code == 422 and talon_rollback.status_code == 403
    assert rollback.status_code == 202 and env.fake.files == {AUTH_FILE: OLD_AUTH}
