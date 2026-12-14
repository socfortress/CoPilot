"""E2E for the SOCFortress rule pack deploy (#1447, PR D) on a real Wazuh manager: Docker's ``wazuh/wazuh-manager:4.14.7``,
started here on 127.0.0.1:15500 with an API password made up for the run, and removed after (``KEEP=1`` keeps it).
NOT collected by pytest: run by hand.

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/wazuh_rule_packs_e2e.py

``WAZUH_E2E_PASSWORD_FILE=<file>`` runs it against a container of that name already running (started with
``-e API_USERNAME=wazuh-wui -e API_PASSWORD=<the file's password>``), and leaves it running: the manager takes
minutes to start.

About four minutes: the manager starts, and every restart waits for analysisd. Its scanners (vulnerability detection,
FIM, rootcheck, SCA, syscollector, the indexer output) are switched off first: on an amd64 image emulated on Apple
silicon they took every core for many minutes after each restart, and the restart's confirmation timed out; nothing
here reads what they produce, and ossec.conf's <ruleset> is left as the image has it. No database and no MinIO: the
release is signed here with a throwaway key, MinIO is a dict, the ruleset lock is the process's own, audit rows are
collected in memory. Everything else is CoPilot's: the Wazuh-Manager connector's helpers (pointed at the container),
``WazuhRulesetApi``, the preview, the deploy (its logtest gate, the restart confirmed by analysisd's start time,
analysisd's log read after it) and the rollback.

What it proves:
A. the preview reads the manager as it is (its stock rules, ossec.conf's <ruleset>, its CDB lists, its version), and
   every rule it says Wazuh would drop or ignore (7612, 7619, 7620, 7610, 7616) is what Wazuh's own logtest says when
   the file is put there by hand, and nothing more;
B. a deploy writes its files (over an earlier release's copy, which defines a stock rule's ID again: 7612), restarts the
   manager and records it, with the 7612 it found before writing; the 7617 one of its rules brings (one parent of two
   missing) is in logtest's messages and in analysisd's log after the restart, worded alike (the deploy's two checks
   compare them), and fails neither;
C. a duplicated rule ID that appears after the review (a file written beside the deploy's at the same moment) fails the
   logtest gate: every file of the deploy is put back and the manager isn't restarted;
D. a rollback puts B's files back, the earlier copy included, and restarts the manager on them: the 7612 that copy
   brings back was there before B, so it fails neither of the rollback's checks.
"""

import asyncio
import os
import secrets
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

PORT = 15500
os.environ.setdefault("MYSQL_URL", "127.0.0.1:1")  # no database is used: the named lock, the disabled rules and audit are replaced
os.environ.setdefault("MYSQL_USER", "copilot")
os.environ.setdefault("MYSQL_PASSWORD", "e2e-unused")
os.environ.setdefault("MYSQL_ROOT_PASSWORD", "e2e-unused")
os.environ.setdefault("JWT_SECRET", "e2e-test-secret-not-the-default")

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

import requests  # noqa: E402
import urllib3  # noqa: E402

from app.audit.services import audit as audit_service  # noqa: E402
from app.connectors.wazuh_manager.services import ruleset_api  # noqa: E402
from app.connectors.wazuh_manager.services.ruleset_api import (  # noqa: E402
    WazuhRulesetApi,
)
from app.connectors.wazuh_manager.utils import universal  # noqa: E402
from app.db import named_lock  # noqa: E402
from app.wazuh_rule_packs.domain import load_messages  # noqa: E402
from app.wazuh_rule_packs.domain.preview import build_preview  # noqa: E402
from app.wazuh_rule_packs.schema.deploy import DeploymentState  # noqa: E402
from app.wazuh_rule_packs.schema.deploy import DeployRequest  # noqa: E402
from app.wazuh_rule_packs.schema.deploy import DeploySelection  # noqa: E402
from app.wazuh_rule_packs.services import deploy  # noqa: E402
from app.wazuh_rule_packs.services import inventory  # noqa: E402
from app.wazuh_rule_packs.services import packs  # noqa: E402
from app.wazuh_rule_packs.services import store  # noqa: E402
from tests.wazuh_rule_packs_support import File  # noqa: E402
from tests.wazuh_rule_packs_support import Signer  # noqa: E402
from tests.wazuh_rule_packs_support import make_release  # noqa: E402
from tests.wazuh_rule_packs_support import rule  # noqa: E402
from tests.wazuh_rule_packs_support import rules_file  # noqa: E402

