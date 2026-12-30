"""#1473: playbook templates as files: the export, reading a file, the GitHub template repos and the Library's merge.

No network (GitHub is an ``httpx.MockTransport``), no database, no MinIO (the customer repo pointers are stubbed)."""
import asyncio
import json
import threading
import time
from collections import Counter
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest

from app.playbooks.domain import detection_hints
from app.playbooks.domain.validate import GraphValidationError
from app.playbooks.services import library
from app.playbooks.services import template_repos
from app.playbooks.services.template_files import FILE_MAX_BYTES
from app.playbooks.services.template_files import PROBLEM_DETECTIONS
from app.playbooks.services.template_files import PROBLEM_GRAPH
from app.playbooks.services.template_files import PROBLEM_NOT_JSON
from app.playbooks.services.template_files import PROBLEM_SAVED_PLAYBOOK
from app.playbooks.services.template_files import PROBLEM_SCHEMA
from app.playbooks.services.template_files import PROBLEM_SLUG
from app.playbooks.services.template_files import PROBLEM_TOO_LARGE
from app.playbooks.services.template_files import REASON_CUSTOMER
from app.playbooks.services.template_files import REASON_HOST
from app.playbooks.services.template_files import REASON_SAVED_PLAYBOOK
from app.playbooks.services.template_files import REASON_SECRET
from app.playbooks.services.template_files import REASON_TAG
from app.playbooks.services.template_files import REASON_TYPED_HOST
from app.playbooks.services.template_files import export_template
from app.playbooks.services.template_files import parse_template_file
from app.playbooks.services.template_files import slugify


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


def _graph():
    return {
        "nodes": [
            {
                "id": "ps",
                "type": "velociraptor_collect",
                "position": {"x": 0, "y": 0},
                "inputs": {
                    "hostname": {"entity": "host"},
                    "artifact_name": "Windows.System.Pslist",
                    "parameters": '{"env": [{"key": "ProcessRegex", "value": "svchost_helper"}]}',
                },
                "notes": "Seen on ACME-DC01 for customer acme",
            },
            {
                "id": "f",
                "type": "filter",
                "position": {"x": 0, "y": 200},
                "inputs": {"source": {"node": "ps", "path": "results"}, "field": "", "operator": "contains", "compare": "acme-dc01"},
            },
            {"id": "who", "type": "alert_assign", "position": {"x": 0, "y": 400}, "inputs": {"assigned_to": "jane"}},
            {"id": "sub", "type": "subplaybook", "position": {"x": 0, "y": 600}, "inputs": {"playbook": "12"}},
            {
                "id": "note",
                "type": "alert_comment",
                "position": {"x": 0, "y": 800},
                "inputs": {"body": "token=ghp_" + "a" * 36},
            },
        ],
        "edges": [{"source": "ps", "target": "f"}, {"source": "f", "target": "who"}],
        "meta": {"playbook_id": "12", "playbook_name": "Mine"},
    }


def test_export_keeps_the_logic_and_removes_what_belongs_to_this_deployment():
    template, changes = export_template(
        "Renamed binary (acme)",
        "Built for acme",
        ["masquerading", "token=ghp_" + "b" * 36, "masquerading"],
        _graph(),
        customer_codes=["acme"],
        hostnames=["ACME-DC01"],
    )
    assert template["schema_version"] == 1 and template["slug"] == "renamed-binary-customer"
    assert "meta" not in template["graph"]
    nodes = {n["id"]: n for n in template["graph"]["nodes"]}
    # the logic stays: the artifact, its parameters, the bindings
    assert nodes["ps"]["inputs"]["artifact_name"] == "Windows.System.Pslist"
    assert "svchost_helper" in nodes["ps"]["inputs"]["parameters"]
    assert nodes["f"]["inputs"]["source"] == {"node": "ps", "path": "results"}
    # what belongs to the deployment goes
    assert nodes["who"]["inputs"]["assigned_to"] == ""
    assert nodes["sub"]["inputs"]["playbook"] == ""
    assert "ghp_" not in nodes["note"]["inputs"]["body"]
    assert nodes["f"]["inputs"]["compare"] == "[HOST]"
    assert nodes["ps"]["notes"] == "Seen on [HOST] for customer [CUSTOMER]"
    assert template["name"] == "Renamed binary ([CUSTOMER])" and template["description"] == "Built for [CUSTOMER]"
    assert template["tags"] == ["masquerading"]  # a secret-looking tag dropped, a repeat once
    text = json.dumps(template).lower()
    assert "acme" not in text and "jane" not in text
    reasons = {(c.node_id, c.input, c.reason) for c in changes}
    assert ("sub", "playbook", REASON_SAVED_PLAYBOOK) in reasons
    assert ("note", "body", REASON_SECRET) in reasons
    assert ("f", "compare", REASON_HOST) in reasons and ("ps", "notes", REASON_CUSTOMER) in reasons
    # no change ever carries a value
    assert all("acme" not in (c.reason + c.input).lower() for c in changes)


