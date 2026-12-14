"""The shared Wazuh ruleset transaction (#1447, PR D): a change takes effect on every node or is undone.

No network: the manager is ``tests/wazuh_ruleset_support.FakeWazuh``, the files kept in memory, and the sleeps between
polls return at once.
"""

import asyncio
import os
from contextlib import asynccontextmanager

import pytest

os.environ.setdefault("JWT_SECRET", "unit-test-jwt-secret-0123456789abcdef0123456789abcdef")

from fastapi import HTTPException  # noqa: E402

from app.connectors.wazuh_manager.services import ruleset_transaction as tx  # noqa: E402
from app.connectors.wazuh_manager.services.ruleset_transaction import (  # noqa: E402
    FileChange,
)
from app.connectors.wazuh_manager.services.ruleset_transaction import (  # noqa: E402
    RulesetBusy,
)
from app.connectors.wazuh_manager.services.ruleset_transaction import (  # noqa: E402
    run_transaction,
)
from app.db import named_lock  # noqa: E402
from tests.wazuh_ruleset_support import FakeWazuh  # noqa: E402
from tests.wazuh_ruleset_support import no_named_lock  # noqa: E402
from tests.wazuh_ruleset_support import no_sleep  # noqa: E402
from tests.wazuh_ruleset_support import sha  # noqa: E402

OLD = b'<group name="a,">\n  <rule id="100001" level="3"><match>old</match><description>old</description></rule>\n</group>\n'
NEW = b'<group name="a,">\n  <rule id="100001" level="5"><match>new</match><description>new</description></rule>\n</group>\n'
EXTRA = b'<group name="b,">\n  <rule id="100002" level="3"><match>b</match><description>b</description></rule>\n</group>\n'
LEFTOVER = b'<group name="a,">\n  <rule id="100009" level="3"><match>x</match><description>x</description></rule>\n</group>\n'


def manager(**kwargs):
    return FakeWazuh({"etc/rules/a.xml": OLD, "etc/rules/old_a.xml": LEFTOVER}, **kwargs)


def changes():
    return [
        FileChange("etc/rules", "a.xml", NEW, sha(OLD)),
        FileChange("etc/rules", "b.xml", EXTRA, None),
        FileChange("etc/rules", "old_a.xml", None, sha(LEFTOVER)),
    ]


def run(fake, change_list=None, **kwargs):
    steps = []

    async def on_step(name, status, detail):
        steps.append((name, status))

    result = asyncio.run(run_transaction(change_list or changes(), api=fake, on_step=on_step, sleep=no_sleep, **kwargs))
    return result, steps


def as_before(fake):
    return fake.files == {"etc/rules/a.xml": OLD, "etc/rules/old_a.xml": LEFTOVER}


def test_a_change_is_written_validated_gated_restarted_confirmed_and_checked():
    fake = manager()
    gated, checked = [], []

    async def gate():
        gated.append(dict(fake.files))
        return None

    async def after_restart(starts, clustered):
        checked.append((starts, clustered))
        return None

    result, steps = run(fake, gate=gate, after_restart=after_restart)
    assert result.ok and result.restarted and result.rollback is None
    assert fake.files == {"etc/rules/a.xml": NEW, "etc/rules/b.xml": EXTRA}
    assert [c[0] for c in fake.calls] == ["write", "write", "delete", "validate", "restart"]
    assert gated == [{"etc/rules/a.xml": NEW, "etc/rules/b.xml": EXTRA}]
    assert checked == [({"manager": "2026-12-14T10:01:00+00:00"}, False)]
    assert [s for s in steps if s[1] != "running"] == [
        ("snapshot", "done"),
        ("write", "done"),
        ("sync", "skipped"),
        ("validate", "done"),
        ("gate", "done"),
        ("restart", "done"),
        ("confirm", "done"),
        ("check", "done"),
    ]
    assert [(b.path, b.content) for b in result.before] == [
        ("etc/rules/a.xml", OLD),
        ("etc/rules/b.xml", None),
        ("etc/rules/old_a.xml", LEFTOVER),
    ]