urllib3.disable_warnings()  # the container's own self-signed certificate, on 127.0.0.1

IMAGE = "wazuh/wazuh-manager:4.14.7"
CONTAINER = "copilot-e2e-wazuh-rule-packs"
URL = f"https://127.0.0.1:{PORT}"
USERNAME = "wazuh-wui"
REUSE = os.environ.get("WAZUH_E2E_PASSWORD_FILE")
# Made up for this run (it meets the API's password policy) and never kept, unless a running container is reused
PASSWORD = Path(REUSE).read_text().strip() if REUSE else f"E2e.{secrets.token_hex(8)}A1"
ADMIN = SimpleNamespace(id=1, username="e2e-admin")

# AUTH's file as an earlier release had it, defining a stock rule's ID again (7612), as 91550-win_autoruns_rules.xml did
# on the lab: B replaces it, and D, rolling B back, brings it back with its 7612
OLD_AUTH = rules_file(
    "e2e_auth,",
    rule(100100, 5, if_sid="5700", match="e2e-auth-old"),
    rule(5716, 3, if_sid="5700", match="e2e-old-duplicate"),
)
AUTH = File(
    "100100-e2e_auth.xml",
    "e2e-auth",
    rules_file("e2e_auth,", rule(100100, 5, if_sid="5700", match="e2e-auth"), rule(100101, 3, if_sid="5700, 999998", match="e2e-partial")),
    previous=[OLD_AUTH],
)
# Every way the preview says Wazuh drops or ignores a rule, written as a pack would (if_matched_sid needs a frequency)
PARENTS = File(
    "100200-e2e_parents.xml",
    "e2e-parents",
    b"""<group name="e2e_parents,">
  <rule id="100200" level="5">
    <if_sid>999999</if_sid>
    <description>E2E: its only parent is missing (7619)</description>
  </rule>
  <rule id="100201" level="5" frequency="2" timeframe="60">
    <if_matched_sid>999997</if_matched_sid>
    <description>E2E: if_matched_sid missing (7620)</description>
  </rule>
  <rule id="100202" level="5">
    <if_group>no_such_group_e2e</if_group>
    <description>E2E: if_group matching nothing (7610)</description>
  </rule>
  <rule id="100203" level="5">
    <if_sid>5700</if_sid>
    <list field="data.e2e_key" lookup="match_key">etc/lists/e2e-missing</list>
    <description>E2E: a CDB list that isn't loaded (7616)</description>
  </rule>
  <rule id="5715" level="3">
    <if_sid>5700</if_sid>
    <match>e2e-duplicate</match>
    <description>E2E: a stock rule's ID again (7612)</description>
  </rule>
</group>
""",
)
LATE = File("100300-e2e_late.xml", "e2e-late", rules_file("e2e_late,", rule(100300, 5, if_sid="5700", match="e2e-late")))
LOCAL_NAME = "100299-e2e_local.xml"  # loads before LATE's file: its 100300 is the one Wazuh keeps
LOCAL_CONFLICT = rules_file("e2e_local,", rule(100300, 7, if_sid="5700", match="e2e-local"))

failures = []
audit_rows = []


def check(condition, what):
    print(f"  {'ok  ' if condition else 'FAIL'} {what}", flush=True)
    if not condition:
        failures.append(what)


def docker(*args, check_exit=True):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check_exit)


def start_manager():
    if not REUSE:
        remove_manager()
        docker(
            "run",
            "-d",
            "--name",
            CONTAINER,
            "-p",
            f"127.0.0.1:{PORT}:55000",
            "-e",
            f"API_USERNAME={USERNAME}",
            "-e",
            f"API_PASSWORD={PASSWORD}",
            IMAGE,
        )
    wait_for_api()
    quiet_scanners()


def wait_for_api():
    started = time.time()
    while time.time() - started < 600:
        try:
            answer = requests.post(f"{URL}/security/user/authenticate", auth=(USERNAME, PASSWORD), verify=False, timeout=10)
            if answer.status_code == 200:
                print(f"  the API answered after {int(time.time() - started)} s", flush=True)
                return
        except requests.RequestException:
            pass
        time.sleep(5)
    raise SystemExit("the Wazuh manager's API didn't answer within 10 minutes")