def test_export_clears_a_typed_host_and_keeps_the_alerts():
    g = _graph()
    g["nodes"][0]["inputs"]["hostname"] = "WIN-01"
    template, changes = export_template("T", "", [], g)
    assert template["graph"]["nodes"][0]["inputs"]["hostname"] == ""
    assert ("ps", "hostname", REASON_TYPED_HOST) in {(c.node_id, c.input, c.reason) for c in changes}


def test_export_takes_names_out_of_tags_block_names_and_domain_names():
    # They stayed in the file: a tag "acme", a block called "acme_dc01_processes", the code in "acme-dc01.acme.local".
    g = _graph()
    for i, name in ((0, "acme_dc01_processes"), (1, "Host_processes"), (4, "acme")):
        g["nodes"][i]["name"] = name
    g["nodes"][4]["inputs"]["body"] = "On acme-dc01.acme.local, through \\\\ACME-DC01\\c$"
    tags = ["masquerading", "acme", "customer-acme", "host:ACME-DC01", "scenario:windows", "vendor:duo", "acmegraph"]
    template, changes = export_template("T", "", tags, g, customer_codes=["acme", "windows", "duo"], hostnames=["ACME-DC01"])
    nodes = template["graph"]["nodes"]
    assert nodes[4]["inputs"]["body"] == "On [HOST].[CUSTOMER].local, through \\\\[HOST]\\c$"
    # a cleaned block name stays unique, ignoring case; blocks without a name still have none
    assert [n.get("name") for n in nodes] == ["host_processes_2", "Host_processes", None, None, "customer"]
    # CoPilot's own tags stay, even for a customer called "windows" or "duo"; a longer word isn't the code
    assert template["tags"] == ["masquerading", "scenario:windows", "vendor:duo", "acmegraph"]
    reasons = [(c.node_id, c.input, c.reason) for c in changes]
    assert reasons.count((None, "tags", REASON_TAG)) == 1
    assert ("ps", "name", REASON_HOST) in reasons and ("note", "name", REASON_CUSTOMER) in reasons
    assert parse_template_file(json.dumps(template).encode())[1] is None


def test_export_replaces_the_longest_name_and_only_whole_words():
    text = "acme-eu acme ACME acmex xacme acme_1 acme-1 (acme) jane@acme.example"
    template, _ = export_template("T", text, [], {"nodes": [], "edges": []}, customer_codes=["acme", "acme-eu", "x"], hostnames=["srv"])
    assert template["description"] == ("[CUSTOMER] [CUSTOMER] [CUSTOMER] acmex xacme acme_1 acme-1 ([CUSTOMER]) jane@[CUSTOMER].example")


def test_export_takes_no_longer_with_many_agents():
    # A regex per host name was compiled again for every text past Python's 512 cached ones: 27 s on the event loop for a
    # 103-block playbook with 550 agents. CPU time, so a busy machine doesn't fail it.
    hosts = [f"ACME-SRV-{i:05d}" for i in range(20_000)]
    started = time.process_time()
    template, _ = export_template("T", "On acme-srv-19999", [], _graph(), customer_codes=["acme"], hostnames=hosts)
    assert time.process_time() - started < 3
    assert template["description"] == "On [HOST]"


