"""Scans for the attack surface tests (#1468), on the harness of ``attack_surface_support``.

``run_scans`` gives a scenario a ``Sky``: the setup tests' world with an internet, a copilot-easm that scans
it (``attack_surface_runner.py``), a MinIO and a clock, all in this process. ``night()`` lets a customer's
next night happen, from the scheduler's own ticks. Below it are rows, for tests that need no scan to have
made them.

Every address and name is a documentation one, so where the code asks whether an address is public the
tests answer (``documentation_is_public``).
"""

import contextlib
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Coroutine
from typing import Dict
from typing import Iterator
from typing import List
from typing import Optional
from typing import Tuple

import httpx
from sqlalchemy import event
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceExclusion
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.services import clues
from app.attack_surface.services import common
from app.attack_surface.services import ingestion
from app.attack_surface.services import news
from app.attack_surface.services import planning
from app.attack_surface.services import results
from app.attack_surface.services import retention
from app.attack_surface.services import runner_client
from app.attack_surface.services import scans
from app.attack_surface.services import scheduler
from app.attack_surface.services import scope as scopes
from app.attack_surface.utils import runs
from app.db.universal_models import NotificationOutbox
from app.notifications.schema.events import NotificationEvent
from app.notifications.services import outbox
from tests.attack_surface_runner import TOKEN
from tests.attack_surface_runner import FakeRunner
from tests.attack_surface_runner import Net
from tests.attack_surface_support import World
from tests.attack_surface_support import run

#: A Monday, two hours into the daily window of ``WINDOWS``.
NOW = datetime(2026, 12, 21, 3)
#: When its first weekly window opens.
FRIDAY = datetime(2026, 12, 25, 22)
MINUTE = timedelta(minutes=1)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
WINDOWS = {"timezone": "UTC", "daily": {"start": "01:00", "hours": 6}, "weekly": {"weekday": 4, "start": "22:00", "hours": 48}}

_DECLARED = {"ip": scopes.DECLARED_RANGE, "dns_domain": scopes.DECLARED_DOMAIN}


_ASSET = (
    "scope",
    "scope_reason",
    "discovery",
    "network",
    "edge",
    "edge_provider",
    "first_seen_at",
    "gone_at",
    "misses",
    "last_check_result",
)
_SERVICE = ("state", "name", "product", "version", "tls_cert_sha256", "http", "ssh_hostkeys", "checked_from", "first_seen_at", "gone_at")
_SERVICE += ("misses", "scripts")


def _seen(row: Any, columns: Tuple[str, ...]) -> Dict[str, Any]:
    return {column: getattr(row, column) for column in columns}


def documentation_is_public(network: Any) -> bool:
    """The rule of the tests: everything is public but 10.0.0.0/8."""
    return not str(network).startswith("10.")


# --- a sky full of scans --------------------------------------------------------------------------------


class Clock:
    """CoPilot's time. It stands still until a test moves it."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def aware(self) -> datetime:
        return self.now.replace(tzinfo=timezone.utc)


class FakeMinio:
    def __init__(self) -> None:
        self.objects: Dict[Tuple[str, str], bytes] = {}
        self.check: Callable[[], None] = lambda: None
        #: Raised by whatever is asked of it.
        self.problem: Optional[Exception] = None

    async def __call__(self) -> "FakeMinio":
        return self

    def _ask(self) -> None:
        self.check()
        if self.problem:
            raise self.problem

    async def bucket_exists(self, bucket: str) -> bool:
        self._ask()
        return any(name == bucket for name, _ in self.objects)

    async def make_bucket(self, bucket: str) -> None:
        self._ask()

    async def put_object(self, bucket: str, key: str, data: Any, length: int, part_size: int, **_: Any) -> None:
        self._ask()
        assert length == -1 and part_size >= 5 << 20
        content = b""
        while part := await data.read(part_size):
            content += part
        self.objects[(bucket, key)] = content

    async def remove_object(self, bucket: str, key: str) -> None:
        self._ask()
        self.objects.pop((bucket, key), None)

    async def close_session(self) -> None:
        return None


class Stopped(BaseException):
    """CoPilot's process ended. Nothing in the app catches it."""