# ossec.conf's scanners, off: (block, what it says while on, what it says off)
SCANNERS = (
    ("rootcheck", "<disabled>no</disabled>", "<disabled>yes</disabled>"),
    ('wodle name="syscollector"', "<disabled>no</disabled>", "<disabled>yes</disabled>"),
    ("sca", "<enabled>yes</enabled>", "<enabled>no</enabled>"),
    ("vulnerability-detection", "<enabled>yes</enabled>", "<enabled>no</enabled>"),
    ("indexer", "<enabled>yes</enabled>", "<enabled>no</enabled>"),
    ("syscheck", "<disabled>no</disabled>", "<disabled>yes</disabled>"),
)
OSSEC_CONF = "/var/ossec/etc/ossec.conf"


def quiet_scanners():
    """Switch the manager's scanners off (see the docstring), and restart it once if that changed ossec.conf."""
    edits = []
    for block, on, off in SCANNERS:
        closing = block.split(" ")[0]
        edits += ["-e", f"/<{block}>/,/<\\/{closing}>/ s|{on}|{off}|"]
    before = docker("exec", CONTAINER, "cat", OSSEC_CONF).stdout
    docker("exec", CONTAINER, "sed", "-i", *edits, OSSEC_CONF)
    if docker("exec", CONTAINER, "cat", OSSEC_CONF).stdout == before:
        return
    print("  the scanners are switched off: restarting the manager once", flush=True)
    docker("exec", CONTAINER, "/var/ossec/bin/wazuh-control", "restart")
    wait_for_api()


def remove_manager():
    """The container and its volumes, gone (a removal that fails is tried again, then said)."""
    for _ in range(3):
        if not docker("ps", "-aq", "--filter", f"name=^{CONTAINER}$").stdout.strip():
            return
        result = docker("rm", "-f", "-v", CONTAINER, check_exit=False)
        if result.returncode != 0:
            print(f"  docker rm: {result.stderr.strip()}", flush=True)
        time.sleep(2)
    print(f"  {CONTAINER} couldn't be removed: docker rm -f -v {CONTAINER}", flush=True)


def wire():
    """CoPilot's code, pointed at the container, with no database and MinIO as a dict."""

    async def connector(name, session):
        return {"connector_url": URL, "connector_username": USERNAME, "connector_password": PASSWORD}

    universal.get_connector_info_from_db = connector
    ruleset_api.get_connector_info_from_db = connector

    @asynccontextmanager
    async def held(prefix, label):
        yield True

    named_lock.mysql_named_lock = held

    async def none_disabled():
        return frozenset()

    inventory._disabled_rule_ids = none_disabled

    async def persist(entries):
        audit_rows.extend(entries)

    audit_service._persist = persist

    objects = {}

    async def read_object(name):
        return objects.get(name)

    async def write_object(name, content, content_type="application/json"):
        objects[name] = content

    async def delete_object(name):
        objects.pop(name, None)

    async def list_ids():
        return sorted({n[len(store.DEPLOYMENTS_PREFIX) :].split("/")[0] for n in objects if n.startswith(store.DEPLOYMENTS_PREFIX)})

    store.read_object, store.write_object, store.delete_object, store.list_deployment_ids = (
        read_object,
        write_object,
        delete_object,
        list_ids,
    )

    async def no_refresh():
        return None

    deploy._refresh_catalog = no_refresh


async def settle():
    while deploy._tasks:
        await asyncio.gather(*list(deploy._tasks))


async def manager_settled(api, quick=3.0, limit=600):
    """
    Until the API answers its root within QUICK seconds. Just after a restart, the emulated manager's API took 58 s to
    answer GET / (busy with its own start), past the preview's 50 s deadline; idle, it answers in 0.3 s.
    """
    began = time.time()
    while time.time() - began < limit:
        asked = time.time()
        if await api.version() and time.time() - asked < quick:
            print(f"  the manager's API answers quickly again after {int(time.time() - began)} s", flush=True)
            return
        await asyncio.sleep(5)
    raise SystemExit("the manager's API stayed slow for 10 minutes")


async def listed(api, directory, name, limit=30):
    """Whether the API lists NAME within LIMIT seconds: it lists a file written moments ago up to 10 s late, and a
    preview before then reads the file as absent (the deploy's snapshot then stops it: "changed since the review")."""
    began = time.time()
    while time.time() - began < limit:
        if name in await api.list_files(directory):
            return True
        await asyncio.sleep(2)
    return False


