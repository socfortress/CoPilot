"""ProjectDiscovery's tools' JSON lines, read one at a time and held to shape.

Each tool writes one JSON object a line. A line that isn't an object, or is longer than
1 MB, is skipped; every value is checked or cleaned before it reaches a record: names
by the runner's name rules, addresses by ``ipaddress``, numbers by range, and text (page
titles, server headers, certificate names) cleaned and bounded, since a scanned host
wrote it. A tool's error text never reaches a record: it becomes a status word.
"""

from __future__ import annotations

import ipaddress
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from urllib.parse import urlsplit

from runner import names
from runner.textutil import bool_or_none
from runner.textutil import int_or_none
from runner.textutil import text_list
from runner.textutil import text_or_none

MAX_LINE_BYTES = 1024 * 1024
MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_ANSWERS = 64
LABEL = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
HEX = {32: re.compile(r"^[0-9a-f]{32}$"), 40: re.compile(r"^[0-9a-f]{40}$"), 64: re.compile(r"^[0-9a-f]{64}$")}
TLS_VERSION = re.compile(r"^(ssl30|tls10|tls11|tls12|tls13)$")
CIPHER = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
SERIAL = re.compile(r"^[0-9A-Fa-f:]{1,128}$")
TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]{8,18}(Z|[+-][0-9]{2}:[0-9]{2})$")


def json_lines(path: Path) -> Iterator[dict]:
    """Each JSON object of `path`, skipping any line that is longer than MAX_LINE_BYTES or
    isn't an object. Stops at MAX_FILE_BYTES."""
    read = 0
    try:
        handle = open(path, "rb")  # noqa: SIM115 - closed below
    except OSError:
        return
    with handle:
        skipping = False
        while read < MAX_FILE_BYTES:
            line = handle.readline(MAX_LINE_BYTES + 1)
            if not line:
                break
            read += len(line)
            if skipping:
                skipping = not line.endswith(b"\n")
                continue
            if len(line) > MAX_LINE_BYTES and not line.endswith(b"\n"):
                skipping = True
                continue
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                yield value


def address(value) -> str | None:
    if not isinstance(value, str) or len(value) > 45 or "%" in value:
        return None
    try:
        return str(ipaddress.ip_address(value.strip().strip("[]")))
    except ValueError:
        return None


def addresses(values, limit: int = MAX_ANSWERS) -> list[str]:
    result: list[str] = []
    for value in values if isinstance(values, list) else []:
        parsed = address(value)
        if parsed and parsed not in result:
            result.append(parsed)
            if len(result) >= limit:
                break
    return result


def name_list(values, limit: int = MAX_ANSWERS) -> list[str]:
    result: list[str] = []
    for value in values if isinstance(values, list) else []:
        name = names.normalize(value)
        if name and name not in result:
            result.append(name)
            if len(result) >= limit:
                break
    return result


def label(value) -> str | None:
    return value if isinstance(value, str) and LABEL.match(value) else None


def hex_digest(value, length: int) -> str | None:
    return value.lower() if isinstance(value, str) and HEX[length].match(value.lower()) else None


def port_number(value) -> int | None:
    return int_or_none(value, 1, 65535)


# --- subfinder ---------------------------------------------------------------------


def subfinder_names(path: Path, domains: list[str]) -> dict[str, set[str]]:
    """Each name subfinder found under a requested domain, with the sources that named it."""
    found: dict[str, set[str]] = {}
    for item in json_lines(path):
        name = names.normalize(item.get("host"))
        if not name or not any(names.under(name, domain) for domain in domains):
            continue
        raw_sources = item.get("sources") if isinstance(item.get("sources"), list) else [item.get("source")]
        found.setdefault(name, set()).update(source for source in (label(value) for value in raw_sources) if source)
    return found


# --- dnsx --------------------------------------------------------------------------


@dataclass
class DnsAnswer:
    a: list[str] = field(default_factory=list)
    aaaa: list[str] = field(default_factory=list)
    cname: list[str] = field(default_factory=list)

    def addresses(self) -> set[str]:
        return {*self.a, *self.aaaa}


