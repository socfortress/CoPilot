"""The Nmap profiles, by name, and the arguments the runner builds for each process.

The API takes a profile's name, targets, exclusions and a few numbers, never Nmap
arguments: no free-form ``--script``, ``--script-args``, ``--datadir``, ``--resume``,
input or output paths, and never ``--allports`` (Nmap's probe file skips printer ports
on purpose) or ``vulners`` (it sends what it finds to an outside service).

Each scan is two kinds of Nmap process (#1468, the lab checks of 17 December 2026):

- **Discovery** finds open ports with a raw SYN scan, the only process with ``NET_RAW``.
- **Enrichment** runs version detection and the script allowlist as an unprivileged
  connect scan (``--unprivileged -sT``), on the open ports only. Nmap 7.991 to 7.993 bind
  every version-detection connection to the raw scan's source port in a privileged scan,
  so a service that needs a second probe goes unnamed (nmap#3603); the split works on
  every version and keeps ``NET_RAW`` away from the scripts that parse hostile answers.
  TLS scripts run in a second enrichment process, only on ports where version detection
  found TLS, and on RDP: Nmap's TLS probes crashed an FTP server (vsftpd 3.0.5) twice.

A UDP scan needs raw sockets for its version detection too, so the weekly UDP pass is one
raw process with the few UDP scripts on the list.

Nothing here reads Nmap's data files: the must-not-miss list is CoPilot's own, never
derived from Nmap's port-frequency file.
"""

from __future__ import annotations

from collections.abc import Iterable

# The script allowlist (decision 5 of the plan): safe scripts only, never anything in the
# intrusive, brute, dos, exploit, fuzzer or malware categories.
TLS_SCRIPTS = ("ssl-cert", "ssl-date", "tls-alpn", "sslv2", "ssl-dh-params")
SERVICE_SCRIPTS = (
    "http-title",
    "http-headers",
    "http-security-headers",
    "http-methods",
    "http-generator",
    "http-ntlm-info",
    "ssh-hostkey",
    "ssh2-enum-algos",
    "rdp-ntlm-info",
    "rdp-enum-encryption",
    "vnc-info",
    "smb-protocols",
    "smb2-security-mode",
    "smb-os-discovery",
    "mysql-info",
    "ms-sql-info",
    "mongodb-info",
    "redis-info",
    "memcached-info",
    "ldap-rootdse",
    "smtp-commands",
    "ftp-anon",
    "snmp-info",
    "ntp-info",
    "dns-recursion",
    "ike-version",
    "banner",
)
ALLOWLIST = TLS_SCRIPTS + SERVICE_SCRIPTS
# In both the discovery and intrusive categories: a per-customer option, off by default.
CIPHER_SCRIPT = "ssl-enum-ciphers"
UDP_SCRIPTS = ("dns-recursion", "ntp-info", "snmp-info", "ike-version", "memcached-info")
# Scripts that run once per host (hostrule), reported without a port.
HOST_SCRIPTS = frozenset({"smb-protocols", "smb2-security-mode", "smb-os-discovery"})

# CoPilot's own list of ports never to miss, scanned beside the top 1,000 every day.
MUST_NOT_MISS = (
    21,
    22,
    23,
    25,
    53,
    80,
    110,
    135,
    139,
    143,
    389,
    443,
    445,
    636,
    993,
    995,
    1433,
    1521,
    2375,
    2376,
    3306,
    3389,
    5432,
    5900,
    5985,
    5986,
    6379,
    8080,
    8443,
    9200,
    11211,
    27017,
)
# The weekly UDP pass: DNS, NTP, SNMP, IKE, SSDP, mDNS and memcached. A full UDP scan of one
# host takes more than 18 hours under ICMP rate limits.
UDP_PORTS = (53, 123, 161, 500, 1900, 5353, 11211)

# A host answering on more ports than this is a tarpit or an edge, not a server: its ports
# are reported, but not enriched.
MAX_ENRICHED_PORTS = 256

# The discovery passes of each profile, then whether its open TCP ports are enriched.
PROFILE_PASSES = {
    "daily": ("top_ports", "must_not_miss"),
    "weekly": ("all_ports",),
    "udp": ("udp",),
}
ENRICHED = {"daily": True, "weekly": True, "udp": False}


