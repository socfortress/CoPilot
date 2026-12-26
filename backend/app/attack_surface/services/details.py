"""What answers on a port, from what a scan or a web probe said about it this time (#1468). Pure: a stored
service goes in and is brought up to date, and what is worth the journal comes out.

**A port that only shows it's open keeps its detail.** Identifying it can fail on its own: a script ran out
of time, the host was slow, or it stopped talking to the scanner. What is known stays, and
``identified_at`` says how old it is. An answer that says less than the last one (Nmap recognises nothing,
or the product no longer shows) is taken for the same thing for a week, and believed after that.

**Only a real difference goes into the journal**: a name, a product or a version that Nmap recognised both
times, or a certificate that was read both times. A detail that is missing tonight isn't a change, nor is
a guess from the port's number that turns out otherwise.

**Some services give away the computer's own name** (``host_name``, and ``host_name_source`` for where it was
read), which finds the agent behind the port (``utils/agent_matching.py``). It isn't in the journal: behind a
load balancer it can be another one every night.

**Nmap doesn't know every OpenSearch**, so where it recognised nothing, the answer itself is read for one
(``utils/opensearch.py``).

Everything here is text a scanned host chose: cut to its column, and never taken for more than text.
"""

import json
import re
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import Iterable
from typing import Iterator
from typing import List
from typing import Mapping
from typing import NamedTuple
from typing import Optional

from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services.exposure import UNRECOGNISED
from app.attack_surface.utils import certificates
from app.attack_surface.utils import host_names
from app.attack_surface.utils import opensearch
from app.attack_surface.utils.certificates import Certificate
from app.attack_surface.utils.host_names import BANNER
from app.attack_surface.utils.host_names import LDAP
from app.attack_surface.utils.host_names import NTLM
from app.attack_surface.utils.host_names import RDP_CERTIFICATE
from app.attack_surface.utils.host_names import SMB

#: How long what is known outweighs an answer that says less.
KEPT = timedelta(days=7)
#: What the journal compares.
_CERTIFICATE_ID = "tls_cert_sha256"
JOURNALED = ("name", "product", "version", _CERTIFICATE_ID)

SCRIPT_OUTPUT = 4000
SCRIPTS_SIZE = 64 * 1024
CERTIFICATE = "ssl-cert"
HOST_KEYS = "ssh-hostkey"
MAX_HOST_KEYS = 10

RDP_SERVICE = "ms-wbt-server"
_SMB_SERVICES = ("microsoft-ds", "netbios-ssn")
_LDAP_HOST = re.compile(r"^[ \t]*dnsHostName:[ \t]*(\S+)[ \t]*\r?$", re.IGNORECASE | re.MULTILINE)

#: Column -> Nmap's own name for it.
_DETAIL = {
    "name": "name",
    "product": "product",
    "version": "version",
    "extra_info": "extrainfo",
    "os_type": "ostype",
    "device_type": "devicetype",
    "tunnel": "tunnel",
    "method": "method",
    "conf": "conf",
    "cpes": "cpe",
}
#: What is kept of a web probe's answer.
_HTTP = (
    "scheme",
    "status_code",
    "title",
    "server",
    "content_type",
    "content_length",
    "location",
    "technologies",
    "cname",
    "cdn",
    "body_sha256",
    "header_sha256",
)
_LENGTHS = {column.name: getattr(column.type, "length", None) for column in AttackSurfaceService.__table__.columns}


class Said(NamedTuple):
    #: The service was recognised this time.
    identified: bool
    #: ``{"before": {...}, "after": {...}}``, or None.
    changed: Optional[Dict[str, Dict[str, Any]]]


def _cut(column: str, value: Any) -> Any:
    return value[: _LENGTHS[column]] if isinstance(value, str) and _LENGTHS[column] else value


def _compared(before: Dict[str, Any], service: AttackSurfaceService, names: Iterable[str]) -> Optional[Dict[str, Dict[str, Any]]]:
    pairs = {name: (before[name], getattr(service, name)) for name in names}
    changed = {name: pair for name, pair in pairs.items() if None not in pair and pair[0] != pair[1]}
    if not changed:
        return None
    return {"before": {name: pair[0] for name, pair in changed.items()}, "after": {name: pair[1] for name, pair in changed.items()}}


