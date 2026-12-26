"""The exposure rules (#1468): what about an open port needs someone's attention, and what to do about it.
Pure: a stored service and what the scripts said this time go in, and what each rule finds comes out.

**A rule has three answers.** ``Found``, with its severity and evidence; ``CLEAR``, when what was read
says it doesn't hold; and ``UNKNOWN``, when nothing was read that could tell. A script that failed, ran
out of time or never ran is unknown, never a safe answer, and leaves the stored finding as it was: on
Nmap 7.992 and 7.993 ``rdp-enum-encryption`` and ``rdp-ntlm-info`` always fail.

**A port Nmap names only by its number is a guess** (``method`` ``table``: RDP because it's 3389). It
still gives a finding, but a medium one, with ``identified`` false. A service Nmap recognised as something
else gives none.

**Critical is what answered the scan without a password**, as it would anybody. No password is ever guessed.
A database that Nmap's questions can't tell that of (MySQL, PostgreSQL, MongoDB since 5.1) is high, as one
that refused is: it still faces the internet.

**That is a finding of its own**, beside the one that the service is open to the internet, and so it is news
when a password goes, and over once there is one.

The titles and the remediation texts are CoPilot's own; the evidence holds what the scanned host sent,
which is untrusted text. A rule's id is stored with its findings: never rename one.
"""

import re
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Callable
from typing import Dict
from typing import FrozenSet
from typing import Iterator
from typing import List
from typing import Mapping
from typing import NamedTuple
from typing import Optional
from typing import Set
from typing import Tuple
from typing import Union

from app.attack_surface.models.attack_surface import AttackSurfaceService

CRITICAL = "critical"
HIGH = "high"
MEDIUM = "medium"
LOW = "low"
INFORMATIONAL = "informational"
#: The most severe first.
SEVERITIES = (CRITICAL, HIGH, MEDIUM, LOW, INFORMATIONAL)

CLEAR = "clear"
UNKNOWN = "unknown"

#: A certificate is expiring once a quarter of its lifetime is left, and at most this long. Automatic
#: renewal comes earlier, at a third, so what is late is what stands out.
EXPIRING = timedelta(days=30)
MIN_RSA_BITS = 2048
MIN_EC_BITS = 224


class Found(NamedTuple):
    severity: str
    evidence: Dict[str, Any]


Outcome = Union[Found, str]


class Port(NamedTuple):
    """An open port as the rules read it: its stored row, and this time's scripts by id."""

    service: AttackSurfaceService
    scripts: Mapping[str, Dict[str, Any]]
    now: datetime
    #: Whether the row is this time's, too, and not what an earlier scan recognised.
    identified: bool = True

    def ran(self, script: str) -> Optional[Dict[str, Any]]:
        """What a script gave: its record, one without output when it found nothing to say, or None when
        that can't be told."""
        record = self.scripts.get(script)
        return record if record and record.get("outcome") in ("output", "empty") else None

    def data(self, script: str) -> Dict[str, Any]:
        """A script's structured output, when it gave one with names."""
        data = (self.ran(script) or {}).get("data")
        return data if isinstance(data, dict) else {}

    def said(self, script: str) -> str:
        return str((self.ran(script) or {}).get("output") or "")


class Rule(NamedTuple):
    title: str
    remediation: str
    check: Callable[[Port], Outcome]
    #: What has to be fixed is the certificate, wherever it shows, and not the server.
    of_certificate: bool = False
    #: The rule that says less about the same port. What to fix first has the port under this one only.
    includes: Optional[str] = None


# --- what speaks on a port ----------------------------------------------------------------------------


class Speaker(NamedTuple):
    """A kind of service: Nmap's names for it, and the TCP ports it is expected on."""

    names: FrozenSet[str]
    ports: FrozenSet[int]
    #: Its UDP ports. One that is open has answered the question that is asked there, so it isn't a guess.
    udp: FrozenSet[int]


def _speaker(names: str, *ports: int, udp: Tuple[int, ...] = ()) -> Speaker:
    return Speaker(frozenset(names.split()), frozenset(ports), frozenset(udp))