def test_export_refuses_a_graph_a_save_would_refuse():
    with pytest.raises(GraphValidationError):
        export_template("T", "", [], {"nodes": [{"id": "x", "type": "no_such_block", "inputs": {}}], "edges": []})


def test_slugify():
    assert slugify("Unknown executable in a user profile") == "unknown-executable-in-a-user-profile"
    assert slugify("  ") == "playbook" and len(slugify("a" * 300)) == 100


def _file(**over):
    template, _ = export_template("Renamed binary", "Looks for persistence.", ["masquerading"], _graph())
    template["graph"]["nodes"][3]["inputs"]["playbook"] = "template:ioc-triage"
    template.update(over)
    return json.dumps(template).encode()


def test_a_template_file_is_read_with_the_saves_checks():
    t, problem = parse_template_file(_file(slug="renamed-binary"))
    assert problem is None and t["slug"] == "renamed-binary" and t["name"] == "Renamed binary"
    assert t["description"].startswith("Looks for persistence.")  # what it needs set up is added, as on a built-in
    assert t["graph"]["nodes"][0]["type"] == "velociraptor_collect" and "meta" not in t["graph"]


@pytest.mark.parametrize(
    "raw, problem",
    [
        (b"{not json", PROBLEM_NOT_JSON),
        ("too large", PROBLEM_TOO_LARGE),
        (None, PROBLEM_SCHEMA),
        ("bad slug", PROBLEM_SLUG),
        ("graph", PROBLEM_GRAPH),
        ("saved", PROBLEM_SAVED_PLAYBOOK),
    ],
    ids=["not-json", "too-large", "schema", "slug", "graph", "saved-playbook"],
)
def test_a_bad_template_file_is_skipped_with_a_fixed_reason(raw, problem):
    if raw == "too large":
        raw = b"x" * (FILE_MAX_BYTES + 1)
    elif raw is None:
        raw = _file(schema_version=2)
    elif raw == "bad slug":
        raw = _file(slug="Bad Slug!")
    elif raw == "graph":
        raw = _file(graph={"nodes": [{"id": "x", "type": "no_such_block", "inputs": {}}], "edges": []})
    elif raw == "saved":
        data = json.loads(_file())
        data["graph"]["nodes"][3]["inputs"]["playbook"] = "12"
        raw = json.dumps(data).encode()
    assert parse_template_file(raw) == (None, problem)


def test_a_files_title_rules_are_read():
    t, problem = parse_template_file(
        _file(detections={"alert_titles": [r"\bmimikatz\b", r"\bword\b.{0,64}?\bstartup\b"], "event_ids": ["01", "4688"]}),
    )
    assert problem is None and t["detections"]["event_ids"] == {"1", "4688"}
    assert any(p.search("Sysmon: MIMIKATZ") for p in t["detections"]["title_patterns"])
    assert "detections" not in parse_template_file(_file())[0]


@pytest.mark.parametrize(
    "detections",
    [
        [],
        {},
        {"alert_titles": []},
        {"alert_titles": "mimikatz"},
        {"alert_titles": [5]},
        {"alert_titles": [" "]},
        {"alert_titles": ["(unclosed"]},
        {"alert_titles": ["a.*b"]},
        {"alert_titles": ["(a+)+b"]},
        {"alert_titles": ["(a{0,9}){0,9}b"]},
        # a choice or an optional piece inside a repeat: each pass can match the same text in several ways
        {"alert_titles": ["(a|a){0,64}b"]},
        {"alert_titles": [r"(?:\w|\w\w){0,40}!"]},
        {"alert_titles": [r"(?:\w?\w?){0,64}!"]},
        {"alert_titles": [r"(?:(?:ab|a)c?){0,9}!"]},
        {"alert_titles": ["a.{0,64}b.{0,64}c.{0,64}d"]},
        {"alert_titles": [r"(a)\1"]},
        {"alert_titles": ["a" * 401]},
        {"alert_titles": ["a"] * 41},
        {"alert_titles": ["a"], "event_ids": [1]},
        {"alert_titles": ["a"], "event_ids": ["1; drop"]},
    ],
)
def test_a_title_rule_that_could_run_for_long_or_isnt_one_is_refused(detections):
    """The rules are regexes from a GitHub repo, run on every alert's title: only bounded ones are taken."""
    assert parse_template_file(_file(detections=detections)) == (None, PROBLEM_DETECTIONS)


