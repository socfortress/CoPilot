"""A customer's scope (#1468): what its seeds say about an asset, what an exclusion or a dismissal
stops, and how the stored assets follow a change. In-memory SQLite."""

import asyncio
import ipaddress
from datetime import timedelta

import pytest

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.services import scope as scopes
from app.attack_surface.services.scope import Scope
from app.attack_surface.services.scope import follow_seeds
from app.attack_surface.services.scope import load_scope
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import asset
from tests.attack_surface_scan_support import exclusion
from tests.attack_surface_scan_support import seed
from tests.attack_surface_support import run

IP = ipaddress.ip_address

SEEDS = [("domain", "example.com"), ("domain", "dev.example.com"), ("host", "app.example.net"), ("range", "192.0.2.0/24")]


def test_what_the_seeds_say_about_a_name():
    scope = Scope(SEEDS)
    assert scope.name("example.com") == scope.name("www.example.com") == scopes.DECLARED_DOMAIN
    assert scope.name("app.example.net") == scopes.DECLARED_NAME
    # A declared name says nothing about what is under it, and a look-alike is under nothing.
    for name in ("www.app.example.net", "example.net", "notexample.com", "com"):
        assert scope.name(name) == scopes.UNDECLARED_DOMAIN
    assert scope.seed_of_name("api.dev.example.com") == {"kind": "domain", "value": "dev.example.com"}
    assert scope.seed_of_name("app.example.net") == {"kind": "host", "value": "app.example.net"}
    assert scope.seed_of_name("example.net") is None


def test_what_the_seeds_say_about_an_address():
    scope = Scope([*SEEDS, ("range", "192.0.2.128/25"), ("range", "2001:db8::/48")])
    assert scope.address(IP("192.0.2.7")) == scope.address(IP("2001:db8::7")) == scopes.DECLARED_RANGE
    assert scope.address(IP("198.51.100.7"), ["www.example.com"]) == scopes.RESOLVED
    assert scope.address(IP("198.51.100.7"), ["www.example.org"]) == scopes.OUTSIDE_RANGES
    assert scope.address(IP("198.51.100.7")) == scopes.OUTSIDE_RANGES
    # The narrowest range that holds it.
    assert scope.seed_of_address(IP("192.0.2.200")) == {"kind": "range", "value": "192.0.2.128/25"}
    assert scope.seed_of_address(IP("192.0.2.7")) == {"kind": "range", "value": "192.0.2.0/24"}
    assert scope.seed_of_address(IP("198.51.100.7")) is None


def test_an_exclusion_stops_the_probes_and_changes_no_scope():
    scope = Scope(
        SEEDS,
        exclusions=[("name", "dev.example.com"), ("range", "192.0.2.64/26")],
        dismissed=[("ip", "192.0.2.9"), ("dns_domain", "old.example.com")],
    )
    for name in ("dev.example.com", "api.dev.example.com", "old.example.com"):
        assert not scope.allows_name(name) and scope.name(name).scope == "in_scope"
    # Dismissing a name is about that name.
    assert scope.allows_name("www.example.com") and scope.allows_name("api.old.example.com")
    for address in ("192.0.2.64", "192.0.2.127", "192.0.2.9"):
        assert not scope.allows_address(IP(address)) and scope.address(IP(address)) == scopes.DECLARED_RANGE
    assert scope.allows_address(IP("192.0.2.63")) and scope.allows_address(IP("192.0.2.128"))
    # What an excluded name resolves to stays the customer's, and isn't scanned on its account.
    outside = IP("198.51.100.7")
    assert scope.address(outside, ["dev.example.com"]) == scopes.RESOLVED
    assert scope.leading(["dev.example.com", "www.example.org"]) == []
    assert scope.leading(["dev.example.com", "www.example.com"]) == ["www.example.com"]


def test_a_customer_without_seeds_has_no_scope():
    scope = Scope([])
    assert scope.name("example.com").scope == scope.address(IP("192.0.2.1")).scope == "candidate"


