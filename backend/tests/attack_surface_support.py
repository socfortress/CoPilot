"""Shared harness for the attack surface setup tests (#1468): an in-memory SQLite database with the real
tables, the real router and the app's own error handlers, with only token decoding, user lookup and
error logging replaced. The registries and Microsoft are an ``httpx.MockTransport`` (``Internet``), the
customers' WAFs a dictionary.

**Nothing outside may be asked while a request holds a database transaction**: the fakes check every
open session each time they are called.
"""

import asyncio
import contextlib
import os
import sqlite3
from types import SimpleNamespace
from typing import Any
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncConnection  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncEngine  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.connectors.talon.models.talon_v2  # noqa: E402,F401 - talon_connector_settings
from app.attack_surface.models.attack_surface import AttackSurfaceGlobal  # noqa: E402
from app.attack_surface.services import hints  # noqa: E402
from app.attack_surface.services import lookups  # noqa: E402
from app.attack_surface.services import seeds  # noqa: E402
from app.audit.models.audit import AuditLog  # noqa: E402
from app.auth.models.users import Role  # noqa: E402
from app.auth.models.users import User  # noqa: E402
from app.auth.models.users import UserCustomerAccess  # noqa: E402
from app.auth.utils import AuthHandler  # noqa: E402
from app.customer_waf.schema.customer_waf import WafSite  # noqa: E402
from app.db.db_session import get_db  # noqa: E402
from app.db.universal_models import CustomerKnowledgeItem  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from app.db.universal_models import CustomerWafInstance  # noqa: E402
from app.middleware import exception_handlers  # noqa: E402

TENANT = "72f988bf-86f1-41af-91ab-2d7cd011db47"
OTHER_TENANT = "11111111-2222-3333-4444-555555555555"

ROLES = {1: "admin", 2: "analyst", 4: "customer_user", 5: "responder"}
#: name -> (id, role id, the token's scopes, the customers assigned)
PEOPLE = {
    "admin": (1, 1, ["admin"], ()),
    "ana": (2, 2, ["analyst"], ("ACME",)),
    "second": (3, 1, ["admin"], ()),
    "portal": (4, 4, ["customer_user"], ("ACME",)),
    # A token still carrying "admin" after its user was made an analyst.
    "demoted": (5, 2, ["admin"], ("ACME",)),
    # The Talon service account, given the admin role: only its own refusal can stop it.
    "talon-analyst": (6, 1, ["admin"], ()),
    "rita": (7, 5, ["responder", "analyst"], ("ACME",)),
}
USERS = {name: SimpleNamespace(id=person[0], username=name, role_id=person[1]) for name, person in PEOPLE.items()}
TABLES = (
    "user",
    "role",
    "user_customer_access",
    "customers",
    "talon_connector_settings",
    "audit_log",
    "notification_outbox",
    "customer_knowledge_item",
    "customer_waf_instances",
    "attack_surface_settings",
    "attack_surface_seed",
    "attack_surface_exclusion",
    "attack_surface_global",
    "attack_surface_scan",
    "attack_surface_asset",
    "attack_surface_service",
    "attack_surface_event",
    "attack_surface_finding",
    "agents",
    "agent_asset_tag",
    "agent_automatic_tag",
    "agent_inventory_check",
    "criticality_rule",
    "agent_rule_level",
    "attack_surface_agent_match",
    "attack_surface_agent_decision",
    "attack_surface_agent_software",
    "attack_surface_match_software",
    "attack_surface_agent_vulnerability",
)


#: Where ``tests/e2e/attack_surface_inventory_mysql_e2e.py`` has the same tests run: its own throwaway MySQL server.
MYSQL = os.environ.get("ATTACK_SURFACE_TEST_MYSQL")
if MYSQL and "@127.0.0.1:13320/" not in MYSQL:
    raise RuntimeError("refusing to empty the tables of anything but the e2e's own server")


