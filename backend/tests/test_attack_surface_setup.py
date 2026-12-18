"""External attack surface setup (#1468): the real router on a real in-memory database.

Pinned here:
- admins change a customer's setup, by the token *and* the database role; analysts and responders read
  their own customers'; a portal user never, and the Talon service account never changes anything;
- a customer is scanned only with its switch on, an approval confirmed and the deployment's switch on.
  The confirmation names the text's current version, is recorded with who and when, and goes when
  scanning is switched off; a newer text stops no scan;
- every change is audited in its own transaction, and one that changes nothing writes nothing;
- a stale save is refused; another customer's seed or exclusion is the same 404 as a missing one;
- an import adds only what its source still says, under the caller's customer, and says what became of
  each item; what outside services answer never holds up or undoes a change;
- whose space overlaps is never said, and only a caller who sees every customer hears that it does.
"""

import asyncio
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import delete
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import OperationalError

from app.attack_surface.models.attack_surface import AttackSurfaceExclusion
from app.attack_surface.models.attack_surface import AttackSurfaceGlobal
from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.routes.attack_surface import attack_surface_router
from app.attack_surface.services import common
from app.attack_surface.services import exclusions
from app.attack_surface.services import hints
from app.attack_surface.services import lookups
from app.attack_surface.services import seeds
from app.attack_surface.services import settings
from app.attack_surface.utils import addresses
from app.attack_surface.utils import names
from app.connectors.talon.services.talon_service_account import REFUSED
from app.customer_knowledge.services import business
from app.customer_knowledge.services import domains
from app.customer_waf.services.crypto import WafTokenUndecryptableError
from app.customer_waf.utils.universal import WafRequestError
from app.db.universal_models import CustomerKnowledgeItem
from app.db.universal_models import CustomerWafInstance
from app.time_utils import now_utc
from app.time_utils import to_naive_utc
from tests.attack_surface_support import OTHER_TENANT
from tests.attack_surface_support import TENANT
from tests.attack_surface_support import Internet
from tests.attack_surface_support import arin
from tests.attack_surface_support import entra
from tests.attack_surface_support import network_answer
from tests.attack_surface_support import no_tenant_answer
from tests.attack_surface_support import run
from tests.attack_surface_support import saved
from tests.attack_surface_support import site
from tests.attack_surface_support import tenant_answer

ON = {"enabled": True, "acknowledge_text_version": settings.APPROVAL_TEXT_VERSION}
SEED = {"kind": "domain", "value": "example.com"}
EXCLUSION = {"kind": "name", "target": "www.example.com", "reason": "fragile"}

READS = {
    ("GET", "/global"),
    ("GET", "/{customer_code}/settings"),
    ("GET", "/{customer_code}/seeds"),
    ("GET", "/{customer_code}/exclusions"),
}
CHANGES = {
    ("PUT", "/global"): {"scanning_enabled": False},
    ("PUT", "/{customer_code}/settings"): saved(**ON),
    ("POST", "/{customer_code}/seeds"): SEED,
    ("GET", "/{customer_code}/seeds/suggestions"): None,
    ("POST", "/{customer_code}/seeds/import"): {"items": [{"source": "knowledge", "source_ref": "1", "value": "example.com"}]},
    ("POST", "/{customer_code}/seeds/{seed_id}/check"): None,
    ("DELETE", "/{customer_code}/seeds/{seed_id}"): None,
    ("POST", "/{customer_code}/exclusions"): EXCLUSION,
    ("DELETE", "/{customer_code}/exclusions/{exclusion_id}"): None,
}


def path_for(template: str, code: str = "ACME") -> str:
    return template.format(customer_code=code, seed_id=1, exclusion_id=1)


# --- who may ----------------------------------------------------------------------------------------


def test_every_route_is_a_read_or_a_change():
    routes = {(method, route.path) for route in attack_surface_router.routes for method in route.methods}
    assert routes == READS | set(CHANGES)


def test_only_an_admin_changes_anything(monkeypatch):
    async def scenario(world):
        await world.waf("edge", [site("1", "www.example.com")])
        await world.db.add(AttackSurfaceSeed(customer_code="ACME", kind="domain", value="example.org", source="manual"))
        before = await world.written()
        refusals = {
            None: (401, None),
            "portal": (403, None),
            "ana": (403, None),
            "rita": (403, None),
            "demoted": (403, common.ADMIN_ONLY),
            "talon-analyst": (403, REFUSED),
        }
        for (method, template), body in CHANGES.items():
            for who, (status, message) in refusals.items():
                response = await world.call(method, path_for(template), body, who)
                assert response.status_code == status, (method, template, who, response.text)
                if message:
                    assert response.json()["message"] == message
        assert await world.written() == before
        assert world.internet.asked == [] and world.wafs_asked == []

    run(scenario, monkeypatch)


def test_soc_users_read_their_own_customers(monkeypatch):
    async def scenario(world):
        for method, template in READS:
            own, other = path_for(template), path_for(template, "GLOBEX")
            for who in ("ana", "rita", "demoted"):
                assert (await world.call(method, own, who=who)).status_code == 200, (template, who)
                if other != own:
                    assert (await world.call(method, other, who=who)).status_code == 403, (template, who)
            for who in ("admin", "talon-analyst"):
                assert (await world.call(method, other, who=who)).status_code == 200, (template, who)
            assert (await world.call(method, own, who="portal")).status_code == 403, template
            assert (await world.call(method, own, who=None)).status_code == 401, template

    run(scenario, monkeypatch)


def test_a_customer_that_doesn_t_exist_is_a_404(monkeypatch):
    async def scenario(world):
        for method, template in [*READS, *CHANGES]:
            if "customer_code" in template:
                await world.refused(404, "Customer not found", method, path_for(template, "NOBODY"), CHANGES.get((method, template)))

    run(scenario, monkeypatch)


# --- settings ---------------------------------------------------------------------------------------