async def follow(world, **more):
    async with world.db.session() as session:
        moved = await follow_seeds(session, "ACME", NOW, **more)
        await session.commit()
    return moved


async def scopes_of(world, code="ACME"):
    rows = await world.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.customer_code == code)
    return {row.value: (row.scope, row.scope_reason, row.confidence) for row in rows}


def test_only_live_exclusions_and_the_customers_own_rows_count(monkeypatch):
    async def scenario(world):
        await world.db.add(
            seed("range", "192.0.2.0/24"),
            seed("range", "198.51.100.0/24", code="GLOBEX"),
            exclusion("192.0.2.1/32"),
            exclusion("192.0.2.2/32", expires_at=NOW + timedelta(seconds=1)),
            exclusion("192.0.2.3/32", expires_at=NOW),
            exclusion("192.0.2.4/32", code="GLOBEX"),
            asset("192.0.2.5", verdict=scopes.Verdict("dismissed", "declared_range", 100)),
            asset("192.0.2.6", code="GLOBEX", verdict=scopes.Verdict("dismissed", "declared_range", 100)),
        )
        async with world.db.session() as session:
            scope = await load_scope(session, "ACME", NOW)
        stopped = [last for last in range(1, 8) if not scope.allows_address(IP(f"192.0.2.{last}"))]
        assert stopped == [1, 2, 5]
        assert scope.address(IP("198.51.100.1")).scope == "candidate"

    run(scenario, monkeypatch)


def test_the_assets_follow_the_seeds(monkeypatch):
    async def scenario(world):
        range_seed = await world.db.add(seed("range", "192.0.2.0/24"), seed("domain", "example.com"))
        names = {"network": {"names": ["www.example.com"], "names_total": 1}}
        await world.db.add(
            asset("192.0.2.7", verdict=scopes.DECLARED_RANGE),
            asset("192.0.2.8", verdict=scopes.DECLARED_RANGE, **names),
            asset("192.0.2.9", verdict=scopes.DECLARED_RANGE, gone_at=NOW),
            asset("192.0.2.10", verdict=scopes.Verdict("dismissed", "declared_range", 100)),
            asset("www.example.com", verdict=scopes.DECLARED_DOMAIN),
            asset("www.example.org", verdict=scopes.UNDECLARED_DOMAIN),
            asset("192.0.2.7", code="GLOBEX", verdict=scopes.DECLARED_RANGE),
        )
        assert await follow(world) == 0
        assert not await world.db.rows(AttackSurfaceEvent)

        await world.db.run(AttackSurfaceSeed.__table__.delete().where(AttackSurfaceSeed.id == range_seed))
        assert await follow(world, actor="admin") == 2
        left = ("candidate", "seed_removed", 50)
        assert await scopes_of(world) == {
            "192.0.2.7": left,
            # A name still leads to it.
            "192.0.2.8": ("in_scope", "resolved", 80),
            "192.0.2.9": left,
            "192.0.2.10": ("dismissed", "declared_range", 100),
            "www.example.com": ("in_scope", "declared_domain", 90),
            "www.example.org": ("candidate", "undeclared_domain", 40),
        }
        assert await scopes_of(world, "GLOBEX") == {"192.0.2.7": ("in_scope", "declared_range", 100)}
        # One event: a reason alone isn't news, nor is what became of an asset that is gone.
        [event] = await world.db.rows(AttackSurfaceEvent)
        assert (event.kind, event.actor_username, event.scan_id, event.baseline) == ("scope_changed", "admin", None, False)
        assert event.detail == {
            "before": {"scope": "in_scope", "reason": "declared_range"},
            "after": {"scope": "candidate", "reason": "seed_removed"},
        }

        # Declared again, and the candidate from a certificate with it.
        await world.db.add(seed("range", "192.0.2.0/24"), seed("host", "www.example.org"))
        assert await follow(world) == 3
        assert (await scopes_of(world))["192.0.2.8"] == ("in_scope", "declared_range", 100)
        assert (await scopes_of(world))["www.example.org"] == ("in_scope", "declared_name", 100)
        # Nothing more to do the second time.
        assert await follow(world) == 0

    run(scenario, monkeypatch)


