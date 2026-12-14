"""The SOCFortress Wazuh rule packs (#1447): verifying a release, storing it, and each pack against the manager.

No network, no MinIO, no Wazuh: GitHub is an httpx.MockTransport, MinIO a dict, the manager an ``Inventory``.

``fixtures/wazuh_rule_packs/release_tool_{early,later}.json`` are two releases the real Wazuh-Rules release tool
(``tools/release.py``) built and signed from its own test history repo (``tests/test_release.py:history_repo``), with a
throwaway key whose public half is ``release_tool_keys.json`` (its private half was never kept). They pin the contract:
what that tool writes, this CoPilot verifies and reads. Build them again with that tool when the format changes.
"""

import asyncio
import base64
import hashlib
import json
from datetime import datetime
from datetime import timezone
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.hazmat.primitives.serialization import PublicFormat

from app.notifications.schema.events import EntityType
from app.notifications.schema.notifications import DISPATCH_TRIGGERS
from app.notifications.schema.notifications import INTERNAL_ONLY_ROUTE_TRIGGERS
from app.notifications.schema.notifications import INTERNAL_TRIGGERS
from app.notifications.schema.notifications import NotificationSeverity
from app.signed_release import parse_trusted_key
from app.wazuh_rule_packs.domain.bundle import BUNDLE_FORMAT
from app.wazuh_rule_packs.domain.bundle import BundleRefused
from app.wazuh_rule_packs.domain.bundle import verify_bundle
from app.wazuh_rule_packs.domain.classify import Inventory
from app.wazuh_rule_packs.domain.classify import ManagerFile
from app.wazuh_rule_packs.domain.classify import changed_packs
from app.wazuh_rule_packs.domain.classify import classify
from app.wazuh_rule_packs.schema.packs import FileState
from app.wazuh_rule_packs.schema.packs import PackState
from app.wazuh_rule_packs.schema.packs import SyncOutcome
from app.wazuh_rule_packs.services import store
from app.wazuh_rule_packs.services import sync

FIXTURES = Path(__file__).parent / "fixtures" / "wazuh_rule_packs"
EARLY = (FIXTURES / "release_tool_early.json").read_bytes()
LATER = (FIXTURES / "release_tool_later.json").read_bytes()
TOOL_KEYS = [parse_trusted_key(entry) for entry in json.loads((FIXTURES / "release_tool_keys.json").read_text())["keys"]]
MOMENT = datetime(2026, 12, 14, tzinfo=timezone.utc)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def lf_hash(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def parts(raw: bytes):
    bundle = json.loads(raw)
    return json.loads(base64.b64decode(bundle["manifest"])), {n: base64.b64decode(v) for n, v in bundle["files"].items()}


class Signer:
    """A key of the test's own, to sign manifests the fixtures don't hold."""

    def __init__(self, key_id: str = "copilot-unit-test", not_after: str = None):
        self.private = Ed25519PrivateKey.generate()
        self.key_id = key_id
        entry = {"key_id": key_id, "public_key": b64(self.private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))}
        if not_after:
            entry["not_after"] = not_after
        self.entry = entry
        self.trusted = parse_trusted_key(entry)

    def bundle(self, manifest: dict, files: dict, key_id: str = None) -> bytes:
        manifest_bytes = canonical(dict(manifest, key_id=key_id or self.key_id))
        return json.dumps(
            {
                "bundle_format": BUNDLE_FORMAT,
                "manifest": b64(manifest_bytes),
                "signature": b64(self.private.sign(manifest_bytes)),
                "files": {name: b64(content) for name, content in files.items()},
            },
        ).encode()


# --------------------------------------------------------------------------------------------------------------------
# What the release tool writes, CoPilot reads
# --------------------------------------------------------------------------------------------------------------------


