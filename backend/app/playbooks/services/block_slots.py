"""RB-8: the slot caps that bound how many Response Builder blocks execute at once.

A ``SlotCap`` is a first-come-first-served counting cap, like ``asyncio.Semaphore``, with three things a semaphore lacks:

- ``acquire(stop=...)`` gives up as soon as ``stop`` (an ``asyncio.Event``) is set, so a block queued for a slot of a
  run that was cancelled, or whose engine crashed, leaves at once instead of waiting for someone else's slot to free;
- ``charge()`` takes a unit even past the limit, for a write or change block the engine stopped waiting for (a
  timeout or a shutdown): it still holds its database session until its route returns, so the cap keeps counting it
  until it finishes (``BlockLease.charge_detached``), and no new block starts until the count is back under the limit;
- ``in_use``, ``waiting`` and ``free_now()`` say what it holds, so the engine can tell a queued block from one that
  hasn't started (``executor.queued_blocks``).

It never awaits while holding anything, so a holder never waits on another holder: caps taken in one fixed order
(run, launcher, process) can't deadlock, even at a limit of 1. Per event loop; never shared across loops.
"""
from __future__ import annotations

import asyncio
import contextvars
from collections import deque
from typing import Deque
from typing import Optional
from typing import Tuple


class SlotCap:
    """A FIFO counting cap whose waits can be stopped (``acquire``) and which can be over-charged (``charge``)."""

    def __init__(self, limit: int) -> None:
        self.limit = max(1, int(limit))
        self.in_use = 0
        self._waiters: Deque[asyncio.Future] = deque()

    @property
    def waiting(self) -> int:
        """How many acquires are queued now."""
        return sum(1 for fut in self._waiters if not fut.done())

    def free_now(self) -> bool:
        """Whether an acquire would be granted without waiting (nobody queued ahead, a unit free)."""
        return self.in_use < self.limit and self.waiting == 0

    def locked(self) -> bool:
        """Whether an acquire would wait (``asyncio.Semaphore.locked``'s meaning)."""
        return not self.free_now()

    def _wake(self) -> None:
        while self._waiters and self.in_use < self.limit:
            fut = self._waiters.popleft()
            if fut.done():  # a waiter that gave up (stopped or cancelled)
                continue
            self.in_use += 1  # granted on the waiter's behalf; it gives it back if it no longer wants it
            fut.set_result(True)

    async def acquire(self, stop: Optional[asyncio.Event] = None) -> bool:
        """Take one unit, first come first served: True once taken, False (nothing taken) when ``stop`` is set first.
        A cancellation of the caller takes nothing either (a unit granted in the same instant is given back)."""
        if stop is not None and stop.is_set():
            return False
        if self.free_now():
            self.in_use += 1
            return True
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiters.append(fut)
        stopper: Optional[asyncio.Task] = None
        try:
            if stop is None:
                await asyncio.shield(fut)
            else:
                stopper = asyncio.ensure_future(stop.wait())
                await asyncio.wait({fut, stopper}, return_when=asyncio.FIRST_COMPLETED)
        except BaseException:
            self._give_up(fut)
            raise
        finally:
            if stopper is not None and not stopper.done():
                stopper.cancel()
        if fut.done() and not fut.cancelled() and not (stop is not None and stop.is_set()):
            return True
        self._give_up(fut)
        return False

    def _give_up(self, fut: asyncio.Future) -> None:
        """A waiter leaves: a unit already granted to it is given back, else it leaves the queue."""
        if fut.done() and not fut.cancelled():
            self.release()
            return
        fut.cancel()
        try:
            self._waiters.remove(fut)
        except ValueError:
            pass

    def charge(self) -> None:
        """Count one more holder now, even past the limit (a detached block still holding its session)."""
        self.in_use += 1

    def release(self) -> None:
        """Give one unit back, and grant it to the first waiter."""
        if self.in_use > 0:
            self.in_use -= 1
        self._wake()

    async def __aenter__(self) -> "SlotCap":
        await self.acquire()
        return self

    async def __aexit__(self, *exc_info) -> None:
        self.release()


class BlockLease:
    """The shared caps (launcher, process) a block holds while it executes. A write or change block the engine stops
    waiting for (``executor._detach``) charges each of them once more, released when that task finishes, so the
    caps count every block still holding a database session."""

    def __init__(self, caps: Tuple[SlotCap, ...]) -> None:
        self.caps = caps

    def charge_detached(self, task: asyncio.Future) -> None:
        if task.done():
            return
        for cap in self.caps:
            cap.charge()

        def _release(_task: asyncio.Future) -> None:
            for cap in self.caps:
                cap.release()

        task.add_done_callback(_release)


#: The lease of the block executing in the current task (set by the engine around a block's execution; read by
#: ``executor._detach``). A task the block spawns inherits it (a copy of the context), so a detach is charged there too.
CURRENT_LEASE: contextvars.ContextVar[Optional[BlockLease]] = contextvars.ContextVar("playbooks_block_lease", default=None)