def test_a_choice_or_an_optional_piece_outside_a_repeat_is_fine():
    rules = [r"\b(?:nc|ncat|netcat)\b.{0,64}?\b(?:reverse )?shell\b", r"\bport ?scan(?:ning|s)?\b", "[ab]{1,9}c"]
    t, problem = parse_template_file(_file(detections={"alert_titles": rules}))
    assert problem is None
    assert [bool(p.search("ncat opened a reverse shell")) for p in t["detections"]["title_patterns"]] == [True, False, False]


def _slow_rule():
    """A rule no check of its text refuses (nothing repeats) that has 2**30 ways to match thirty a's."""
    rule = detection_hints.compile_title_rule("(a|a)" * 30 + "b")
    assert rule is not None
    return rule


def test_a_title_rule_that_runs_too_long_is_stopped_and_the_others_still_answer():
    fine = detection_hints.compile_title_rule(r"\bmimikatz\b")
    rules = {"slow": (_slow_rule(),), "fine": (fine,), "both": (_slow_rule(), fine), "other": (detection_hints.compile_title_rule("sshd"),)}
    found, unanswered = detection_hints.templates_naming("mimikatz " + "a" * 400, rules)
    assert found == {"fine", "both"} and unanswered == {"slow"}
    assert detection_hints.templates_naming("", rules) == (set(), set())


def test_all_the_title_rules_together_have_a_time_limit(monkeypatch):
    # A repo may hold 500 files of 40 rules: one listing never waits for each of them in turn.
    monkeypatch.setattr(detection_hints, "TITLE_RULES_SECONDS", 0.2)
    rules = {f"slow-{i}": (_slow_rule(),) for i in range(400)}
    rules["last"] = (detection_hints.compile_title_rule("a"),)
    started = time.monotonic()
    found, unanswered = detection_hints.templates_naming("a" * 400, rules)
    assert time.monotonic() - started < 2  # 400 rules at 10 ms each would be 4 s
    assert found == set() and unanswered == set(rules)


def test_the_title_rules_all_answer_on_a_busy_backend():
    # They run in a thread. Letting go of the interpreter in every search took 2.4 s for the real repo's rules while the
    # event loop had work to do, past the limit: good suggestions would come and go with the load.
    fine = detection_hints.compile_title_rule(r"\bmimikatz\b.{0,64}?\bdetected\b")
    rules = {f"t{i}": (fine,) for i in range(3000)}
    answers = []
    worker = threading.Thread(target=lambda: answers.append(detection_hints.templates_naming("Mimikatz was detected", rules)))
    worker.start()
    while worker.is_alive():  # work that keeps the interpreter until it is asked for it
        pass
    assert answers == [(set(rules), set())]


def test_every_built_in_template_round_trips_through_a_file():
    for t in library.STARTER_TEMPLATES:
        template, changes = export_template(
            t["name"],
            t["description"],
            t["tags"],
            t["graph"],
            needs_entities=t.get("needs_entities") or (),
        )
        template["slug"] = t["slug"]
        assert changes == [], t["slug"]
        back, problem = parse_template_file(json.dumps(template).encode())
        assert problem is None, (t["slug"], problem)
        assert back["graph"] == template["graph"] and back["description"] == t["description"], t["slug"]


# --- the GitHub repos ---------------------------------------------------------------------------------------------