class Sky:
    """What a scenario with scans uses. ``ACME`` is the customer unless a call says otherwise."""

    def __init__(self, world: World, net: Net, runner: FakeRunner, clock: Clock, minio: FakeMinio, spawned: List[Coroutine]) -> None:
        self.world = world
        self.db = world.db
        self.net = net
        self.runner = runner
        self.clock = clock
        self.minio = minio
        self._spawned = spawned
        #: The notifications whose delivery was started: from the outbox, and without it.
        self.kicked: List[NotificationEvent] = []
        self.emitted: List[NotificationEvent] = []

    async def customer(self, *seeds: str, code: str = "ACME", **overrides: Any) -> None:
        """Switched on and confirmed, with daily runs only, and what it declares: a range, or a domain."""
        await self.db.add(settings(code, **{"weekly_enabled": False, **overrides}))
        await self.db.add(*(seed("range" if "/" in value else "domain", value, code, created_at=NOW - 9 * DAY) for value in seeds))

    # --- time

    async def settle(self) -> None:
        """Let what runs beside the scheduler finish."""
        while self._spawned:
            await self._spawned.pop(0)

    async def tick(self, minutes: float = 1) -> Dict[str, int]:
        """The scheduler's minute, so many minutes after the last."""
        self.clock.now += timedelta(minutes=minutes)
        try:
            did = await scheduler.run_tick()
            await self.settle()
            return did
        except Stopped:
            for lost in self._spawned:
                lost.close()
            self._spawned.clear()
            return {}

    async def night(self, at: Optional[datetime] = None) -> List[AttackSurfaceScan]:
        """The next daily window, or the time ``at``, until every run has ended. Its jobs."""
        last = await self.db.value(select(func.max(AttackSurfaceScan.id))) or 0
        self.clock.now = at or (self.clock.now if not last else self._tomorrow())
        for _ in range(100):
            await self.tick(5)
            new = await self.jobs(AttackSurfaceScan.id > last)
            if new and not any(job.status in runs.ACTIVE for job in new):
                return new
        raise AssertionError(f"the night didn't end: {[(job.kind, job.profile, job.status, job.error_code) for job in new]}")

    def _tomorrow(self) -> datetime:
        return (self.clock.now + DAY).replace(hour=1, minute=0)

    async def between(self, start: datetime, end: datetime, minutes: float = 15) -> List[AttackSurfaceScan]:
        """What the scheduler does from ``start`` to ``end``, looked at less often while nothing runs. The jobs it
        queued."""
        before = {job.id for job in await self.jobs()}
        self.clock.now = start - timedelta(minutes=minutes)
        while self.clock.now < end:
            await self.tick(minutes if self.runner.jobs or self.clock.now < start else max(minutes, 60))
        return [job for job in await self.jobs() if job.id not in before]

    async def weekend(self, number: int = 0) -> List[AttackSurfaceScan]:
        """The weekly window, the first one after ``NOW`` or a later one. The daily runs in it aren't told apart."""
        friday = FRIDAY + number * timedelta(days=7)
        return await self.between(friday, friday + timedelta(hours=48))

    # --- a backend that stops

    @contextlib.contextmanager
    def stopping(self, at: Optional[Tuple[str, int]] = None) -> Iterator[List[Tuple[str, int]]]:
        """End CoPilot ``at`` one of its commits: ``("after", 7)`` is right after the seventh that wrote something,
        and ``("before", 7)`` just before it. Answers the ends that make a difference, as they are passed: one
        before a commit does when copilot-easm or MinIO was told something the database doesn't know yet."""
        commit, engine = AsyncSession.commit, self.db.engine.sync_engine
        passed: List[Tuple[str, int]] = []
        wrote, told, number = [False], [self._told()], [0]

        def note(_connection: Any, _cursor: Any, statement: str, *_: Any) -> None:
            wrote[0] = wrote[0] or statement.startswith(("INSERT", "UPDATE", "DELETE"))

        def pass_by(when: str) -> None:
            passed.append((when, number[0]))
            if passed[-1] == at:
                raise Stopped

        async def and_stop(session: AsyncSession) -> None:
            if not wrote[0]:
                return await commit(session)
            number[0] += 1
            if told[0] != self._told():
                told[0] = self._told()
                pass_by("before")
            await commit(session)
            wrote[0] = False
            pass_by("after")

        event.listen(engine, "before_cursor_execute", note)
        AsyncSession.commit = and_stop  # type: ignore[method-assign]
        try:
            yield passed
        finally:
            AsyncSession.commit = commit  # type: ignore[method-assign]
            event.remove(engine, "before_cursor_execute", note)

    def _told(self) -> int:
        return sum(method != "GET" for method, _ in self.runner.asked) + len(self.minio.objects)

    async def saved(self) -> Tuple[Any, ...]:
        """Everything as it is now, for ``back_to``. While the runner has no job."""
        assert not self.runner.jobs
        return await self.db.saved(), self.clock.now, dict(self.minio.objects)

    async def back_to(self, saved: Tuple[Any, ...]) -> None:
        stored, self.clock.now, objects = saved
        await self.db.back_to(stored)
        self.runner.restart()
        self.runner.asked.clear()
        self.minio.objects = dict(objects)

    # --- what is stored

    async def jobs(self, *where: Any) -> List[AttackSurfaceScan]:
        return await self.db.rows(AttackSurfaceScan, *where)

    async def assets(self, code: str = "ACME") -> Dict[str, AttackSurfaceAsset]:
        return {row.value: row for row in await self.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.customer_code == code)}

    async def asset(self, value: str, code: str = "ACME") -> AttackSurfaceAsset:
        return (await self.assets(code))[value]

    async def ports(self, value: str, code: str = "ACME") -> Dict[int, AttackSurfaceService]:
        """An asset's ports by number."""
        asset = await self.asset(value, code)
        return {row.port: row for row in await self.db.rows(AttackSurfaceService, AttackSurfaceService.asset_id == asset.id)}

    async def events(self, *kinds: str, since: int = 0, news: bool = True) -> List[Tuple[Any, ...]]:
        """What the journal says after event ``since``: ``(kind, asset, port, detail)``. Only news, unless told otherwise."""
        assets = {row.id: row.value for row in await self.db.rows(AttackSurfaceAsset)}
        services = {row.id: row.port for row in await self.db.rows(AttackSurfaceService)}
        found = await self.db.rows(AttackSurfaceEvent, AttackSurfaceEvent.id > since)
        return [
            (row.kind, assets[row.asset_id], services.get(row.service_id), row.detail)
            for row in found
            if (not kinds or row.kind in kinds) and not (news and row.baseline)
        ]

    async def last_event(self) -> int:
        return await self.db.value(select(func.max(AttackSurfaceEvent.id))) or 0

    async def told(self, since: int = 0) -> List[NotificationEvent]:
        """The notifications in the outbox, but for its first ``since``."""
        return [NotificationEvent.model_validate_json(row.event_json) for row in (await self.db.rows(NotificationOutbox))[since:]]

    async def inventory(self, code: str = "ACME") -> Dict[str, Any]:
        """Everything stored about a customer that a person would see, but for ids and when it was last looked at."""
        found: Dict[str, Any] = {}
        for value, row in (await self.assets(code)).items():
            states = {search: {**entry, "at": None} for search, entry in (row.port_states or {}).items()}
            ports = {number: _seen(service, _SERVICE) for number, service in (await self.ports(value, code)).items()}
            found[value] = {**_seen(row, _ASSET), "states": states, "ports": ports}
        for (rule, where), row in (await self.findings()).items():
            found[f"{rule} {where}"] = _seen(row, ("severity", "evidence", "first_seen_at", "opened_at"))
        return found

    async def findings(self, status: str = "open") -> Dict[Tuple[str, str], AttackSurfaceFinding]:
        """``(rule, "asset:port")`` -> the finding."""
        assets = {row.id: row.value for row in await self.db.rows(AttackSurfaceAsset)}
        services = {row.id: row.port for row in await self.db.rows(AttackSurfaceService)}
        rows = await self.db.rows(AttackSurfaceFinding, AttackSurfaceFinding.status == status)
        return {(row.rule, f"{assets[row.asset_id]}:{services[row.service_id]}"): row for row in rows}


