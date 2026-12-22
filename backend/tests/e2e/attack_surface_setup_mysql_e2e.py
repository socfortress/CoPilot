"""E2E for the attack surface setup (#1468) on real MySQL 8.0 and 8.4: migration a1468a0b1c2d, and requests
that race each other. NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway
servers on 127.0.0.1:13320 and removes them after (the helpers of ``agent_id_keys_mysql_e2e.py`` and
``automatic_tags_mysql_e2e.py``).

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/attack_surface_setup_mysql_e2e.py

``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated. Both servers take about four
minutes there; ``E2E_SERVERS=8.4`` runs one, in about one.

What it proves, with the real routes, tokens and SQL (the registries and Microsoft are a fake: no request
leaves the machine):
- a start (``apply_migrations``) on a database one release behind adds the four tables and touches no
  other, also where duplicate customer codes kept the old index; a second start leaves a deployment that
  was switched off alone; the models and the database agree; the downgrade drops the four tables only, and
  a new database gets them. (The same start also adds the scans' and the inventory's five tables, migration
  b1468a0c1d2e, which ``attack_surface_inventory_mysql_e2e.py`` checks; the downgrade drops them first.)
- requests at once end in a saved change or a refusal, never in a 500 or half a change: first saves, saves
  of one version, the same seed, exclusion or import twice, the same row removed twice, the deployment's
  switch, and a customer deleted meanwhile;
- a deleted customer takes its setup along, and no one else's;
- no database connection is held while an outside service answers;
- how long the lists and an import take among 10,000 seeds, the statements they need, and how long they
  keep the backend's event loop busy.
"""

import asyncio
import json
import os
import random
import sys
import time
from collections import Counter
from unittest.mock import AsyncMock
from unittest.mock import patch

from tests.e2e import agent_id_keys_mysql_e2e as mysql
from tests.e2e import automatic_tags_mysql_e2e as tags

check, query, fill_table = mysql.check, mysql.query, mysql.bulk

import httpx  # noqa: E402
import pymysql  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from sqlalchemy import event  # noqa: E402

from app.attack_surface.services import hints  # noqa: E402
from app.attack_surface.services import lookups  # noqa: E402
from app.auth.utils import AuthHandler  # noqa: E402
from app.db.db_session import async_engine  # noqa: E402
from app.db.db_setup import apply_migrations  # noqa: E402
from app.db.mysql_compat import relax_fk_restriction  # noqa: E402
from app.middleware import exception_handlers  # noqa: E402
from tests.attack_surface_support import network_answer  # noqa: E402
from tests.attack_surface_support import saved  # noqa: E402
from tests.attack_surface_support import tenant_answer  # noqa: E402

PREVIOUS = "a1464a0b1c2d"
A_CUSTOMERS = ("attack_surface_settings", "attack_surface_seed", "attack_surface_exclusion")
NEW_TABLES = {*A_CUSTOMERS, "attack_surface_global"}
ADMIN, ANALYST = "e2e-admin", "e2e-analyst"
CODE_INDEX = "ix_customers_customer_code"
MICROSOFT = "login.microsoftonline.com"


# -- the data --


def customers(prefix, how_many):
    codes = [f"{prefix}_{n}" for n in range(how_many)]
    fill_table("customers", [{"customer_code": code, "customer_name": code} for code in codes])
    return codes


def facts(code, how_many):
    """Own domains in Customer Knowledge, as the items of an import."""
    fact = {"customer_code": code, "kind": "own_domain", "status": "approved", "source": "soc"}
    values = [json.dumps({"domain": f"site{n}.{code.lower().replace('_', '-')}.com", "uses": ["web"]}) for n in range(how_many)]
    fill_table("customer_knowledge_item", [{**fact, "value": value} for value in values])
    stored = query("SELECT id, value FROM customer_knowledge_item WHERE customer_code = %s ORDER BY id", (code,))
    return [{"source": "knowledge", "source_ref": str(row_id), "value": json.loads(value)["domain"]} for row_id, value in stored]


def count(table, where="TRUE", *args):
    return query(f"SELECT COUNT(*) FROM {table} WHERE {where}", args or None)[0][0]


def audited(action, code):
    return count("audit_log", "action = %s AND customer_code = %s", f"attack_surface.{action}", code)


def deadlocks():
    """How many the server has broken up since it started."""
    return query("SELECT COUNT FROM information_schema.INNODB_METRICS WHERE NAME = 'lock_deadlocks'", who=mysql.ROOT)[0][0]