def test_a_file_changed_since_the_review_stops_everything():
    fake = manager()
    fake.files["etc/rules/a.xml"] = OLD + b"<!-- edited -->\n"
    result, _ = run(fake)
    assert not result.ok and result.step == "snapshot" and "changed on the manager since the review" in result.why
    assert result.rollback is None and fake.calls == [] and fake.restarts == 0


def test_a_file_that_cannot_be_read_stops_everything():
    fake = manager()
    fake.unreadable.add("etc/rules/a.xml")
    result, _ = run(fake)
    assert result.step == "snapshot" and "couldn't be read" in result.why and fake.calls == []


def test_without_the_kept_copies_nothing_changes():
    fake = manager()

    async def keep_before(befores):
        raise OSError("MinIO is down")

    result, _ = run(fake, keep_before=keep_before)
    assert result.step == "snapshot" and "couldn't be kept (OSError)" in result.why and fake.calls == []


def test_unreadable_start_times_stop_everything():
    fake = manager(clustered=None)
    result, _ = run(fake)
    assert result.step == "snapshot" and "start time" in result.why and fake.calls == []


def test_a_refused_write_puts_everything_back_without_a_restart():
    fake = manager()
    fake.refused["etc/rules/b.xml"] = "Uploading, updating or deleting default rules is not allowed."
    result, steps = run(fake)
    assert result.step == "write" and "refused etc/rules/b.xml" in result.why
    assert result.rollback.ok and not result.rollback.restarted and as_before(fake) and fake.restarts == 0
    assert ("rollback", "done") in steps


def test_a_file_that_does_not_read_back_is_a_failure():
    fake = manager()
    real_write = fake.write

    async def write_something_else(directory, name, content):
        return await real_write(directory, name, content + b"<!-- mangled -->")

    fake.write = write_something_else
    result, _ = run(fake, [FileChange("etc/rules", "a.xml", NEW, sha(OLD))])
    assert result.step == "write" and "doesn't read back" in result.why


def test_a_new_file_the_api_lists_late_still_reads_back():
    fake = manager()
    fake.lagging["etc/rules/b.xml"] = 3  # the API's listing catches up after a few seconds
    result, _ = run(fake)
    assert result.ok


@pytest.mark.parametrize("answer, kind", [((False, "invalid: rules"), "invalid"), ((None, "no node answered"), "unchecked")])
def test_a_ruleset_that_does_not_validate_is_put_back_without_a_restart(answer, kind):
    fake = manager()
    fake.validation = lambda f: answer
    result, _ = run(fake)
    assert (result.step, result.validation) == ("validate", kind)
    assert result.rollback.ok and as_before(fake) and fake.restarts == 0


def test_a_gate_that_refuses_puts_everything_back_without_a_restart():
    fake = manager()

    async def gate():
        return "Wazuh would not load the new ruleset as reviewed: WARNING: (7612): Rule ID '100001' is duplicated."

    result, _ = run(fake, gate=gate)
    assert result.step == "gate" and "7612" in result.why
    assert result.rollback.ok and as_before(fake) and fake.restarts == 0


def test_a_refused_restart_that_restarted_nothing_puts_the_files_back_only():
    fake = manager()
    fake.restart_ok = False
    result, _ = run(fake)
    assert result.step == "restart" and result.rollback.ok and not result.rollback.restarted and as_before(fake)


def test_a_refused_restart_that_still_restarted_a_node_restarts_it_onto_the_files_put_back():
    fake = manager()
    real_restart = fake.restart
    answers = iter([False, True])

    async def restart():
        if next(answers):
            return await real_restart()
        fake.restarts += 1  # a node came back on the new files although the request "failed"
        return False, "timed out"

    fake.restart = restart
    result, _ = run(fake)
    assert result.step == "restart" and result.rollback.ok and result.rollback.restarted and as_before(fake)
    assert fake.restarts == 2


