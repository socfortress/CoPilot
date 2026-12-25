"""External attack surface tables (#1468).

The setup, what each customer allows CoPilot to scan:

- ``attack_surface_settings``: one row per customer. No row is scanning switched off.
- ``attack_surface_seed``: the domains, names and ranges declared as the customer's.
- ``attack_surface_exclusion``: what is never scanned, and why.
- ``attack_surface_global``: one row, the kill switch for the whole deployment.

Scans and what they found:

- ``attack_surface_scan``: one row per job given to the runner.
- ``attack_surface_asset``: one row per address or name.
- ``attack_surface_service``: one row per port of an asset.
- ``attack_surface_event``: the change journal.
- ``attack_surface_finding``: exposures.

Which of the customer's own machines answers on a port, and with what:

- ``attack_surface_agent_match``: the agents behind it, and what says so.
- ``attack_surface_agent_decision``: what people said about it.
- ``attack_surface_agent_software``: an agent's software that answers on any of them.
- ``attack_surface_match_software``: which of it answers for an agent on a port, and what says so.
- ``attack_surface_agent_vulnerability``: what Wazuh lists in that software.

Tenancy: ``customer_code`` is a hard FK to ``customers.customer_code`` with ON DELETE CASCADE, so
deleting a customer deletes everything here. On services, events, findings, matches and decisions it is
a copy, for scoping, and the cascade comes through their asset.

The services check every value before it is stored (``services/``), and JSON columns hold shapes the
schema validates, so a new option needs no migration. Datetimes are naive UTC, like every other table.
"""

from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from sqlalchemy import JSON
from sqlalchemy import BigInteger
from sqlalchemy import Boolean
from sqlalchemy import Column
from sqlalchemy import DateTime
from sqlalchemy import Double
from sqlalchemy import ForeignKey
from sqlalchemy import Index
from sqlalchemy import Integer
from sqlalchemy import SmallInteger
from sqlalchemy import String
from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects.mysql import VARCHAR
from sqlmodel import Field
from sqlmodel import SQLModel

from app.time_utils import now_utc

# None is SQL NULL, not the JSON value null, so "IS NULL" means "nothing stored".
_NULLABLE_JSON = JSON(none_as_null=True)
# SQLite, which the unit tests use, numbers only an INTEGER primary key by itself.
_BIG = BigInteger().with_variant(Integer, "sqlite")


def _customer_code() -> Any:
    # CASCADE: customer deletion only deletes the customer row.
    return Field(sa_column=Column(String(50), ForeignKey("customers.customer_code", ondelete="CASCADE"), nullable=False))


def _switch(default: bool) -> Any:
    return Field(default=default, sa_column=Column(Boolean, nullable=False, server_default="1" if default else "0"))


def _big_id() -> Any:
    return Field(default=None, sa_column=Column(_BIG, primary_key=True, autoincrement=True))


def _parent(target: str, *, nullable: bool = False) -> Any:
    column = Column(_BIG, ForeignKey(target, ondelete="CASCADE"), nullable=nullable)
    return Field(default=None, sa_column=column) if nullable else Field(sa_column=column)


def _agent() -> Any:
    return Field(sa_column=Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False))


def _json() -> Any:
    return Field(default=None, sa_column=Column(_NULLABLE_JSON, nullable=True))


def _text(length: int) -> Any:
    return Field(default=None, max_length=length, nullable=True)


def _any_text(length: int, *, nullable: bool = True) -> Any:
    # utf8mb4 whatever the database gives its tables: latin1 in one that MySQL 5.7 made.
    column = Column(String(length).with_variant(VARCHAR(length, charset="utf8mb4"), "mysql"), nullable=nullable)
    return Field(default=None, sa_column=column) if nullable else Field(sa_column=column)


def _when() -> Any:
    return Field(default=None, sa_column=Column(DateTime, nullable=True))


def _score() -> Any:
    return Field(default=None, sa_column=Column(Double, nullable=True))


def _misses() -> Any:
    return Field(default=0, sa_column=Column(SmallInteger, nullable=False, server_default="0"))