RDP = _speaker("ms-wbt-server", 3389)
VNC = _speaker("vnc", 5900)
SMB = _speaker("microsoft-ds netbios-ssn", 139, 445)
TELNET = _speaker("telnet", 23)
FTP = _speaker("ftp", 21)
DOCKER = _speaker("docker", 2375, 2376)
DATABASES = {
    "Microsoft SQL Server": _speaker("ms-sql-s", 1433),
    "Oracle Database": _speaker("oracle-tns oracle", 1521),
    "MySQL": _speaker("mysql mysqlx", 3306),
    "PostgreSQL": _speaker("postgresql", 5432),
    "CouchDB": _speaker("couchdb", 5984),
    "Redis": _speaker("redis", 6379),
    "Cassandra": _speaker("cassandra-native cassandra", 9042),
    "Elasticsearch": _speaker("elasticsearch", 9200, 9300),
    "Memcached": _speaker("memcached memcache", 11211, udp=(11211,)),
    "MongoDB": _speaker("mongodb mongod", 27017),
}
#: What is in the product of a database that speaks HTTP -> the database. "Elasticsearch Kibana" isn't one.
HTTP_DATABASES = {
    "Elasticsearch REST API": "Elasticsearch",
    "OpenSearch": "OpenSearch",
    "CouchDB": "CouchDB",
    "InfluxDB": "InfluxDB",
}

#: Names that say nothing about what is there.
UNRECOGNISED = (None, "unknown", "tcpwrapped")


def _speaks(service: AttackSurfaceService, speaker: Speaker) -> Optional[bool]:
    """True when Nmap recognised the service as this one, False when only the port's number says so, and
    None when neither does."""
    recognised = service.method == "probed" and service.name not in UNRECOGNISED
    if service.transport != "tcp":
        return True if service.port in speaker.udp and (service.name in speaker.names or not recognised) else None
    if recognised:
        return True if service.name in speaker.names else None
    return False if service.port in speaker.ports else None


def _evidence(service: AttackSurfaceService, **more: Any) -> Dict[str, Any]:
    shown = {"port": service.port, "product": service.product, "version": service.version, **more}
    return {key: value for key, value in shown.items() if value not in (None, "", [], {})}


def _open_to_the_internet(service: AttackSurfaceService, recognised: Optional[bool], severity: str = HIGH, **more: Any) -> Outcome:
    """The rules that hold as soon as the service answers at all. ``recognised``: as ``_speaks`` tells it."""
    if recognised is None:
        return CLEAR
    if recognised:
        return Found(severity, _evidence(service, **more))
    return Found(MEDIUM, _evidence(service, **more, identified=False))


# --- the rules ----------------------------------------------------------------------------------------


def _computer(port: Port) -> Optional[str]:
    """The computer's name, as its RDP service states it."""
    data = port.data("rdp-ntlm-info")
    return data.get("DNS_Computer_Name") or data.get("NetBIOS_Computer_Name") or port.service.host_name


def _exposed_rdp(port: Port) -> Outcome:
    return _open_to_the_internet(port.service, _speaks(port.service, RDP), host_name=_computer(port))


def _rdp_without_nla(port: Port) -> Outcome:
    if _speaks(port.service, RDP) is None:
        return CLEAR
    said = port.said("rdp-enum-encryption")
    accepted = [layer for layer in ("Native RDP", "SSL") if f"{layer}: SUCCESS" in said]
    if accepted:
        return Found(HIGH, _evidence(port.service, accepts=accepted))
    # It has to have said that Network Level Authentication works: anything else is no answer.
    return CLEAR if "CredSSP (NLA): SUCCESS" in said or "CredSSP with Early User Auth: SUCCESS" in said else UNKNOWN


def _exposed_vnc(port: Port) -> Outcome:
    return _open_to_the_internet(port.service, _speaks(port.service, VNC))


