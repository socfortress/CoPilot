"""Storing a job's result (#1468): what the three kinds of job share. Each has a module of its own that reads
its records: ``ingest_discovery.py``, ``ingest_scan.py`` and ``ingest_probe.py``. The rules for what is stored
are in ``changes.py``, and what a result mentions on the side goes through ``clues.py``.

**No transaction is open while records are read**: they come from another machine, as slowly as it likes.

**So much silence at once is hardly the customer's doing.** When most names don't resolve, or most open ports
don't answer, the likelier reason is on this side: DNS is down, or something blocks the scanner's way out. Those
misses are left out, with a warning on the job. When it happens the third night in a row they count: a customer
can really have left.
"""

import ipaddress
from time import monotonic
from typing import Any
from typing import AsyncIterator
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional

from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.services.changes import Abandoned
from app.attack_surface.services.changes import Changes
from app.attack_surface.services.clues import MAX_NAMES_FOUND
from app.attack_surface.services.clues import Clues
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.history import History
from app.attack_surface.services.runner_client import JOB_ERRORS
from app.attack_surface.services.runner_client import parse_time
from app.attack_surface.services.runner_client import parse_version
from app.attack_surface.services.runner_client import parse_warnings
from app.attack_surface.services.scope import follow_seeds
from app.attack_surface.services.scope import load_scope
from app.attack_surface.utils import runs
from app.attack_surface.utils.addresses import is_public

#: Seconds between two signs of life.
BEAT = 60
#: Up to this many misses are always believed.
FEW = 3
#: From this many nights in a row on, so are any.
BELIEVED_AFTER = 3
#: A list of ports longer than this isn't kept.
MAX_PORT_LIST = 500

#: CoPilot's own warnings on a job, beside the runner's.
MOST_NAMES_FAILED = "most_names_failed"
MOST_PORTS_SILENT = "most_ports_silent"
NAMES_LEFT_OUT = "names_left_out"
CANDIDATES_LEFT_OUT = "candidates_left_out"
WILDCARD_NAMES_LEFT_OUT = "wildcard_names_left_out"

#: What a job keeps of its runner's summary as it is.
_KEPT = ("targets", "rate", "user_agent", "nmap", "chunks", "counts", "sources", "tools")
_GROUP = ("family", "targets", "started_at", "finished_at")


class Ingestion:
    """Stores one result. ``alive`` says that it is still being worked on, and answers whether the job still
    waits for that."""

    def __init__(
        self,
        session: AsyncSession,
        job: AttackSurfaceScan,
        summary: Dict[str, Any],
        alive: Callable[[], Awaitable[bool]],
    ) -> None:
        self.session = session
        self.job = job
        self.summary = summary
        self.changes = Changes(session, job)
        self.history = History(session, job)
        self.warnings = parse_warnings(summary.get("warnings"))
        # The runner's clock can be ahead of this one, and nothing was seen later than now: it would keep
        # what the next jobs see from being stored.
        self.now = naive_now()
        self.finished = min(parse_time(summary.get("finished_at")) or self.now, self.now)
        self.started = min(parse_time(summary.get("started_at")) or job.started_at or self.finished, self.finished)
        #: As of when it saw what it saw (``changes.py``, "Older results").
        self.observed = self.started
        self._alive = alive
        self._beaten_at = monotonic()

    async def read(self, records: AsyncIterator[Dict[str, Any]]) -> None:
        """Store what the records say."""
        raise NotImplementedError

    async def run(self, records: AsyncIterator[Dict[str, Any]]) -> Dict[str, Any]:
        """Store the result, and answer the job's columns that come from it, with its ``error_code``."""
        code = self.job.customer_code
        self.scope = await load_scope(self.session, code, self.now)
        await self.changes.load()
        await self.session.commit()
        self.clues = Clues(self.changes, self.history, self.scope)
        await self.read(records)
        self._left_out(CANDIDATES_LEFT_OUT, await self.clues.store_candidates(self.beat, self.observed))
        # The seeds may have changed while this ran.
        await self.changes.commit(lambda: follow_seeds(self.session, code, naive_now(), scan_id=self.job.id))
        error = (self.summary.get("error") or {}).get("code")
        ending = {
            "error_code": error if error in JOB_ERRORS else None,
            "started_at": self.started,
            "finished_at": self.finished,
            "runner_version": parse_version(self.summary.get("runner_version")),
            "nmap_version": parse_version((self.summary.get("nmap") or {}).get("version")),
            "summary": await self._kept(),
        }
        await self.session.commit()
        return ending

    # --- for the kinds --------------------------------------------------------------------------------

    async def beat(self) -> None:
        """Called between two transactions: a sign of life, once a minute."""
        if monotonic() - self._beaten_at < BEAT:
            return
        self._beaten_at = monotonic()
        if not await self._alive():
            raise Abandoned

    async def mostly(self, code: str, failed: int, asked: int) -> bool:
        """Whether so many of those ``asked`` failed that it isn't believed yet."""
        if self.job.trigger_type == runs.RECHECK or failed <= max(FEW, asked / 2):
            return False
        self.warnings[code] = await self.history.nights(code)
        return self.warnings[code] < BELIEVED_AFTER

    def _left_out(self, code: str, count: int) -> None:
        if count:
            self.warnings[code] = count

    def checked_from(self, version: int) -> Optional[str]:
        """The public address the runner's packets came from: the one it was told, else its own."""
        source = self.summary.get("source") or {}
        told = next((text for text in source.get("declared") or [] if ipaddress.ip_address(text).version == version), None)
        own = source.get(f"ipv{version}")
        return told or (own if own and is_public(ipaddress.ip_network(own)) else None)

    # --- what the job keeps ---------------------------------------------------------------------------

    def noted(self) -> Dict[str, Any]:
        """What this kind of job keeps, beside what they all do."""
        return {}

    async def _kept(self) -> Dict[str, Any]:
        said, found = self.summary, self.clues.names_found()
        self._left_out(NAMES_LEFT_OUT, max(len(found) - MAX_NAMES_FOUND, 0))
        kept: Dict[str, Any] = {name: said[name] for name in _KEPT if name in said}
        if said.get("groups") is not None:
            kept["groups"] = [{name: group[name] for name in _GROUP} for group in said["groups"]]
        if said.get("passes"):
            kept["passes"] = [
                {name: value for name, value in entry.items() if name != "ports" or len(value or "") <= MAX_PORT_LIST}
                for entry in said["passes"]
            ]
        kept["source"] = {f"ipv{version}": self.checked_from(version) for version in (4, 6)}
        kept.update(self.noted())
        kept["names_found"] = found[:MAX_NAMES_FOUND]
        kept["changes"] = await self._changes()
        kept["warnings"] = self._listed_warnings()
        return kept

    def _listed_warnings(self) -> List[Dict[str, Any]]:
        return [{"code": code, "count": count} for code, count in self.warnings.items()]

    async def _changes(self) -> Dict[str, Dict[str, int]]:
        """How much of each kind of change this job brought. Read from the journal: an ingest that started over
        has only seen the end of it."""
        counted = (
            select(AttackSurfaceEvent.baseline, AttackSurfaceEvent.kind, func.count())
            .where(AttackSurfaceEvent.scan_id == self.job.id)
            .group_by(AttackSurfaceEvent.baseline, AttackSurfaceEvent.kind)
        )
        changes: Dict[str, Dict[str, int]] = {"news": {}, "baseline": {}}
        for baseline, kind, count in (await self.session.execute(counted)).all():
            changes["baseline" if baseline else "news"][kind] = count
        return changes
