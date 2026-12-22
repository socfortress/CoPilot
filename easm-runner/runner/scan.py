"""Scan jobs: a profile's Nmap passes over the job's addresses, 256 at a time.

For each chunk of addresses (one family at a time), the profile's discovery passes run
first (raw SYN scans, or the UDP pass), then, for the daily and weekly profiles, the
enrichment passes on the open TCP ports only: version detection and the service scripts
in an unprivileged connect scan, then the TLS scripts on the ports where version
detection found TLS (and on RDP). Hosts are grouped by their exact set of open ports, so
each enrichment process scans exactly the ports it reports on. A chunk's host records are
written when the chunk is done: a job stopped later keeps every finished chunk.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field

from runner import addresses
from runner.jobs import JobContext
from runner.jobs import JobFailure
from runner.jobs import stamp
from runner.layout import OUT_DIR
from runner.models import ScanRequest
from runner.nmap_xml import HostResult
from runner.nmap_xml import NmapOutputError
from runner.nmap_xml import NmapRun
from runner.nmap_xml import ScriptResult
from runner.nmap_xml import parse_file
from runner.nse_log import NmapLog
from runner.nse_log import ScriptEvents
from runner.profiles import CIPHER_SCRIPT
from runner.profiles import ENRICHED
from runner.profiles import HOST_SCRIPTS
from runner.profiles import MAX_ENRICHED_PORTS
from runner.profiles import PROFILE_PASSES
from runner.profiles import SERVICE_SCRIPTS
from runner.profiles import TLS_SCRIPTS
from runner.profiles import UDP_SCRIPTS
from runner.profiles import discovery_arguments
from runner.profiles import is_tls_port
from runner.profiles import process_rate
from runner.profiles import services_arguments
from runner.profiles import tls_arguments
from runner.profiles import udp_arguments
from runner.scripts import script_record
from runner.textutil import text_or_none

SCRIPT_ORDER = (*TLS_SCRIPTS, CIPHER_SCRIPT, *SERVICE_SCRIPTS)
SERVICE_FIELDS = (
    ("name", 64),
    ("product", 256),
    ("version", 256),
    ("extrainfo", 512),
    ("ostype", 64),
    ("devicetype", 64),
    ("hostname", 253),
    ("tunnel", 16),
    ("method", 16),
)
CPE = re.compile(r"^cpe:/[aho](?::[^\s:]{0,128}){1,6}$")


def clean_service(service: dict | None) -> dict | None:
    """Nmap's service fields, cleaned and bounded. ``servicefp`` (the raw fingerprint of an
    unknown service) is dropped; a CPE that isn't a CPE 2.2 URI is dropped."""
    if not service:
        return None
    cleaned: dict = {}
    for key, limit in SERVICE_FIELDS:
        text = text_or_none(service.get(key), limit)
        if text:
            cleaned[key] = text
    if isinstance(service.get("conf"), int):
        cleaned["conf"] = service["conf"]
    cpes = []
    for cpe in service.get("cpe") or []:
        if isinstance(cpe, str) and len(cpe) <= 256 and CPE.match(cpe) and cpe not in cpes:
            cpes.append(cpe)
    if cpes:
        cleaned["cpe"] = cpes[:8]
    return cleaned or None


def _canonical(address: str) -> str | None:
    try:
        return str(ipaddress.ip_address(address))
    except ValueError:
        return None


@dataclass
class ScriptSeen:
    events: ScriptEvents | None = None
    result: ScriptResult | None = None
    nmap_version: str | None = None


@dataclass
class PortSeen:
    protocol: str
    port: int
    reason: str | None
    found_by: list[str] = field(default_factory=list)
    # What the unprivileged connect scan saw on the port (it may have closed since).
    connect_state: str | None = None
    service: dict | None = None
    scripts: dict[str, ScriptSeen] = field(default_factory=dict)

    def record(self) -> dict:
        return {
            "protocol": self.protocol,
            "port": self.port,
            "state": "open",
            "reason": self.reason,
            "found_by": self.found_by,
            "connect_state": self.connect_state,
            "service": self.service,
            "scripts": _script_records(self.scripts),
        }


@dataclass
class HostSeen:
    address: str
    family: int
    passes: dict[str, dict] = field(default_factory=dict)
    ports: dict[tuple[str, int], PortSeen] = field(default_factory=dict)
    host_scripts: dict[str, ScriptSeen] = field(default_factory=dict)
    # Version detection and scripts: done, timed_out, failed, skipped_too_many_ports,
    # not_needed (no open TCP port), or None for the UDP profile (one pass does all).
    enrichment: str | None = None

    def state(self) -> str:
        states = [entry["state"] for entry in self.passes.values()]
        if "no_route" in states:
            return "no_route"
        if "done" in states:
            return "up"
        if "timed_out" in states:
            return "timed_out"
        return "missing"

    def open_tcp_ports(self) -> list[int]:
        return sorted(port for protocol, port in self.ports if protocol == "tcp")

    def record(self) -> dict:
        return {
            "type": "host",
            "address": self.address,
            "family": self.family,
            "state": self.state(),
            "passes": self.passes,
            "enrichment": self.enrichment,
            "ports": [self.ports[key].record() for key in sorted(self.ports)],
            "host_scripts": _script_records(self.host_scripts),
        }