#: The types of VNC security that come with a list of their own, and how the script's names for that list begin.
_VNC_LISTS = {"16": "Tight auth", "18": "TLS auth", "19": "VeNCrypt auth"}
#: "None, Server-authenticated TLS", in the last of them. Nmap 7.993 doesn't warn of it, as it does of all others without a password.
_X509_NONE = "260"


def _offered(said: Mapping[str, Any], of: str) -> Set[str]:
    listed = said.get(of)
    return {str(one.get("type")) for one in listed if isinstance(one, dict)} if isinstance(listed, list) else set()


def _vnc_without_password(port: Port) -> Outcome:
    said = port.data("vnc-info")
    if "WARNING" in said or _X509_NONE in _offered(said, "VeNCrypt auth subtypes"):
        return Found(CRITICAL, _evidence(port.service))
    # A list that is missing could have had one without a password.
    needed = [_VNC_LISTS[kind] for kind in _offered(said, "Security types") if kind in _VNC_LISTS]
    whole = said and all(any(name.startswith(its) for name in said) for its in needed)
    return UNKNOWN if _speaks(port.service, VNC) and not whole else CLEAR


def _exposed_smb(port: Port) -> Outcome:
    dialects = port.data("smb-protocols").get("dialects")
    old = isinstance(dialects, list) and any("SMBv1" in str(dialect) for dialect in dialects)
    return _open_to_the_internet(port.service, _speaks(port.service, SMB), smb1=old or None)


def _smb_signing_not_required(port: Port) -> Outcome:
    if _speaks(port.service, SMB) is None:
        return CLEAR
    said = port.said("smb2-security-mode")
    if "not required" in said:
        return Found(MEDIUM, _evidence(port.service, dialects=sorted(port.data("smb2-security-mode"))))
    return CLEAR if "and required" in said else UNKNOWN


def _exposed_telnet(port: Port) -> Outcome:
    return _open_to_the_internet(port.service, _speaks(port.service, TELNET))


def _ftp_anonymous_login(port: Port) -> Outcome:
    if _speaks(port.service, FTP) is None:
        return CLEAR
    record = port.ran("ftp-anon")
    if record is None:
        return UNKNOWN
    if "Anonymous FTP login allowed" in port.said("ftp-anon"):
        return Found(MEDIUM, _evidence(port.service, writable="[NSE: writeable]" in port.said("ftp-anon") or None))
    return CLEAR if record["outcome"] == "empty" else UNKNOWN


def _database(service: AttackSurfaceService) -> Tuple[Optional[str], Optional[bool]]:
    """The database that answers, and whether Nmap recognised it, as ``_speaks`` tells it. None twice when none does."""
    if service.name == "http" and service.product:
        database = next((name for product, name in HTTP_DATABASES.items() if product in service.product), None)
        return database, True if database else None
    for database, speaker in DATABASES.items():
        recognised = _speaks(service, speaker)
        if recognised is not None:
            return database, recognised
    # What a search engine that asks for a password can look like.
    return ("Elasticsearch", False) if service.name == "http" and service.port == 9200 else (None, None)


def _exposed_database(port: Port) -> Outcome:
    database, recognised = _database(port.service)
    return _open_to_the_internet(port.service, recognised, database=database)


def _redis_answered(port: Port) -> Optional[bool]:
    record = port.scripts.get("redis-info") or {}
    if record.get("outcome") == "output":
        return True
    # Refused, the script fails. It also does while Redis is full or busy, which it says to those it would let in.
    refused = re.match(r"\s*ERROR: (Authentication required|-NOAUTH|-NOPERM|-DENIED)", str(record.get("output")))
    return False if refused else None


def _memcached_answered(port: Port) -> Optional[bool]:
    settings = port.data("memcached-info")
    if settings:
        return settings.get("Authentication") != "yes"
    # What it says to Nmap's other questions. One with SASL says nothing at all.
    return False if "CLIENT_ERROR unauthenticated" in port.said("fingerprint-strings") else None