def test_a_customer_nobody_set_up_is_off_with_the_defaults(monkeypatch):
    monkeypatch.delenv("EASM_RUNNER_TOKEN", raising=False)

    async def scenario(world):
        answer = await world.ok("GET", "/ACME/settings", who="ana")
        assert answer == {
            "success": True,
            "message": "No scan settings saved yet",
            "settings": {
                "customer_code": "ACME",
                "enabled": False,
                "acknowledgement": None,
                "daily_enabled": True,
                "weekly_enabled": True,
                "udp_enabled": False,
                "ssl_enum_ciphers": False,
                "extra_ports": [],
                "max_rate": None,
                "windows": saved()["windows"],
                "version": 0,
                "updated_at": None,
                "updated_by_username": None,
            },
            "approval": {"version": settings.APPROVAL_TEXT_VERSION, "text": settings.APPROVAL_TEXT},
            "needs_acknowledgement": True,
            "blocked_by": ["customer_off"],
            "runner_configured": False,
        }
        monkeypatch.setenv("EASM_RUNNER_TOKEN", "t" * 40)
        assert (await world.ok("GET", "/ACME/settings"))["runner_configured"] is True
        assert await world.db.rows(AttackSurfaceSettings) == []

    run(scenario, monkeypatch)


def test_the_default_windows_are_in_the_customer_s_own_time_zone(monkeypatch):
    profile = {"time_zone": "Europe/Rome", "week": {}, "always_open": True, "countries": ["IT"]}

    async def scenario(world):
        async def zone():
            return (await world.ok("GET", "/ACME/settings"))["settings"]["windows"]["timezone"]

        await world.fact("business_profile", profile, code="GLOBEX")
        await world.fact("business_profile", profile, status="pending")
        await world.fact("business_profile", profile, expires_at=to_naive_utc(now_utc() - timedelta(minutes=1)))
        assert await zone() == "UTC"
        await world.fact("business_profile", profile)
        assert await zone() == "Europe/Rome"
        # Once saved, the windows are the admin's.
        await world.ok("PUT", "/ACME/settings", saved(udp_enabled=True))
        assert await zone() == "UTC"

    run(scenario, monkeypatch)


def test_switching_on_takes_a_confirmed_approval(monkeypatch):
    async def scenario(world):
        put = ("PUT", "/ACME/settings")
        await world.refused(422, settings.NOT_CONFIRMED, *put, saved(enabled=True))
        for version in (0, settings.APPROVAL_TEXT_VERSION + 1):
            await world.refused(409, settings.OTHER_TEXT, *put, saved(enabled=True, acknowledge_text_version=version))
        await world.refused(422, settings.CONFIRMED_WHILE_OFF, *put, saved(acknowledge_text_version=settings.APPROVAL_TEXT_VERSION))

        answer = await world.ok(*put, saved(**ON))
        confirmed = answer["settings"]["acknowledgement"]
        assert (confirmed["text_version"], confirmed["username"]) == (settings.APPROVAL_TEXT_VERSION, "admin")
        assert abs(datetime.fromisoformat(confirmed["at"]) - now_utc()) < timedelta(minutes=1)
        assert (answer["settings"]["version"], answer["blocked_by"], answer["needs_acknowledgement"]) == (1, [], False)

        changed, acknowledged = await world.audit()
        for row in (changed, acknowledged):
            assert (row.actor_user_id, row.actor_username, row.customer_code, row.result) == (1, "admin", "ACME", "success")
            assert (row.entity_type, row.entity_id) == ("attack_surface_settings", "1")
        assert changed.action == "attack_surface.settings_update" and changed.old_value is None
        assert changed.new_value == {key: value for key, value in saved(enabled=True).items() if key != "expected_version"}
        assert acknowledged.action == "attack_surface.approval_acknowledged"
        assert acknowledged.new_value == {"text_version": settings.APPROVAL_TEXT_VERSION}

        # It holds for later saves, whoever makes them, and confirming it again records nothing.
        await world.ok(*put, saved(expected_version=1, udp_enabled=True, enabled=True), who="second")
        again = await world.ok(*put, saved(expected_version=2, udp_enabled=False, **ON), who="second")
        assert again["settings"]["acknowledgement"] == confirmed
        assert [row.action for row in await world.audit()].count("attack_surface.approval_acknowledged") == 1

        # Switching off clears it, so switching on asks again.
        off = await world.ok(*put, saved(expected_version=3))
        assert off["settings"]["acknowledgement"] is None and off["blocked_by"] == ["customer_off"]
        row = (await world.db.rows(AttackSurfaceSettings))[0]
        assert (row.acknowledged_text_version, row.acknowledged_by_user_id, row.acknowledged_by_username, row.acknowledged_at) == (
            None,
        ) * 4
        await world.refused(422, settings.NOT_CONFIRMED, *put, saved(expected_version=4, enabled=True))
        back = await world.ok(*put, saved(expected_version=4, **ON), who="second")
        assert back["settings"]["acknowledgement"]["username"] == "second"

    run(scenario, monkeypatch)


def test_a_newer_approval_text_stops_no_scan_and_is_asked_for_again(monkeypatch):
    async def scenario(world):
        put = ("PUT", "/ACME/settings")
        first = await world.ok(*put, saved(**ON))
        newer = settings.APPROVAL_TEXT_VERSION + 1
        monkeypatch.setattr(settings, "APPROVAL_TEXT_VERSION", newer)
        answer = await world.ok("GET", "/ACME/settings")
        assert (answer["needs_acknowledgement"], answer["blocked_by"]) == (True, [])
        # A save that doesn't confirm it keeps the record of what was confirmed.
        kept = await world.ok(*put, saved(expected_version=1, enabled=True, udp_enabled=True))
        assert kept["settings"]["acknowledgement"] == first["settings"]["acknowledgement"] and kept["needs_acknowledgement"] is True
        confirmed = await world.ok(
            *put,
            saved(expected_version=2, enabled=True, udp_enabled=True, acknowledge_text_version=newer),
            who="second",
        )
        assert confirmed["settings"]["acknowledgement"]["username"] == "second" and confirmed["needs_acknowledgement"] is False
        # Only the confirmation changed, so only it is audited.
        assert [row.action for row in await world.audit()][-2:] == [
            "attack_surface.settings_update",
            "attack_surface.approval_acknowledged",
        ]
        assert len(await world.audit()) == 4

    run(scenario, monkeypatch)


def test_each_approval_text_keeps_its_version():
    """A row's version says what its admin read, so a version's text never changes: add a version."""
    assert {settings.APPROVAL_TEXT_VERSION: settings.APPROVAL_TEXT} == {
        1: "Always seek approval from the end customer before setting up external scanning. Scanning sends probes to every address "
        "and name listed for this customer, on the schedule below, and can take a fragile service down.",
    }