def test_the_release_tools_bundles_verify_and_read():
    early = verify_bundle(EARLY, TOOL_KEYS, MOMENT)
    later = verify_bundle(LATER, TOOL_KEYS, MOMENT)
    assert (early.sequence, later.sequence) == (4, 9)
    assert {p.id for p in later.manifest.packs} == {"pack-a", "pack-b"}
    assert later.file("210-b.xml").replaces[0].name == "200-b.xml"
    assert later.file("b_decoders.xml").dir == "etc/decoders"
    assert [r.name for r in later.manifest.removed] == ["old.xml"]
    # every earlier content of a file is listed as such
    assert lf_hash(early.files["100-a.xml"]) in later.file("100-a.xml").previous
    assert changed_packs(later.manifest, early.sequence) == ["pack-a"]


def test_the_first_release_is_a_baseline():
    assert changed_packs(verify_bundle(LATER, TOOL_KEYS, MOMENT).manifest, None) == []


# --------------------------------------------------------------------------------------------------------------------
# Refusals
# --------------------------------------------------------------------------------------------------------------------


def refused(raw: bytes, keys) -> str:
    with pytest.raises(BundleRefused) as e:
        verify_bundle(raw, keys, MOMENT)
    return e.value.message


def test_a_changed_file_is_refused():
    bundle = json.loads(LATER)
    content = base64.b64decode(bundle["files"]["100-a.xml"])
    bundle["files"]["100-a.xml"] = b64(content.replace(b"level=", b"level =", 1))
    assert "is not the file the signed manifest names" in refused(json.dumps(bundle).encode(), TOOL_KEYS)


@pytest.mark.parametrize("change", ["extra", "missing"])
def test_files_must_be_exactly_the_manifests(change):
    bundle = json.loads(LATER)
    if change == "extra":
        bundle["files"]["planted.xml"] = b64(b"<group/>")
    else:
        del bundle["files"]["b_decoders.xml"]
    assert "not exactly the files" in refused(json.dumps(bundle).encode(), TOOL_KEYS)


def test_another_keys_signature_is_refused():
    manifest, files = parts(LATER)
    stranger = Signer("stranger")
    message = refused(stranger.bundle(manifest, files), TOOL_KEYS)
    assert "doesn't verify with a release key this CoPilot trusts (copilot-test-fixture)" in message


def test_an_expired_key_is_named():
    signer = Signer("old-key", not_after="2026-01-01T00:00:00Z")
    manifest, files = parts(LATER)
    assert "stopped trusting on 2026-01-01T00:00:00Z" in refused(signer.bundle(manifest, files), [signer.trusted])


def test_the_manifest_must_name_the_key_that_signed_it():
    signer = Signer()
    manifest, files = parts(LATER)
    assert "names release key someone-else" in refused(signer.bundle(manifest, files, key_id="someone-else"), [signer.trusted])


def test_the_signature_is_checked_before_the_manifest_is_read():
    signer = Signer()
    bundle = json.loads(signer.bundle(*parts(LATER)))
    bundle["manifest"] = b64(b'{"format": "not even close"')
    assert "doesn't verify" in refused(json.dumps(bundle).encode(), [signer.trusted])


@pytest.mark.parametrize(
    "mutate, words",
    [
        (lambda m: m.update(format="socfortress-wazuh-rules/2"), "at format"),
        (lambda m: m["files"][0].update(name="../../etc/ossec.conf"), "at files.0.name"),
        (lambda m: m["files"][0].update(dir="etc/lists"), "at files.0.dir"),
        (lambda m: m["packs"][0].update(title="x" * 300), "at packs.0.title"),
        (lambda m: m.update(sequence="9"), "at sequence"),
    ],
)
def test_a_signed_manifest_outside_its_format_is_refused(mutate, words):
    signer = Signer()
    manifest, files = parts(LATER)
    mutate(manifest)
    assert words in refused(signer.bundle(manifest, files), [signer.trusted])


def test_a_pack_listing_another_packs_file_is_refused():
    signer = Signer()
    manifest, files = parts(LATER)
    pack_b = next(p for p in manifest["packs"] if p["id"] == "pack-b")
    pack_b["files"].append("100-a.xml")
    assert "isn't one of its files" in refused(signer.bundle(manifest, files), [signer.trusted])