class Outside:
    """The registries and Microsoft. Notes how many database connections the app held whenever it asked."""

    def __init__(self):
        self.held = []

    def __call__(self, request):
        self.held.append(async_engine.pool.checkedout())
        return tenant_answer() if request.url.host == MICROSOFT else network_answer()


class Api:
    def __init__(self, client, tokens):
        self.client, self.tokens = client, tokens

    async def call(self, method, path, body=None, who=ADMIN):
        return await self.client.request(method, path, json=body, headers={"Authorization": f"Bearer {self.tokens[who]}"})

    async def ok(self, method, path, body=None, who=ADMIN):
        response = await self.call(method, path, body, who)
        assert response.status_code == 200, f"{method} {path}: {response.status_code} {response.text[:300]}"
        return response.json()

    async def at_once(self, calls):
        """The sorted statuses of these calls, sent together."""
        return sorted(response.status_code for response in await asyncio.gather(*(self.call(*call) for call in calls)))


def build_app():
    """The real routers, with the app's own error handlers."""
    from app.routers import attack_surface
    from app.routers import customers

    app = FastAPI()
    for module in (attack_surface, customers):
        app.include_router(module.router)
    app.add_exception_handler(HTTPException, exception_handlers.custom_http_exception_handler)
    app.add_exception_handler(RequestValidationError, exception_handlers.validation_exception_handler)
    return app


# -- the scenarios --


async def basics(api, outside):
    """What MySQL does that the unit tests' SQLite doesn't."""
    (code,) = customers("E2E_BASIC", 1)
    path = f"/attack_surface/{code.lower()}"
    on = saved(enabled=True, acknowledge_text_version=1, extra_ports=[8443, 8080], max_rate=200)
    answer = await api.ok("PUT", f"{path}/settings", on)
    stored = query("SELECT customer_code FROM attack_surface_settings")
    check("a customer's code in another case is the same customer", stored == ((code,),) and answer["settings"]["customer_code"] == code)
    again = await api.ok("GET", f"{path}/settings")
    whole = ("updated_at", "acknowledgement")  # a DATETIME keeps whole seconds
    same = {key: value for key, value in answer["settings"].items() if key not in whole}
    check(
        "the settings are read as they were saved, and nothing blocks a scan",
        same == {key: value for key, value in again["settings"].items() if key not in whole} and again["blocked_by"] == [],
        str(again["settings"]["extra_ports"]),
    )
    for kind, value in (("domain", "myshop.com"), ("domain", "my-shop.com"), ("host", "vpn.myshop.com"), ("range", "8.8.8.0/24")):
        await api.ok("POST", f"{path}/seeds", {"kind": kind, "value": value})
    stored = dict(query("SELECT value, COALESCE(JSON_TYPE(hints), 'NULL') FROM attack_surface_seed WHERE customer_code = %s", (code,)))
    check(
        "names that differ by a hyphen are two seeds; hints are NULL where nothing is asked, else JSON",
        stored == {"myshop.com": "OBJECT", "my-shop.com": "OBJECT", "vpn.myshop.com": "NULL", "8.8.8.0/24": "OBJECT"},
        str(stored),
    )
    check("no database connection is held while an outside service answers", outside.held == [0, 0, 0], str(outside.held))
    exclusion = {"kind": "range", "target": "8.8.8.8", "reason": "fragile", "expires_at": "2037-01-01T02:00:00+02:00"}
    await api.ok("POST", f"{path}/exclusions", exclusion)
    expires_at = query("SELECT expires_at FROM attack_surface_exclusion WHERE customer_code = %s", (code,))[0][0]
    check("an expiry is stored in UTC", str(expires_at) == "2037-01-01 00:00:00", str(expires_at))


async def first_saves(api):
    codes, before = customers("E2E_FIRST", 20), deadlocks()
    statuses = await api.at_once([("PUT", f"/attack_surface/{code}/settings", saved(udp_enabled=True)) for code in codes])
    met = deadlocks() - before
    check("first saves of 20 customers at once: all are saved, without a deadlock", (statuses, met) == ([200] * 20, 0), f"{met} deadlocks")
    codes, rounds = customers("E2E_TWICE", 10), []
    for code in codes:
        path = f"/attack_surface/{code}/settings"
        rounds.append(await api.at_once([("PUT", path, saved(extra_ports=[1000 + n])) for n in range(6)]))
    check("six first saves of one customer at once: one is saved, the others are a 409", rounds == [[200] + [409] * 5] * 10, str(rounds[0]))
    stored = query("SELECT COUNT(*), MIN(version), MAX(version) FROM attack_surface_settings WHERE customer_code LIKE 'E2E\\_TWICE%'")[0]
    check("...with one row and one audit row each", stored == (10, 1, 1) and all(audited("settings_update", code) == 1 for code in codes))