def _github(files, status=200):
    """A fake GitHub: the tree API and raw files of one repo."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            if status != 200:
                return httpx.Response(status)
            tree = [{"type": "blob", "path": p} for p in files] + [{"type": "tree", "path": "windows"}]
            return httpx.Response(200, json={"tree": tree})
        path = request.url.path.split("/", 4)[4]  # /<owner>/<repo>/<branch>/<path>
        return httpx.Response(200, content=files[path]) if path in files else httpx.Response(404)

    return httpx.MockTransport(handler)


@pytest.fixture
def fake_github(monkeypatch):
    def use(files, status=200):
        monkeypatch.setattr(template_repos, "_transport", _github(files, status))

    return use


def test_a_repos_templates_are_read_with_their_folder(fake_github):
    fake_github(
        {
            "windows/sysmon/event-1-process-creation/renamed-binary.json": _file(slug="renamed-binary"),
            "linux/broken.json": b"{nope",
            "windows/other/renamed-binary.json": _file(slug="renamed-binary"),
            "README.md": b"# not a template",
            "schema/template.schema.json": b"{}",
        },
    )
    got = _run(template_repos.fetch_repo_templates("socfortress/CoPilot-Playbook-Templates", "main", None))
    assert [(t["slug"], t["path"]) for t in got["templates"]] == [("renamed-binary", "windows/other")]
    reasons = {s["path"]: s["reason"] for s in got["skipped"]}
    assert reasons["linux/broken.json"] == PROBLEM_NOT_JSON
    assert reasons["windows/sysmon/event-1-process-creation/renamed-binary.json"].startswith("slug already used")
    assert "schema/template.schema.json" not in reasons


@pytest.mark.parametrize("status", [404, 401, 403, 500])
def test_an_unreadable_repo_says_why(fake_github, status):
    fake_github({}, status=status)
    with pytest.raises(template_repos.FetchProblem):
        _run(template_repos.fetch_repo_templates("socfortress/CoPilot-Playbook-Templates", "main", None))


def test_a_repo_name_is_checked_before_github_is_asked():
    with pytest.raises(template_repos.FetchProblem):
        _run(template_repos.fetch_repo_templates("not a repo", "main", None))


@pytest.fixture
def cache(monkeypatch):
    c = template_repos.template_repo_cache
    c.reset()
    yield c
    c.reset()


def _refresh_with(monkeypatch, fake_github, socfortress, customer, pointers):
    def handler(request: httpx.Request) -> httpx.Response:
        repo = (
            "/".join(request.url.path.split("/")[2:4])
            if request.url.host == "api.github.com"
            else "/".join(request.url.path.split("/")[1:3])
        )
        own = customer if repo == "acme/templates" else socfortress
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"tree": [{"type": "blob", "path": p} for p in own]})
        path = request.url.path.split("/", 4)[4]
        return httpx.Response(200, content=own[path]) if path in own else httpx.Response(404)

    monkeypatch.setattr(template_repos, "_transport", httpx.MockTransport(handler))

    async def fake_pointers():
        return pointers

    monkeypatch.setattr(template_repos, "list_pointers", fake_pointers)
    _run(template_repos.template_repo_cache.refresh())


def test_socfortress_repo_replaces_a_built_in_template_by_slug_and_adds_new_ones(monkeypatch, fake_github, cache):
    _refresh_with(
        monkeypatch,
        fake_github,
        {"general/ioc-triage.json": _file(slug="ioc-triage", name="IOC triage v2"), "windows/new-one.json": _file(slug="new-one")},
        {},
        [],
    )
    by_slug = {t["slug"]: t for t in library.deployment_templates()}
    assert len(by_slug) == len(library.STARTER_TEMPLATES) + 1
    assert by_slug["ioc-triage"]["name"] == "IOC triage v2" and by_slug["ioc-triage"]["source"] == "socfortress"
    assert by_slug["new-one"]["path"] == "windows"
    assert by_slug["host-triage"]["source"] == "builtin"
    assert library._template_summary(by_slug["new-one"]).source == "socfortress"


def test_a_customer_repos_templates_are_that_customers_only(monkeypatch, fake_github, cache):
    _refresh_with(
        monkeypatch,
        fake_github,
        {},
        {"mine/acme-only.json": _file(slug="acme-only")},
        [{"customer_code": "acme", "repo": "acme/templates", "branch": "main", "token": None, "enabled": True}],
    )

    async def can_see(user, code, session):
        return code in user.codes

    monkeypatch.setattr(library, "_can_see", can_see)
    acme, other = SimpleNamespace(codes={"acme"}), SimpleNamespace(codes={"beta"})
    ids = lambda user: {library.template_id(t) for t in _run(library.visible_templates(user, None))}  # noqa: E731
    assert "template:custom:acme:acme-only" in ids(acme)
    assert "template:custom:acme:acme-only" not in ids(other)
    detail = _run(library.get_library_item("template:custom:acme:acme-only", acme, None))
    assert detail.customer_code == "acme" and detail.source == "customer" and detail.source_path == "mine"
    with pytest.raises(Exception) as missing:
        _run(library.get_library_item("template:custom:acme:acme-only", other, None))
    assert getattr(missing.value, "status_code", None) == 404


def test_a_source_that_fails_keeps_what_it_had(monkeypatch, fake_github, cache):
    _refresh_with(monkeypatch, fake_github, {"windows/new-one.json": _file(slug="new-one")}, {}, [])
    assert any(t["slug"] == "new-one" for t in cache.socfortress_templates())
    monkeypatch.setattr(template_repos, "_transport", _github({}, status=401))
    _run(cache.refresh())
    status = cache.statuses()[0]
    assert status["ok"] is False and "refused" in status["error"]
    assert any(t["slug"] == "new-one" for t in cache.socfortress_templates())


class _Repo:
    """A GitHub repo whose downloads can fail: ``fail[path]`` holds the statuses (or errors) its next downloads give, the
    last one again and again. ``tree`` replaces the tree API's answer."""

    def __init__(self, monkeypatch, files):
        self.files, self.fail, self.tree, self.calls = dict(files), {}, None, Counter()
        monkeypatch.setattr(template_repos, "_transport", httpx.MockTransport(self._answer))

        async def no_pointers():
            return []

        monkeypatch.setattr(template_repos, "list_pointers", no_pointers)

    def _answer(self, request):
        if request.url.host == "api.github.com":
            tree = {"tree": [{"type": "blob", "path": p} for p in self.files]} if self.tree is None else self.tree
            return httpx.Response(200, json=tree)
        path = request.url.path.split("/", 4)[4]
        self.calls[path] += 1
        if self.fail.get(path):
            answer = self.fail[path][0] if len(self.fail[path]) == 1 else self.fail[path].pop(0)
            if isinstance(answer, Exception):
                raise answer
            if answer != 200:
                return httpx.Response(answer)
        return httpx.Response(200, content=self.files[path])