def test_what_leaves_the_scope_leaves_no_open_finding(monkeypatch):
    async def scenario(world):
        await world.db.add(seed("range", "192.0.2.0/24"))
        rows = [asset("192.0.2.7", verdict=scopes.DECLARED_RANGE), asset("198.51.100.7", verdict=scopes.DECLARED_RANGE)]
        await world.db.add(*rows)
        times = {"first_seen_at": NOW, "opened_at": NOW, "last_seen_at": NOW}
        for row in rows:
            finding = {"rule": "exposed_rdp", "dedupe_key": f"exposed_rdp:{row.id}:tcp/3389", "severity": "high"}
            await world.db.add(AttackSurfaceFinding(customer_code="ACME", asset_id=row.id, **finding, **times))
        assert await follow(world) == 1
        found = {finding.asset_id: finding.status for finding in await world.db.rows(AttackSurfaceFinding)}
        assert found == {rows[0].id: "open", rows[1].id: "resolved"}
        kinds = [event.kind for event in await world.db.rows(AttackSurfaceEvent)]
        assert kinds == ["scope_changed", "finding_resolved"]

    run(scenario, monkeypatch)


def test_a_dismissal_made_meanwhile_stays(monkeypatch):
    async def scenario(world):
        await world.db.add(asset("192.0.2.7", verdict=scopes.DECLARED_RANGE))
        locked = scopes._locked

        async def dismissed_first(session, ids):
            await world.db.run(AttackSurfaceAsset.__table__.update().values(scope="dismissed", dismissed_reason="the ISP's"))
            return await locked(session, ids)

        monkeypatch.setattr(scopes, "_locked", dismissed_first)
        assert await follow(world) == 0
        [row] = await world.db.rows(AttackSurfaceAsset)
        assert (row.scope, row.scope_reason, row.dismissed_reason) == ("dismissed", "declared_range", "the ISP's")
        assert await world.db.rows(AttackSurfaceEvent) == []

    run(scenario, monkeypatch)


def test_following_the_seeds_gives_the_event_loop_a_turn_now_and_then(monkeypatch):
    """Every asset of the customer is checked against the seeds, already read: without a turn now and then,
    nothing else in the backend would run until the last one."""
    monkeypatch.setattr(scopes, "ASSETS_PER_TURN", 2)
    turns, at_each = [0], []
    verdict_of = scopes.verdict_of

    def counted(scope, asset):
        at_each.append(turns[0])
        return verdict_of(scope, asset)

    monkeypatch.setattr(scopes, "verdict_of", counted)

    async def scenario(world):
        await world.db.add(*(asset(f"192.0.2.{n}", verdict=scopes.DECLARED_RANGE) for n in range(1, 6)), seed("range", "192.0.2.0/24"))

        async def watch():
            while True:
                turns[0] += 1
                await asyncio.sleep(0)

        watcher = asyncio.create_task(watch())
        assert await follow(world) == 0
        watcher.cancel()
        # A turn before the 2nd asset and before the 4th, and nowhere else between two of them.
        changed = [n for n in range(1, len(at_each)) if at_each[n] != at_each[n - 1]]
        assert len(at_each) == 5 and changed == [1, 3]

    run(scenario, monkeypatch)


@pytest.mark.parametrize("many", [1201])
def test_many_assets_move_in_batches(monkeypatch, many):
    async def scenario(world):
        addresses = [str(IP("198.18.0.0") + at) for at in range(many)]
        await world.db.add(*(asset(address, verdict=scopes.DECLARED_RANGE) for address in addresses))
        assert await follow(world) == many
        assert set((await scopes_of(world)).values()) == {("candidate", "seed_removed", 50)}
        assert len(await world.db.rows(AttackSurfaceEvent)) == many

    run(scenario, monkeypatch)
