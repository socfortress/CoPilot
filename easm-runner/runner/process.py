"""Starting a tool, reading what it prints, and stopping it with everything it started.

Every tool runs from an argument list (never a shell), in a session of its own, with an
environment the runner builds from scratch, so stopping a job stops the whole process
group: Nmap and anything it forked.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
from collections.abc import Callable
from pathlib import Path

TERMINATE_GRACE_SECONDS = 10
READER_GRACE_SECONDS = 10
READ_CHUNK = 64 * 1024
MAX_LINE = 64 * 1024


def signal_group(pid: int, signal_number: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal_number)


async def read_lines(stream: asyncio.StreamReader, feed: Callable[[str], None]) -> None:
    """Pass each line of `stream` to `feed`; a line longer than MAX_LINE is dropped."""
    pending = b""
    dropping = False
    while True:
        chunk = await stream.read(READ_CHUNK)
        if not chunk:
            break
        pending += chunk
        *lines, pending = pending.split(b"\n")
        for line in lines:
            if dropping:
                dropping = False
                continue
            feed(line.decode("utf-8", "replace"))
        if len(pending) > MAX_LINE:
            pending = b""
            dropping = True
    if pending and not dropping:
        feed(pending.decode("utf-8", "replace"))


async def terminate(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    signal_group(process.pid, signal.SIGTERM)
    try:
        await asyncio.wait_for(process.wait(), TERMINATE_GRACE_SECONDS)
    except TimeoutError:
        signal_group(process.pid, signal.SIGKILL)
        await process.wait()


async def run(
    argv: list[str],
    *,
    env: dict[str, str],
    cwd: Path,
    feed: Callable[[str], None],
    stdout_path: Path | None = None,
    on_start: Callable[[asyncio.subprocess.Process], None] | None = None,
) -> int | None:
    """Run `argv` to its end and return its exit code. With `stdout_path`, standard output
    goes to that file and standard error to `feed`; without, both go to `feed`. Cancelled,
    it stops the process group and re-raises."""
    handle = None
    if stdout_path is not None:
        descriptor = os.open(stdout_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        handle = os.fdopen(descriptor, "wb")
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            env=env,
            cwd=str(cwd),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=handle if handle is not None else asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE if handle is not None else asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
    finally:
        if handle is not None:
            # The child has its own copy of the descriptor.
            handle.close()
    if on_start is not None:
        on_start(process)
    reader = asyncio.create_task(read_lines(process.stderr if handle is not None else process.stdout, feed))
    try:
        returncode = await process.wait()
    except asyncio.CancelledError:
        await terminate(process)
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)
        raise
    finally:
        # Whatever the tool started goes with it.
        signal_group(process.pid, signal.SIGKILL)
    try:
        await asyncio.wait_for(reader, READER_GRACE_SECONDS)
    except TimeoutError:
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)
    return returncode