def _names(cache):
    return {t["slug"]: t["name"] for t in cache.socfortress_templates()}


def test_a_file_that_cant_be_downloaded_keeps_the_version_read_before(monkeypatch, cache):
    repo = _Repo(
        monkeypatch,
        {
            "general/ioc-triage.json": _file(slug="ioc-triage", name="IOC triage v2"),
            "windows/new-one.json": _file(slug="new-one", name="One"),
            "windows/two.json": _file(slug="two", name="Two"),
        },
    )
    _run(cache.refresh())
    before = _names(cache)
    # an hour later two downloads fail; the third file changed
    repo.fail = {"general/ioc-triage.json": [429], "windows/new-one.json": [httpx.ConnectTimeout("slow")]}
    repo.files["windows/two.json"] = _file(slug="two", name="Two, improved")
    _run(cache.refresh())
    assert _names(cache) == {**before, "two": "Two, improved"}
    by_slug = {t["slug"]: t for t in library.deployment_templates()}
    assert by_slug["ioc-triage"]["source"] == "socfortress"  # not the older built-in one
    status = cache.statuses()[0]
    assert status["ok"] is True and status["template_count"] == 3
    reasons = {f["path"]: f["reason"] for f in status["skipped"]}
    assert set(reasons) == set(repo.fail) and "(429)" in reasons["general/ioc-triage.json"]
    assert all("read before is kept" in r for r in reasons.values())
    # a file taken out of the repo still goes
    del repo.files["windows/new-one.json"]
    repo.fail = {}
    _run(cache.refresh())
    assert set(_names(cache)) == {"ioc-triage", "two"} and cache.statuses()[0]["skipped"] == []