def _stored(service: AttackSurfaceService) -> Dict[str, Any]:
    return {name: getattr(service, name) for name in JOURNALED}


def _set_certificate(service: AttackSurfaceService, certificate: Optional[Certificate]) -> None:
    service.tls_cert_sha256 = certificate.sha256 if certificate else None
    service.tls_not_after = certificate.not_after if certificate else None
    service.tls = certificate.tls if certificate else None


# --- a port scan ----------------------------------------------------------------------------------------


def certificate_of(scripts: Mapping[str, Dict[str, Any]]) -> Optional[Certificate]:
    """The certificate Nmap read from a port."""
    return certificates.from_nmap(scripts.get(CERTIFICATE, {}).get("data"))


def _recognised(method: Optional[str], name: Optional[str]) -> bool:
    return method == "probed" and name not in UNRECOGNISED


def _says_less(service: AttackSurfaceService, said: Dict[str, Any], observed: datetime) -> bool:
    if service.identified_at is None or observed - service.identified_at >= KEPT:
        return False
    if _recognised(service.method, service.name) and not _recognised(said.get("method"), said.get("name")):
        return True
    return said.get("name") == service.name and service.product is not None and said.get("product") is None


def _speaks_tls(said: Dict[str, Any]) -> bool:
    # Remote Desktop starts TLS inside its own protocol.
    return said.get("tunnel") == "ssl" or said.get("name") == RDP_SERVICE


class NameGiven(NamedTuple):
    name: Optional[str] = None
    source: Optional[str] = None


def _names_stated(said: Dict[str, Any], scripts: Mapping[str, Dict[str, Any]], tls: Mapping[str, Any]) -> Iterator[NameGiven]:
    """Every name the computer gives itself on a port, the surest first."""

    def data(script: str) -> Dict[str, Any]:
        found = scripts.get(script, {}).get("data")
        return found if isinstance(found, dict) else {}

    for script in ("rdp-ntlm-info", "http-ntlm-info"):
        yield NameGiven(data(script).get("DNS_Computer_Name"), NTLM)
        yield NameGiven(data(script).get("NetBIOS_Computer_Name"), NTLM)
    service, nmap = said.get("name"), said.get("hostname")
    yield NameGiven(data("smb-os-discovery").get("fqdn"), SMB)
    yield NameGiven(data("smb-os-discovery").get("server"), SMB)
    yield NameGiven(nmap if service in _SMB_SERVICES else None, SMB)
    ldap = _LDAP_HOST.search(str(scripts.get("ldap-rootdse", {}).get("output") or ""))
    yield NameGiven(ldap.group(1) if ldap else None, LDAP)
    yield NameGiven(nmap if "ldap" in str(service).lower() else None, LDAP)
    # Windows signs the certificate for Remote Desktop itself, with the computer's name on it. One from an
    # authority carries whatever name people connect to, often a gateway's.
    yield NameGiven(tls.get("subject") if service == RDP_SERVICE and tls.get("self_signed") else None, RDP_CERTIFICATE)


def _name_given(said: Dict[str, Any], scripts: Mapping[str, Dict[str, Any]], tls: Mapping[str, Any]) -> NameGiven:
    greeting = NameGiven(said["hostname"], BANNER) if said.get("hostname") else NameGiven()
    return next((given for given in _names_stated(said, scripts, tls) if host_names.parse(given.name)), greeting)


