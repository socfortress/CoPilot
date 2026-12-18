"""What Nmap prints while it runs (``-d``), read for what its XML leaves out.

- **Which scripts ran.** The XML has a script's output only when it returned some, so a
  script that ran and found nothing looks the same there as one that never ran. At debug
  level 1 Nmap's script engine prints "NSE: Starting <script> against <target>." and
  "NSE: Finished …", or "… threw an error!", "Finished … Reason: <message>" (a script
  stopped by one of its own checks), or "… timed out" (nse_main.lua's Thread:d).
- **Which IPv6 targets had no route.** Nmap prints "setup_target: failed to determine
  route to <address>" on stderr, leaves the host out of its XML, and exits 0.
- **Whether raw sockets failed**, or packets couldn't be sent (a full connection-tracking
  table makes ``sendto`` fail with "Operation not permitted", and Nmap carries on, so the
  pass's misses mean nothing), and how far a pass has got (``--stats-every``).

A line counts only when it has one of these exact shapes, names a script on the
allowlist and a target the process was given. A hostile host could still forge such a
line if a script printed what the host sent at the start of a line (none on the list
does at debug level 1); the worst it could do is mark a script's outcome wrongly.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable
from dataclasses import dataclass

TARGET = r"(?P<target>[^\s()]+(?: \([^\s()]+\))?)"
SCRIPT = r"(?P<script>[a-z0-9][a-z0-9-]{0,63})"
FINISHED_REASON = re.compile(rf"^NSE: Finished {SCRIPT} against {TARGET}\. Reason: (?P<reason>.*)$")
STARTING = re.compile(rf"^NSE: Starting {SCRIPT} against {TARGET}\.$")
FINISHED = re.compile(rf"^NSE: Finished {SCRIPT} against {TARGET}\.$")
THREW = re.compile(rf"^NSE: {SCRIPT} against {TARGET} threw an error!$")
TIMED_OUT = re.compile(rf"^NSE: {SCRIPT} against {TARGET} timed out$")
NO_ROUTE = re.compile(r"failed to determine route to (?P<address>[0-9A-Fa-f:.]{2,45})\s*$")
PROGRESS = re.compile(r" Timing: About (?P<percent>[0-9]{1,3}(?:\.[0-9]+)?)% done")
RAW_SOCKET_FAILURES = (
    "requires root privileges",
    "Couldn't open a raw socket",
    "Failed to open device",
    "permission to capture",
)
SEND_ERRORS = re.compile(r"sendto in send_|Operation not permitted|No buffer space available")
FATAL = "QUITTING!"
MAX_REASON = 200


@dataclass
class ScriptEvents:
    started: bool = False
    finished: bool = False
    threw: bool = False
    timed_out: bool = False
    reason: str | None = None


def _canonical(address: str) -> str | None:
    try:
        return str(ipaddress.ip_address(address))
    except ValueError:
        return None


class NmapLog:
    """Feed it Nmap's output line by line; read what it found when the process ends."""

    def __init__(self, scripts: Iterable[str] = (), host_scripts: Iterable[str] = (), targets: Iterable[str] | None = None) -> None:
        self.scripts = frozenset(scripts)
        self.host_scripts = frozenset(host_scripts)
        self.targets = None if targets is None else frozenset(targets)
        # (script, address, port or None for a host script) -> what happened
        self.events: dict[tuple[str, str, int | None], ScriptEvents] = {}
        self.no_route: set[str] = set()
        self.raw_socket_failure = False
        self.send_errors = 0
        self.fatal = False
        self.percent: float | None = None
        self.lines = 0

    def _key(self, script: str, target: str) -> tuple[str, str, int | None] | None:
        if script not in self.scripts:
            return None
        if "(" in target:
            target = target[target.index("(") + 1 : -1]
        if script in self.host_scripts:
            address, port = _canonical(target), None
        else:
            host, _, port_text = target.rpartition(":")
            address = _canonical(host)
            port = int(port_text) if port_text.isdigit() and 0 < int(port_text) < 65536 else None
            if port is None:
                return None
        if address is None or (self.targets is not None and address not in self.targets):
            return None
        return script, address, port

    def _event(self, match: re.Match) -> ScriptEvents | None:
        key = self._key(match.group("script"), match.group("target"))
        if key is None:
            return None
        return self.events.setdefault(key, ScriptEvents())

    def feed(self, line: str) -> None:
        self.lines += 1
        line = line.rstrip("\r\n")
        if line.startswith("NSE: "):
            self._feed_nse(line)
            return
        match = NO_ROUTE.search(line)
        if match:
            address = _canonical(match.group("address"))
            if address and (self.targets is None or address in self.targets):
                self.no_route.add(address)
            return
        match = PROGRESS.search(line)
        if match:
            self.percent = min(float(match.group("percent")), 100.0)
            return
        if any(marker in line for marker in RAW_SOCKET_FAILURES):
            self.raw_socket_failure = True
        elif SEND_ERRORS.search(line):
            self.send_errors += 1
        if FATAL in line:
            self.fatal = True

    def _feed_nse(self, line: str) -> None:
        match = FINISHED_REASON.match(line)
        if match:
            events = self._event(match)
            if events:
                events.finished = True
                events.reason = match.group("reason")[:MAX_REASON]
            return
        for pattern, attribute in ((STARTING, "started"), (FINISHED, "finished"), (THREW, "threw"), (TIMED_OUT, "timed_out")):
            match = pattern.match(line)
            if match:
                events = self._event(match)
                if events:
                    setattr(events, attribute, True)
                return