def test_a_download_that_fails_once_is_tried_again(monkeypatch, cache):
    repo = _Repo(monkeypatch, {f"windows/{n}.json": _file(slug=n) for n in ("one", "two", "three")})
    repo.fail = {"windows/one.json": [502, 200], "windows/two.json": [httpx.ReadTimeout("slow"), 200], "windows/three.json": [404]}
    _run(cache.refresh())
    assert set(_names(cache)) == {"one", "two"}
    assert repo.calls == {"windows/one.json": 2, "windows/two.json": 2, "windows/three.json": 1}  # a 404 is an answer
    assert cache.statuses()[0]["skipped"] == [{"path": "windows/three.json", "reason": "could not be downloaded (404)"}]


def test_a_read_gives_up_when_nothing_can_be_downloaded(monkeypatch, cache):
    # GitHub limiting CoPilot, or a firewall that lets only its API through: not 100 files with their timeouts, every time
    files = {f"windows/t{i:03d}.json": _file(slug=f"t{i:03d}") for i in range(100)}
    repo = _Repo(monkeypatch, files)
    _run(cache.refresh())
    assert len(_names(cache)) == 100
    repo.calls.clear()
    repo.fail = {path: [429] for path in files}
    _run(cache.refresh())
    assert sum(repo.calls.values()) < template_repos.GIVE_UP_AFTER + template_repos.FETCH_CONCURRENCY
    assert len(_names(cache)) == 100 and len(cache.statuses()[0]["skipped"]) == 100


def test_a_read_that_missed_something_is_done_again_in_minutes_not_an_hour(monkeypatch, cache):
    def stale_after(minutes):
        cache._last_refresh = template_repos._now() - timedelta(minutes=minutes)
        return cache.is_stale

    repo = _Repo(monkeypatch, {"windows/one.json": _file(slug="one")})
    _run(cache.refresh())
    assert not stale_after(59) and stale_after(61)
    repo.fail = {"windows/one.json": [503]}
    _run(cache.refresh())
    assert not stale_after(4) and stale_after(6)
    repo.fail, repo.tree = {}, {"message": "Server Error"}
    _run(cache.refresh())
    assert stale_after(6)
    repo.tree = None
    _run(cache.refresh())
    assert not stale_after(59)
    # a file GitHub says isn't there won't be in five minutes either
    repo.fail = {"windows/one.json": [404]}
    _run(cache.refresh())
    assert set(_names(cache)) == {"one"} and not stale_after(59)


@pytest.mark.parametrize("odd", ["nested", "crash"])
def test_one_odd_file_never_costs_the_others(monkeypatch, cache, odd):
    # A file of 60,000 nested objects raised out of the JSON reader, and the whole repo's templates went with it.
    nested = b'{"schema_version": 1, "slug": "odd", "graph": ' + b'{"a":' * 60_000 + b"1" + b"}" * 60_000 + b"}"
    _Repo(monkeypatch, {"windows/one.json": _file(slug="one"), "windows/odd.json": nested if odd == "nested" else b"crash"})
    if odd == "nested":
        assert parse_template_file(nested) == (None, PROBLEM_NOT_JSON)
    else:
        real = template_repos.parse_template_file

        def parse(raw):
            if raw == b"crash":
                raise KeyError("a bug in a check")
            return real(raw)

        monkeypatch.setattr(template_repos, "parse_template_file", parse)
    _run(cache.refresh())
    status = cache.statuses()[0]
    assert set(_names(cache)) == {"one"} and status["ok"] is True
    assert [f["path"] for f in status["skipped"]] == ["windows/odd.json"]