class Db:
    def __init__(self) -> None:
        self.engine = self._mysql() if MYSQL else self._sqlite()
        self._factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        self.open: List[AsyncSession] = []

    def _mysql(self) -> AsyncEngine:
        return create_async_engine(MYSQL, pool_size=20)

    def _sqlite(self) -> AsyncEngine:
        engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(engine.sync_engine, "connect")
        def _foreign_keys(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine

    async def _empty_tables(self, conn: AsyncConnection) -> None:
        """This test's own. The migrations made MySQL's."""
        if not MYSQL:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=[SQLModel.metadata.tables[name] for name in TABLES]))
            return
        await conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for name in TABLES:
            await conn.execute(text(f"TRUNCATE TABLE `{name}`"))
        await conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))

    @contextlib.asynccontextmanager
    async def session(self):
        """A session as the app opens one, known to ``check_idle`` until it closes."""
        async with self._factory() as session:
            self.open.append(session)
            try:
                yield session
            finally:
                self.open.remove(session)

    def check_idle(self) -> None:
        assert not any(session.in_transaction() for session in self.open), "a transaction is open while an outside service is asked"

    async def create(self) -> "Db":
        async with self.engine.begin() as conn:
            await self._empty_tables(conn)
        await self.add(*(Role(id=role_id, name=name, description=name) for role_id, name in ROLES.items()))
        await self.add(
            Customers(customer_code="ACME", customer_name="Acme Corp"),
            Customers(customer_code="GLOBEX", customer_name="Globex"),
            AttackSurfaceGlobal(id=1),
            *(
                User(id=i, username=name, password="x" * 8, email=f"{name}@example.com", role_id=role)
                for name, (i, role, _, _) in PEOPLE.items()
            ),
        )
        await self.add(*(UserCustomerAccess(user_id=i, customer_code=code) for i, _, _, codes in PEOPLE.values() for code in codes))
        return self

    async def add(self, *rows: Any) -> Any:
        """Store rows and answer the first one's id."""
        async with self._factory() as session:
            session.add_all(rows)
            await session.commit()
        return getattr(rows[0], "id", None) if rows else None

    async def rows(self, model: Any, *where: Any) -> list:
        async with self._factory() as session:
            return list((await session.execute(select(model).where(*where).order_by(model.id))).scalars().all())

    async def value(self, statement: Any) -> Any:
        """The first column of the first row a statement answers."""
        async with self._factory() as session:
            return (await session.execute(statement)).scalar()

    async def run(self, statement: Any) -> None:
        async with self._factory() as session:
            await session.execute(statement)
            await session.commit()

    async def saved(self) -> Any:
        """Everything stored, for ``back_to``."""
        async with self.engine.connect() as connection:
            if MYSQL:
                for name in TABLES:
                    await connection.execute(text(f"DROP TABLE IF EXISTS `saved_{name}`"))
                    await connection.execute(text(f"CREATE TABLE `saved_{name}` AS SELECT * FROM `{name}`"))
                return None
            copy = sqlite3.connect(":memory:", check_same_thread=False)
            await (await connection.get_raw_connection()).driver_connection.backup(copy)
            return copy

    async def back_to(self, saved: Any) -> None:
        async with self.engine.begin() as connection:
            if MYSQL:
                await self._empty_tables(connection)
                await connection.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
                for name in TABLES:
                    await connection.execute(text(f"INSERT INTO `{name}` SELECT * FROM `saved_{name}`"))
                await connection.execute(text("SET FOREIGN_KEY_CHECKS = 1"))
                return
            driver = (await connection.get_raw_connection()).driver_connection
            await driver._execute(saved.backup, driver._conn)