async def one_version(api):
    (code,) = customers("E2E_VERSION", 1)
    path, rounds = f"/attack_surface/{code}/settings", []
    await api.ok("PUT", path, saved(udp_enabled=True))
    for version in range(1, 11):
        saves = [("PUT", path, saved(expected_version=version, extra_ports=[1000 * version + n])) for n in range(8)]
        rounds.append(await api.at_once(saves))
    check("eight saves of one version at once: one is saved, the others are a 409", rounds == [[200] + [409] * 7] * 10, str(rounds[0]))
    version = query("SELECT version FROM attack_surface_settings WHERE customer_code = %s", (code,))[0][0]
    check("...and the version counts the saves", version == audited("settings_update", code) == 11, str(version))


async def the_same_twice(api):
    (code,) = customers("E2E_SAME", 1)
    rounds = {"seeds": [], "exclusions": []}
    for n in range(10):
        rounds["seeds"].append(
            await api.at_once([("POST", f"/attack_surface/{code}/seeds", {"kind": "domain", "value": f"race{n}.com"})] * 8),
        )
        exclusion = {"kind": "name", "target": f"race{n}.com", "reason": "fragile"}
        rounds["exclusions"].append(await api.at_once([("POST", f"/attack_surface/{code}/exclusions", exclusion)] * 8))
    for what, table in (("seed", "attack_surface_seed"), ("exclusion", "attack_surface_exclusion")):
        answers = rounds[f"{what}s"]
        once = count(table, "customer_code = %s", code) == audited(f"{what}_create", code) == 10
        check(
            f"the same {what} eight times at once: added once, the others are a 409",
            answers == [[200] + [409] * 7] * 10 and once,
            str(answers[0]),
        )
    statuses = await api.at_once(
        [("POST", f"/attack_surface/{code}/seeds", {"kind": "domain", "value": f"other{n}.com"}) for n in range(20)],
    )
    check("20 different seeds at once: all are added", statuses == [200] * 20, str(Counter(statuses)))


async def imports(api):
    """Two admins import the same 40 facts in opposite order, so each adds a row the other waits for."""
    statuses, before = Counter(), deadlocks()
    codes = customers("E2E_IMPORT", 15)
    for code in codes:
        items, path = facts(code, 40), f"/attack_surface/{code}/seeds/import"
        statuses.update(await api.at_once([("POST", path, {"items": items}), ("POST", path, {"items": items[::-1]})]))
    details = f"{dict(statuses)}, {deadlocks() - before} deadlocks"
    check("the same import twice at once: done, or a 409", set(statuses) <= {200, 409} and statuses[200] >= 15, details)
    check("...every seed is there once, with its hints", all(seeds_of(code) == (40, 40) for code in codes))
    check("...and one audit row each", all(audited("seed_create", code) == 40 for code in codes))


def seeds_of(code):
    """How many seeds a customer has, and how many were looked up."""
    return query("SELECT COUNT(*), COUNT(hints) FROM attack_surface_seed WHERE customer_code = %s", (code,))[0]


async def removed_twice(api):
    (code,) = customers("E2E_REMOVED", 1)
    bodies = {
        "seed": {"kind": "domain", "value": "example.com"},
        "exclusion": {"kind": "name", "target": "example.com", "reason": "fragile"},
    }
    for what, body in bodies.items():
        path, rounds = f"/attack_surface/{code}/{what}s", []
        for _ in range(10):
            row_id = (await api.ok("POST", path, body))[what]["id"]
            rounds.append(await api.at_once([("DELETE", f"{path}/{row_id}")] * 4))
        once = audited(f"{what}_delete", code) == 10
        check(
            f"the same {what} removed four times at once: removed once, then gone",
            rounds == [[200, 404, 404, 404]] * 10 and once,
            str(rounds[0]),
        )