class AttackSurfaceSettings(SQLModel, table=True):
    """A customer's switch, its approval, and what is scanned when.

    A customer is scanned only while ``enabled`` is true, ``acknowledged_text_version`` is set and the
    deployment's switch is on (``services/settings.py:scan_blocks``). The four ``acknowledged_*``
    columns record who confirmed the end customer's approval, when, and which version of the text
    they were shown; switching scanning off clears them. The user has no FK: the record outlives them.

    ``extra_ports`` are added to the daily profile's must-not-miss ports. ``max_rate`` is in packets a
    second; NULL is the runner's share of its budget. ``windows`` is
    ``{"timezone", "daily": {"start", "hours"}, "weekly": {"weekday", "start", "hours"}}``, its times
    local to the zone and its weekday 0 for Monday. ``version`` goes up with every save.
    """

    __tablename__ = "attack_surface_settings"
    __table_args__ = (UniqueConstraint("customer_code", name="uq_attack_surface_settings_customer"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = _customer_code()
    enabled: bool = _switch(False)
    acknowledged_text_version: Optional[int] = Field(default=None, sa_column=Column(SmallInteger, nullable=True))
    acknowledged_by_user_id: Optional[int] = Field(default=None, nullable=True)
    acknowledged_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)
    acknowledged_at: Optional[datetime] = Field(default=None, nullable=True)
    daily_enabled: bool = _switch(True)
    weekly_enabled: bool = _switch(True)
    udp_enabled: bool = _switch(False)
    ssl_enum_ciphers: bool = _switch(False)
    extra_ports: List[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    max_rate: Optional[int] = Field(default=None, nullable=True)
    windows: Dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    version: int = Field(default=1, sa_column=Column(Integer, nullable=False, server_default="1"))
    created_at: datetime = Field(default_factory=now_utc, nullable=False)
    updated_at: datetime = Field(default_factory=now_utc, nullable=False)
    updated_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)


class AttackSurfaceSeed(SQLModel, table=True):
    """Something declared as the customer's, and so in scope.

    ``kind`` is ``domain`` (the name and everything under it; discovery runs on it), ``host`` (one
    name, nothing under it) or ``range`` (an address or a CIDR, with its ``family``, 4 or 6).
    ``value`` is canonical: a lower-case IDNA name, or a range as ``ip_network`` writes it.

    ``source`` is ``manual``, ``knowledge`` (a Customer Knowledge fact, its id in ``source_ref``) or
    ``waf`` (a WAF's site, ``<waf id>:<site id>``). ``hints`` holds what outside registries answered
    about the value when they were last asked (``services/hints.py``); NULL until then.
    """

    __tablename__ = "attack_surface_seed"
    __table_args__ = (UniqueConstraint("customer_code", "kind", "value", name="uq_attack_surface_seed_customer_kind_value"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = _customer_code()
    kind: str = Field(max_length=16, nullable=False)
    value: str = Field(max_length=255, nullable=False)
    family: Optional[int] = Field(default=None, sa_column=Column(SmallInteger, nullable=True))
    source: str = Field(max_length=16, nullable=False)
    source_ref: Optional[str] = Field(default=None, max_length=64, nullable=True)
    note: Optional[str] = Field(default=None, max_length=500, nullable=True)
    hints: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(_NULLABLE_JSON, nullable=True))
    hints_checked_at: Optional[datetime] = Field(default=None, nullable=True)
    created_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)
    created_at: datetime = Field(default_factory=now_utc, nullable=False)


class AttackSurfaceExclusion(SQLModel, table=True):
    """Something never scanned: an address or range (``range``), or a name and everything under it
    (``name``). Past ``expires_at`` it no longer applies, and stays listed as expired."""

    __tablename__ = "attack_surface_exclusion"
    __table_args__ = (UniqueConstraint("customer_code", "kind", "target", name="uq_attack_surface_exclusion_customer_kind_target"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = _customer_code()
    kind: str = Field(max_length=16, nullable=False)
    target: str = Field(max_length=255, nullable=False)
    reason: str = Field(max_length=500, nullable=False)
    expires_at: Optional[datetime] = Field(default=None, nullable=True)
    created_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)
    created_at: datetime = Field(default_factory=now_utc, nullable=False)


class AttackSurfaceGlobal(SQLModel, table=True):
    """The deployment's kill switch: one row, ``id`` 1, which the migration inserts. A missing row
    reads as off."""

    __tablename__ = "attack_surface_global"

    id: int = Field(default=1, sa_column=Column(Integer, primary_key=True, autoincrement=False))
    scanning_enabled: bool = _switch(True)
    updated_by_username: Optional[str] = Field(default=None, max_length=256, nullable=True)
    updated_at: datetime = Field(default_factory=now_utc, nullable=False)


class AttackSurfaceScan(SQLModel, table=True):
    """One job given to the runner. ``run_id`` ties one night's jobs together: a discovery, a scan, a
    second discovery for the names found on the way, then a web probe (``services/scans.py``).

    ``status`` is ``queued``, ``starting``, ``running``, ``ingesting``, then ``completed``, ``partial``,
    ``failed`` or ``cancelled``; ``status_changed_at`` finds a job stuck in one of them. A job with an
    ``error_code`` that is still ``running`` is being stopped. ``request`` is what the runner was sent.
    ``started_at`` and ``finished_at`` are the runner's own. The ``result_`` columns say where the raw
    result is in MinIO, and are NULL once it is deleted.
    """

    __tablename__ = "attack_surface_scan"
    __table_args__ = (
        Index("ix_attack_surface_scan_customer_queued", "customer_code", "queued_at"),
        Index("ix_attack_surface_scan_status", "status"),
        Index("ix_attack_surface_scan_run", "run_id"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    customer_code: str = _customer_code()
    run_id: str = Field(max_length=32, nullable=False)
    kind: str = Field(max_length=16, nullable=False)
    profile: str = Field(max_length=16, nullable=False)
    trigger_type: str = Field(max_length=16, nullable=False)
    requested_by_username: Optional[str] = _text(256)
    # No FK: the asset may be deleted before its scans are.
    recheck_asset_id: Optional[int] = Field(default=None, sa_column=Column(_BIG, nullable=True))
    request: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    status: str = Field(max_length=16, nullable=False)
    status_changed_at: datetime = Field(default_factory=now_utc, nullable=False)
    error_code: Optional[str] = _text(64)
    runner_job_id: Optional[str] = _text(32)
    progress: Optional[Dict[str, Any]] = _json()
    queued_at: datetime = Field(default_factory=now_utc, nullable=False)
    started_at: Optional[datetime] = _when()
    finished_at: Optional[datetime] = _when()
    nmap_version: Optional[str] = _text(32)
    runner_version: Optional[str] = _text(32)
    summary: Optional[Dict[str, Any]] = _json()
    result_bucket: Optional[str] = _text(63)
    result_object_key: Optional[str] = _text(512)
    result_file_size: Optional[int] = Field(default=None, sa_column=Column(BigInteger, nullable=True))
    result_file_hash: Optional[str] = _text(64)


class AttackSurfaceAsset(SQLModel, table=True):
    """An address (``ip``) or a name (``dns_domain``) on the internet.

    ``scope`` is ``in_scope``, ``candidate`` or ``dismissed``, and only ``in_scope`` is ever scanned.
    ``scope_reason`` follows the customer's seeds (``services/scope.py``); a person's dismissal wins over
    them. ``discovery`` is the path from the seed that led to it. ``edge`` says whose platform it is on.

    ``last_check_result`` and ``port_states`` are the last scan's, ``misses`` the looks in a row that didn't
    find it (``services/changes.py`` says when it is gone). ``last_scan_id`` is the last job stored for this
    asset, so that an ingest that starts over never counts a miss twice; it has no FK.

    ``version`` goes up when a person changes the asset, never when a scan does.
    """

    __tablename__ = "attack_surface_asset"
    __table_args__ = (
        UniqueConstraint("customer_code", "kind", "value", name="uq_attack_surface_asset_customer_kind_value"),
        Index("ix_attack_surface_asset_customer_scope", "customer_code", "scope", "gone_at"),
    )

    id: Optional[int] = _big_id()
    customer_code: str = _customer_code()
    kind: str = Field(max_length=16, nullable=False)
    value: str = Field(max_length=255, nullable=False)
    scope: str = Field(max_length=16, nullable=False)
    scope_reason: str = Field(max_length=32, nullable=False)
    dismissed_reason: Optional[str] = _text(500)
    dismissed_by_username: Optional[str] = _text(256)
    dismissed_at: Optional[datetime] = _when()
    confidence: int = Field(sa_column=Column(SmallInteger, nullable=False))
    discovery: Dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    edge: Optional[str] = _text(16)
    edge_provider: Optional[str] = _text(64)
    network: Optional[Dict[str, Any]] = _json()
    criticality: Optional[str] = _text(16)
    criticality_by_username: Optional[str] = _text(256)
    criticality_at: Optional[datetime] = _when()
    triage_status: str = Field(default="untriaged", sa_column=Column(String(16), nullable=False, server_default="untriaged"))
    triage_assignee: Optional[str] = _text(256)
    triage_note: Optional[str] = _text(500)
    triage_by_username: Optional[str] = _text(256)
    triage_at: Optional[datetime] = _when()
    version: int = Field(default=1, sa_column=Column(Integer, nullable=False, server_default="1"))
    first_seen_at: datetime = Field(nullable=False)
    last_seen_at: datetime = Field(nullable=False)
    last_checked_at: Optional[datetime] = _when()
    last_check_result: Optional[str] = _text(16)
    port_states: Optional[Dict[str, Any]] = _json()
    all_ports_checked_at: Optional[datetime] = _when()
    misses: int = _misses()
    gone_at: Optional[datetime] = _when()
    last_scan_id: Optional[int] = Field(default=None, nullable=True)


class AttackSurfaceService(SQLModel, table=True):
    """What answers on a port of an asset. ``state`` is ``open`` or ``gone``.

    The lengths of the text columns are the runner's own limits. A scan that finds the port open but
    can't identify it keeps the older detail, whose age is ``identified_at``. ``checked_from`` is the
    scan host's public address the last time the port was checked: a miss counts only when the check
    before it came from the same one. ``scripts`` holds each script's outcome (``output``, ``empty``,
    ``failed`` or ``timeout``) and is never read by a list.

    ``host_name`` is the machine's own name, when the port gives it away, and ``host_name_source`` where it
    was read (``services/details.py``). A name without a source was stored before CoPilot kept one.
    """

    __tablename__ = "attack_surface_service"
    __table_args__ = (
        UniqueConstraint("asset_id", "transport", "port", name="uq_attack_surface_service_asset_port"),
        Index("ix_attack_surface_service_customer_state_port", "customer_code", "state", "port"),
        Index("ix_attack_surface_service_customer_cert", "customer_code", "tls_cert_sha256"),
    )

    id: Optional[int] = _big_id()
    asset_id: int = _parent("attack_surface_asset.id")
    customer_code: str = Field(max_length=50, nullable=False)
    transport: str = Field(max_length=16, nullable=False)
    port: int = Field(nullable=False)
    state: str = Field(max_length=16, nullable=False)
    name: Optional[str] = _text(64)
    product: Optional[str] = _text(256)
    version: Optional[str] = _text(256)
    extra_info: Optional[str] = _text(512)
    os_type: Optional[str] = _text(64)
    device_type: Optional[str] = _text(64)
    host_name: Optional[str] = _text(253)
    host_name_source: Optional[str] = _text(32)
    tunnel: Optional[str] = _text(16)
    method: Optional[str] = _text(16)
    conf: Optional[int] = Field(default=None, sa_column=Column(SmallInteger, nullable=True))
    cpes: Optional[List[str]] = _json()
    identified_at: Optional[datetime] = _when()
    tls_cert_sha256: Optional[str] = _text(64)
    tls_not_after: Optional[datetime] = _when()
    tls: Optional[Dict[str, Any]] = _json()
    http: Optional[Dict[str, Any]] = _json()
    ssh_hostkeys: Optional[List[Dict[str, Any]]] = _json()
    scripts: Optional[List[Dict[str, Any]]] = _json()
    first_seen_at: datetime = Field(nullable=False)
    last_seen_at: datetime = Field(nullable=False)
    checked_from: Optional[str] = _text(45)
    misses: int = _misses()
    gone_at: Optional[datetime] = _when()
    last_scan_id: Optional[int] = Field(default=None, nullable=True)


class AttackSurfaceEvent(SQLModel, table=True):
    """The change journal: what a scan found, lost or saw change, and what a person decided.

    ``baseline`` marks what the first scan that looked there found, so it isn't news. ``observed_at`` is
    when the scan began to look, ``recorded_at`` when CoPilot stored it. An event outlives its scan.
    """

    __tablename__ = "attack_surface_event"
    __table_args__ = (
        Index("ix_attack_surface_event_customer_recorded", "customer_code", "recorded_at"),
        Index("ix_attack_surface_event_asset_recorded", "asset_id", "recorded_at"),
        Index("ix_attack_surface_event_service", "service_id"),
        Index("ix_attack_surface_event_scan", "scan_id"),
    )

    id: Optional[int] = _big_id()
    customer_code: str = Field(max_length=50, nullable=False)
    asset_id: int = _parent("attack_surface_asset.id")
    service_id: Optional[int] = _parent("attack_surface_service.id", nullable=True)
    scan_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("attack_surface_scan.id", ondelete="SET NULL"), nullable=True),
    )
    kind: str = Field(max_length=32, nullable=False)
    baseline: bool = _switch(False)
    detail: Optional[Dict[str, Any]] = _json()
    actor_username: Optional[str] = _text(256)
    observed_at: datetime = Field(nullable=False)
    recorded_at: datetime = Field(default_factory=now_utc, nullable=False)


class AttackSurfaceFinding(SQLModel, table=True):
    """An exposure: a rule (``services/exposure.py``) that holds for a service. ``dedupe_key`` is the
    rule, the asset and the port in one value, so a finding that comes back is the same row, opened
    again. The rule's title and remediation text are CoPilot's, in code, and never stored."""

    __tablename__ = "attack_surface_finding"
    __table_args__ = (
        UniqueConstraint("customer_code", "dedupe_key", name="uq_attack_surface_finding_customer_key"),
        Index("ix_attack_surface_finding_customer_status_severity", "customer_code", "status", "severity"),
        Index("ix_attack_surface_finding_asset", "asset_id"),
        Index("ix_attack_surface_finding_service", "service_id"),
    )

    id: Optional[int] = _big_id()
    customer_code: str = Field(max_length=50, nullable=False)
    asset_id: int = _parent("attack_surface_asset.id")
    service_id: Optional[int] = _parent("attack_surface_service.id", nullable=True)
    rule: str = Field(max_length=64, nullable=False)
    dedupe_key: str = Field(max_length=255, nullable=False)
    severity: str = Field(max_length=16, nullable=False)
    status: str = Field(default="open", sa_column=Column(String(16), nullable=False, server_default="open"))
    evidence: Optional[Dict[str, Any]] = _json()
    first_seen_at: datetime = Field(nullable=False)
    opened_at: datetime = Field(nullable=False)
    last_seen_at: datetime = Field(nullable=False)
    resolved_at: Optional[datetime] = _when()


class AttackSurfaceAgentMatch(SQLModel, table=True):
    """An agent that answers on an open port, or could (``services/agent_matching.py``, the only writer).

    ``state`` is ``matched``, which counts everywhere, or ``suggested``, which waits for a person. ``method``
    is the strongest reason there is, and ``evidence`` what it goes by. A port has several agents when several
    answer at one address, as behind a load balancer.

    ``confirmed_at`` is the last time it was seen to hold, brought up to date once a day at most. A match
    that can't be checked, as while its agent is silent, stays for a while. An agent counts only while it is
    ``customer_code``'s.
    """

    __tablename__ = "attack_surface_agent_match"
    __table_args__ = (
        UniqueConstraint("service_id", "agent_row_id", name="uq_attack_surface_agent_match_service_agent"),
        Index("ix_attack_surface_agent_match_agent_state", "agent_row_id", "state"),
        Index("ix_attack_surface_agent_match_customer_state", "customer_code", "state"),
    )

    id: Optional[int] = _big_id()
    customer_code: str = Field(max_length=50, nullable=False)
    service_id: int = _parent("attack_surface_service.id")
    agent_row_id: int = _agent()
    state: str = Field(max_length=16, nullable=False)
    method: str = Field(max_length=32, nullable=False)
    evidence: Optional[Dict[str, Any]] = _json()
    matched_at: datetime = Field(nullable=False)
    confirmed_at: datetime = Field(nullable=False)


class AttackSurfaceAgentDecision(SQLModel, table=True):
    """A person's word on whether an agent answers on an asset's port. It outweighs what CoPilot works out.

    ``transport`` ``''`` and ``port`` 0 stand for every port of the asset, and what was said of one port
    outweighs that. They aren't NULL: a unique key lets any number of NULLs through.
    """

    __tablename__ = "attack_surface_agent_decision"
    __table_args__ = (
        UniqueConstraint("asset_id", "transport", "port", "agent_row_id", name="uq_attack_surface_agent_decision_port_agent"),
        Index("ix_attack_surface_agent_decision_agent", "agent_row_id"),
    )

    id: Optional[int] = _big_id()
    customer_code: str = Field(max_length=50, nullable=False)
    asset_id: int = _parent("attack_surface_asset.id")
    transport: str = Field(default="", sa_column=Column(String(16), nullable=False, server_default=""))
    port: int = Field(default=0, sa_column=Column(Integer, nullable=False, server_default="0"))
    agent_row_id: int = _agent()
    is_match: bool = Field(nullable=False)
    decided_by_username: Optional[str] = _text(256)
    decided_at: datetime = Field(nullable=False)


class AttackSurfaceAgentSoftware(SQLModel, table=True):
    """A piece of an agent's software that answers on one of its open ports, and how bad what Wazuh lists in it is
    (``services/port_software.py``, the only writer of this and the two tables below).

    ``identity`` is a hash of its name and its packages, which stays the same when they are updated. ``packages`` are
    those of Wazuh's inventory, with their versions, and NULL for a part of Windows, which has none.

    ``severity`` is that of its worst vulnerability: ``critical`` to ``low``, ``unrated``, or NULL when Wazuh lists none.
    ``problem`` says when that can't be taken as good news. ``epss`` is the highest EPSS score among them, brought up to
    date with the scores. ``digest`` tells whether anything else has changed, without reading the vulnerabilities.
    ``checked_at`` is the last time all of it was seen to hold, once a day at most.
    """

    __tablename__ = "attack_surface_agent_software"
    __table_args__ = (
        UniqueConstraint("agent_row_id", "identity", name="uq_attack_surface_agent_software_agent_identity"),
        Index("ix_attack_surface_agent_software_customer_severity", "customer_code", "severity"),
    )

    id: Optional[int] = _big_id()
    customer_code: str = _customer_code()
    agent_row_id: int = _agent()
    identity: str = Field(max_length=64, nullable=False)
    name: str = _any_text(255, nullable=False)
    version: Optional[str] = _any_text(255)
    packages: Optional[List[Dict[str, Any]]] = _json()
    problem: Optional[str] = _text(32)
    severity: Optional[str] = _text(16)
    epss: Optional[float] = _score()
    digest: str = Field(max_length=64, nullable=False)
    checked_at: datetime = Field(nullable=False)


class AttackSurfaceMatchSoftware(SQLModel, table=True):
    """The software that answers for an agent on a port, a row each: a web application, the web server before it and
    Windows' own part of both can share one.

    ``method`` is how it was found and ``evidence`` what by. A row without software says in ``problem`` why it isn't
    known, or not all of it, so that nothing found never looks like nothing there. A program's arguments, which can hold
    passwords, are never stored.
    """

    __tablename__ = "attack_surface_match_software"
    __table_args__ = (
        UniqueConstraint("match_id", "software_id", name="uq_attack_surface_match_software_match_software"),
        Index("ix_attack_surface_match_software_software", "software_id"),
    )

    id: Optional[int] = _big_id()
    match_id: int = _parent("attack_surface_agent_match.id")
    software_id: Optional[int] = _parent("attack_surface_agent_software.id", nullable=True)
    method: Optional[str] = _text(32)
    problem: Optional[str] = _text(32)
    evidence: Optional[Dict[str, Any]] = _json()


class AttackSurfaceAgentVulnerability(SQLModel, table=True):
    """A vulnerability that Wazuh lists in the software of an open port. It goes when Wazuh no longer lists it.

    ``package_name`` and ``package_version`` are what Wazuh lists it for, as it writes them. ``fixed_in`` is the version
    that no longer has it, when Wazuh says. A CVE's EPSS score changes every day, so it is looked up when it is shown.
    """

    __tablename__ = "attack_surface_agent_vulnerability"
    __table_args__ = (
        UniqueConstraint("software_id", "cve", name="uq_attack_surface_agent_vulnerability_software_cve"),
        Index("ix_attack_surface_agent_vulnerability_cve", "cve"),
    )

    id: Optional[int] = _big_id()
    software_id: int = _parent("attack_surface_agent_software.id")
    cve: str = Field(max_length=64, nullable=False)
    severity: str = Field(max_length=16, nullable=False)
    cvss: Optional[float] = _score()
    package_name: str = _any_text(255, nullable=False)
    package_version: Optional[str] = _any_text(255)
    fixed_in: Optional[str] = _any_text(255)
    description: Optional[str] = _any_text(500)
    detected_at: Optional[datetime] = _when()
