"""Probe jobs: each name over HTTP and TLS, connecting only to the addresses CoPilot vetted.

Most web services answer only when asked by name (SNI and the Host header), so web and
TLS detail comes from names. httpx resolves each name itself and may connect only to the
job's vetted addresses (``-allow``): a name that now resolves elsewhere is reported
``not_allowed``, never probed. It follows no redirect. tlsx connects to the vetted
addresses with each name as SNI, grouped so each name is tried only on its own addresses.

Records: one ``web`` per name and HTTP port asked for (``no_answer`` when httpx reported
nothing for it), and one ``tls`` per name, address and TLS port tlsx reported.
"""

from __future__ import annotations

from collections import defaultdict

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


def _ignore(_line: str) -> None:
    """Tool messages are never relayed or logged: they can name the customer's hosts."""


class ProbeJob:
    def __init__(self, ctx: JobContext, request: ProbeRequest) -> None:
        self.ctx = ctx
        self.request = request
        self.tools = ctx.toolchain.tools
        self.counts = {"web": 0, "web_ok": 0, "tls": 0, "tls_ok": 0}

    async def http(self) -> None:
        settings = self.ctx.settings
        self.ctx.set_progress(step="http")
        names_file = self.ctx.write_lines("names", sorted({target.name for target in self.request.targets}))
        allowed = sorted({value for target in self.request.targets for value in target.addresses})
        allow_file = self.ctx.write_lines("allow", allowed)
        output = self.ctx.path(OUT_DIR, "httpx", ".jsonl")
        rate = min(MAX_HTTP_RATE, process_rate(settings.packet_budget, settings.max_concurrent))
        argv = [
            *self.tools["httpx"],
            "-l",
            str(names_file),
            "-p",
            ",".join(str(port) for port in self.request.http_ports),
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
        self.write_web(httpx_records(output))
        output.unlink(missing_ok=True)
        self.ctx.unit_done()

    def write_web(self, records) -> None:
        """One record per name and asked-for port. An answer is written as it comes; a failure
        waits, since httpx can report a port's plain-HTTP fallback under another port; a failure
        before any connection (no address, an address outside the vetted ones) is the name's."""
        wanted_names = {target.name for target in self.request.targets}
        ports = self.request.http_ports
        answered: set[tuple[str, int]] = set()
        failures: dict[tuple[str, int], dict] = {}
        name_status: dict[str, str] = {}
        for record in records:
            name = record["name"]
            if name not in wanted_names:
                continue
            if record["status"] in NAME_STATUSES:
                name_status.setdefault(name, record["status"])
                continue
            key = (name, record["port"])
            if record["port"] not in ports or key in answered:
                continue
            if record["status"] == "ok":
                answered.add(key)
                failures.pop(key, None)
                self._write_web(record)
            else:
                failures.setdefault(key, record)
        for name in sorted(wanted_names):
            for port in ports:
                if (name, port) in answered:
                    continue
                self._write_web(failures.get((name, port)) or web_record(name, port, name_status.get(name, "no_answer")))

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