async def the_switch(api):
    statuses = await api.at_once([("PUT", "/attack_surface/global", {"scanning_enabled": bool(n % 2)}) for n in range(20)])
    rows = query("SELECT old_value, new_value FROM audit_log WHERE action = 'attack_surface.global_update' ORDER BY id")
    changes = [(json.loads(old)["scanning_enabled"], json.loads(new)["scanning_enabled"]) for old, new in rows]
    chained = [True, *(new for _, new in changes)]
    stored = bool(query("SELECT scanning_enabled FROM attack_surface_global WHERE id = 1")[0][0])
    check(
        "the deployment's switch set 20 times at once: each change starts from the one before",
        statuses == [200] * 20 and [old for old, _ in changes] == chained[:-1] and chained[-1] == stored,
        f"{len(changes)} changes",
    )
    await api.ok("PUT", "/attack_surface/global", {"scanning_enabled": True})


async def deleted_meanwhile(api):
    """Every kind of write while the customer is being deleted."""
    (kept, *codes), before, answers, deletions = customers("E2E_GONE", 31), deadlocks(), Counter(), Counter()
    everything = (("PUT", "settings", saved(udp_enabled=True)), ("POST", "seeds", {"kind": "domain", "value": "example.com"}))
    everything += (("POST", "exclusions", {"kind": "name", "target": "example.com", "reason": "fragile"}),)
    for method, what, body in everything:
        await api.ok(method, f"/attack_surface/{kept}/{what}", body)

    async def soon(method, path, body=None):
        await asyncio.sleep(random.random() * 0.04)
        return (await api.call(method, path, body)).status_code

    for code in codes:
        writes = [(method, f"/attack_surface/{code}/{what}", body) for method, what, body in everything]
        writes.append(("POST", f"/attack_surface/{code}/seeds/import", {"items": facts(code, 10)}))
        deletion, *statuses = await asyncio.gather(soon("DELETE", f"/customers/{code}"), *(soon(*write) for write in writes))
        answers.update(statuses)
        deletions[deletion] += 1
        if deletion != 200:
            await api.ok("DELETE", f"/customers/{code}")
    details = f"{dict(answers)}, {deadlocks() - before} deadlocks, the deletions {dict(deletions)}"
    check("setup saved while its customer is deleted: saved, a 404 or a 409", set(answers) <= {200, 404, 409}, details)
    left = {table: query(f"SELECT DISTINCT customer_code FROM {table} WHERE customer_code LIKE 'E2E\\_GONE%'") for table in A_CUSTOMERS}
    check("a deleted customer takes its setup along, and no one else's", left == dict.fromkeys(A_CUSTOMERS, ((kept,),)), str(left))


async def size(api, server):
    """20 customers with 500 seeds each. Twenty of the second one's lie in the first one's."""
    codes = customers("E2E_SIZE", 20)
    fill_table("user_customer_access", [{"user_id": 2, "customer_code": codes[0]}])
    rows = []
    for at, code in enumerate(codes):
        values = [("range", f"8.{at}.{n}.0/24") for n in range(250)] + [("domain", f"site{n}.customer{at}.com") for n in range(250)]
        if at == 1:
            values[:10] = [("range", f"8.0.{n}.7/32") for n in range(10)]
            values[-10:] = [("host", f"www.site{n}.customer0.com") for n in range(10)]
        rows += [{"customer_code": code, "kind": kind, "value": value, "source": "manual"} for kind, value in values]
    fill_table("attack_surface_seed", rows)
    print(f"  ({count('attack_surface_seed'):,} seeds)")

    def claimed(answer):
        return len(answer["seeds"]), Counter(seed["hints"]["claimed_elsewhere"] for seed in answer["seeds"])

    path = f"/attack_surface/{codes[0]}/seeds"
    await server.measured(
        "an admin's list",
        lambda: api.ok("GET", path),
        lambda found: claimed(found) == (500, {True: 20, False: 480}),
        within=5,
    )
    of_one = lambda: api.ok("GET", path, who=ANALYST)  # noqa: E731
    await server.measured(
        "...an analyst's, which says nothing of other customers",
        of_one,
        lambda found: claimed(found) == (500, {None: 500}),
        within=5,
    )
    (code,) = customers("E2E_NEW", 1)
    path = f"/attack_surface/{code}/seeds"
    one = {"kind": "range", "value": "8.3.0.0/16"}
    await server.measured(
        "adding one",
        lambda: api.ok("POST", path, one),
        lambda found: found["seed"]["hints"]["claimed_elsewhere"],
        within=5,
    )
    items = facts(code, 499)
    await server.measured(
        "499 suggestions",
        lambda: api.ok("GET", f"{path}/suggestions"),
        lambda found: len(found["suggestions"]) == 499,
        within=5,
    )
    with patch.object(hints, "refresh_later", AsyncMock()) as later:
        all_at_once = lambda: api.ok("POST", f"{path}/import", {"items": items})  # noqa: E731
        await server.measured("importing them", all_at_once, lambda found: found["message"] == "499 of 499 added", within=20)
    added = later.await_args.args[0]
    await server.measured(
        "...and looking them up afterwards",
        lambda: hints.refresh_later(added),
        lambda _: seeds_of(code) == (500, 500),
        within=60,
    )