def test_a_stale_save_is_refused_and_an_unchanged_one_writes_nothing(monkeypatch):
    async def scenario(world):
        put = ("PUT", "/ACME/settings")
        await world.refused(409, settings.STALE, *put, saved(expected_version=1, udp_enabled=True))
        unsaved = await world.ok(*put, saved())
        assert (unsaved["message"], unsaved["settings"]["version"]) == ("Nothing changed", 0)
        assert await world.db.rows(AttackSurfaceSettings) == [] and await world.audit() == []

        await world.ok(*put, saved(udp_enabled=True))
        for version in (0, 2):
            await world.refused(409, settings.STALE, *put, saved(expected_version=version))
        before = await world.written()
        assert (await world.ok(*put, saved(expected_version=1, udp_enabled=True), who="second"))["message"] == "Nothing changed"
        assert await world.written() == before

        answer = await world.ok(*put, saved(expected_version=1, extra_ports=[8443]), who="second")
        assert (answer["settings"]["version"], answer["settings"]["updated_by_username"]) == (2, "second")
        last = (await world.audit())[-1]
        assert (last.old_value["extra_ports"], last.new_value["extra_ports"]) == ([], [8443])
        assert (last.old_value["udp_enabled"], last.new_value["udp_enabled"]) == (True, False)
        # One customer's settings are no other's.
        assert (await world.ok("GET", "/GLOBEX/settings"))["settings"]["version"] == 0

    run(scenario, monkeypatch)


def window(**overrides):
    windows = {name: dict(value) if isinstance(value, dict) else value for name, value in saved()["windows"].items()}
    for name, value in overrides.items():
        windows[name] = {**windows[name], **value} if isinstance(value, dict) else value
    return {"windows": windows}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (window(timezone="Mars/Phobos"), f"windows.timezone: {business.BAD_TIME_ZONE}"),
        (window(daily={"start": "22:30"}), "windows.daily.start: a window starts on the hour, such as 22:00"),
        (window(daily={"start": "24:00"}), "windows.daily.start: a window starts on the hour, such as 22:00"),
        (window(daily={"start": "1:00"}), "windows.daily.start: a window starts on the hour, such as 22:00"),
        (window(daily={"hours": 0}), None),
        (window(daily={"hours": 25}), None),
        (window(daily={"hours": 6.5}), None),
        (window(weekly={"hours": 73}), None),
        (window(weekly={"weekday": 7}), None),
        (window(weekly={"days": 2}), None),
        ({"extra_ports": [0]}, None),
        ({"extra_ports": [65536]}, None),
        ({"extra_ports": ["443"]}, None),
        ({"extra_ports": [True]}, None),
        ({"extra_ports": list(range(1, 258))}, None),
        ({"max_rate": 0}, None),
        ({"max_rate": 10**6}, None),
        ({"enabled": "true"}, None),
        ({"enabled": 1}, None),
        ({"expected_version": -1}, None),
        ({"acknowledge_text_version": "1"}, None),
        ({"actor": "someone"}, None),
    ],
)
def test_settings_that_make_no_sense_are_a_422(change, message, monkeypatch):
    async def scenario(world):
        response = await world.call("PUT", "/ACME/settings", saved(**change))
        assert response.status_code == 422, response.text
        if message:
            assert response.json()["message"] == message
        assert await world.db.rows(AttackSurfaceSettings) == []

    run(scenario, monkeypatch)


def test_a_setting_left_out_is_refused_never_reset(monkeypatch):
    async def scenario(world):
        for field in saved():
            body = {name: value for name, value in saved(**ON).items() if name != field}
            response = await world.call("PUT", "/ACME/settings", body)
            assert response.status_code == 422 and response.json()["details"][0]["field"] == field
        assert await world.db.rows(AttackSurfaceSettings) == []

    run(scenario, monkeypatch)


def test_ports_are_kept_once_and_in_order(monkeypatch):
    async def scenario(world):
        answer = await world.ok("PUT", "/ACME/settings", saved(extra_ports=[8443, 22, 8443, 65535, 1], max_rate=100))
        assert (answer["settings"]["extra_ports"], answer["settings"]["max_rate"]) == ([1, 22, 8443, 65535], 100)

    run(scenario, monkeypatch)


# --- who is scanned ---------------------------------------------------------------------------------


def test_a_customer_is_scanned_only_with_both_switches_and_an_approval():
    def row(enabled, version):
        return AttackSurfaceSettings(customer_code="ACME", enabled=enabled, acknowledged_text_version=version, windows={})

    on, off = AttackSurfaceGlobal(scanning_enabled=True), AttackSurfaceGlobal(scanning_enabled=False)
    assert settings.blocked_by(row(True, 1), on) == []
    assert settings.blocked_by(row(True, None), on) == ["not_acknowledged"]
    assert settings.blocked_by(row(False, 1), on) == ["customer_off"]
    assert settings.blocked_by(None, on) == ["customer_off"]
    assert settings.blocked_by(row(True, 1), off) == ["deployment_off"]
    assert settings.blocked_by(row(True, 1), None) == ["deployment_off"]
    assert settings.blocked_by(None, None) == ["customer_off", "deployment_off"]


def test_the_deployment_s_switch_stops_every_customer(monkeypatch):
    async def scenario(world):
        async def blocks():
            async with world.db.session() as session:
                return await settings.scan_blocks(session, "ACME")

        await world.ok("PUT", "/ACME/settings", saved(**ON))
        answer = await world.ok("GET", "/global", who="ana")
        assert (answer["scanning_enabled"], answer["updated_by_username"]) == (True, None)
        assert await blocks() == []

        # Switching on what is on writes nothing.
        before = await world.written()
        assert (await world.ok("PUT", "/global", {"scanning_enabled": True}))["scanning_enabled"] is True
        assert await world.written() == before

        answer = await world.ok("PUT", "/global", {"scanning_enabled": False})
        assert (answer["scanning_enabled"], answer["updated_by_username"]) == (False, "admin")
        assert await blocks() == (await world.ok("GET", "/ACME/settings"))["blocked_by"] == ["deployment_off"]
        last = (await world.audit())[-1]
        assert (last.action, last.entity_type, last.entity_id) == ("attack_surface.global_update", "attack_surface_global", "1")
        assert (last.old_value, last.new_value, last.customer_code) == ({"scanning_enabled": True}, {"scanning_enabled": False}, None)

        # A switch that isn't there reads as off, and can be put back.
        await world.db.run(delete(AttackSurfaceGlobal))
        assert (await world.ok("GET", "/global"))["scanning_enabled"] is False
        assert await blocks() == ["deployment_off"]
        assert (await world.ok("PUT", "/global", {"scanning_enabled": True}))["scanning_enabled"] is True
        assert await blocks() == []
        assert (await world.call("PUT", "/global", {"scanning_enabled": "no"})).status_code == 422

    run(scenario, monkeypatch)


