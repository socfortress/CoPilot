"""Request bodies for the three kinds of job.

Every field is checked before anything reaches a tool: addresses and names by shape,
ports and numbers by range, sources and profiles by name. Nothing a request carries is
ever passed on as a command-line option. Unknown fields are refused. Whether an address
is public is checked by the job manager (tests treat documentation networks as public),
which refuses the whole request when one isn't.
"""

from __future__ import annotations

from typing import Annotated
from typing import Literal
from typing import Union

from pydantic import AfterValidator
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import RootModel
from pydantic import ValidationInfo
from pydantic import field_validator
from pydantic import model_validator
from pydantic_core import PydanticCustomError

from runner import addresses
from runner import names
from runner.sources import ALLOWED_SOURCES
from runner.sources import DEFAULT_SOURCES

MAX_SCAN_TARGETS = 4096
MAX_EXTRA_PORTS = 256
MAX_DOMAINS = 100
MAX_NAMES = 20000
MAX_REVERSE = 4096
MAX_PROBE_TARGETS = 5000
MAX_PROBE_PORTS = 32


def _problem(code: str) -> PydanticCustomError:
    # The message is fixed: the 422 names the field and this code, never the value.
    return PydanticCustomError(code, "The value is not valid ({code}).", {"code": code})


def _scan_target(value: str) -> str:
    try:
        return str(addresses.scan_target(value))
    except addresses.TargetProblem as problem:
        raise _problem(problem.code) from None


def _reverse_target(value: str) -> str:
    try:
        return str(addresses.scan_target(value, min_ipv4_prefix=addresses.MIN_REVERSE_PREFIX))
    except addresses.TargetProblem as problem:
        raise _problem(problem.code) from None


def _exclusion(value: str) -> str:
    try:
        return str(addresses.exclusion(value))
    except addresses.TargetProblem as problem:
        raise _problem(problem.code) from None


def _address(value: str) -> str:
    try:
        return str(addresses.parse_address(value))
    except addresses.TargetProblem as problem:
        raise _problem(problem.code) from None


def _name(value: str) -> str:
    name = names.normalize(value)
    if name is None:
        raise _problem("not_a_name")
    return name


ScanTarget = Annotated[str, AfterValidator(_scan_target)]
ReverseTarget = Annotated[str, AfterValidator(_reverse_target)]
Exclusion = Annotated[str, AfterValidator(_exclusion)]
Address = Annotated[str, AfterValidator(_address)]
Name = Annotated[str, AfterValidator(_name)]
Port = Annotated[int, Field(ge=1, le=65535)]


def _unique(values: list) -> list:
    return list(dict.fromkeys(values))


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Scans -------------------------------------------------------------------------


class ScanOptions(_Strict):
    # Seconds before the job is stopped. None: the runner's EASM_SCAN_TIMEOUT.
    timeout_seconds: int | None = Field(None, ge=300, le=604800)
    # Packets a second for this job's Nmap processes, never above its share of the budget.
    max_rate: int | None = Field(None, ge=1, le=100000)
    # ssl-enum-ciphers, in Nmap's discovery and intrusive categories: a per-customer choice.
    ssl_enum_ciphers: bool = False


class ScanRequest(_Strict):
    kind: Literal["scan"]
    profile: Literal["daily", "weekly", "udp"]
    targets: list[ScanTarget] = Field(min_length=1, max_length=MAX_SCAN_TARGETS)
    exclude: list[Exclusion] = Field(default_factory=list, max_length=MAX_SCAN_TARGETS)
    # More ports for the daily must-not-miss pass (a customer's own admin port, say).
    extra_ports: list[Port] = Field(default_factory=list, max_length=MAX_EXTRA_PORTS)
    options: ScanOptions = Field(default_factory=ScanOptions)

    @field_validator("targets", "exclude")
    @classmethod
    def _once(cls, value: list[str]) -> list[str]:
        return _unique(value)

    @field_validator("extra_ports")
    @classmethod
    def _daily_only(cls, value: list[int], info: ValidationInfo) -> list[int]:
        if value and info.data.get("profile") != "daily":
            raise _problem("daily_only")
        return sorted(set(value))


# --- Discovery ---------------------------------------------------------------------


class DiscoverOptions(_Strict):
    timeout_seconds: int | None = Field(None, ge=60, le=86400)
    # subfinder's passive sources. None: the default ones (runner/sources.py).
    sources: list[Literal[ALLOWED_SOURCES]] | None = Field(None, max_length=len(ALLOWED_SOURCES))
    # The most names a discovery keeps, the given ones included.
    max_names: int = Field(MAX_NAMES, ge=1, le=50000)

    @field_validator("sources")
    @classmethod
    def _sources_once(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _unique(value)

    def chosen_sources(self) -> list[str]:
        return list(DEFAULT_SOURCES) if self.sources is None else list(self.sources)


class DiscoverRequest(_Strict):
    kind: Literal["discover"]
    # Domains whose names subfinder looks for in passive sources (each is resolved too).
    domains: list[Name] = Field(default_factory=list, max_length=MAX_DOMAINS)
    # Names to resolve as they are: from certificates, the customer's own lists.
    names: list[Name] = Field(default_factory=list, max_length=MAX_NAMES)
    # Addresses or IPv4 ranges (no wider than /20) to look up reverse DNS names for.
    reverse: list[ReverseTarget] = Field(default_factory=list, max_length=MAX_REVERSE)
    options: DiscoverOptions = Field(default_factory=DiscoverOptions)

    @field_validator("domains", "names", "reverse")
    @classmethod
    def _once(cls, value: list[str]) -> list[str]:
        return _unique(value)

    @model_validator(mode="after")
    def _something(self) -> DiscoverRequest:
        if not (self.domains or self.names or self.reverse):
            raise _problem("empty")
        return self


# --- Probes ------------------------------------------------------------------------


class ProbeTarget(_Strict):
    name: Name
    # The addresses the name resolved to, vetted by the backend: the probes connect to
    # these only, whatever the name resolves to when the probe runs.
    addresses: list[Address] = Field(min_length=1, max_length=16)

    @field_validator("addresses")
    @classmethod
    def _once(cls, value: list[str]) -> list[str]:
        return _unique(value)


class ProbeOptions(_Strict):
    timeout_seconds: int | None = Field(None, ge=60, le=86400)


class ProbeRequest(_Strict):
    kind: Literal["probe"]
    targets: list[ProbeTarget] = Field(min_length=1, max_length=MAX_PROBE_TARGETS)
    # httpx tries HTTPS, then HTTP, on each port.
    http_ports: list[Port] = Field(default_factory=lambda: [80, 443], max_length=MAX_PROBE_PORTS)
    tls_ports: list[Port] = Field(default_factory=lambda: [443], max_length=MAX_PROBE_PORTS)
    options: ProbeOptions = Field(default_factory=ProbeOptions)

    @field_validator("http_ports", "tls_ports")
    @classmethod
    def _ports_once(cls, value: list[int]) -> list[int]:
        return sorted(set(value))

    @model_validator(mode="after")
    def _ports(self) -> ProbeRequest:
        if not (self.http_ports or self.tls_ports):
            raise _problem("no_ports")
        return self


JobRequest = Union[ScanRequest, DiscoverRequest, ProbeRequest]


class JobPayload(RootModel):
    """The body of ``POST /v1/jobs``."""

    root: Annotated[JobRequest, Field(discriminator="kind")]