def _mongodb_answered(port: Port) -> Optional[bool]:
    said = port.said("mongodb-info")
    status = said.partition("Server status")[2]
    # Refused, that is all it says. Since version 5.1 it answers nobody who asks in this way, so nothing would end the finding either.
    if re.search(r"^ {4}errmsg = ", status, re.MULTILINE):
        return False
    if re.search(r"^ {6}", status, re.MULTILINE):
        return True
    # The answer is long, and a slow scanner may not get to its end. But Nmap has read the version from the same one, which it can't
    # when it is refused.
    whole = port.identified and re.fullmatch(r"[0-9]+(\.[0-9]+){2}", port.service.version or "")
    return True if whole and "converting from bson" in said else None


def _search_engine_answered(port: Port) -> Optional[bool]:
    # Its greeting names its node. Refused, Nmap says by what ("Shield plugin; realm: security", "Basic auth").
    said = port.service.extra_info if port.identified else None
    return said.startswith("name: ") if said else None


class Question(NamedTuple):
    """What Nmap asks a database without signing in."""

    asked: str
    #: True when it answered, False when it refused, and None when this scan can't tell.
    answered: Callable[[Port], Optional[bool]]


QUESTIONS = {
    "Redis": Question("INFO", _redis_answered),
    "Memcached": Question("stats", _memcached_answered),
    "MongoDB": Question("serverStatus", _mongodb_answered),
    "Elasticsearch": Question("GET /", _search_engine_answered),
    "OpenSearch": Question("GET /", _search_engine_answered),
}


def _database_without_password(port: Port) -> Outcome:
    database, recognised = _database(port.service)
    question = QUESTIONS.get(database)
    answered = question.answered(port) if question else False
    if answered:
        return Found(CRITICAL, _evidence(port.service, database=database, answered=question.asked))
    # One that Nmap no longer recognises won't tell any more, either.
    return UNKNOWN if answered is None and recognised else CLEAR


def _exposed_docker_api(port: Port) -> Outcome:
    # It has no passwords. With client certificates, it answers nobody else, and Nmap only knows its port.
    answered = _speaks(port.service, DOCKER) and port.identified
    return _open_to_the_internet(port.service, answered, CRITICAL)


def _open_dns_recursion(port: Port) -> Outcome:
    if port.service.transport != "udp" or port.service.port != 53:
        return CLEAR
    record = port.ran("dns-recursion")
    if record is None:
        return UNKNOWN
    return Found(MEDIUM, _evidence(port.service)) if record["outcome"] == "output" else CLEAR


#: What NTLM's answer calls each name -> what the evidence calls it.
_NTLM_NAMES = {
    "DNS_Computer_Name": "computer",
    "NetBIOS_Computer_Name": "netbios_computer",
    "DNS_Domain_Name": "domain",
    "NetBIOS_Domain_Name": "netbios_domain",
    "DNS_Tree_Name": "forest",
}


def _internal_names_exposed(port: Port) -> Outcome:
    outcome: Outcome = CLEAR
    for script in ("http-ntlm-info", "rdp-ntlm-info"):
        if script not in port.scripts:
            continue
        if port.ran(script) is None:
            outcome = UNKNOWN
            continue
        data = port.data(script)
        names = {ours: data[theirs] for theirs, ours in _NTLM_NAMES.items() if data.get(theirs)}
        if names:
            return Found(LOW, _evidence(port.service, **names))
    return outcome


# --- certificates and TLS -----------------------------------------------------------------------------


def _issued(service: AttackSurfaceService) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str((service.tls or {}).get("not_before")).rstrip("Z"))
    except ValueError:
        return None


def _certificate(service: AttackSurfaceService, **more: Any) -> Dict[str, Any]:
    tls = service.tls or {}
    return _evidence(service, subject=tls.get("subject"), sha256=service.tls_cert_sha256, **more)


def _expires(service: AttackSurfaceService) -> str:
    return service.tls_not_after.isoformat() + "Z"


def _certificate_expired(port: Port) -> Outcome:
    service = port.service
    if service.tls_not_after is None or service.tls_not_after > port.now:
        return CLEAR
    return Found(MEDIUM, _certificate(service, not_after=_expires(service)))