def dnsx_answers(path: Path) -> dict[str, DnsAnswer]:
    answers: dict[str, DnsAnswer] = {}
    for item in json_lines(path):
        name = names.normalize(item.get("host"))
        if not name:
            continue
        answer = DnsAnswer(a=addresses(item.get("a")), aaaa=addresses(item.get("aaaa")), cname=name_list(item.get("cname")))
        if answer.a or answer.aaaa or answer.cname:
            answers[name] = answer
    return answers


def dnsx_ptr(path: Path) -> dict[str, list[str]]:
    answers: dict[str, list[str]] = {}
    for item in json_lines(path):
        host = address(item.get("host"))
        ptr = name_list(item.get("ptr"))
        if host and ptr:
            answers[host] = ptr
    return answers


# --- cdncheck ----------------------------------------------------------------------


def cdncheck_edges(path: Path) -> dict[str, dict]:
    """The addresses cdncheck matched, with the CDN, WAF or cloud it named. It reports only
    matched addresses."""
    edges: dict[str, dict] = {}
    for item in json_lines(path):
        host = address(item.get("ip") or item.get("input"))
        if not host:
            continue
        edge = {kind: label(item.get(f"{kind}_name")) if item.get(kind) is True else None for kind in ("cdn", "waf", "cloud")}
        if any(edge.values()):
            edges[host] = edge
    return edges


# --- Certificates (httpx's -tls-grab and tlsx) ---------------------------------------


def certificate(item: dict) -> dict | None:
    """A certificate's names, dates and fingerprints as tlsx (and httpx's ``tls``) report them."""
    if not isinstance(item, dict):
        return None
    fingerprints = item.get("fingerprint_hash") if isinstance(item.get("fingerprint_hash"), dict) else {}
    not_before = item.get("not_before") if isinstance(item.get("not_before"), str) and TIMESTAMP.match(item["not_before"]) else None
    not_after = item.get("not_after") if isinstance(item.get("not_after"), str) and TIMESTAMP.match(item["not_after"]) else None
    serial = item.get("serial") if isinstance(item.get("serial"), str) and SERIAL.match(item["serial"]) else None
    sans = []
    for value in item.get("subject_an") if isinstance(item.get("subject_an"), list) else []:
        text = text_or_none(value, 253)
        if text and text not in sans:
            sans.append(text)
            if len(sans) >= 500:
                break
    result = {
        "subject_dn": text_or_none(item.get("subject_dn"), 1024),
        "subject_cn": text_or_none(item.get("subject_cn"), 253),
        "subject_org": text_list(item.get("subject_org"), 256, 8),
        "san": sans,
        "issuer_dn": text_or_none(item.get("issuer_dn"), 1024),
        "issuer_cn": text_or_none(item.get("issuer_cn"), 253),
        "issuer_org": text_list(item.get("issuer_org"), 256, 8),
        "serial": serial,
        "not_before": not_before,
        "not_after": not_after,
        "self_signed": bool_or_none(item.get("self_signed")) or False,
        "mismatched": bool_or_none(item.get("mismatched")) or False,
        "expired": bool_or_none(item.get("expired")) or False,
        "wildcard": bool_or_none(item.get("wildcard_certificate")) or False,
        "md5": hex_digest(fingerprints.get("md5"), 32),
        "sha1": hex_digest(fingerprints.get("sha1"), 40),
        "sha256": hex_digest(fingerprints.get("sha256"), 64),
    }
    if not (result["sha256"] or result["subject_cn"] or result["san"]):
        return None
    return result


# --- httpx -------------------------------------------------------------------------


#: httpx's failures before any connection: about the name, whatever the port. httpx then
#: reports a port of its own choosing (443's fallback to plain HTTP as port 80).
NAME_STATUSES = ("not_allowed", "no_address")


def web_record(name: str, port: int, status: str) -> dict:
    """A web record with nothing but its name, port and status."""
    return {
        "type": "web",
        "name": name,
        "address": None,
        "port": port,
        "scheme": None,
        "status": status,
        "status_code": None,
        "title": None,
        "server": None,
        "content_type": None,
        "content_length": None,
        "location": None,
        "technologies": [],
        "cname": [],
        "cdn": None,
        "body_sha256": None,
        "header_sha256": None,
        "certificate": None,
    }


