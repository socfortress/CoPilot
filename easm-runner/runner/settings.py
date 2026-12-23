"""Runner settings, read once from the environment at startup.

No setting chooses what the runner executes: Nmap is looked for on a fixed path, its
raw-socket copy has a fixed path, and ProjectDiscovery's tools live where the image put
them. Tests build ``Settings`` themselves, with fakes in their place.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path

from runner import __version__

# A shorter token is treated as no token: the runner then refuses every request.
MIN_TOKEN_LENGTH = 32

# Where the runner looks for Nmap (the image's own, built from source, in /usr/local/bin;
# Debian's package, in /usr/bin, for the Dockerfile's debian target), and the PATH every
# tool starts with.
TOOL_PATH = "/usr/local/bin:/usr/bin:/bin"
# The copy of Nmap that carries the raw-socket file capability (README, "Nmap").
NMAP_RAW = "/usr/local/libexec/copilot-easm/nmap-raw"
TOOLS_DIR = Path("/opt/copilot-easm/tools")
TOOLS_MANIFEST = Path("/opt/copilot-easm/tools.json")
PD_TOOLS = ("subfinder", "dnsx", "cdncheck", "httpx", "tlsx")

# Proxy settings a deployment may need for subfinder's passive sources, the only tool that
# may use one: a scan or a probe through a proxy would come from the proxy's address.
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")

DEFAULT_USER_AGENT = f"CoPilot-EASM/{__version__} (authorised external attack surface scan)"
# Printable ASCII without quotes or backslashes: the value goes into Nmap's script arguments
# inside double quotes, and into httpx's User-Agent header.
USER_AGENT = re.compile(r"^[\x21\x23-\x5b\x5d-\x7e](?:[\x20\x21\x23-\x5b\x5d-\x7e]{0,254}[\x21\x23-\x5b\x5d-\x7e])?$")


def _int(name: str, default: int, low: int, high: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be a whole number") from error
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


def _addresses(name: str, limit: int = 16) -> tuple[str, ...]:
    """A comma-separated list of IP addresses, as canonical text."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return ()
    values = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            values.append(str(ipaddress.ip_address(part)))
        except ValueError as error:
            raise ValueError(f"{name} must list IP addresses, separated by commas") from error
    if len(values) > limit:
        raise ValueError(f"{name} may list at most {limit} addresses")
    return tuple(dict.fromkeys(values))


def user_agent_from(value: str | None) -> str:
    if value is None or not value.strip():
        return DEFAULT_USER_AGENT
    value = value.strip()
    if not USER_AGENT.match(value):
        raise ValueError("EASM_HTTP_USER_AGENT must be 1 to 256 printable ASCII characters, without quotes or backslashes")
    return value


@dataclass(frozen=True)
class Settings:
    token: str | None
    # How to start Nmap. None: look for ``nmap`` on TOOL_PATH (and use NMAP_RAW for raw sockets).
    nmap_cmd: tuple[str, ...] | None
    nmap_raw_cmd: tuple[str, ...] | None
    tool_cmds: dict[str, tuple[str, ...]]
    tools_manifest: Path
    work_dir: Path
    max_concurrent: int
    packet_budget: int
    scan_timeout: int
    discover_timeout: int
    probe_timeout: int
    job_ttl: int
    max_jobs: int
    user_agent: str
    public_addresses: tuple[str, ...]
    resolvers: tuple[str, ...]
    tool_path: str = TOOL_PATH
    passthrough_env: dict[str, str] = field(default_factory=dict)
    # Tests only, never read from the environment: variables every child process gets (the
    # fakes read their plans from them), and documentation networks to treat as public.
    extra_env: dict[str, str] = field(default_factory=dict)
    test_public_networks: tuple[str, ...] = ()

    @property
    def token_configured(self) -> bool:
        return bool(self.token) and len(self.token) >= MIN_TOKEN_LENGTH

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            token=os.environ.get("EASM_RUNNER_TOKEN", "").strip() or None,
            nmap_cmd=None,
            nmap_raw_cmd=None,
            tool_cmds={tool: (str(TOOLS_DIR / tool / tool),) for tool in PD_TOOLS},
            tools_manifest=TOOLS_MANIFEST,
            work_dir=Path(os.environ.get("EASM_WORK_DIR", "/work")),
            max_concurrent=_int("EASM_MAX_CONCURRENT", 2, 1, 8),
            # Packets a second for the whole runner, shared by its Nmap processes. 300 lost
            # nothing on a 2-vCPU, 4 GiB host; raise it from the scan host's connection-tracking
            # tables (README, "The packet budget").
            packet_budget=_int("EASM_PACKET_BUDGET", 300, 10, 100000),
            # A weekly all-ports pass of 256 hosts takes about 31 hours at 300 packets a second.
            scan_timeout=_int("EASM_SCAN_TIMEOUT", 172800, 300, 604800),
            discover_timeout=_int("EASM_DISCOVER_TIMEOUT", 3600, 60, 86400),
            probe_timeout=_int("EASM_PROBE_TIMEOUT", 3600, 60, 86400),
            job_ttl=_int("EASM_JOB_TTL_SECONDS", 86400, 300, 604800),
            max_jobs=_int("EASM_MAX_JOBS", 200, 1, 5000),
            user_agent=user_agent_from(os.environ.get("EASM_HTTP_USER_AGENT")),
            public_addresses=_addresses("EASM_PUBLIC_ADDRESSES"),
            resolvers=_addresses("EASM_RESOLVERS"),
            passthrough_env={name: os.environ[name] for name in PROXY_VARIABLES if os.environ.get(name)},
        )