def test_a_restart_analysisd_never_comes_back_from_is_rolled_back_and_says_so():
    fake = manager()
    fake.stuck_after = 0
    result, _ = run(fake)
    assert result.step == "confirm" and "did not report a new start time" in result.why
    assert not result.rollback.ok and "restarted onto them, but" in result.rollback.detail and as_before(fake)
    assert fake.restarts == 2


def test_a_check_that_fails_after_the_restart_is_rolled_back_and_restarted_again():
    fake = manager()

    async def after_restart(starts, clustered):
        return "analysisd reported loading problems after the restart: manager: WARNING: (7619): ..."

    result, steps = run(fake, after_restart=after_restart)
    assert result.step == "check" and result.rollback.ok and result.rollback.restarted
    assert as_before(fake) and fake.restarts == 2 and "analysisd restarted on them (manager)" in result.rollback.detail


def test_a_rollback_that_cannot_be_verified_says_which_files_and_not_to_restart():
    fake = manager()
    fake.refused["etc/rules/b.xml"] = "disk full"
    real_write = fake.write

    async def write(directory, name, content):
        if name == "a.xml" and content == OLD:
            return "disk full"  # the restore of a.xml is refused too
        return await real_write(directory, name, content)

    fake.write = write
    result, _ = run(fake)
    assert not result.rollback.ok
    assert "etc/rules/a.xml is not as before" in result.rollback.detail and "Don't restart the manager" in result.rollback.detail
    assert [d.path for d in result.rollback.on_disk if not d.as_it_was] == ["etc/rules/a.xml"]


def test_a_cluster_waits_for_its_workers_and_rolls_back_when_they_never_sync():
    fake = manager(clustered=True, nodes=("master", "worker1"))
    result, _ = run(fake)
    assert result.ok and result.nodes == ["master", "worker1"] and result.clustered
    fake = manager(clustered=True, nodes=("master", "worker1"))
    fake.synced = False
    result, _ = run(fake)
    assert result.step == "sync" and as_before(fake) and fake.restarts == 0


# --------------------------------------------------------------------------------------------------------------------
# The lock
# --------------------------------------------------------------------------------------------------------------------


def test_one_ruleset_change_at_a_time_in_this_process(monkeypatch):
    no_named_lock(monkeypatch)

    async def scenario():
        async with tx.ruleset_lock("a pack deploy"):
            assert tx.ruleset_busy() == "a pack deploy"
            with pytest.raises(RulesetBusy) as busy:
                async with tx.ruleset_lock("a rule disable"):
                    pass
            with pytest.raises(HTTPException) as refused:
                async with tx.ruleset_lock_or_409("a manager restart"):
                    pass
            assert await tx.ruleset_in_use() == "a pack deploy"
            return busy.value, refused.value

    busy, refused = asyncio.run(scenario())
    assert "under way: a pack deploy" in str(busy) and refused.status_code == 409 and "a pack deploy" in refused.detail
    assert tx.ruleset_busy() is None


def test_another_replicas_change_is_refused_too(monkeypatch):
    @asynccontextmanager
    async def taken(prefix, label):
        assert prefix == tx.NAMED_LOCK_PREFIX
        yield False

    monkeypatch.setattr(named_lock, "mysql_named_lock", taken)

    async def scenario():
        with pytest.raises(RulesetBusy) as busy:
            async with tx.ruleset_lock("a pack deploy"):
                pass
        return busy.value

    assert "Another change to the Wazuh ruleset is under way." in str(asyncio.run(scenario()))
    assert tx.ruleset_busy() is None


def test_the_lock_is_released_when_the_change_fails(monkeypatch):
    no_named_lock(monkeypatch)

    async def scenario():
        with pytest.raises(RuntimeError):
            async with tx.ruleset_lock_or_409("a rule disable"):
                raise RuntimeError("boom")
        async with tx.ruleset_lock("next"):
            return True

    assert asyncio.run(scenario())