def test_a_repeated_key_in_the_manifest_is_refused():
    signer = Signer()
    manifest, files = parts(LATER)
    text = canonical(dict(manifest, key_id=signer.key_id)).decode()
    doubled = text.replace('"channel":"stable"', '"channel":"stable","channel":"stable"').encode()
    bundle = {
        "bundle_format": BUNDLE_FORMAT,
        "manifest": b64(doubled),
        "signature": b64(signer.private.sign(doubled)),
        "files": {n: b64(c) for n, c in files.items()},
    }
    assert "canonical JSON" in refused(json.dumps(bundle).encode(), [signer.trusted])


def test_not_a_bundle():
    assert "not JSON" in refused(b"\x00not json", TOOL_KEYS)
    assert "is not a socfortress-wazuh-rules-bundle/1 bundle" in refused(b'{"bundle_format": "x"}', TOOL_KEYS)


# --------------------------------------------------------------------------------------------------------------------
# Each pack against the manager
# --------------------------------------------------------------------------------------------------------------------

LATER_RELEASE = verify_bundle(LATER, TOOL_KEYS, MOMENT)
EARLY_RELEASE = verify_bundle(EARLY, TOOL_KEYS, MOMENT)


def on_manager(*entries, disabled=()):
    files = {}
    for directory, name, content in entries:
        sha = None if content is None else (content if isinstance(content, str) else lf_hash(content))
        files[(directory, name)] = ManagerFile(name=name, dir=directory, sha256_lf=sha)
    return Inventory(files=files, disabled_rule_ids=frozenset(disabled))


def states(result):
    return {p.id: (p.state, {f.name: (f.state, f.reason, f.installed_as) for f in p.files}) for p in result.packs}


def test_nothing_installed():
    result = classify(LATER_RELEASE.manifest, on_manager(), {})
    assert {p.id: p.state for p in result.packs} == {"pack-a": PackState.NOT_INSTALLED, "pack-b": PackState.NOT_INSTALLED}
    assert result.counts.not_installed == 2 and result.local_files == [] and result.retired == []


def test_current_outdated_and_a_crlf_copy():
    later = LATER_RELEASE.files
    inventory = on_manager(
        ("etc/rules", "100-a.xml", EARLY_RELEASE.files["100-a.xml"]),
        ("etc/rules", "210-b.xml", later["210-b.xml"].replace(b"\r\n", b"\n")),
        ("etc/decoders", "b_decoders.xml", later["b_decoders.xml"].replace(b"\n", b"\r\n")),
    )
    result = classify(LATER_RELEASE.manifest, inventory, {}, previous_sequence=4)
    found = states(result)
    assert found["pack-a"] == (PackState.UPDATE_AVAILABLE, {"100-a.xml": (FileState.OUTDATED, None, None)})
    assert found["pack-b"][0] == PackState.UP_TO_DATE
    assert result.counts.update_available == 1 and result.counts.up_to_date == 1
    assert next(p for p in result.packs if p.id == "pack-a").changed_since_previous


def test_an_edit_on_the_manager_and_a_disabled_rule():
    rule_ids = LATER_RELEASE.file("100-a.xml").rule_ids
    edited = on_manager(("etc/rules", "100-a.xml", b"<group name='mine'/>\n"))
    assert states(classify(LATER_RELEASE.manifest, edited, {}))["pack-a"] == (
        PackState.CHANGED_HERE,
        {"100-a.xml": (FileState.CHANGED_HERE, "edited", None)},
    )
    disabled = on_manager(("etc/rules", "100-a.xml", b"<group name='mine'/>\n"), disabled=[rule_ids[0]])
    pack = next(p for p in classify(LATER_RELEASE.manifest, disabled, {}).packs if p.id == "pack-a")
    assert (pack.files[0].reason, pack.files[0].disabled_rules) == ("rules_disabled", [rule_ids[0]])