def _certificate_expiring(port: Port) -> Outcome:
    service = port.service
    if service.tls_not_after is None or service.tls_not_after <= port.now:
        return CLEAR
    issued = _issued(service)
    notice = min(EXPIRING, (service.tls_not_after - issued) / 4) if issued else EXPIRING
    if service.tls_not_after - port.now > notice:
        return CLEAR
    return Found(LOW, _certificate(service, not_after=_expires(service)))


def _certificate_self_signed(port: Port) -> Outcome:
    service = port.service
    tls = service.tls or {}
    # Windows signs its own for Remote Desktop, and everyone keeps it.
    if not tls.get("self_signed") or _speaks(service, RDP) is not None:
        return CLEAR
    return Found(LOW, _certificate(service))


def _certificate_weak(port: Port) -> Outcome:
    tls = port.service.tls or {}
    key = tls.get("key") or {}
    kind, bits, signature = str(key.get("type") or "").lower(), key.get("bits"), str(tls.get("signature") or "").lower()
    why = []
    if kind in ("rsa", "dsa") and isinstance(bits, int) and bits < MIN_RSA_BITS:
        why.append(f"{bits}-bit {kind.upper()} key")
    if kind == "ec" and isinstance(bits, int) and bits < MIN_EC_BITS:
        why.append(f"{bits}-bit EC key")
    # What signs a self-signed certificate protects nothing, so only its key counts.
    if not tls.get("self_signed"):
        why.extend(f"signed with {algorithm.upper()}" for algorithm in ("md5", "sha1") if algorithm in signature)
    return Found(MEDIUM, _certificate(port.service, weak=why)) if why else CLEAR


#: What ``ssl-dh-params`` reports when it is certain. Its fourth report says "MAY be secure".
_WEAK_KEY_EXCHANGE = {
    "Anonymous Diffie-Hellman Key Exchange": "anonymous key exchange",
    "DHE_EXPORT Ciphers Downgrade": "export-grade key exchange (Logjam)",
    "Insufficient Group Strength": "a key exchange of 1,024 bits or less",
}
_OLD_PROTOCOLS = {"SSLv3": "SSL 3.0", "TLSv1.0": "TLS 1.0", "TLSv1.1": "TLS 1.1"}
#: As the web probe writes the version it agreed on, which is the best the server offers.
_OLD_VERSIONS = {"ssl30": "SSL 3.0", "tls10": "TLS 1.0", "tls11": "TLS 1.1"}


def _weak_tls(port: Port) -> Outcome:
    service = port.service
    version = (service.tls or {}).get("version")
    if version:  # a name, which only the web probe looks at
        old = _OLD_VERSIONS.get(version)
        return Found(MEDIUM, _evidence(service, offers=[f"nothing newer than {old}"])) if old else CLEAR
    if service.tunnel != "ssl" and not service.tls_cert_sha256:
        return CLEAR
    offers: List[str] = []
    if "SSLv2 supported" in port.said("sslv2"):
        offers.append("SSL 2.0")
    offers += [ours for theirs, ours in _OLD_PROTOCOLS.items() if theirs in port.data("ssl-enum-ciphers")]
    offers += [ours for theirs, ours in _WEAK_KEY_EXCHANGE.items() if theirs in port.said("ssl-dh-params")]
    if offers:
        return Found(MEDIUM, _evidence(service, offers=offers))
    asked = ("sslv2", "ssl-dh-params") + (("ssl-enum-ciphers",) if "ssl-enum-ciphers" in port.scripts else ())
    return CLEAR if all(port.ran(script) is not None for script in asked) else UNKNOWN


# --- all of them --------------------------------------------------------------------------------------