# --- seeds ------------------------------------------------------------------------------------------


def test_a_seed_is_stored_canonically_with_what_outside_services_say(monkeypatch):
    internet = Internet({entra("example.com"): tenant_answer(), arin("8.8.8.0/24"): network_answer()})

    async def scenario(world):
        post = ("POST", "/ACME/seeds")
        domain = (await world.ok(*post, {"kind": "domain", "value": " Example.COM. ", "note": "  the  main one "}))["seed"]
        network = (await world.ok(*post, {"kind": "range", "value": "8.8.8.9/24"}))["seed"]
        host = (await world.ok(*post, {"kind": "host", "value": "shop.example.org"}))["seed"]
        v6 = (await world.ok(*post, {"kind": "range", "value": "2606:4700::"}))["seed"]

        assert (domain["kind"], domain["value"], domain["family"], domain["note"]) == ("domain", "example.com", None, "the main one")
        assert (domain["source"], domain["source_ref"], domain["source_gone"]) == ("manual", None, False)
        assert (domain["created_by_username"], domain["hints"]["entra_tenant_id"]) == ("admin", TENANT)
        assert (domain["hints"]["entra"], domain["hints"]["registration"]) == ("not_recorded", None)
        assert (network["value"], network["family"]) == ("8.8.8.0/24", 4)
        assert network["hints"]["registration"]["organisation"] == "Example Corp" and network["hints"]["entra"] is None
        for seed in (domain, network):
            assert abs(datetime.fromisoformat(seed["hints"]["checked_at"]) - now_utc()) < timedelta(minutes=1)
        # Nothing is asked about a single name, and one nobody answers about is saved all the same.
        assert host["hints"]["checked_at"] is None and v6["hints"]["checked_at"] is None
        assert (v6["value"], v6["family"]) == ("2606:4700::/128", 6)
        assert world.internet.urls == [entra("example.com"), arin("8.8.8.0/24"), arin("2606:4700::/128")]

        listed = await world.ok("GET", "/ACME/seeds", who="ana")
        assert [seed["value"] for seed in listed["seeds"]] == ["example.com", "shop.example.org", "2606:4700::/128", "8.8.8.0/24"]
        assert (listed["limit"], listed["lookups_enabled"], listed["message"]) == (500, True, "4 seed(s)")
        shown = {seed["id"]: seed for seed in listed["seeds"]}
        # An analyst reads the same, but for what only a caller who sees every customer may know.
        for seed in (domain, network, host, v6):
            assert seed["hints"].pop("claimed_elsewhere") is False and shown[seed["id"]]["hints"].pop("claimed_elsewhere") is None
            assert shown[seed["id"]] == seed
        assert (await world.ok("GET", "/GLOBEX/seeds"))["seeds"] == []

        first = (await world.audit())[0]
        assert (first.action, first.customer_code, first.actor_username) == ("attack_surface.seed_create", "ACME", "admin")
        assert (first.entity_type, first.entity_id) == ("attack_surface_seed", str(domain["id"]))
        assert first.new_value == {"kind": "domain", "value": "example.com", "source": "manual", "source_ref": None, "note": "the main one"}

    run(scenario, monkeypatch, internet)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"kind": "domain", "value": "co.uk"}, f"value: {domains.SHARED_SUFFIX}"),
        ({"kind": "domain", "value": "gmail.com"}, f"value: {domains.FREE_MAIL}"),
        ({"kind": "domain", "value": "secret.corp.local"}, f"value: {names.INTERNAL_NAME}"),
        ({"kind": "host", "value": "*.secret.com"}, f"value: {domains.BAD_DOMAIN}"),
        ({"kind": "host", "value": "8.8.8.8"}, f"value: {domains.BAD_DOMAIN}"),
        ({"kind": "range", "value": "192.168.77.0/24"}, f"value: {addresses.NOT_PUBLIC}"),
        ({"kind": "range", "value": "8.0.0.0/8"}, f"value: {addresses.TOO_WIDE}"),
        ({"kind": "range", "value": "secret.com"}, f"value: {addresses.BAD_RANGE}"),
        ({"kind": "domain", "value": "example.com", "note": "a\u202eb"}, "note: "),
        ({"kind": "domain", "value": "example.com", "note": "x" * 501}, "note: "),
        ({"kind": "asn", "value": "AS64500"}, None),
        ({"kind": "domain", "value": "x" * 301}, None),
        ({"kind": "domain", "value": 42}, None),
        ({"kind": "domain"}, None),
        ({"kind": "domain", "value": "example.com", "source": "waf"}, None),
    ],
)
def test_a_seed_that_can_t_be_one_is_a_422_that_never_echoes_it(body, message, monkeypatch):
    async def scenario(world):
        response = await world.call("POST", "/ACME/seeds", body)
        assert response.status_code == 422, response.text
        if message and message.endswith(": "):
            assert response.json()["message"].startswith(message)
        elif message:
            assert response.json()["message"] == message
        assert "secret" not in response.text and "192.168" not in response.text
        assert await world.db.rows(AttackSurfaceSeed) == [] and world.internet.asked == []

    run(scenario, monkeypatch)


def test_a_customer_has_each_seed_once_and_a_limited_number(monkeypatch):
    async def scenario(world):
        await world.ok("POST", "/ACME/seeds", SEED)
        await world.refused(409, seeds.DUPLICATE, "POST", "/ACME/seeds", {"kind": "domain", "value": "EXAMPLE.com."})
        # The name alone is another seed, and another customer may declare the same one.
        await world.ok("POST", "/ACME/seeds", {"kind": "host", "value": "example.com"})
        await world.ok("POST", "/GLOBEX/seeds", SEED)
        monkeypatch.setattr(seeds, "MAX_SEEDS", 2)
        await world.refused(409, seeds.TOO_MANY, "POST", "/ACME/seeds", {"kind": "domain", "value": "example.org"})
        await world.ok("POST", "/GLOBEX/seeds", {"kind": "domain", "value": "example.org"})

    run(scenario, monkeypatch)