def test_the_disabled_rules_read_without_their_table(monkeypatch):
    """A ``disabledrule`` that can't be read (here: no such table, as on every database Alembic made before migration
    ``d1462a0b1c2d``) reads as no rule disabled, never as a failed read of the manager (it made the whole packs page a
    500)."""
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.connectors.wazuh_manager.models.rules import DisabledRule
    from app.wazuh_rule_packs.services import inventory

    async def run():
        engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
        monkeypatch.setattr(inventory, "AsyncSessionLocal", sessionmaker(engine, class_=AsyncSession, expire_on_commit=False))
        without_table = await inventory._disabled_rule_ids()
        async with engine.begin() as conn:
            await conn.run_sync(DisabledRule.__table__.create)
        async with AsyncSession(engine) as session:
            for rule_id in ("100620", " 100621 ", "not-a-rule"):
                session.add(
                    DisabledRule(
                        rule_id=rule_id,
                        previous_level="5",
                        new_level="1",
                        reason_for_disabling="noisy",
                        length_of_time="1",
                        disabled_by="admin",
                    ),
                )
            await session.commit()
        with_rows = await inventory._disabled_rule_ids()
        await engine.dispose()
        return without_table, with_rows

    assert asyncio.run(run()) == (frozenset(), frozenset({100620, 100621}))


def test_a_file_under_its_earlier_name():
    content = LATER_RELEASE.files["210-b.xml"]
    renamed = on_manager(("etc/rules", "200-b.xml", content), ("etc/decoders", "b_decoders.xml", LATER_RELEASE.files["b_decoders.xml"]))
    pack = next(p for p in classify(LATER_RELEASE.manifest, renamed, {}).packs if p.id == "pack-b")
    assert pack.state == PackState.UPDATE_AVAILABLE
    assert (pack.files[0].state, pack.files[0].installed_as) == (FileState.RENAMED, "200-b.xml")
    # the earlier name with content no release had is an edit, under that name
    edited = on_manager(("etc/rules", "200-b.xml", b"<group name='mine'/>\n"))
    pack = next(p for p in classify(LATER_RELEASE.manifest, edited, {}).packs if p.id == "pack-b")
    assert (pack.files[0].state, pack.files[0].reason, pack.files[0].installed_as) == (FileState.CHANGED_HERE, "edited", "200-b.xml")


def test_an_earlier_name_beside_the_new_one_is_a_warning():
    content = LATER_RELEASE.files["210-b.xml"]
    both = on_manager(("etc/rules", "200-b.xml", content), ("etc/rules", "210-b.xml", content))
    pack = next(p for p in classify(LATER_RELEASE.manifest, both, {}).packs if p.id == "pack-b")
    assert pack.files[0].leftovers == ["200-b.xml"]
    assert "200-b.xml is still on the manager beside 210-b.xml" in pack.warnings[0]


def test_unreadable_retired_and_local_files():
    removed = LATER_RELEASE.manifest.removed[0]
    inventory = on_manager(
        ("etc/rules", "100-a.xml", None),
        ("etc/rules", "old.xml", removed.sha256_lf[0]),
        ("etc/rules", "local_rules.xml", None),
        ("etc/decoders", "local_decoder.xml", None),
    )
    result = classify(LATER_RELEASE.manifest, inventory, {})
    assert states(result)["pack-a"] == (PackState.UNKNOWN, {"100-a.xml": (FileState.UNKNOWN, "unreadable", None)})
    assert [(r.name, r.released_content) for r in result.retired] == [("old.xml", True)]
    assert [(f.dir, f.name) for f in result.local_files] == [("etc/decoders", "local_decoder.xml"), ("etc/rules", "local_rules.xml")]


def test_a_dismissed_update_lasts_until_the_pack_changes_again():
    inventory = on_manager(("etc/rules", "100-a.xml", EARLY_RELEASE.files["100-a.xml"]))
    pack_a = LATER_RELEASE.pack("pack-a")
    now = classify(LATER_RELEASE.manifest, inventory, {"pack-a": pack_a.changed_in})
    assert next(p for p in now.packs if p.id == "pack-a").ignored and now.counts.update_available == 0
    later = classify(LATER_RELEASE.manifest, inventory, {"pack-a": pack_a.changed_in - 1})
    assert later.counts.update_available == 1