def httpx_status(error) -> str:
    text = error if isinstance(error, str) else ""
    if "denied address found for host" in text:
        return "not_allowed"
    if "no address found for host" in text:
        return "no_address"
    if "connection refused" in text:
        return "refused"
    if "timeout" in text or "deadline exceeded" in text:
        return "timeout"
    return "failed"


def _asked(value) -> str | None:
    """The name httpx was asked for, from the input line it repeats: the name, or an object
    that also gives the address to connect to (runner/probe.py)."""
    if isinstance(value, str) and value.startswith("{"):
        try:
            value = json.loads(value).get("target")
        except ValueError:
            return None
    return names.normalize(value)


def httpx_record(item: dict) -> dict | None:
    name = _asked(item.get("input"))
    if not name:
        return None
    url = item.get("url") if isinstance(item.get("url"), str) else ""
    parts = urlsplit(url[:4096]) if url else None
    scheme = (
        item.get("scheme")
        if item.get("scheme") in ("http", "https")
        else (parts.scheme if parts and parts.scheme in ("http", "https") else None)
    )
    port = port_number(item.get("port"))
    if port is None and parts is not None:
        try:
            port = parts.port
        except ValueError:
            port = None
    if port is None:
        return None
    failed = item.get("failed") is True
    hashes = item.get("hash") if isinstance(item.get("hash"), dict) else {}
    cdn = None
    if item.get("cdn") is True:
        cdn = {"name": label(item.get("cdn_name")), "type": label(item.get("cdn_type"))}
    record = {
        "type": "web",
        "name": name,
        "address": address(item.get("host_ip")),
        "port": port,
        "scheme": scheme,
        "status": httpx_status(item.get("error")) if failed else "ok",
        "status_code": int_or_none(item.get("status_code"), 100, 999) if not failed else None,
        "title": text_or_none(item.get("title"), 512),
        "server": text_or_none(item.get("webserver"), 256),
        "content_type": text_or_none(item.get("content_type"), 128),
        "content_length": int_or_none(item.get("content_length"), 0),
        "location": text_or_none(item.get("location"), 2048),
        "technologies": text_list(item.get("tech"), 128, 64),
        "cname": name_list(item.get("cname")),
        "cdn": cdn,
        "body_sha256": hex_digest(hashes.get("body_sha256"), 64),
        "header_sha256": hex_digest(hashes.get("header_sha256"), 64),
        "certificate": certificate(item.get("tls")) if not failed else None,
    }
    if failed:
        for key in ("address", "title", "server", "content_type", "content_length", "location"):
            record[key] = None
    return record


def httpx_records(path: Path) -> Iterator[dict]:
    for item in json_lines(path):
        record = httpx_record(item)
        if record is not None:
            yield record


# --- tlsx --------------------------------------------------------------------------


def tlsx_status(error) -> str:
    text = error if isinstance(error, str) else ""
    if "port closed or filtered" in text:
        return "closed"
    if "timeout" in text or "deadline exceeded" in text:
        return "timeout"
    return "failed"


def tlsx_record(item: dict) -> dict | None:
    host = address(item.get("ip")) or address(item.get("host"))
    port = port_number(item.get("port"))
    sni = names.normalize(item.get("sni"))
    if not host or port is None or not sni:
        return None
    ok = item.get("probe_status") is True
    return {
        "type": "tls",
        "name": sni,
        "address": host,
        "port": port,
        "status": "ok" if ok else tlsx_status(item.get("error")),
        "version": item.get("tls_version")
        if ok and isinstance(item.get("tls_version"), str) and TLS_VERSION.match(item["tls_version"])
        else None,
        "cipher": item.get("cipher") if ok and isinstance(item.get("cipher"), str) and CIPHER.match(item["cipher"]) else None,
        "certificate": certificate(item) if ok else None,
    }


def tlsx_records(path: Path) -> Iterator[dict]:
    for item in json_lines(path):
        record = tlsx_record(item)
        if record is not None:
            yield record
