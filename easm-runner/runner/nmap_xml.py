"""Nmap's XML output (``-oX``), read with defusedxml against Nmap's published DTD.

Only the structure is trusted. Everything inside it that a scanned host influenced
(service names and versions, CPEs, script output and data) is untrusted text, bounded and
cleaned later (``runner/records.py``, ``runner/scripts.py``). An output file that isn't
Nmap's XML, or doesn't parse, is an error, never an empty result.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from xml.etree.ElementTree import Element

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError
from defusedxml.ElementTree import fromstring

from runner.textutil import int_or_none
from runner.textutil import text_or_none

MAX_XML_BYTES = 256 * 1024 * 1024
PROTOCOLS = ("tcp", "udp", "sctp")
PORT_STATES = ("open", "closed", "filtered", "unfiltered", "open|filtered", "closed|filtered")
SERVICE_TEXT = ("name", "product", "version", "extrainfo", "ostype", "devicetype", "hostname", "tunnel", "method")


class NmapOutputError(Exception):
    """Nmap's output could not be read. The message is fixed text, never the file's."""


@dataclass
class ScriptResult:
    id: str
    output: str
    # The script's structured output (<elem>/<table>), read by runner/scripts.py.
    element: Element


@dataclass
class PortResult:
    protocol: str
    port: int
    state: str
    reason: str | None
    service: dict | None
    scripts: list[ScriptResult] = field(default_factory=list)


@dataclass
class HostResult:
    address: str
    family: int
    # Nmap returns no ports for a host that ran past --host-timeout.
    timed_out: bool
    status: str | None
    ports: list[PortResult] = field(default_factory=list)
    # Ports Nmap counted rather than listed, by state ("filtered": 987).
    extraports: dict[str, int] = field(default_factory=dict)
    host_scripts: list[ScriptResult] = field(default_factory=list)

    def port_states(self) -> dict[str, int]:
        counts = dict(self.extraports)
        for port in self.ports:
            counts[port.state] = counts.get(port.state, 0) + 1
        return counts


@dataclass
class ScanInfo:
    type: str | None
    protocol: str | None
    # The ports the pass covered, in Nmap's list syntax ("1,3-4,6-7").
    services: str | None


@dataclass
class NmapRun:
    version: str | None
    scaninfo: list[ScanInfo]
    hosts: list[HostResult]
    exit: str | None
    elapsed: float | None
    hosts_up: int | None
    hosts_total: int | None


def _services_text(value: str | None) -> str | None:
    """The scanned port list, kept only when it is the port-list syntax and nothing else."""
    if not value or len(value) > 200000:
        return None
    allowed = set("0123456789,-TUSY:")
    return value if all(character in allowed for character in value) else None


def _service(node: Element | None) -> dict | None:
    if node is None:
        return None
    service = {key: node.get(key) for key in SERVICE_TEXT if node.get(key) is not None}
    conf = int_or_none(node.get("conf"), 0, 10)
    if conf is not None:
        service["conf"] = conf
    cpes = [cpe.text for cpe in node.findall("cpe") if cpe.text]
    if cpes:
        service["cpe"] = cpes
    return service


def _scripts(parent: Element | None) -> list[ScriptResult]:
    if parent is None:
        return []
    results = []
    for node in parent.findall("script"):
        script_id = node.get("id")
        if script_id:
            results.append(ScriptResult(id=script_id, output=node.get("output") or "", element=node))
    return results


def _port(node: Element) -> PortResult | None:
    protocol = node.get("protocol")
    number = int_or_none(node.get("portid"), 1, 65535)
    state_node = node.find("state")
    state = state_node.get("state") if state_node is not None else None
    if protocol not in PROTOCOLS or number is None or state not in PORT_STATES:
        return None
    return PortResult(
        protocol=protocol,
        port=number,
        state=state,
        reason=text_or_none(state_node.get("reason"), 64),
        service=_service(node.find("service")),
        scripts=_scripts(node),
    )


def _host(node: Element) -> HostResult | None:
    address = None
    family = None
    for address_node in node.findall("address"):
        kind = address_node.get("addrtype")
        if kind in ("ipv4", "ipv6"):
            address = address_node.get("addr")
            family = 4 if kind == "ipv4" else 6
            break
    if not address:
        return None
    status = node.find("status")
    host = HostResult(
        address=address,
        family=family,
        timed_out=node.get("timedout") == "true",
        status=status.get("state") if status is not None else None,
    )
    ports = node.find("ports")
    if ports is not None:
        for extra in ports.findall("extraports"):
            state = extra.get("state")
            count = int_or_none(extra.get("count"), 0, 65535)
            if state in PORT_STATES and count is not None:
                host.extraports[state] = host.extraports.get(state, 0) + count
        for port_node in ports.findall("port"):
            port = _port(port_node)
            if port is not None:
                host.ports.append(port)
    host.host_scripts = _scripts(node.find("hostscript"))
    return host


def parse_bytes(data: bytes) -> NmapRun:
    if len(data) > MAX_XML_BYTES:
        raise NmapOutputError("Nmap's output is too large")
    try:
        root = fromstring(data)
    except (ParseError, DefusedXmlException, ValueError):
        raise NmapOutputError("Nmap's output is not well-formed XML") from None
    if root.tag != "nmaprun":
        raise NmapOutputError("Nmap's output is not an nmaprun document")
    scaninfo = [
        ScanInfo(type=node.get("type"), protocol=node.get("protocol"), services=_services_text(node.get("services")))
        for node in root.findall("scaninfo")
    ]
    hosts = [host for host in (_host(node) for node in root.findall("host")) if host is not None]
    finished = root.find("runstats/finished")
    counts = root.find("runstats/hosts")
    elapsed = None
    if finished is not None:
        try:
            elapsed = round(float(finished.get("elapsed", "")), 2)
        except ValueError:
            elapsed = None
    return NmapRun(
        version=text_or_none(root.get("version"), 32),
        scaninfo=scaninfo,
        hosts=hosts,
        exit=finished.get("exit") if finished is not None else None,
        elapsed=elapsed,
        hosts_up=int_or_none(counts.get("up"), 0) if counts is not None else None,
        hosts_total=int_or_none(counts.get("total"), 0) if counts is not None else None,
    )


def parse_file(path: Path) -> NmapRun:
    try:
        size = path.stat().st_size
        if size > MAX_XML_BYTES:
            raise NmapOutputError("Nmap's output is too large")
        data = path.read_bytes()
    except OSError:
        raise NmapOutputError("Nmap wrote no output") from None
    return parse_bytes(data)