def test_the_sysmon_health_rules_are_left_to_their_own_feature():
    signer = Signer()
    manifest, files = parts(LATER)
    content = b"<group name='sysmon_health'/>\n"
    files["sysmon_sensor_health_rules.xml"] = content
    manifest["files"].append(
        dict(
            manifest["files"][0],
            name="sysmon_sensor_health_rules.xml",
            path="Pack A/sysmon_sensor_health_rules.xml",
            sha256=hashlib.sha256(content).hexdigest(),
            sha256_lf=lf_hash(content),
            size=len(content),
            previous=[],
            replaces=[],
        ),
    )
    next(p for p in manifest["packs"] if p["id"] == "pack-a")["files"].append("sysmon_sensor_health_rules.xml")
    release = verify_bundle(signer.bundle(manifest, files), [signer.trusted], MOMENT)
    current = on_manager(("etc/rules", "100-a.xml", release.files["100-a.xml"]), ("etc/rules", "sysmon_sensor_health_rules.xml", b"other"))
    pack = next(p for p in classify(release.manifest, current, {}).packs if p.id == "pack-a")
    assert pack.state == PackState.UP_TO_DATE
    assert pack.files[1].state == FileState.OWNED_ELSEWHERE


# --------------------------------------------------------------------------------------------------------------------
# The hourly check
# --------------------------------------------------------------------------------------------------------------------


class GitHub:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def handler(self, request):
        self.requests.append(request)
        return self.answers.pop(0)

    @property
    def transport(self):
        return httpx.MockTransport(self.handler)


@pytest.fixture
def minio(monkeypatch):
    objects = {}

    async def read_object(name):
        return objects.get(name)

    async def write_object(name, content, content_type="application/json"):
        objects[name] = content

    async def delete_object(name):
        objects.pop(name, None)

    monkeypatch.setattr(store, "read_object", read_object)
    monkeypatch.setattr(store, "write_object", write_object)
    monkeypatch.setattr(store, "delete_object", delete_object)
    return objects


@pytest.fixture
def trusted(monkeypatch, tmp_path):
    def trust(*entries):
        path = tmp_path / "keys.json"
        path.write_text(json.dumps({"keys": list(entries)}))
        monkeypatch.setattr(sync, "TRUSTED_KEYS_FILE", path)

    trust(*json.loads((FIXTURES / "release_tool_keys.json").read_text())["keys"])
    monkeypatch.delenv("WAZUH_RULE_PACKS_SYNC", raising=False)
    monkeypatch.delenv("SOCFORTRESS_WAZUH_RULES_URL", raising=False)
    return trust


@pytest.fixture
def sent(monkeypatch):
    from app.notifications.services import emit as emit_module

    events = []
    monkeypatch.setattr(emit_module, "emit", events.append)
    return events


def check(github, trigger="scheduled"):
    return asyncio.run(sync.run_sync(trigger=trigger, transport=github.transport))


def test_off_fetches_nothing(minio, trusted, monkeypatch):
    monkeypatch.setenv("WAZUH_RULE_PACKS_SYNC", "off")
    github = GitHub()
    assert check(github).outcome == SyncOutcome.OFF and github.requests == []


def test_no_trusted_key_fetches_nothing(minio, trusted):
    trusted()
    github = GitHub()
    assert check(github).outcome == SyncOutcome.NOT_CONFIGURED and github.requests == []


def test_the_shipped_trust_list_holds_the_socfortress_release_key():
    """The public half of Wazuh-Rules' release signing key, as in its tools/release-keys.json (the private half lives
    only in that repository's release environment). Rotation adds the next key here, and there, before the old one
    expires."""
    data = json.loads(sync.TRUSTED_KEYS_FILE.read_text())
    assert [k["key_id"] for k in data["keys"]] == ["wazuh-rules-release-2026-12"]
    entry = data["keys"][0]
    assert len(base64.b64decode(entry["public_key"], validate=True)) == 32
    assert entry["not_after"] == "2028-12-31T23:59:59Z"
    assert [k.key_id for k in sync.load_trusted_keys()] == ["wazuh-rules-release-2026-12"]