RULES: Dict[str, Rule] = {
    "exposed_rdp": Rule(
        "Remote Desktop is open to the internet",
        "Put it behind a VPN or a remote access gateway with multi-factor authentication, and let only those reach the port.",
        _exposed_rdp,
    ),
    "rdp_without_nla": Rule(
        "Remote Desktop accepts connections without Network Level Authentication",
        "Require Network Level Authentication on the host, so that nobody reaches the sign-in screen without valid credentials.",
        _rdp_without_nla,
    ),
    "exposed_vnc": Rule(
        "VNC is open to the internet",
        "Put it behind a VPN, and let nothing else reach the port. VNC's own password is short and easy to guess.",
        _exposed_vnc,
    ),
    "vnc_without_password": Rule(
        "VNC lets anyone in without a password",
        "Close the port now, or let only a VPN reach it, and set a password. Whoever connects sees the screen, and can usually control "
        "the computer.",
        _vnc_without_password,
        includes="exposed_vnc",
    ),
    "exposed_smb": Rule(
        "Windows file sharing (SMB) is open to the internet",
        "Block TCP ports 139 and 445 at the edge. If files have to be shared with the outside, use a VPN or a service made for it.",
        _exposed_smb,
    ),
    "smb_signing_not_required": Rule(
        "SMB accepts messages that aren't signed",
        "Require message signing on the server, so that a session can't be relayed or altered on its way.",
        _smb_signing_not_required,
    ),
    "exposed_telnet": Rule(
        "Telnet is open to the internet",
        "Switch it off and use SSH. Telnet sends everything, passwords included, in clear text.",
        _exposed_telnet,
    ),
    "ftp_anonymous_login": Rule(
        "The FTP server lets anyone in",
        "Switch anonymous login off. If the files are meant to be public, make sure nobody can write to the server.",
        _ftp_anonymous_login,
    ),
    "exposed_database": Rule(
        "A database is open to the internet",
        "Let only the hosts that use it reach the port, over a VPN if they are elsewhere, and require authentication.",
        _exposed_database,
    ),
    "database_without_password": Rule(
        "A database lets anyone in without a password",
        "Close the port now, or let only the hosts that use it reach it, and require a password. Assume that others have found it: check "
        "whether its data was copied, changed or deleted.",
        _database_without_password,
        includes="exposed_database",
    ),
    "exposed_docker_api": Rule(
        "Docker's API is open to the internet",
        "Close the port now, or require client certificates. Whoever reaches this API without one controls the host.",
        _exposed_docker_api,
    ),
    "open_dns_recursion": Rule(
        "The DNS server answers anyone's questions",
        "Switch recursion off, or allow it for your own networks only. Open resolvers are used to flood others with traffic.",
        _open_dns_recursion,
    ),
    "internal_names_exposed": Rule(
        "The service gives away internal computer and domain names",
        "Let only the networks that need the service reach it, or switch NTLM sign-in off for it.",
        _internal_names_exposed,
    ),
    "certificate_expired": Rule(
        "The certificate has expired",
        "Replace it, and have it renewed automatically.",
        _certificate_expired,
        of_certificate=True,
    ),
    "certificate_expiring": Rule(
        "The certificate is about to expire",
        "Renew it. If its renewal is automatic, find out why it hasn't happened yet.",
        _certificate_expiring,
        of_certificate=True,
    ),
    "certificate_self_signed": Rule(
        "The certificate is self-signed",
        "Use one from a public certificate authority, so that a visitor can tell the service from an impostor.",
        _certificate_self_signed,
        of_certificate=True,
    ),
    "certificate_weak": Rule(
        "The certificate is weak",
        f"Replace it with one that has an RSA key of at least {MIN_RSA_BITS} bits, or an elliptic-curve key, signed with SHA-256 or better.",
        _certificate_weak,
        of_certificate=True,
    ),
    "weak_tls": Rule(
        "The service offers outdated encryption",
        "Offer only TLS 1.2 and 1.3, with key exchanges of at least 2,048 bits.",
        _weak_tls,
    ),
}


def review(
    service: AttackSurfaceService,
    scripts: Mapping[str, Dict[str, Any]],
    now: datetime,
    identified: bool = True,
) -> Iterator[Tuple[str, Outcome]]:
    """What each rule says about an open port. ``scripts``: this scan's, by id. ``identified``: this scan recognised the
    service."""
    port = Port(service, scripts, now, identified)
    for rule, entry in RULES.items():
        yield rule, entry.check(port)