def run_scans(scenario: Callable[[Sky], Awaitable[Any]], monkeypatch: Any, net: Optional[Net] = None) -> Any:
    """Run ``scenario(sky)`` on a fresh database, with nothing outside it reachable but the fakes."""

    async def under_the_sky(world: World) -> Any:
        clock, minio, internet, spawned = Clock(), FakeMinio(), net or Net(), []
        runner = FakeRunner(internet, clock)
        runner.check = minio.check = world.db.check_idle
        monkeypatch.setenv(runner_client.URL_ENV, "http://copilot-easm.test")
        monkeypatch.setenv(runner_client.TOKEN_ENV, TOKEN)
        monkeypatch.setattr(runner_client, "TRANSPORT", httpx.MockTransport(runner))
        monkeypatch.setattr(results, "new_client", minio)
        monkeypatch.setattr(scans, "new_session", world.db.session)
        monkeypatch.setattr(scans, "spawn", spawned.append)
        monkeypatch.setattr(common, "now_utc", clock.aware)
        monkeypatch.setattr(retention, "_last", None)
        for module in (clues, ingestion, planning):
            monkeypatch.setattr(module, "is_public", documentation_is_public)
        sky = Sky(world, internet, runner, clock, minio, spawned)
        monkeypatch.setattr(outbox, "kick", lambda event: (runner.check(), sky.kicked.append(event)))
        monkeypatch.setattr(news, "emit", lambda event: (runner.check(), sky.emitted.append(event)))
        try:
            return await scenario(sky)
        finally:
            for left in spawned:
                left.close()

    return run(under_the_sky, monkeypatch)