def test_a_first_release_is_stored_without_news(minio, trusted, sent, audit_rows):
    github = GitHub(httpx.Response(200, content=EARLY, headers={"ETag": '"early"'}))
    result = check(github)
    assert (result.outcome, result.sequence) == (SyncOutcome.STORED, 4)
    assert github.requests[0].url == sync.DEFAULT_URL and "If-None-Match" not in github.requests[0].headers
    state = asyncio.run(store.read_state())
    assert (state.sequence, state.etag, state.previous_sequence, state.changed_packs) == (4, '"early"', None, [])
    assert minio[store.bundle_object(state.bundle_sha256)] == EARLY
    assert sent == []
    assert [(r.action, r.result) for r in audit_rows] == [("wazuh_rules.release_sync", "success")]


def test_then_a_304_and_then_a_newer_release_with_news(minio, trusted, sent):
    check(GitHub(httpx.Response(200, content=EARLY, headers={"ETag": '"early"'})))
    github = GitHub(httpx.Response(304))
    assert check(github).outcome == SyncOutcome.UP_TO_DATE
    assert github.requests[0].headers["If-None-Match"] == '"early"'
    result = check(GitHub(httpx.Response(200, content=LATER, headers={"ETag": '"later"'})))
    assert (result.outcome, result.sequence) == (SyncOutcome.STORED, 9)
    state = asyncio.run(store.read_state())
    assert (state.previous_sequence, state.changed_packs) == (4, ["pack-a"])
    # the replaced release's bundle is gone; one release is kept
    assert [name for name in minio if name.startswith("release/bundle-")] == [store.bundle_object(state.bundle_sha256)]
    [event] = sent
    assert (event.dedupe_key, event.entity_type, event.entity_id, event.customer_code) == (
        "wazuh_rule_packs:9",
        EntityType.WAZUH_RULES_RELEASE,
        9,
        None,
    )
    assert event.context["wazuh_rules"]["changed_packs"] == [{"id": "pack-a", "title": LATER_RELEASE.pack("pack-a").title}]


def test_an_earlier_release_never_replaces_a_later_one(minio, trusted, sent, audit_rows):
    check(GitHub(httpx.Response(200, content=LATER)))
    result = check(GitHub(httpx.Response(200, content=EARLY)))
    assert result.outcome == SyncOutcome.OLDER
    assert asyncio.run(store.read_state()).sequence == 9
    assert audit_rows[-1].result == "failure"


def test_the_same_number_with_other_content_is_a_conflict(minio, trusted):
    signer = Signer()
    trusted(*json.loads((FIXTURES / "release_tool_keys.json").read_text())["keys"], signer.entry)
    check(GitHub(httpx.Response(200, content=LATER)))
    manifest, files = parts(LATER)
    manifest["wazuh_tested"] = ["4.99.0"]
    result = check(GitHub(httpx.Response(200, content=signer.bundle(manifest, files))))
    assert result.outcome == SyncOutcome.CONFLICT
    assert asyncio.run(store.read_state()).key_id == "copilot-test-fixture"


def test_a_tampered_release_is_refused_and_nothing_is_stored(minio, trusted, audit_rows):
    bundle = json.loads(LATER)
    bundle["files"]["100-a.xml"] = b64(b"<group name='planted'/>")
    result = check(GitHub(httpx.Response(200, content=json.dumps(bundle).encode())))
    assert result.outcome == SyncOutcome.VERIFICATION_FAILED
    assert asyncio.run(store.read_state()) is None
    assert audit_rows[-1].result == "failure"