def _script_records(seen: dict[str, ScriptSeen]) -> list[dict]:
    records = []
    for script_id in [*[s for s in SCRIPT_ORDER if s in seen], *sorted(s for s in seen if s not in SCRIPT_ORDER)]:
        entry = seen[script_id]
        record = script_record(script_id, entry.events, entry.result, entry.nmap_version)
        if record is not None:
            records.append(record)
    return records


@dataclass
class PassSummary:
    name: str
    family: int
    protocol: str
    arguments: list[str]
    ports: str | None = None
    processes: int = 0
    hosts: int = 0
    timed_out_hosts: int = 0
    no_route_hosts: int = 0
    send_errors: int = 0
    elapsed_seconds: float = 0.0

    def public(self) -> dict:
        return {
            "name": self.name,
            "family": self.family,
            "protocol": self.protocol,
            "arguments": self.arguments,
            "ports": self.ports,
            "processes": self.processes,
            "hosts": self.hosts,
            "timed_out_hosts": self.timed_out_hosts,
            "no_route_hosts": self.no_route_hosts,
            "send_errors": self.send_errors,
            "elapsed_seconds": round(self.elapsed_seconds, 2),
        }


def _without_ports(arguments: list[str]) -> list[str]:
    """An enrichment pass's arguments without its per-group port list."""
    result = []
    skip = False
    for argument in arguments:
        if skip:
            skip = False
            continue
        if argument == "-p":
            skip = True
            result.append("-p")
            result.append("<open ports>")
            continue
        result.append(argument)
    return result