# --- rows -----------------------------------------------------------------------------------------------


def settings(code: str = "ACME", **overrides: Any) -> AttackSurfaceSettings:
    """Switched on and confirmed."""
    confirmed = {"acknowledged_text_version": 1, "acknowledged_by_username": "admin", "acknowledged_at": NOW - 9 * DAY}
    return AttackSurfaceSettings(customer_code=code, **{"enabled": True, "windows": WINDOWS, "extra_ports": [], **confirmed, **overrides})


def seed(kind: str, value: str, code: str = "ACME", **more: Any) -> AttackSurfaceSeed:
    family = (6 if ":" in value else 4) if kind == "range" else None
    return AttackSurfaceSeed(customer_code=code, kind=kind, value=value, family=family, source="manual", **more)


def exclusion(target: str, code: str = "ACME", expires_at: Optional[datetime] = None) -> AttackSurfaceExclusion:
    kind = "range" if "/" in target else "name"
    return AttackSurfaceExclusion(customer_code=code, kind=kind, target=target, reason="fragile", expires_at=expires_at)


def asset(value: str, verdict: Optional[scopes.Verdict] = None, code: str = "ACME", **more: Any) -> AttackSurfaceAsset:
    """An address or a name, by default one the seeds declare."""
    kind = "ip" if value[0].isdigit() or ":" in value else "dns_domain"
    verdict = verdict or _DECLARED[kind]
    seen = {"discovery": {"seed": None, "steps": []}, "first_seen_at": NOW - 9 * DAY, "last_seen_at": NOW - DAY}
    row = {"scope": verdict.scope, "scope_reason": verdict.reason, "confidence": verdict.confidence}
    return AttackSurfaceAsset(customer_code=code, kind=kind, value=value, **{**seen, **row, **more})


def name(value: str, *addresses: str, checked_at: datetime = NOW, **more: Any) -> AttackSurfaceAsset:
    """A name that led to these addresses when it was last looked up."""
    network = {"a": [a for a in addresses if ":" not in a], "aaaa": [a for a in addresses if ":" in a], "cname": [], "wildcard": False}
    return asset(value, network=network, last_checked_at=checked_at, last_check_result="resolved" if addresses else "no_address", **more)


def service(asset_id: int, port: int, code: str = "ACME", **more: Any) -> AttackSurfaceService:
    seen = {"first_seen_at": NOW - 9 * DAY, "last_seen_at": NOW - DAY}
    return AttackSurfaceService(asset_id=asset_id, customer_code=code, port=port, **{"transport": "tcp", "state": "open", **seen, **more})


def job(stage: str, status: str = "completed", code: str = "ACME", plan: Optional[Dict[str, Any]] = None, **more: Any) -> AttackSurfaceScan:
    """A job of a run, by default one of tonight's daily run that ended ten minutes ago."""
    began = more.pop("began", NOW - HOUR)
    row = {
        "run_id": "tonight",
        "kind": runs.KINDS[stage],
        "profile": "daily",
        "trigger_type": "schedule",
        "queued_at": began,
        "started_at": began,
        "status_changed_at": NOW - timedelta(minutes=10),
    }
    sent = more.pop("sent", {})
    return AttackSurfaceScan(
        customer_code=code,
        status=status,
        request={"plan": {"stage": stage, **(plan or {})}, **sent},
        **{**row, **more},
    )