def test_a_seed_is_removed_by_its_own_customer_only(monkeypatch):
    async def scenario(world):
        seed = (await world.ok("POST", "/ACME/seeds", SEED))["seed"]
        for path in (f"/GLOBEX/seeds/{seed['id']}", "/ACME/seeds/999"):
            await world.refused(404, "Seed not found", "DELETE", path)
            await world.refused(404, "Seed not found", "POST", f"{path}/check")
        await world.ok("DELETE", f"/ACME/seeds/{seed['id']}", who="second")
        assert await world.db.rows(AttackSurfaceSeed) == []
        last = (await world.audit())[-1]
        assert (last.action, last.actor_username, last.entity_id) == ("attack_surface.seed_delete", "second", str(seed["id"]))
        assert last.old_value["value"] == "example.com" and last.new_value is None

    run(scenario, monkeypatch)


def test_no_change_is_stored_without_its_audit_row(monkeypatch):
    async def scenario(world):
        seed = (await world.ok("POST", "/ACME/seeds", SEED))["seed"]
        exclusion = (await world.ok("POST", "/ACME/exclusions", EXCLUSION))["exclusion"]
        fact = await world.fact("own_domain", {"domain": "example.org", "uses": ["web"]})
        before = await world.written()

        async def fails(session, events):
            raise RuntimeError("the audit log is full")

        for module in (settings, seeds, exclusions):
            monkeypatch.setattr(module, "add_audit_events", fails)
        item = {"source": "knowledge", "source_ref": str(fact), "value": "example.org"}
        for method, path, body in (
            ("PUT", "/ACME/settings", saved(**ON)),
            ("PUT", "/global", {"scanning_enabled": False}),
            ("POST", "/ACME/seeds", {"kind": "domain", "value": "example.net"}),
            ("POST", "/ACME/seeds/import", {"items": [item]}),
            ("DELETE", f"/ACME/seeds/{seed['id']}", None),
            ("POST", "/ACME/exclusions", {**EXCLUSION, "target": "example.net"}),
            ("DELETE", f"/ACME/exclusions/{exclusion['id']}", None),
        ):
            with pytest.raises(RuntimeError):
                await world.call(method, path, body)
        assert await world.written() == before

    run(scenario, monkeypatch)


def test_an_overlap_is_told_only_to_who_sees_every_customer_and_names_nobody(monkeypatch):
    async def scenario(world):
        await world.ok("POST", "/GLOBEX/seeds", {"kind": "range", "value": "8.8.8.8"})
        await world.ok("POST", "/GLOBEX/seeds", {"kind": "host", "value": "www.example.com"})
        wide = (await world.ok("POST", "/ACME/seeds", {"kind": "range", "value": "8.8.0.0/16"}))["seed"]
        domain = (await world.ok("POST", "/ACME/seeds", SEED))["seed"]
        own = (await world.ok("POST", "/ACME/seeds", {"kind": "range", "value": "1.1.1.0/24"}))["seed"]
        assert [seed["hints"]["claimed_elsewhere"] for seed in (wide, domain, own)] == [True, True, False]
        assert {seed["hints"]["claimed_elsewhere"] for seed in (await world.ok("GET", "/ACME/seeds", who="ana"))["seeds"]} == {None}
        details = {row.entity_id: row.details for row in await world.audit() if row.customer_code == "ACME"}
        assert details == {str(wide["id"]): seeds.CLAIMED_ELSEWHERE, str(domain["id"]): seeds.CLAIMED_ELSEWHERE, str(own["id"]): None}
        assert "GLOBEX" not in seeds.CLAIMED_ELSEWHERE

    run(scenario, monkeypatch)


def test_asking_again_about_a_seed(monkeypatch):
    internet = Internet()

    async def scenario(world):
        seed = (await world.ok("POST", "/ACME/seeds", SEED))["seed"]
        check = ("POST", f"/ACME/seeds/{seed['id']}/check")
        assert seed["hints"]["checked_at"] is None
        await world.refused(502, seeds.NO_ANSWER, *check)
        internet.answers[entra("example.com")] = tenant_answer()
        found = (await world.ok(*check))["seed"]["hints"]
        assert (found["entra_tenant_id"], found["entra"]) == (TENANT, "not_recorded")
        # No answer keeps the earlier one, with its date.
        internet.answers.clear()
        await world.refused(502, seeds.NO_ANSWER, *check)
        assert (await world.ok("GET", "/ACME/seeds"))["seeds"][0]["hints"] == found
        internet.answers[entra("example.com")] = no_tenant_answer()
        found = (await world.ok(*check))["seed"]["hints"]
        assert (found["entra_tenant_id"], found["entra"]) == (None, "no_tenant")

        monkeypatch.setenv(lookups.ENABLED_ENV, "false")
        asked = len(internet.asked)
        await world.refused(409, seeds.LOOKUPS_OFF, *check)
        other = (await world.ok("POST", "/ACME/seeds", {"kind": "domain", "value": "example.org"}))["seed"]
        assert other["hints"]["checked_at"] is None and len(internet.asked) == asked
        assert (await world.ok("GET", "/ACME/seeds"))["lookups_enabled"] is False

    run(scenario, monkeypatch, internet)


def test_a_domain_s_tenant_is_compared_with_the_ones_customer_knowledge_has(monkeypatch):
    internet = Internet({entra("example.com"): tenant_answer()})

    async def scenario(world):
        await world.ok("POST", "/ACME/seeds", SEED)

        async def verdict():
            return (await world.ok("GET", "/ACME/seeds"))["seeds"][0]["hints"]["entra"]

        assert await verdict() == "not_recorded"
        await world.fact("identity_tenant", {"provider": "google", "tenant_id": "C01b2c3d4", "name": None})
        await world.fact("identity_tenant", {"provider": "entra", "tenant_id": TENANT, "name": None}, code="GLOBEX")
        assert await verdict() == "not_recorded"
        await world.fact("identity_tenant", {"provider": "entra", "tenant_id": OTHER_TENANT, "name": None})
        assert await verdict() == "differs"
        await world.fact("identity_tenant", {"provider": "entra", "tenant_id": TENANT, "name": None})
        assert await verdict() == "match"
        assert len(internet.asked) == 1

    run(scenario, monkeypatch, internet)


