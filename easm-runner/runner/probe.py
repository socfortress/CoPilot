"""Probe jobs: each name over HTTP and TLS, connecting only to the addresses CoPilot vetted.

Most web services answer only when asked by name (SNI and the Host header), so web and
TLS detail comes from names. httpx resolves each name itself and may connect only to the
job's vetted addresses (``-allow``), whatever the name resolves to by then. S3, a CDN or a
load balancer can answer with other addresses at every lookup, so a name that leads httpx
to none it may connect to is asked again at its first vetted address, still by name. httpx
follows no redirect. tlsx connects to the vetted addresses with each name as SNI, grouped
so each name is tried only on its own addresses.

Records: one ``web`` per name and HTTP port asked for (``no_answer`` when httpx reported
nothing for it), and one ``tls`` per name, address and TLS port tlsx reported.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable

from runner.jobs import JobContext
from runner.jobs import JobFailure
from runner.layout import OUT_DIR
from runner.models import ProbeRequest
from runner.pd_output import NAME_STATUSES
from runner.pd_output import httpx_records
from runner.pd_output import tlsx_records
from runner.pd_output import web_record
from runner.profiles import process_rate

MAX_HTTP_RATE = 50

#: A name and an HTTP port to ask it on.
Ask = tuple[str, int]


def _ignore(_line: str) -> None:
    """Tool messages are never relayed or logged: they can name the customer's hosts."""


