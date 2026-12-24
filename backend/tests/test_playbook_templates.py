"""#1473: playbook templates as files: the export, reading a file, the GitHub template repos and the Library's merge.

No network (GitHub is an ``httpx.MockTransport``), no database, no MinIO (the customer repo pointers are stubbed)."""
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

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