class Internet:
    """The registries and Microsoft's sign-in service. ``answers`` maps a URL to a response, an
    exception to raise, or a function of the request; a URL without one can't be reached."""

    def __init__(self, answers: Optional[Dict[str, Any]] = None) -> None:
        self.answers = answers or {}
        self.asked: List[httpx.Request] = []
        self.check: Callable[[], None] = lambda: None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.check()
        self.asked.append(request)
        answer = self.answers.get(str(request.url), httpx.ConnectError("unreachable"))
        answer = answer(request) if callable(answer) else answer
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def urls(self) -> List[str]:
        return [str(request.url) for request in self.asked]


def entra(domain: str) -> str:
    return f"https://login.microsoftonline.com/{domain}/.well-known/openid-configuration"


def arin(network: str) -> str:
    return f"https://rdap.arin.net/registry/ip/{network}"


def tenant_answer(tenant: str = TENANT) -> httpx.Response:
    return httpx.Response(200, json={"token_endpoint": f"https://login.microsoftonline.com/{tenant}/oauth2/token"})


def no_tenant_answer() -> httpx.Response:
    return httpx.Response(400, json={"error": "invalid_tenant", "error_description": "AADSTS90002: no such tenant"})


def network_answer(**overrides: Any) -> httpx.Response:
    """A registry's answer, in the shape ARIN gives."""
    document = {
        "objectClassName": "ip network",
        "handle": "NET-EXAMPLE-1",
        "name": "EXAMPLE-NET",
        "startAddress": "8.8.8.0",
        "endAddress": "8.8.8.255",
        "entities": [registrant("Example Corp")],
    }
    document.update(overrides)
    return httpx.Response(200, json=document, headers={"content-type": "application/rdap+json"})


def registrant(name: str, kind: str = "org", roles: tuple = ("registrant",)) -> Dict[str, Any]:
    return {
        "objectClassName": "entity",
        "handle": "EX-1",
        "roles": list(roles),
        "vcardArray": ["vcard", [["version", {}, "text", "4.0"], ["fn", {}, "text", name], ["kind", {}, "text", kind]]],
    }


def make_app(db: Db) -> FastAPI:
    from app.routers import attack_surface

    api = FastAPI()
    api.include_router(attack_surface.router)
    api.add_exception_handler(HTTPException, exception_handlers.custom_http_exception_handler)
    api.add_exception_handler(RequestValidationError, exception_handlers.validation_exception_handler)

    async def _session():
        async with db.session() as session:
            yield session

    api.dependency_overrides[get_db] = _session
    return api


class World:
    """Everything a scenario uses."""

    def __init__(self, db: Db, client: httpx.AsyncClient, internet: Internet, sites: Dict[str, Any]) -> None:
        self.db = db
        self.client = client
        self.internet = internet
        #: WAF name -> its sites, or an exception: what ``fetch_sites`` answers.
        self.sites = sites
        self.wafs_asked: List[str] = []

    async def call(self, method: str, path: str, body: Any = None, who: Optional[str] = "admin") -> httpx.Response:
        headers = {"Authorization": f"Bearer {who}"} if who else {}
        return await self.client.request(method, f"/attack_surface{path}", json=body, headers=headers)

    async def get(self, path: str, who: str = "admin") -> httpx.Response:
        return await self.call("GET", path, who=who)

    async def ok(self, method: str, path: str, body: Any = None, who: str = "admin") -> Dict[str, Any]:
        """A call that must succeed, and its answer."""
        response = await self.call(method, path, body, who)
        assert response.status_code == 200, response.text
        answer = response.json()
        assert answer["success"] is True and answer["message"]
        return answer

    async def refused(self, status: int, message: str, method: str, path: str, body: Any = None, who: str = "admin") -> None:
        """A call that must be refused with this status and message, and writes nothing."""
        before = await self.written()
        response = await self.call(method, path, body, who)
        assert (response.status_code, response.json()["message"]) == (status, message), response.text
        assert await self.written() == before, "a refused call wrote something"

    async def written(self) -> Dict[str, list]:
        """Every row a route can write."""
        found = {}
        for name in [name for name in TABLES if name.startswith("attack_surface_")] + ["audit_log"]:
            table = SQLModel.metadata.tables[name]
            async with self.db._factory() as session:
                found[name] = [tuple(row) for row in (await session.execute(select(table).order_by(table.c.id))).all()]
        return found

    async def audit(self) -> List[AuditLog]:
        return await self.db.rows(AuditLog)

    async def fact(self, kind: str, value: Dict[str, Any], code: str = "ACME", **overrides: Any) -> int:
        row = {"status": "approved", "source": "soc", "branch": "test", "updated_by_username": "admin", **overrides}
        return await self.db.add(CustomerKnowledgeItem(customer_code=code, kind=kind, value=value, **row))

    async def waf(self, name: str, sites: Any, code: str = "ACME", enabled: bool = True) -> int:
        self.sites[name] = sites
        row = CustomerWafInstance(
            customer_code=code,
            name=name,
            api_url=f"https://{name}.waf.test",
            service_token_encrypted="x",
            token_prefix="wafst_x",
            enabled=enabled,
        )
        return await self.db.add(row)