# --- suggestions and imports ------------------------------------------------------------------------


def test_suggestions_are_what_knowledge_and_the_wafs_say_is_the_customer_s(monkeypatch):
    async def scenario(world):
        domain = await world.fact("own_domain", {"domain": "example.com", "uses": ["web"]}, note="main site")
        network = await world.fact("public_range", {"cidr": "8.8.8.0/24", "use": "egress"})
        wide = await world.fact("public_range", {"cidr": "192.0.0.0/16", "use": "egress"})
        await world.fact("own_domain", {"domain": "draft.com", "uses": ["web"]}, status="pending")
        await world.fact("own_domain", {"domain": "old.com", "uses": ["web"]}, expires_at=to_naive_utc(now_utc() - timedelta(days=1)))
        await world.fact("own_domain", {"domain": "theirs.com", "uses": ["web"]}, code="GLOBEX")
        await world.fact("asset_role", {"host": "dc01", "role": "domain_controller", "crown_jewel": True, "owner": None})
        edge = await world.waf(
            "edge",
            [site("a1", "Shop.Example.com", name="Shop\u202e"), site("a2", "*.example.com"), site("a3", "intranet.local", enabled=False)],
        )
        await world.waf("spare", [site("b1", "spare.example.com")], enabled=False)
        await world.waf("theirs", [site("c1", "www.theirs.com")], code="GLOBEX")
        down = await world.waf("down", WafRequestError("unreachable", "no route to 203.0.113.9"))
        locked = await world.waf("locked", WafTokenUndecryptableError("re-enter the token"))
        odd = await world.waf("odd", KeyError("id"))
        await world.ok("POST", "/ACME/seeds", SEED)

        answer = await world.ok("GET", "/ACME/seeds/suggestions")
        shown = {(item["source"], item["source_ref"]): item for item in answer["suggestions"]}
        assert set(shown) == {
            ("knowledge", str(domain)),
            ("knowledge", str(network)),
            ("knowledge", str(wide)),
            *(("waf", f"{edge}:a{n}") for n in (1, 2, 3)),
        }
        assert shown["knowledge", str(domain)] == {
            "source": "knowledge",
            "source_ref": str(domain),
            "source_name": None,
            "label": "main site",
            "kind": "domain",
            "value": "example.com",
            "added": True,
            "problem": None,
        }
        assert (shown["knowledge", str(network)]["kind"], shown["knowledge", str(network)]["added"]) == ("range", False)
        assert shown["knowledge", str(wide)]["problem"] == addresses.NOT_PUBLIC
        shop = shown["waf", f"{edge}:a1"]
        assert (shop["kind"], shop["value"], shop["source_name"], shop["label"]) == ("host", "shop.example.com", "edge", "Shop")
        wildcard = shown["waf", f"{edge}:a2"]
        assert (wildcard["value"], wildcard["problem"]) == ("*.example.com", domains.BAD_DOMAIN)
        assert shown["waf", f"{edge}:a3"]["problem"] == names.INTERNAL_NAME
        assert sorted((item["waf_id"], item["name"], item["reason"]) for item in answer["unread_wafs"]) == [
            (down, "down", "unreachable"),
            (locked, "locked", "token_unreadable"),
            (odd, "odd", "bad_response"),
        ]
        assert sorted(world.wafs_asked) == ["down", "edge", "locked", "odd"]
        assert "203.0.113.9" not in str(answer)

    run(scenario, monkeypatch)


def test_a_slow_waf_doesn_t_hold_up_the_others(monkeypatch):
    monkeypatch.setattr(seeds, "WAF_SECONDS", 0.05)

    async def scenario(world):
        async def never():
            await asyncio.sleep(30)

        slow = await world.waf("slow", never)
        await world.waf("edge", [site("a1", "shop.example.com")])
        answer = await world.ok("GET", "/ACME/seeds/suggestions")
        assert [item["value"] for item in answer["suggestions"]] == ["shop.example.com"]
        assert answer["unread_wafs"] == [{"waf_id": slow, "name": "slow", "reason": "timeout"}]

    run(scenario, monkeypatch)


def test_an_import_adds_only_what_its_source_still_says(monkeypatch):
    internet = Internet({entra("example.com"): tenant_answer(), arin("8.8.8.0/24"): network_answer()})

    async def scenario(world):
        domain = await world.fact("own_domain", {"domain": "example.com", "uses": ["web"]})
        network = await world.fact("public_range", {"cidr": "8.8.8.0/24", "use": "egress"})
        renamed = await world.fact("own_domain", {"domain": "new-name.com", "uses": ["web"]})
        theirs = await world.fact("own_domain", {"domain": "theirs.com", "uses": ["web"]}, code="GLOBEX")
        edge = await world.waf("edge", [site("a1", "shop.example.com"), site("a2", "*.example.com"), site("a3", "shop.example.com")])
        down = await world.waf("down", WafRequestError("unreachable", "no route"))
        other = await world.waf("theirs", [site("c1", "www.theirs.com")], code="GLOBEX")
        await world.waf("unnamed", [site("d1", "unnamed.example.com")])
        await world.ok("POST", "/ACME/seeds", {"kind": "range", "value": "8.8.8.0/24"})
        asked = len(internet.asked)

        def item(source, ref, value):
            return {"source": source, "source_ref": str(ref), "value": value}

        expected = [
            (item("knowledge", domain, "example.com"), "added", None),
            (item("knowledge", network, "8.8.8.0/24"), "already", None),
            (item("knowledge", renamed, "old-name.com"), "refused", seeds.NOT_NAMED),
            (item("knowledge", theirs, "theirs.com"), "refused", seeds.NOT_NAMED),
            (item("knowledge", 999, "example.net"), "refused", seeds.NOT_NAMED),
            (item("waf", f"{edge}:a1", "shop.example.com"), "added", None),
            (item("waf", f"{edge}:a2", "*.example.com"), "refused", domains.BAD_DOMAIN),
            (item("waf", f"{edge}:a3", "shop.example.com"), "already", None),
            (item("waf", f"{edge}:a9", "gone.example.com"), "refused", seeds.NOT_NAMED),
            (item("waf", f"{down}:x1", "www.example.org"), "refused", seeds.WAF_UNREAD),
            (item("waf", f"{other}:c1", "www.theirs.com"), "refused", seeds.NOT_NAMED),
        ]
        answer = await world.ok("POST", "/ACME/seeds/import", {"items": [body for body, _, _ in expected]}, who="second")
        assert answer["message"] == "2 of 11 added"
        assert answer["results"] == [{**body, "outcome": outcome, "problem": problem} for body, outcome, problem in expected]
        assert sorted(world.wafs_asked) == ["down", "edge"]

        stored = {row.value: row for row in await world.db.rows(AttackSurfaceSeed, AttackSurfaceSeed.source != "manual")}
        assert {value: (row.kind, row.source, row.source_ref, row.created_by_username) for value, row in stored.items()} == {
            "example.com": ("domain", "knowledge", str(domain), "second"),
            "shop.example.com": ("host", "waf", f"{edge}:a1", "second"),
        }
        created = [row for row in await world.audit() if row.actor_username == "second"]
        assert [(row.action, row.new_value["value"]) for row in created] == [
            ("attack_surface.seed_create", "example.com"),
            ("attack_surface.seed_create", "shop.example.com"),
        ]
        # Their hints come after the answer.
        assert internet.urls[asked:] == [entra("example.com")]
        assert stored["example.com"].hints == {"entra_tenant_id": TENANT}

    run(scenario, monkeypatch, internet)