async def scenarios():
    server, outside = tags.Server(), Outside()
    event.listen(async_engine.sync_engine, "before_cursor_execute", server.count)
    transport = httpx.ASGITransport(app=build_app(), raise_app_exceptions=False)
    try:
        with patch.object(lookups, "TRANSPORT", httpx.MockTransport(outside)):
            async with httpx.AsyncClient(transport=transport, base_url="http://e2e", timeout=120) as client:
                api = Api(client, {name: await AuthHandler().encode_token(name) for name in (ADMIN, ANALYST)})
                await basics(api, outside)
                for race in (first_saves, one_version, the_same_twice, imports, removed_twice, the_switch, deleted_meanwhile):
                    await race(api)
                await size(api, server)
    finally:
        event.remove(async_engine.sync_engine, "before_cursor_execute", server.count)
        await server.engine.dispose()
        await async_engine.dispose()


# -- the migration --


def agree():
    return tags.new_tables(NEW_TABLES) == NEW_TABLES and tags.model_differences(NEW_TABLES) == []


def replace_code_index(kind):
    """The index on ``customers.customer_code`` as ``UNIQUE INDEX`` or ``INDEX``."""
    with pymysql.connect(**mysql.APP, autocommit=True) as conn, conn.cursor() as cursor:
        relax_fk_restriction(conn)
        cursor.execute(f"ALTER TABLE customers DROP INDEX {CODE_INDEX}, ADD {kind} {CODE_INDEX} (customer_code)")


def migration():
    mysql.alembic("upgrade", PREVIOUS)
    customers("E2E_OLD", 2)
    before = tags.tables()
    begun = time.monotonic()
    apply_migrations()
    seconds, after = time.monotonic() - begun, tags.tables()
    check("a start on the release before adds the four tables", agree(), f"{seconds:.1f} s; {tags.model_differences(NEW_TABLES)}")
    check("...and touches no other", {name: after.get(name) for name in before} == before)
    switch = query("SELECT id, scanning_enabled, updated_by_username FROM attack_surface_global")
    check("...with no customer switched on", switch == ((1, 1, None),) and all(count(table) == 0 for table in A_CUSTOMERS), str(switch))
    query("UPDATE attack_surface_global SET scanning_enabled = 0")
    apply_migrations()
    off = query("SELECT scanning_enabled FROM attack_surface_global") == ((0,),)
    check("a second start changes nothing: a deployment switched off stays off", tags.tables() == after and off)
    mysql.alembic("downgrade", PREVIOUS)
    check("the downgrade drops the four tables, the inventory's before them, and no other", tags.tables() == before)

    replace_code_index("INDEX")
    fill_table("customers", [{"customer_code": "E2E_OLD_0", "customer_name": "the same code again"}])
    apply_migrations()
    check("the same start where duplicate customer codes kept the old index", agree())
    mysql.alembic("downgrade", PREVIOUS)
    query("DELETE FROM customers WHERE customer_name = 'the same code again'")
    replace_code_index("UNIQUE INDEX")
    apply_migrations()


def a_new_database():
    query("DROP DATABASE copilot", who=mysql.ROOT)
    query("CREATE DATABASE copilot", who=mysql.ROOT)
    apply_migrations()
    check("a new database gets the same", agree() and query("SELECT id, scanning_enabled FROM attack_surface_global") == ((1, 1),))


def main():
    os.environ.pop(lookups.ENABLED_ENV, None)
    for image, platform in mysql.SERVERS:
        print(f"\n{image}{' (emulated)' if platform else ''}")
        try:
            mysql.start(image, platform)
            migration()
            users = ((1, ADMIN, 1), (2, ANALYST, 2))
            fill_table("user", [{"id": i, "username": name, "email": f"{name}@example.com", "role_id": role} for i, name, role in users])
            asyncio.run(scenarios())
            a_new_database()
        finally:
            mysql.stop()
    failed = [label for label, passed in mysql.results if not passed]
    print(f"\n{len(mysql.results) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed or not mysql.results else 0)


if __name__ == "__main__":
    main()