def process_rate(budget: int, max_concurrent: int, requested: int | None = None) -> int:
    """Packets a second for one Nmap process: an even share of the runner's budget between the
    jobs it may run at once (one Nmap process each at a time), or less when the job asks."""
    share = max(1, budget // max_concurrent)
    return min(share, requested) if requested else share


def ports_text(ports: Iterable[int]) -> str:
    """Ports as Nmap's list syntax, with runs as ranges: ``21-23,25``."""
    values = sorted(set(ports))
    parts: list[str] = []
    index = 0
    while index < len(values):
        start = end = values[index]
        while index + 1 < len(values) and values[index + 1] == end + 1:
            index += 1
            end = values[index]
        parts.append(str(start) if start == end else f"{start}-{end}")
        index += 1
    return ",".join(parts)


def _family(ipv6: bool) -> list[str]:
    return ["-6"] if ipv6 else []


def discovery_arguments(pass_name: str, *, rate: int, ipv6: bool, extra_ports: Iterable[int] = ()) -> list[str]:
    """A raw SYN scan for open ports, at exactly `rate` packets a second, with no version
    detection or scripts."""
    common = ["-Pn", "-n", "--privileged", "-sS", "-T4"]
    if pass_name == "top_ports":
        spec = ["--top-ports", "1000", "--max-retries", "2", "--min-hostgroup", "128", "--host-timeout", "30m"]
    elif pass_name == "must_not_miss":
        ports = ports_text([*MUST_NOT_MISS, *extra_ports])
        spec = ["-p", ports, "--max-retries", "2", "--min-hostgroup", "128", "--host-timeout", "30m"]
    elif pass_name == "all_ports":
        # --defeat-rst-ratelimit can make closed ports read as filtered: harmless in a pass
        # that looks only for open ones.
        spec = ["-p-", "--max-retries", "1", "--defeat-rst-ratelimit", "--min-hostgroup", "256", "--host-timeout", "2h"]
    else:
        raise ValueError(f"unknown discovery pass {pass_name!r}")
    rates = ["--min-rate", str(rate), "--max-rate", str(rate)]
    return [*common, *spec, *rates, "--stats-every", "30s", "--no-stylesheet", *_family(ipv6)]


def udp_arguments(*, rate: int, ipv6: bool) -> list[str]:
    return [
        "-Pn",
        "-n",
        "--privileged",
        "-sU",
        "-p",
        "U:" + ports_text(UDP_PORTS),
        "--min-hostgroup",
        "100",
        "-sV",
        "--version-intensity",
        "5",
        "--max-rate",
        str(rate),
        "--script",
        ",".join(UDP_SCRIPTS),
        "--script-timeout",
        "2m",
        "--host-timeout",
        "30m",
        "-d",
        "--stats-every",
        "30s",
        "--no-stylesheet",
        *_family(ipv6),
    ]


def _enrichment(scripts: Iterable[str], *, ports: Iterable[int], rate: int, ipv6: bool, user_agent: str) -> list[str]:
    return [
        "-Pn",
        "-n",
        "--unprivileged",
        "-sT",
        "-T4",
        "-sV",
        "--version-intensity",
        "5",
        "--max-retries",
        "2",
        "--max-rate",
        str(rate),
        "--script",
        ",".join(scripts),
        "--script-timeout",
        "2m",
        # The user agent is checked at startup: printable ASCII without quotes or backslashes.
        "--script-args",
        f'http.useragent="{user_agent}"',
        "--host-timeout",
        "30m",
        "-d",
        "--no-stylesheet",
        "-p",
        ports_text(ports),
        *_family(ipv6),
    ]


def services_arguments(*, ports: Iterable[int], rate: int, ipv6: bool, user_agent: str) -> list[str]:
    return _enrichment(SERVICE_SCRIPTS, ports=ports, rate=rate, ipv6=ipv6, user_agent=user_agent)


def tls_arguments(*, ports: Iterable[int], rate: int, ipv6: bool, user_agent: str, ciphers: bool = False) -> list[str]:
    scripts = (*TLS_SCRIPTS, CIPHER_SCRIPT) if ciphers else TLS_SCRIPTS
    return _enrichment(scripts, ports=ports, rate=rate, ipv6=ipv6, user_agent=user_agent)


def is_tls_port(service: dict | None) -> bool:
    """Whether the TLS scripts may run on a port: version detection found TLS there, or RDP
    (whose TLS starts inside its own protocol)."""
    if not service:
        return False
    return service.get("tunnel") == "ssl" or service.get("name") == "ms-wbt-server"