def test_an_import_stops_at_the_limit_and_takes_a_bounded_list(monkeypatch):
    async def scenario(world):
        facts = [await world.fact("own_domain", {"domain": f"example{n}.com", "uses": ["web"]}) for n in range(3)]
        items = [{"source": "knowledge", "source_ref": str(fact), "value": f"example{n}.com"} for n, fact in enumerate(facts)]
        monkeypatch.setattr(seeds, "MAX_SEEDS", 2)
        answer = await world.ok("POST", "/ACME/seeds/import", {"items": items})
        assert [(result["outcome"], result["problem"]) for result in answer["results"]] == [
            ("added", None),
            ("added", None),
            ("refused", seeds.TOO_MANY),
        ]
        for bad in ([], items * 167, [{**items[0], "source": "manual"}], [{**items[0], "source_ref": ""}], [{"source": "waf"}]):
            assert (await world.call("POST", "/ACME/seeds/import", {"items": bad})).status_code == 422

    run(scenario, monkeypatch)


def test_seeds_added_meanwhile_are_a_409_and_nothing_is_kept(monkeypatch):
    async def scenario(world):
        fact = await world.fact("own_domain", {"domain": "example.com", "uses": ["web"]})
        await world.ok("POST", "/ACME/seeds", SEED)

        async def not_yet(session, code):
            return []  # what a request that began before the other one committed still reads

        monkeypatch.setattr(seeds, "_rows", not_yet)
        await world.refused(409, seeds.CHANGED, "POST", "/ACME/seeds", SEED)
        items = [{"source": "knowledge", "source_ref": str(fact), "value": "example.com"}]
        await world.refused(409, seeds.CHANGED, "POST", "/ACME/seeds/import", {"items": items})

        monkeypatch.setattr(exclusions, "_rows", not_yet)
        await world.ok("POST", "/ACME/exclusions", EXCLUSION)
        await world.refused(409, exclusions.CHANGED, "POST", "/ACME/exclusions", EXCLUSION)

    run(scenario, monkeypatch)


@pytest.mark.parametrize(
    "error",
    [
        IntegrityError("INSERT", {}, Exception(1062, "Duplicate entry")),
        IntegrityError("INSERT", {}, Exception(1452, "a foreign key constraint fails")),  # the customer was deleted
        OperationalError("INSERT", {}, Exception(1213, "Deadlock found")),
        OperationalError("INSERT", {}, Exception(1205, "Lock wait timeout exceeded")),
    ],
)
def test_a_lost_race_is_a_409(error):
    session = AsyncMock(flush=AsyncMock(side_effect=error))
    with pytest.raises(HTTPException) as refused:
        asyncio.run(common.flush_or_conflict(session, "changed meanwhile"))
    assert (refused.value.status_code, refused.value.detail) == (409, "changed meanwhile")
    session.rollback.assert_awaited_once()


def test_any_other_database_error_is_no_conflict():
    error = OperationalError("INSERT", {}, Exception(2013, "Lost connection to MySQL server during query"))
    with pytest.raises(OperationalError):
        asyncio.run(common.flush_or_conflict(AsyncMock(flush=AsyncMock(side_effect=error)), "changed meanwhile"))


def test_a_seed_says_when_its_source_is_gone(monkeypatch):
    async def scenario(world):
        fact = await world.fact("own_domain", {"domain": "example.com", "uses": ["web"]})
        edge = await world.waf("edge", [site("a1", "shop.example.org")])
        items = [
            {"source": "knowledge", "source_ref": str(fact), "value": "example.com"},
            {"source": "waf", "source_ref": f"{edge}:a1", "value": "shop.example.org"},
        ]
        await world.ok("POST", "/ACME/seeds/import", {"items": items})

        async def gone():
            return {seed["source"]: seed["source_gone"] for seed in (await world.ok("GET", "/ACME/seeds", who="ana"))["seeds"]}

        assert await gone() == {"knowledge": False, "waf": False}
        renamed = (
            update(CustomerKnowledgeItem).where(CustomerKnowledgeItem.id == fact).values(value={"domain": "new-name.com", "uses": ["web"]})
        )
        await world.db.run(renamed)
        assert await gone() == {"knowledge": True, "waf": False}
        await world.db.run(update(CustomerKnowledgeItem).values(value={"domain": "example.com", "uses": ["web"]}))
        await world.db.run(delete(CustomerWafInstance))
        assert await gone() == {"knowledge": False, "waf": True}
        await world.db.run(delete(CustomerKnowledgeItem))
        assert await gone() == {"knowledge": True, "waf": True}

    run(scenario, monkeypatch)