async def deploy_and_wait(chosen, api):
    preview = await deploy.preview(DeploySelection(packs=chosen), api=api)
    started = await deploy.start_deploy(DeployRequest(packs=chosen, review_token=preview.review_token), ADMIN, None, api=api)
    if not hasattr(started, "deployment_id"):
        raise SystemExit(f"the deploy was refused: {started.body!r}")
    began = time.time()
    await settle()
    deployment = await deploy.get_deployment(started.deployment_id)
    print(f"  {deployment.state.value} after {int(time.time() - began)} s: {deployment.message}", flush=True)
    return preview, deployment


def codes_and_rules(messages):
    """(code, rule) of every message a deploy fails on."""
    found = set()
    for text in messages:
        message = load_messages.parse(text)
        if message.fails:
            found |= {(message.code, r) for r in message.rules}
    return found


async def scenario():
    api = WazuhRulesetApi()
    release = make_release(Signer(), 900, [AUTH, PARENTS, LATE], {"e2e-auth": "Auth", "e2e-parents": "Parents", "e2e-late": "Late"})[1]

    async def stored():
        return release

    packs._release_or_409 = stored

    print("A. the preview against what Wazuh's logtest says", flush=True)
    view = await deploy.read_view(release, api)
    check(any(r.id == 5715 and r.dir == "ruleset/rules" for r in view.rules), "the manager's stock rules are listed with their directory")
    check(view.ruleset_read and "etc/rules" in view.rule_dirs, f"ossec.conf's <ruleset> is read (rule_dir {list(view.rule_dirs)})")
    check(bool(view.present_lists) and "etc/lists/audit-keys" in view.present_lists, f"the CDB lists are read ({view.present_lists})")
    check(list(view.nodes) == ["manager"] and view.clustered is False, f"one node, no cluster ({view.nodes})")
    plan = build_preview(release, DeploySelection(packs=["e2e-parents"]), view)
    preview = plan.preview
    check(preview.compatibility.tested_here is True, f"the version is read ({preview.compatibility.version})")
    predicted = {(p.code, p.rule_id) for p in preview.parents if p.blocks}
    predicted |= {(7612, c.rule_id) for c in preview.conflicts}
    predicted |= {(7616, r) for x in preview.lists if x.declared is False or x.present is False for r in x.rules}
    check(
        predicted == {(7619, 100200), (7620, 100201), (7610, 100202), (7616, 100203), (7612, 5715)},
        f"the preview's findings: {sorted(predicted)}",
    )
    check(not preview.can_deploy, "and they block the deploy")
    baseline, why = await api.logtest_load_messages()
    check(baseline is not None, f"logtest answers on the stock ruleset {why}")
    check(await api.write("etc/rules", PARENTS.name, PARENTS.content) is None, "the file is put there by hand")
    after, why = await api.logtest_load_messages()
    check(after is not None, f"logtest answers with it {why}")
    recorded, failing = load_messages.problems(after or [], baseline, set())
    seen = codes_and_rules(failing)
    check(seen == predicted, f"logtest says the same: {sorted(seen)}")
    print("  logtest's new messages:\n    " + "\n    ".join(recorded), flush=True)
    check(await api.delete("etc/rules", PARENTS.name) is None, "the file is deleted again")

    print("B. a deploy over an earlier copy, with a 7617 in logtest and in the log after the restart", flush=True)
    check(await api.write("etc/rules", AUTH.name, OLD_AUTH) is None, "an earlier release's copy of the file is put there by hand")
    check(await listed(api, "etc/rules", AUTH.name), "and the API lists it")
    starts = await api.analysisd_starts()
    check(bool(starts), f"analysisd's start time is read ({starts})")
    preview, deployment = await deploy_and_wait(["e2e-auth"], api)
    check(
        [(f.name, f.action.value) for f in preview.files if f.action != "skip"] == [(AUTH.name, "update")],
        f"the preview updates the earlier copy: {[(f.name, f.action.value) for f in preview.files]}",
    )
    check(preview.can_deploy and any("7617" in w for w in preview.warnings), "the preview warns of the missing parent, and doesn't block")
    check(deployment.state == DeploymentState.SUCCEEDED, f"the deploy succeeded: {deployment.message}")
    check(
        any("(7612)" in m and "5716" in m for m in deployment.messages_before or []),
        f"its record keeps the earlier copy's 7612, from before it wrote: {deployment.messages_before}",
    )
    check(
        [s.name for s in deployment.steps if s.status == "failed"] == [],
        f"no step failed: {[(s.name, s.status) for s in deployment.steps]}",
    )
    check((await api.read("etc/rules", AUTH.name)).content == AUTH.content, "the file is on the manager as signed")
    after_starts = await api.analysisd_starts()
    check(bool(after_starts) and after_starts != starts, f"analysisd started again ({starts} -> {after_starts})")
    in_logtest = [m for m in deployment.load_messages if "(7617)" in m and "100101" in m]
    in_log = [m for m in deployment.log_warnings if "(7617)" in m and "100101" in m]
    check(len(in_logtest) == 1, f"logtest named the missing parent: {deployment.load_messages}")
    check(len(in_log) == 1, f"analysisd's log after the restart named it too: {deployment.log_warnings}")
    if in_logtest and in_log:
        check(load_messages.key(in_logtest[0]) == load_messages.key(in_log[0].split(": ", 1)[1]), "worded alike in both")
    first = deployment

    print("C. a duplicated rule ID that appears after the review fails the gate", flush=True)
    await manager_settled(api)

    class SomeoneElse(WazuhRulesetApi):
        """Writes a file of its own defining LATE's rule just before the deploy's first write."""

        wrote = False

        async def write(self, directory, name, content):
            if not SomeoneElse.wrote:
                SomeoneElse.wrote = True
                await super().write("etc/rules", LOCAL_NAME, LOCAL_CONFLICT)
            return await super().write(directory, name, content)

    starts = await api.analysisd_starts()
    _, deployment = await deploy_and_wait(["e2e-late"], SomeoneElse())
    check(deployment.state == DeploymentState.ROLLED_BACK, f"the deploy was rolled back: {deployment.message}")
    check(any("(7612)" in m and "100300" in m for m in deployment.load_messages), f"for the duplicated ID: {deployment.load_messages}")
    check((await api.read("etc/rules", LATE.name)).state == "missing", "its file is gone again")
    check(await api.analysisd_starts() == starts, "and the manager wasn't restarted")
    check(await api.delete("etc/rules", LOCAL_NAME) is None, "the other file is deleted")

    print("D. B rolled back", flush=True)
    await manager_settled(api)
    started = await deploy.start_rollback(first.id, ADMIN, None, api=api)
    began = time.time()
    await settle()
    rollback = await deploy.get_deployment(started.deployment_id)
    print(f"  {rollback.state.value} after {int(time.time() - began)} s: {rollback.message}", flush=True)
    check(rollback.state == DeploymentState.SUCCEEDED, f"the rollback succeeded: {rollback.message}")
    check((await api.read("etc/rules", AUTH.name)).content == OLD_AUTH, "the earlier copy is back, as B found it")
    check(
        not any("5716" in m for m in rollback.messages_before or []),
        f"its 7612 wasn't there when the rollback began, so only B's record let it through: {rollback.messages_before}",
    )
    messages, why = await api.logtest_load_messages()
    check(any("(7612)" in m and "5716" in m for m in messages or []), f"logtest names it again {why}")
    check((await deploy.get_deployment(first.id)).rolled_back_by == rollback.id, "B says what rolled it back")
    check(await api.analysisd_starts() != after_starts, "analysisd started again")
    check(await api.delete("etc/rules", AUTH.name) is None, "the earlier copy is deleted, as the run found the manager")
    history = await deploy.list_deployments()
    check([h.id for h in history] == [rollback.id, deployment.id, first.id], f"the history, newest first: {[h.id for h in history]}")

    rows = [(row.action, row.result, row.entity_id) for row in audit_rows]
    check(
        rows
        == [
            ("wazuh_rules.deploy", "success", first.id),
            ("wazuh_rules.deploy", "failure", deployment.id),
            ("wazuh_rules.rollback", "success", rollback.id),
        ],
        f"audited: {rows}",
    )


def main():
    keep = os.environ.get("KEEP") == "1"
    print(f"Starting {IMAGE} on 127.0.0.1:{PORT}", flush=True)
    start_manager()
    try:
        wire()
        asyncio.run(scenario())
    finally:
        if keep or REUSE:
            print(f"Kept {CONTAINER}: docker rm -f -v {CONTAINER}", flush=True)
        else:
            remove_manager()
    if failures:
        print(f"\n{len(failures)} check(s) failed", flush=True)
        sys.exit(1)
    print("\nEvery check passed", flush=True)


if __name__ == "__main__":
    main()