def site(site_id: str, hostname: str, name: str = "", enabled: bool = True) -> WafSite:
    return WafSite(
        id=site_id,
        name=name or hostname,
        hostname=hostname,
        upstream_url="http://127.0.0.1",
        is_enabled=enabled,
        detection_mode=False,
    )


def run(scenario: Any, monkeypatch: Any, internet: Optional[Internet] = None) -> Any:
    """Run ``scenario(world)`` on a fresh database, with nothing outside it reachable but the fakes."""
    internet = internet or Internet()
    monkeypatch.setattr(lookups, "TRANSPORT", httpx.MockTransport(internet))
    monkeypatch.delenv(lookups.ENABLED_ENV, raising=False)

    async def _inner():
        db = await Db().create()
        internet.check = db.check_idle
        transport = httpx.ASGITransport(app=make_app(db))
        sites: Dict[str, Any] = {}

        async def resolve_user(self, request, username):
            return USERS.get(username)

        stored = MagicMock()
        stored.__aenter__ = AsyncMock(return_value=MagicMock(commit=AsyncMock()))
        stored.__aexit__ = AsyncMock(return_value=False)
        logged = MagicMock(get_user_id_from_request=AsyncMock(return_value=None), log_error=AsyncMock())
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(AuthHandler, "decode_token", lambda self, token: (token, PEOPLE[token][2])))
            stack.enter_context(patch.object(AuthHandler, "_resolve_user", resolve_user))
            # The handlers log each refusal to the configured database.
            stack.enter_context(patch.object(exception_handlers, "AsyncSession", MagicMock(return_value=stored)))
            stack.enter_context(patch.object(exception_handlers, "Logger", MagicMock(return_value=logged)))
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                world = World(db, client, internet, sites)

                async def fetch_sites(waf):
                    db.check_idle()
                    world.wafs_asked.append(waf.name)
                    answer = sites[waf.name]
                    answer = await answer() if callable(answer) else answer
                    if isinstance(answer, BaseException):
                        raise answer
                    return answer

                stack.enter_context(patch.object(seeds, "fetch_sites", fetch_sites))
                stack.enter_context(patch.object(hints, "new_session", db.session))
                try:
                    return await scenario(world)
                finally:
                    await db.engine.dispose()

    return asyncio.run(_inner())


def saved(**overrides: Any) -> Dict[str, Any]:
    """A body for the settings PUT: the defaults, as a first save."""
    body = {
        "expected_version": 0,
        "enabled": False,
        "daily_enabled": True,
        "weekly_enabled": True,
        "udp_enabled": False,
        "ssl_enum_ciphers": False,
        "extra_ports": [],
        "max_rate": None,
        "windows": {
            "timezone": "UTC",
            "daily": {"start": "01:00", "hours": 6},
            "weekly": {"weekday": 4, "start": "22:00", "hours": 48},
        },
    }
    body.update(overrides)
    return body