def test_the_hints_of_an_import_stop_once_nobody_answers(monkeypatch):
    def domain(n):
        return f"example{n}.com"

    # The first three fail, with an answer in between: only failures in a row count.
    internet = Internet({entra(domain(2)): tenant_answer()})

    async def scenario(world):
        items = []
        for n in range(8):
            fact = await world.fact("own_domain", {"domain": domain(n), "uses": ["web"]})
            items.append({"source": "knowledge", "source_ref": str(fact), "value": domain(n)})
        assert (await world.ok("POST", "/ACME/seeds/import", {"items": items}))["message"] == "8 of 8 added"
        assert internet.urls == [entra(domain(n)) for n in range(6)]
        assert [row.value for row in await world.db.rows(AttackSurfaceSeed) if row.hints] == [domain(2)]

        # A seed removed before its turn is skipped.
        ids = [row.id for row in await world.db.rows(AttackSurfaceSeed)]
        internet.answers = {entra(domain(n)): tenant_answer() for n in range(8)}
        internet.asked.clear()
        await world.db.run(delete(AttackSurfaceSeed).where(AttackSurfaceSeed.id == ids[6]))
        await hints.refresh_later(ids[5:])
        assert internet.urls == [entra(domain(5)), entra(domain(7))]

    run(scenario, monkeypatch, internet)


# --- exclusions -------------------------------------------------------------------------------------


def test_exclusions_are_listed_with_their_reason_and_expire(monkeypatch):
    async def scenario(world):
        post = ("POST", "/ACME/exclusions")
        until = (now_utc() + timedelta(days=1)).astimezone(timezone(timedelta(hours=2)))
        name = (await world.ok(*post, {"kind": "name", "target": " Legacy.Example.com. ", "reason": "falls  over"}))["exclusion"]
        private = (await world.ok(*post, {"kind": "range", "target": "10.1.2.3/8", "reason": "lab", "expires_at": until.isoformat()}))[
            "exclusion"
        ]
        assert (name["target"], name["reason"], name["expires_at"], name["expired"]) == ("legacy.example.com", "falls over", None, False)
        assert (private["target"], private["expired"], private["created_by_username"]) == ("10.0.0.0/8", False, "admin")
        assert datetime.fromisoformat(private["expires_at"]) == until.replace(microsecond=0)
        stored = {row.target: row for row in await world.db.rows(AttackSurfaceExclusion)}
        assert stored["10.0.0.0/8"].expires_at == to_naive_utc(until).replace(microsecond=0)

        past = to_naive_utc(now_utc() - timedelta(minutes=1))
        await world.db.run(update(AttackSurfaceExclusion).where(AttackSurfaceExclusion.id == private["id"]).values(expires_at=past))
        listed = await world.ok("GET", "/ACME/exclusions", who="ana")
        assert [(row["target"], row["expired"]) for row in listed["exclusions"]] == [("legacy.example.com", False), ("10.0.0.0/8", True)]
        assert (listed["limit"], listed["message"]) == (500, "2 exclusion(s)")
        # Nobody is told it is excluded when it isn't any more.
        await world.refused(409, exclusions.EXPIRED, *post, {"kind": "range", "target": "10.0.0.0/8", "reason": "lab"})
        await world.refused(409, exclusions.DUPLICATE, *post, {"kind": "name", "target": "legacy.example.com", "reason": "falls over"})

        row = (await world.audit())[1]
        assert (row.action, row.entity_type, row.entity_id) == (
            "attack_surface.exclusion_create",
            "attack_surface_exclusion",
            str(private["id"]),
        )
        expiry = until.astimezone(timezone.utc).replace(microsecond=0).isoformat()
        assert row.new_value == {"kind": "range", "target": "10.0.0.0/8", "reason": "lab", "expires_at": expiry}

    run(scenario, monkeypatch)


def test_an_exclusion_is_had_once_and_removed_by_its_own_customer_only(monkeypatch):
    async def scenario(world):
        kept = (await world.ok("POST", "/ACME/exclusions", EXCLUSION))["exclusion"]
        await world.refused(
            409,
            exclusions.DUPLICATE,
            "POST",
            "/ACME/exclusions",
            {**EXCLUSION, "target": "WWW.example.com", "reason": "other"},
        )
        await world.ok("POST", "/GLOBEX/exclusions", EXCLUSION)
        monkeypatch.setattr(exclusions, "MAX_EXCLUSIONS", 1)
        await world.refused(409, exclusions.TOO_MANY, "POST", "/ACME/exclusions", {**EXCLUSION, "target": "vpn.example.com"})
        for path in (f"/GLOBEX/exclusions/{kept['id']}", "/ACME/exclusions/999"):
            await world.refused(404, "Exclusion not found", "DELETE", path)
        await world.ok("DELETE", f"/ACME/exclusions/{kept['id']}")
        assert [row.customer_code for row in await world.db.rows(AttackSurfaceExclusion)] == ["GLOBEX"]
        last = (await world.audit())[-1]
        assert last.action == "attack_surface.exclusion_delete"
        assert last.old_value == {"kind": "name", "target": "www.example.com", "reason": "fragile", "expires_at": None}

    run(scenario, monkeypatch)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"reason": "   "}, "reason: say why this is never scanned"),
        ({"target": "*.secret.com"}, f"target: {domains.BAD_DOMAIN}"),
        ({"kind": "range", "target": "secret"}, f"target: {addresses.BAD_RANGE}"),
        ({"expires_at": "2020-01-01T00:00:00Z"}, "expires_at: the expiry is in the past"),
        ({"expires_at": "9999-12-31T23:59:59-14:00"}, "expires_at: enter a real date and time"),
        ({"expires_at": "2999-01-01T00:00:00"}, None),  # without an offset nobody knows when that is
        ({"reason": None}, None),
        ({"reason": "x" * 501}, None),
        ({"kind": "domain"}, None),
        ({"created_by_username": "someone"}, None),
    ],
)
def test_an_exclusion_that_makes_no_sense_is_a_422(change, message, monkeypatch):
    async def scenario(world):
        response = await world.call("POST", "/ACME/exclusions", {**EXCLUSION, **change})
        assert response.status_code == 422, response.text
        if message:
            assert response.json()["message"] == message
        assert "secret" not in response.text
        assert await world.db.rows(AttackSurfaceExclusion) == []

    run(scenario, monkeypatch)