def _said_to_answer(port: Dict[str, Any], scripts: Mapping[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """What answers on a port, in Nmap's words, if this scan could look."""
    # A UDP port is identified by the pass that finds it; a TCP one by a second scan it has to be open to.
    said = port["service"] if port["protocol"] == "udp" or port["connect_state"] == "open" else None
    if not said or _recognised(said.get("method"), said.get("name")):
        return said
    return {**said, **(opensearch.recognise(scripts) or {})}


def from_scan(service: AttackSurfaceService, port: Dict[str, Any], scripts: Mapping[str, Dict[str, Any]], observed: datetime) -> Said:
    """``port``: its entry in the runner's record. ``scripts``: those that ran for it, by id."""
    before, recognised = _stored(service), _recognised(service.method, service.name)
    said = _said_to_answer(port, scripts)
    identified = bool(said) and not _says_less(service, said, observed)
    if identified:
        for column, key in _DETAIL.items():
            setattr(service, column, _cut(column, said.get(key)))
        service.scripts = kept_scripts(scripts.values())
        service.identified_at = observed
    certificate = certificate_of(scripts)
    if certificate or (identified and not _speaks_tls(said) and CERTIFICATE not in scripts):
        _set_certificate(service, certificate)
    if identified:
        # After the certificate: one that couldn't be read tonight still stands for what it said before.
        given = _name_given(said, scripts, service.tls or {})
        service.host_name = _cut("host_name", host_names.clean(given.name)) or None
        service.host_name_source = given.source if service.host_name else None
    keys = _host_keys(scripts.get(HOST_KEYS, {}).get("data"))
    if keys:
        service.ssh_hostkeys = keys
    sure = identified and recognised and _recognised(service.method, service.name)
    return Said(identified, _compared(before, service, JOURNALED if sure else (_CERTIFICATE_ID,)))


def _host_keys(data: Any) -> List[Dict[str, Any]]:
    """An SSH server's keys, one of a type."""
    found: Dict[str, Dict[str, Any]] = {}
    for key in data.get("keys", []) if isinstance(data, dict) else []:
        if key.get("type") and key.get("sha256"):
            found.setdefault(key["type"], {name: key.get(name) for name in ("type", "bits", "sha256")})
    return list(found.values())[:MAX_HOST_KEYS]


def kept_scripts(scripts: Iterable[Dict[str, Any]]) -> Optional[List[Dict[str, Any]]]:
    """Every script's outcome, with its output while there is room. The certificate and the host keys have
    columns of their own."""
    kept, room = [], SCRIPTS_SIZE
    for script in scripts:
        entry = {name: script[name] for name in ("id", "outcome", "reason") if script.get(name)}
        if script["id"] not in (CERTIFICATE, HOST_KEYS):
            full = dict(entry)
            if script.get("output"):
                full["output"] = script["output"][:SCRIPT_OUTPUT]
            if script.get("data") is not None and len(json.dumps(script["data"])) <= SCRIPT_OUTPUT:
                full["data"] = script["data"]
            size = len(json.dumps(full))
            if size <= room:
                entry, room = full, room - size
        kept.append(entry)
    return kept or None


# --- a web probe ----------------------------------------------------------------------------------------


def certificate_of_probe(records: Iterable[Dict[str, Any]]) -> Optional[Certificate]:
    """The certificate a name's port showed. A name can lead to several servers with one each: always the
    same of them then, so that it doesn't look like a change every night."""
    found = [certificates.from_probe(record.get("certificate"), record.get("version")) for record in records]
    known = [certificate for certificate in found if certificate]
    # The TLS probe's know the version it agreed on, and the web probe's don't.
    best = [certificate for certificate in known if "version" in certificate.tls] or known
    return min(best, key=lambda certificate: (certificate.not_after or datetime.max, certificate.sha256), default=None)


def from_probe(service: AttackSurfaceService, records: List[Dict[str, Any]], observed: datetime) -> Said:
    """``records``: the ``web`` and ``tls`` ones that got an answer from the port."""
    before = _stored(service)
    web = next((record for record in records if record["type"] == "web"), None)
    certificate = certificate_of_probe(records)
    speaks_tls = certificate is not None or any(record["type"] == "tls" for record in records)
    if web is not None:
        service.name = web["scheme"]
        service.http = {name: web[name] for name in _HTTP if web.get(name) not in (None, [], {})}
    if certificate or (web is not None and web["scheme"] == "http" and not speaks_tls):
        _set_certificate(service, certificate)
    if speaks_tls or web is not None:
        service.tunnel = "ssl" if speaks_tls or web["scheme"] == "https" else None
    service.identified_at = observed
    return Said(True, _compared(before, service, JOURNALED))