@pytest.mark.parametrize("answer", [[1], {"message": "Server Error"}, {"tree": "none"}])
def test_an_answer_that_isnt_a_list_of_files_keeps_what_it_had(monkeypatch, cache, answer):
    repo = _Repo(monkeypatch, {"windows/one.json": _file(slug="one")})
    _run(cache.refresh())
    repo.tree = answer
    _run(cache.refresh())
    status = cache.statuses()[0]
    assert set(_names(cache)) == {"one"} and status["ok"] is False and status["template_count"] == 1


def test_a_source_pointed_at_another_repo_never_keeps_the_old_repos_templates(monkeypatch, cache):
    repo = _Repo(monkeypatch, {"windows/one.json": _file(slug="one")})
    _run(cache.refresh())
    monkeypatch.setenv("PLAYBOOK_TEMPLATES_REPO", "socfortress/Another-Repo")
    repo.fail = {"windows/one.json": [503]}
    _run(cache.refresh())
    assert _names(cache) == {}


def test_reading_the_socfortress_repo_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("PLAYBOOK_TEMPLATES_ENABLED", "false")
    assert template_repos.canonical_repo() is None
    monkeypatch.setenv("PLAYBOOK_TEMPLATES_ENABLED", "true")
    assert template_repos.canonical_repo()["repo"] == "socfortress/CoPilot-Playbook-Templates"


def test_a_pointer_never_shows_its_token():
    out = template_repos.redact_pointer({"customer_code": "acme", "repo": "a/b", "branch": "main", "token": "secret", "enabled": True})
    assert out["has_token"] is True and "secret" not in json.dumps(out)


def test_a_file_keeps_what_a_built_in_template_needs_set_up():
    # #1473: a repo copy replaces the built-in by slug, so it must say the same: Shuffle and its apps (the Library's
    # "this customer can't run it" checks) and the values an analyst types in (the alert suggestions).
    for t in library.STARTER_TEMPLATES:
        template, _ = export_template(t["name"], t["description"], t["tags"], t["graph"], needs_entities=t.get("needs_entities") or ())
        template["slug"] = t["slug"]
        back, _ = parse_template_file(json.dumps(template).encode())
        assert bool(back.get("requires_shuffle")) == bool(t.get("requires_shuffle")), t["slug"]
        assert sorted(back.get("requires_shuffle_apps") or []) == sorted(t.get("requires_shuffle_apps") or []), t["slug"]
        assert back.get("needs_entities", []) == list(t.get("needs_entities") or []), t["slug"]


class _FakeMinio:
    """MinIO as miniopy_async answers: an empty listing yields None (found live on the lab, #1473)."""

    def __init__(self):
        self.objects = {}

    async def list_objects(self, bucket, prefix="", recursive=False):
        names = [n for n in sorted(self.objects) if n.startswith(prefix)]
        if not names:
            yield None
        for n in names:
            yield SimpleNamespace(object_name=n)

    async def get_object(self, bucket, name, http):
        data = self.objects[name]

        class _Resp:
            async def read(self):
                return data

            def close(self):
                pass

        return _Resp()

    async def put_object(self, bucket, name, stream, length, content_type=None):
        self.objects[name] = stream.read()

    async def remove_object(self, bucket, name):
        self.objects.pop(name, None)


def test_customer_repo_pointers_are_saved_read_and_deleted_in_minio(monkeypatch):
    fake = _FakeMinio()

    async def _client():
        return fake

    monkeypatch.setattr(template_repos, "_minio", _client)

    async def flow():
        assert await template_repos.list_pointers() == []
        assert await template_repos.get_pointer("acme") is None
        await template_repos.save_pointer("acme", {"repo": "acme/templates", "branch": "main", "token": "secret", "enabled": True})
        fake.objects["custom-repos/notes.txt"] = b"not a pointer"
        pointers = await template_repos.list_pointers()
        got = await template_repos.get_pointer("acme")
        await template_repos.delete_pointer("acme")
        return pointers, got, await template_repos.list_pointers()

    pointers, got, after = _run(flow())
    assert [p["customer_code"] for p in pointers] == ["acme"]
    assert got["repo"] == "acme/templates" and got["token"] == "secret"
    assert "secret" not in json.dumps(template_repos.redact_pointer(got))
    assert after == []