class ProbeJob:
    def __init__(self, ctx: JobContext, request: ProbeRequest) -> None:
        self.ctx = ctx
        self.request = request
        self.tools = ctx.toolchain.tools
        self.counts = {"web": 0, "web_ok": 0, "tls": 0, "tls_ok": 0}

    async def http(self) -> None:
        self.ctx.set_progress(step="http")
        vetted: dict[str, str] = {}
        for target in self.request.targets:
            vetted.setdefault(target.name, target.addresses[0])
        elsewhere = await self.ask(sorted(vetted), {(name, port) for name in vetted for port in self.request.http_ports})
        if elsewhere:
            # httpx's own form of curl's --resolve: the request still names the site, and nothing is looked up.
            pinned = [json.dumps({"target": name, "ip": vetted[name]}) for name in sorted({name for name, _ in elsewhere})]
            await self.ask(pinned, elsewhere, last=True)

    async def ask(self, lines: list[str], wanted: set[Ask], *, last: bool = False) -> set[Ask]:
        """Have httpx ask, and write what it says of the names and ports wanted. Returns those left to ask again."""
        settings = self.ctx.settings
        names_file = self.ctx.write_lines("names", lines)
        allowed = sorted({value for target in self.request.targets for value in target.addresses})
        allow_file = self.ctx.write_lines("allow", allowed)
        output = self.ctx.path(OUT_DIR, "httpx", ".jsonl")
        rate = min(MAX_HTTP_RATE, process_rate(settings.packet_budget, settings.max_concurrent))
        argv = [
            *self.tools["httpx"],
            "-l",
            str(names_file),
            "-p",
            ",".join(str(port) for port in sorted({port for _, port in wanted})),
            "-j",
            "-silent",
            "-nc",
            "-duc",
            "-probe",
            "-sc",
            "-title",
            "-server",
            "-ip",
            "-cname",
            "-cdn",
            "-td",
            "-tls-grab",
            "-hash",
            "sha256",
            "-ob",
            "-ct",
            "-cl",
            "-location",
            "-random-agent=false",
            "-H",
            f"User-Agent: {settings.user_agent}",
            "-timeout",
            "10",
            "-retries",
            "1",
            "-rl",
            str(rate),
            "-t",
            "25",
            "-allow",
            str(allow_file),
            *(["-r", ",".join(settings.resolvers)] if settings.resolvers else []),
        ]
        exit_code = await self.ctx.run(argv, feed=_ignore, stdout_path=output)
        if exit_code != 0:
            raise JobFailure("tool_failed")
        left = self.write_web(httpx_records(output), wanted, last=last)
        output.unlink(missing_ok=True)
        # Each look is a unit: a job stopped during the second keeps the first one's records.
        self.ctx.unit_done()
        return left

    def write_web(self, records: Iterable[dict], wanted: set[Ask], *, last: bool = False) -> set[Ask]:
        """One record per name and port wanted. An answer is written as it comes; a failure
        waits, since httpx can report a port's plain-HTTP fallback under another port; a failure
        before any connection (no address, an address outside the vetted ones) is the name's.
        Those aren't written but returned, to be asked again, unless this is the last look."""
        names = {name for name, _ in wanted}
        answered: set[Ask] = set()
        failures: dict[Ask, dict] = {}
        name_status: dict[str, str] = {}
        for record in records:
            name = record["name"]
            if name not in names:
                continue
            if record["status"] in NAME_STATUSES:
                name_status.setdefault(name, record["status"])
                continue
            key = (name, record["port"])
            if key not in wanted or key in answered:
                continue
            if record["status"] == "ok":
                answered.add(key)
                failures.pop(key, None)
                self._write_web(record)
            else:
                failures.setdefault(key, record)
        left: set[Ask] = set()
        for name, port in sorted(wanted - answered):
            failure = failures.get((name, port))
            if failure is None and name in name_status and not last:
                left.add((name, port))
            else:
                self._write_web(failure or web_record(name, port, name_status.get(name, "no_answer")))
        return left

    def _write_web(self, record: dict) -> None:
        self.ctx.write(record)
        self.counts["web"] += 1
        self.counts["web_ok"] += record["status"] == "ok"

    async def tls(self) -> None:
        self.ctx.set_progress(step="tls")
        groups: dict[tuple[str, ...], list[str]] = defaultdict(list)
        for target in self.request.targets:
            groups[tuple(sorted(target.addresses))].append(target.name)
        ports = ",".join(str(port) for port in self.request.tls_ports)
        for group_addresses, group_names in groups.items():
            addresses_file = self.ctx.write_lines("tls-addresses", group_addresses)
            # A file, not a comma list on the command line: a shared address can carry thousands of names.
            names_file = self.ctx.write_lines("tls-names", sorted(set(group_names)))
            output = self.ctx.path(OUT_DIR, "tlsx", ".jsonl")
            argv = [
                *self.tools["tlsx"],
                "-l",
                str(addresses_file),
                "-p",
                ports,
                "-sni",
                str(names_file),
                "-j",
                "-silent",
                "-nc",
                "-duc",
                "-tps",
                "-timeout",
                "10",
                "-retry",
                "1",
                "-c",
                "25",
            ]
            exit_code = await self.ctx.run(argv, feed=_ignore, stdout_path=output)
            if exit_code != 0:
                raise JobFailure("tool_failed")
            wanted = set(group_names)
            for record in tlsx_records(output):
                if record["name"] not in wanted or record["address"] not in group_addresses:
                    continue
                self.ctx.write(record)
                self.counts["tls"] += 1
                self.counts["tls_ok"] += record["status"] == "ok"
            output.unlink(missing_ok=True)
            # Each group is a unit: a job stopped during the next one keeps this one's records.
            self.ctx.unit_done()

    async def run(self) -> None:
        self.ctx.details.update(
            {
                "source": {"declared": list(self.ctx.settings.public_addresses)},
                "user_agent": self.ctx.settings.user_agent,
                "tools": {tool: self.ctx.toolchain.tool_versions.get(tool) for tool in ("httpx", "tlsx")},
                "counts": self.counts,
            },
        )
        if self.request.http_ports:
            await self.http()
        if self.request.tls_ports:
            await self.tls()


async def run(ctx: JobContext, request: ProbeRequest) -> None:
    await ProbeJob(ctx, request).run()