class ScanJob:
    def __init__(self, ctx: JobContext, request: ScanRequest) -> None:
        self.ctx = ctx
        self.request = request
        self.toolchain = ctx.toolchain
        settings = ctx.settings
        self.rate = process_rate(settings.packet_budget, settings.max_concurrent, request.options.max_rate)
        self.user_agent = settings.user_agent
        self.passes: dict[tuple[str, int], PassSummary] = {}
        self.counts = {"hosts_up": 0, "hosts_timed_out": 0, "hosts_no_route": 0, "hosts_missing": 0, "open_ports": 0}
        self.versions: set[str] = set()

    # --- One Nmap process --------------------------------------------------------------

    async def nmap(self, arguments: list[str], targets: list[str], *, raw: bool, log: NmapLog, step: dict) -> NmapRun:
        targets_file = self.ctx.write_lines("targets", targets)
        xml = self.ctx.path(OUT_DIR, "nmap", ".xml")
        command = self.toolchain.nmap_raw_cmd if raw else self.toolchain.nmap_cmd
        argv = [*command, *arguments, "-iL", str(targets_file), "-oX", str(xml)]

        def feed(line: str) -> None:
            log.feed(line)
            if log.percent is not None:
                self.ctx.job.progress["percent"] = log.percent

        self.ctx.set_progress(**step)
        try:
            exit_code = await self.ctx.run(argv, feed=feed)
            if exit_code != 0:
                raise JobFailure("no_raw_socket" if raw and log.raw_socket_failure else "nmap_failed")
            try:
                run = await asyncio.to_thread(parse_file, xml)
            except NmapOutputError:
                raise JobFailure("output_invalid") from None
            if run.exit == "error":
                raise JobFailure("nmap_failed")
            if run.version:
                self.versions.add(run.version)
            return run
        finally:
            xml.unlink(missing_ok=True)
            targets_file.unlink(missing_ok=True)

    def _pass(self, name: str, family: int, protocol: str, arguments: list[str]) -> PassSummary:
        key = (name, family)
        if key not in self.passes:
            self.passes[key] = PassSummary(name=name, family=family, protocol=protocol, arguments=arguments)
        return self.passes[key]

    def _record_hosts(
        self,
        summary: PassSummary,
        run: NmapRun,
        log: NmapLog,
        seen: dict[str, HostSeen],
        asked: list[str],
    ) -> dict[str, HostResult]:
        """Each asked host's state in this pass. Returns the hosts Nmap reported, by address."""
        summary.processes += 1
        summary.hosts += len(asked)
        summary.elapsed_seconds += run.elapsed or 0.0
        summary.send_errors += log.send_errors
        if summary.ports is None:
            for info in run.scaninfo:
                if info.protocol == summary.protocol and info.services:
                    summary.ports = info.services
                    break
        reported: dict[str, HostResult] = {}
        for host in run.hosts:
            address = _canonical(host.address)
            if address in seen and address in asked:
                reported[address] = host
        for address in asked:
            host = reported.get(address)
            entry: dict
            if host is None:
                no_route = address in log.no_route
                entry = {"state": "no_route" if no_route else "missing"}
                if no_route:
                    summary.no_route_hosts += 1
            elif host.timed_out:
                entry = {"state": "timed_out"}
                summary.timed_out_hosts += 1
            else:
                entry = {"state": "done", "port_states": host.port_states()}
                if log.send_errors:
                    # Packets were lost on the way out: this pass's misses mean nothing.
                    entry["degraded"] = True
            seen[address].passes[summary.name] = entry
        return reported

    def _attach_scripts(self, host: HostSeen, result: HostResult, log: NmapLog, version: str | None) -> None:
        for port in result.ports:
            seen_port = host.ports.get((port.protocol, port.port))
            if seen_port is None:
                continue
            for script in port.scripts:
                seen_port.scripts.setdefault(script.id, ScriptSeen(nmap_version=version)).result = script
        for script in result.host_scripts:
            host.host_scripts.setdefault(script.id, ScriptSeen(nmap_version=version)).result = script

    def _attach_events(self, seen: dict[str, HostSeen], log: NmapLog, protocol: str, version: str | None) -> None:
        for (script, address, port), events in log.events.items():
            host = seen.get(address)
            if host is None:
                continue
            if port is None:
                host.host_scripts.setdefault(script, ScriptSeen(nmap_version=version)).events = events
                continue
            seen_port = host.ports.get((protocol, port))
            if seen_port is not None:
                seen_port.scripts.setdefault(script, ScriptSeen(nmap_version=version)).events = events

    # --- Passes ------------------------------------------------------------------------

    async def discovery(self, pass_name: str, family: int, chunk: list[str], seen: dict[str, HostSeen], step: dict) -> None:
        ipv6 = family == 6
        if pass_name == "udp":
            arguments = udp_arguments(rate=self.rate, ipv6=ipv6)
            log = NmapLog(UDP_SCRIPTS, (), chunk)
            protocol = "udp"
        else:
            arguments = discovery_arguments(pass_name, rate=self.rate, ipv6=ipv6, extra_ports=self.request.extra_ports)
            log = NmapLog((), (), chunk)
            protocol = "tcp"
        run = await self.nmap(arguments, chunk, raw=True, log=log, step={**step, "step": pass_name})
        version = run.version or self.toolchain.nmap_version
        summary = self._pass(pass_name, family, protocol, arguments)
        reported = self._record_hosts(summary, run, log, seen, chunk)
        for address, result in reported.items():
            if result.timed_out:
                continue
            host = seen[address]
            for port in result.ports:
                if port.protocol != protocol or port.state != "open":
                    continue
                seen_port = host.ports.get((protocol, port.port))
                if seen_port is None:
                    seen_port = host.ports[(protocol, port.port)] = PortSeen(
                        protocol=protocol,
                        port=port.port,
                        reason=text_or_none(port.reason, 64),
                    )
                if pass_name not in seen_port.found_by:
                    seen_port.found_by.append(pass_name)
                if pass_name == "udp":
                    seen_port.service = clean_service(port.service)
            if pass_name == "udp":
                self._attach_scripts(host, result, log, version)
        if pass_name == "udp":
            self._attach_events(seen, log, "udp", version)

    async def enrich(self, family: int, seen: dict[str, HostSeen], step: dict) -> None:
        groups: dict[tuple[int, ...], list[str]] = defaultdict(list)
        for address, host in seen.items():
            ports = host.open_tcp_ports()
            if not ports:
                host.enrichment = "not_needed"
            elif len(ports) > MAX_ENRICHED_PORTS:
                host.enrichment = "skipped_too_many_ports"
                self.ctx.warn("too_many_open_ports")
            else:
                groups[tuple(ports)].append(address)
        for ports, hosts in groups.items():
            await self._enrichment_pass("services", family, list(ports), hosts, seen, step)
        if not groups:
            return
        tls_groups: dict[tuple[int, ...], list[str]] = defaultdict(list)
        for address, host in seen.items():
            if host.enrichment != "done":
                continue
            ports = tuple(
                port for (protocol, port), entry in sorted(host.ports.items()) if protocol == "tcp" and is_tls_port(entry.service)
            )
            if ports:
                tls_groups[ports].append(address)
        for ports, hosts in tls_groups.items():
            await self._enrichment_pass("tls", family, list(ports), hosts, seen, step)

    async def _enrichment_pass(
        self,
        name: str,
        family: int,
        ports: list[int],
        hosts: list[str],
        seen: dict[str, HostSeen],
        step: dict,
    ) -> None:
        ipv6 = family == 6
        if name == "services":
            arguments = services_arguments(ports=ports, rate=self.rate, ipv6=ipv6, user_agent=self.user_agent)
            log = NmapLog(SERVICE_SCRIPTS, HOST_SCRIPTS, hosts)
        else:
            arguments = tls_arguments(
                ports=ports,
                rate=self.rate,
                ipv6=ipv6,
                user_agent=self.user_agent,
                ciphers=self.request.options.ssl_enum_ciphers,
            )
            log = NmapLog((*TLS_SCRIPTS, CIPHER_SCRIPT), (), hosts)
        try:
            run = await self.nmap(arguments, hosts, raw=False, log=log, step={**step, "step": name})
        except JobFailure as failure:
            # Discovery's results stand; this pass's hosts are reported without its detail.
            self.ctx.warn(f"{name}_pass_failed_{failure.code}")
            for address in hosts:
                seen[address].passes[name] = {"state": "failed"}
                if name == "services":
                    seen[address].enrichment = "failed"
            return
        version = run.version or self.toolchain.nmap_version
        summary = self._pass(name, family, "tcp", _without_ports(arguments))
        reported = self._record_hosts(summary, run, log, seen, hosts)
        for address in hosts:
            host = seen[address]
            result = reported.get(address)
            if name == "services":
                host.enrichment = (
                    "done" if result is not None and not result.timed_out else ("timed_out" if result is not None else "missing")
                )
            if result is None or result.timed_out:
                continue
            if name == "services":
                for port in result.ports:
                    seen_port = host.ports.get((port.protocol, port.port))
                    if seen_port is not None:
                        seen_port.connect_state = port.state
                        seen_port.service = clean_service(port.service)
            self._attach_scripts(host, result, log, version)
        self._attach_events({address: seen[address] for address in hosts}, log, "tcp", version)

    # --- The job -----------------------------------------------------------------------

    async def run(self) -> None:
        plan = self.ctx.plan
        profile = self.request.profile
        chunk_list = [(family, chunk) for family in (4, 6) for chunk in addresses.chunks(plan.addresses(family))]
        sources = {}
        for family in (4, 6):
            first = next(plan.addresses(family), None)
            if first is not None:
                sources[f"ipv{family}"] = addresses.local_source(first)
        self.ctx.details.update(
            {
                "nmap": {"version": self.toolchain.nmap_version, "raw_mode": self.toolchain.raw_mode},
                "source": {**sources, "declared": list(self.ctx.settings.public_addresses)},
                "targets": {"ipv4": plan.count(4), "ipv6": plan.count(6), "excluded": plan.excluded},
                "rate": self.rate,
                "user_agent": self.user_agent,
                "chunks": {"total": len(chunk_list), "done": 0},
                # When each chunk was probed. The one under way when a job stops was probed too, so it
                # is listed, without a finish.
                "groups": [],
            },
        )
        self._update_details()
        for index, (family, addressed) in enumerate(chunk_list):
            group = {"family": family, "targets": addresses.ranges(addressed), "started_at": stamp(), "finished_at": None}
            self.ctx.details["groups"].append(group)
            chunk = [str(address) for address in addressed]
            step = {"chunk": index + 1, "chunks": len(chunk_list), "family": family}
            seen = {address: HostSeen(address=address, family=family) for address in chunk}
            for pass_name in PROFILE_PASSES[profile]:
                await self.discovery(pass_name, family, chunk, seen, step)
            if ENRICHED[profile]:
                await self.enrich(family, seen, step)
            for host in seen.values():
                self._count(host)
                self.ctx.write(host.record())
            group["finished_at"] = stamp()
            self.ctx.details["chunks"]["done"] = index + 1
            self._update_details()
            self.ctx.unit_done()

    def _count(self, host: HostSeen) -> None:
        state = host.state()
        key = {"up": "hosts_up", "timed_out": "hosts_timed_out", "no_route": "hosts_no_route"}.get(state, "hosts_missing")
        self.counts[key] += 1
        self.counts["open_ports"] += len(host.ports)

    def _update_details(self) -> None:
        if self.versions:
            # The version each output file reported, should Nmap have been replaced under a running job.
            self.ctx.details["nmap"]["versions_seen"] = sorted(self.versions)
        self.ctx.details["passes"] = [summary.public() for summary in self.passes.values()]
        self.ctx.details["counts"] = dict(self.counts)


async def run(ctx: JobContext, request: ScanRequest) -> None:
    await ScanJob(ctx, request).run()