@pytest.mark.parametrize(
    "answer, outcome",
    [
        (httpx.Response(404), SyncOutcome.NOT_PUBLISHED),
        (httpx.Response(500), SyncOutcome.HTTP_ERROR),
        (httpx.Response(302, headers={"Location": "https://elsewhere.example/bundle.json"}), SyncOutcome.REDIRECT_REFUSED),
        (httpx.Response(200, stream=httpx.ByteStream(b"x" * 10), headers={"Content-Length": str(17 * 1024 * 1024)}), SyncOutcome.TOO_LARGE),
        (httpx.Response(200, stream=httpx.ByteStream(EARLY), headers={"Content-Encoding": "gzip"}), SyncOutcome.HTTP_ERROR),
    ],
)
def test_unusable_answers(minio, trusted, answer, outcome):
    assert check(GitHub(answer)).outcome == outcome
    assert asyncio.run(store.read_state()) is None
    assert asyncio.run(store.read_last_check()).outcome == outcome


def test_only_an_https_url(minio, trusted, monkeypatch):
    monkeypatch.setenv("SOCFORTRESS_WAZUH_RULES_URL", "http://example.com/bundle.json")
    github = GitHub()
    assert check(github).outcome == SyncOutcome.INVALID_URL and github.requests == []


def test_an_upload_is_checked_like_a_fetch(minio, trusted, sent, audit_rows):
    class Admin:
        id, username = 1, "admin"

    stored = asyncio.run(sync.upload_release(EARLY, Admin()))
    assert (stored.outcome, asyncio.run(store.read_state()).uploaded_by) == (SyncOutcome.STORED, "admin")
    assert asyncio.run(sync.upload_release(EARLY, Admin())).outcome == SyncOutcome.UP_TO_DATE
    assert asyncio.run(sync.upload_release(b"junk", Admin())).outcome == SyncOutcome.VERIFICATION_FAILED
    assert [r.actor_username for r in audit_rows] == ["admin", "admin", "admin"]


# --------------------------------------------------------------------------------------------------------------------
# The notification and the routes
# --------------------------------------------------------------------------------------------------------------------


def test_the_trigger_is_the_socs_alone():
    assert "wazuh_rule_pack_released" in INTERNAL_TRIGGERS
    assert "wazuh_rule_pack_released" in INTERNAL_ONLY_ROUTE_TRIGGERS
    assert "wazuh_rule_pack_released" in DISPATCH_TRIGGERS


def test_the_event_and_its_default_body():
    from app.notifications.services.event_builders import wazuh_rules_sample_event
    from app.notifications.services.notifications import _format_default_body_core
    from app.notifications.services.payload_v1 import v1_envelope
    from app.notifications.services.templates import sample_event

    event = wazuh_rules_sample_event()
    assert (event.severity, event.entity_type, event.customer_code) == (NotificationSeverity.LOW, EntityType.WAZUH_RULES_RELEASE, None)
    body = _format_default_body_core(event)
    assert "release 742 changed 2 packs" in body and "- Windows Sysmon (`windows-sysmon`)" in body
    assert "Nothing changes on the Wazuh manager" in body
    envelope = v1_envelope(event, None)
    assert envelope["ai_report"] is None and envelope["wazuh_rules"]["sequence"] == 742
    assert sample_event("wazuh_rule_pack_released", None).entity_type == EntityType.WAZUH_RULES_RELEASE


def test_every_route_is_an_admins_and_writes_refuse_the_talon_service_account():
    from app.connectors.talon.services.talon_service_account import (
        refuse_talon_service_account_dependency,
    )
    from app.wazuh_rule_packs.routes.wazuh_rule_packs import admin_only
    from app.wazuh_rule_packs.routes.wazuh_rule_packs import wazuh_rule_packs_router

    assert len(wazuh_rule_packs_router.routes) == 12
    for route in wazuh_rule_packs_router.routes:
        dependencies = [d.dependency for d in route.dependencies]
        assert admin_only in dependencies, route.path
        writes = route.methods != {"GET"}
        assert (refuse_talon_service_account_dependency in dependencies) == writes, route.path


def test_the_job_is_registered_and_admin_only():
    from app.schedulers.routes.scheduler import ADMIN_ONLY_JOBS
    from app.schedulers.scheduler import get_function_by_name

    assert "sync_wazuh_rule_packs" in ADMIN_ONLY_JOBS
    assert get_function_by_name("sync_wazuh_rule_packs").__name__ == "sync_wazuh_rule_packs"
