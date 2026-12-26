"""External attack surface scans and inventory: queries, request bodies and responses (#1468).

Names, products, page titles, certificates and script output are what the scanned hosts sent: text to
show, never markup or a link. Times are UTC.
"""

from datetime import date
from datetime import datetime
from typing import Annotated
from typing import Any
from typing import Dict
from typing import List
from typing import Literal
from typing import Optional

from pydantic import BaseModel
from pydantic import BeforeValidator
from pydantic import ConfigDict
from pydantic import Field
from pydantic import StrictBool
from pydantic import StrictInt
from pydantic import field_validator
from pydantic import model_validator

from app.agents.asset_context.schema.asset_context import CriticalityBody
from app.agents.asset_context.utils.criticality import requested_levels
from app.agents.asset_context.utils.text import one_line
from app.attack_surface.schema.attack_surface import TEXT_MAX
from app.attack_surface.schema.attack_surface import Answer
from app.attack_surface.schema.attack_surface import Block
from app.attack_surface.schema.attack_surface import Body
from app.time_utils import as_utc

NO_REASON = "say why this isn't looked at any more"
HALF_A_PORT = "name both the transport and the port, or neither for every port"
SAME_AGENT_TWICE = "name each agent once"

MAX_PAGE = 200
#: The longest search, and the most of anything one filter names.
SEARCH_MAX = 200
MAX_NAMED = 100
#: How many agents a person can name for a port.
MAX_AGENTS = 20

AssetKind = Literal["ip", "dns_domain"]
AssetScope = Literal["in_scope", "candidate", "dismissed"]
TriageStatus = Literal["untriaged", "investigating", "expected", "accepted_risk", "not_ours"]
Severity = Literal["critical", "high", "medium", "low", "informational"]
Priority = Literal["P1", "P2", "P3", "P4", "P5"]
Transport = Literal["tcp", "udp"]
Port = Annotated[int, Field(ge=0, le=65535)]
EventKind = Literal[
    "asset_found",
    "asset_gone",
    "service_found",
    "service_changed",
    "service_gone",
    "scope_changed",
    "triage_changed",
    "criticality_changed",
    "finding_opened",
    "finding_resolved",
    "agents_changed",
    "agents_set",
]

#: A stored time is naive UTC, and a response says so.
Moment = Annotated[datetime, BeforeValidator(as_utc)]


class Row(BaseModel):
    """Read off a stored row. It never refuses one."""

    model_config = ConfigDict(from_attributes=True)


# --- queries ----------------------------------------------------------------------------------------


class Query(Body):
    """What every list takes. A parameter it doesn't know is refused, not ignored."""

    #: Customers to look at. None named is every one the caller may see.
    customer_codes: List[str] = Field(default_factory=list, max_length=1000)
    limit: int = Field(50, ge=1, le=MAX_PAGE)


class Search(Query):
    offset: int = Field(0, ge=0)
    q: Optional[str] = Field(None, max_length=SEARCH_MAX)

    @field_validator("q")
    @classmethod
    def _trimmed(cls, value: Optional[str]) -> Optional[str]:
        return (value or "").strip() or None


class AssetQuery(Search):
    kind: Optional[AssetKind] = None
    scope: List[AssetScope] = ["in_scope"]
    #: Assets that are gone, instead of those that are there.
    gone: bool = False
    #: A level, or ``not_set``.
    criticality: List[str] = Field(default_factory=list, max_length=MAX_NAMED)
    triage: List[TriageStatus] = []
    assignee: Optional[str] = Field(None, max_length=256)
    #: ``exposure`` is the worst open finding first, then the most critical asset.
    sort: Literal["exposure", "criticality", "newest", "value"] = "exposure"

    @field_validator("criticality")
    @classmethod
    def _levels(cls, value: List[str]) -> List[str]:
        return requested_levels(value)


class ServiceQuery(Search):
    """Ports of assets in scope."""

    asset_id: Optional[int] = None
    state: Literal["open", "gone"] = "open"
    transport: Optional[Transport] = None
    port: List[Port] = Field(default_factory=list, max_length=MAX_NAMED)
    #: A certificate's SHA-256: every port that shows it.
    certificate: Optional[str] = Field(None, pattern=r"^[0-9a-f]{64}$")
    #: Ports whose agent is known (``matched``), that wait for a person to say (``suggested``), or that no agent
    #: is known for at all (``none``).
    agent: List[Literal["matched", "suggested", "none"]] = []
    #: The ports of one agent, suggested ones too. Two customers' agents can have the same id.
    agent_id: Optional[str] = Field(None, max_length=256)
    hostname: Optional[str] = Field(None, max_length=256)
    #: What Wazuh lists in the software that answers: anything critical, critical or high, anything at all, nothing
    #: (``none``), or whether that isn't known. Only ports with an agent that counts are any of these.
    vulnerable: Optional[Literal["critical", "high", "any", "none", "unknown"]] = None
    #: ``vulnerability`` is the highest EPSS score first, and then the worst severity.
    sort: Literal["port", "newest", "certificate", "vulnerability"] = "port"


class FindingQuery(Search):
    asset_id: Optional[int] = None
    status: Literal["open", "resolved"] = "open"
    severity: List[Severity] = []
    rule: List[str] = Field(default_factory=list, max_length=MAX_NAMED)


class FixQuery(Search):
    """What to fix, the most urgent first."""

    priority: List[Priority] = []
    kind: Optional[Literal["exposure", "software"]] = None
    #: What is on an address or a name with one of these.
    triage: List[TriageStatus] = []


class EventQuery(Query):
    """The change journal, newest first."""

    #: The last event of the page before.
    before: Optional[int] = None
    asset_id: Optional[int] = None
    kind: List[EventKind] = []
    #: What the first scan that looked somewhere found, too.
    baseline: bool = False


class RunQuery(Query):
    """Runs of scans, newest first."""

    #: The last run of the page before: its first job.
    before: Optional[int] = None


# --- the runner and its scans -----------------------------------------------------------------------


class Notice(BaseModel):
    code: str
    #: Null for a code this CoPilot doesn't know.
    text: Optional[str]
    count: int = 1


class RunnerOut(BaseModel):
    runner_version: Optional[str]
    nmap_version: Optional[str]
    running: int
    max_concurrent: Optional[int]
    #: Packets a second, all jobs together, and what one job gets of them.
    packet_budget: Optional[int]
    process_rate: Optional[int]
    #: Where its probes come from.
    public_addresses: List[str]
    warnings: List[Notice]


class RunnerResponse(Answer):
    #: Why no scan can start now.
    problem: Optional[str]
    runner: Optional[RunnerOut]


class ScanOut(BaseModel):
    """One job given to the runner."""

    id: int
    customer_code: str
    run_id: str
    kind: str
    #: What it is for in its run: ``discover``, ``scan``, ``names`` or ``probe``.
    stage: str
    profile: str
    trigger_type: str
    requested_by_username: Optional[str]
    recheck_asset_id: Optional[int]
    status: str
    #: Someone, or CoPilot itself, is stopping it.
    stopping: bool
    error_code: Optional[str]
    error: Optional[str]
    progress: Optional[Dict[str, Any]]
    queued_at: Moment
    #: The runner's times. ``finished_at`` is null for a job it didn't finish: one that was cancelled, say.
    started_at: Optional[Moment]
    finished_at: Optional[Moment]
    #: When it ended, however it did. Null until then.
    ended_at: Optional[Moment]
    warnings: List[Notice]
    #: How much of each kind of change it brought: ``{"news": {...}, "baseline": {...}}``.
    changes: Dict[str, Dict[str, int]]


class ScanDetail(ScanOut):
    runner_version: Optional[str]
    nmap_version: Optional[str]
    #: What the runner was sent. Of a long list, how many it held.
    request: Dict[str, Any]
    summary: Dict[str, Any]


class RunOut(BaseModel):
    """The jobs of one night, or of one re-check."""

    #: Its first job.
    id: int
    run_id: str
    customer_code: str
    profile: str
    trigger_type: str
    requested_by_username: Optional[str]
    recheck_asset_id: Optional[int]
    queued_at: Moment
    ended_at: Optional[Moment]
    outcome: Literal["active", "done", "failed", "cancelled", "void"]
    jobs: List[ScanOut]


class RunListResponse(Answer):
    runs: List[RunOut]
    more: bool


class ScanResponse(Answer):
    scan: ScanDetail


class ScanStart(Body):
    profile: Literal["daily", "weekly", "udp"]


# --- the customers ----------------------------------------------------------------------------------


class CustomerOverview(BaseModel):
    customer_code: str
    customer_name: Optional[str]
    #: Someone has saved its scan settings.
    set_up: bool
    #: Why it isn't scanned now. Empty when it is.
    blocked_by: List[Block]
    #: A scan is waiting or under way.
    scanning: bool
    #: Its last port scan that ended, re-checks aside.
    last_scan: Optional[ScanOut]
    #: When its next window opens.
    next_window_at: Optional[Moment]
    #: The time zone its windows are set in. Null while nobody has saved its settings.
    timezone: Optional[str]
    #: Assets in scope that are there, their open ports and their open findings.
    addresses: int
    names: int
    open_ports: int
    #: Of those ports, the ones whose agent is known and the ones with a suggestion only. And how many agents that is.
    ports_matched: int
    ports_suggested: int
    exposed_agents: int
    #: Its open ports whose software has a vulnerability that Wazuh lists, by the worst of each.
    vulnerable_ports: Dict[str, int]
    open_findings: Dict[str, int]
    #: What scans came across that no seed covers.
    candidates: int
    #: What scans found, lost or saw change lately.
    changes: int


class OverviewResponse(Answer):
    customers: List[CustomerOverview]
    #: How far back ``changes`` goes.
    changes_days: int


# --- the inventory ----------------------------------------------------------------------------------


class AssetRef(Row):
    id: int
    kind: str
    value: str
    scope: str
    criticality: Optional[str]


class AssetOut(Row):
    """An address or a name."""

    id: int
    customer_code: str
    kind: str
    value: str
    scope: str
    scope_reason: str
    confidence: int
    #: Nothing is sent to it: it is excluded, or every name that leads to it is excluded or dismissed.
    excluded: bool = False
    edge: Optional[str]
    edge_provider: Optional[str]
    criticality: Optional[str]
    triage_status: str
    triage_assignee: Optional[str]
    version: int
    first_seen_at: Moment
    last_seen_at: Moment
    last_checked_at: Optional[Moment]
    last_check_result: Optional[str]
    gone_at: Optional[Moment]
    open_ports: int = 0
    open_findings: Dict[str, int] = {}


class AgentRef(Row):
    """A Wazuh agent of the customer's. Another customer's can have the same id."""

    agent_id: str
    hostname: str
    os: Optional[str]
    criticality: Optional[str]
    #: When Wazuh last heard of it.
    last_seen: Moment


class KevOut(BaseModel):
    """That attackers are known to exploit a vulnerability: it is on CISA's list."""

    #: Since when it is.
    added: date
    #: Whether CISA knows of ransomware that used it.
    ransomware: bool


class VulnerabilityOut(Row):
    """A vulnerability that Wazuh lists in the software of a port."""

    cve: str
    #: ``critical`` to ``low``, or ``unrated``.
    severity: str
    cvss: Optional[float]
    #: Null when it has none, or CoPilot has no scores: that isn't a score of 0.
    epss: Optional[float] = None
    #: Null when it isn't on CISA's list, or CoPilot has no list.
    kev: Optional[KevOut] = None
    #: What Wazuh lists it for: a package, or Windows as a whole.
    package_name: str
    package_version: Optional[str]
    #: The version that no longer has it, when Wazuh says.
    fixed_in: Optional[str]
    description: Optional[str]
    detected_at: Optional[Moment]


class SoftwareOut(BaseModel):
    """What answers for an agent on a port. One without a name says why that isn't known, or not all of it
    (``services/port_software.py``)."""

    #: The same for one piece of software on all of its agent's ports.
    id: Optional[int]
    name: Optional[str]
    version: Optional[str]
    #: Those of Wazuh's inventory. Null for a part of Windows, whose version is Windows' own.
    packages: Optional[List[Dict[str, Any]]]
    #: How CoPilot knows, and what it goes by. An endpoint can call its processes anything: text, never markup.
    method: Optional[str]
    evidence: Dict[str, Any]
    #: Why the software, or whether it is vulnerable, isn't known.
    problem: Optional[str]
    #: How much Wazuh lists in it, and the highest EPSS score of that.
    vulnerabilities: Dict[str, int]
    epss: Optional[float]
    #: The last time all of this was seen to hold: once a day at most.
    checked_at: Optional[Moment]
    #: All of it, what is known to be exploited first, then the likeliest. Only on a port's own page.
    listed: Optional[List[VulnerabilityOut]] = None


class AgentMatch(BaseModel):
    """An agent that answers on a port, or could (``services/agent_matching.py``)."""

    agent: AgentRef
    #: ``matched`` counts. ``suggested`` waits for a person.
    state: str
    #: How CoPilot knows, and what it goes by. A port can give any name: it is text, never markup.
    method: str
    evidence: Dict[str, Any]
    matched_at: Moment
    #: The last time it was seen to hold.
    confirmed_at: Moment
    #: What answers for it there. Empty for a suggestion, and while CoPilot hasn't looked yet.
    software: List[SoftwareOut] = []


class AgentDecisionOut(BaseModel):
    """What a person said about an agent: of one port, or of every port when both are null."""

    agent: AgentRef
    transport: Optional[str]
    port: Optional[int]
    is_match: bool
    decided_by_username: Optional[str]
    decided_at: Moment


class ServiceOut(Row):
    """A port of an asset, and what answers on it."""

    id: int
    customer_code: str
    asset: AssetRef
    transport: str
    port: int
    state: str
    name: Optional[str]
    product: Optional[str]
    version: Optional[str]
    extra_info: Optional[str]
    os_type: Optional[str]
    device_type: Optional[str]
    #: The computer's own name, when the port gives it away, and where that was read. A ``banner`` is only a greeting.
    host_name: Optional[str]
    host_name_source: Optional[str]
    tunnel: Optional[str]
    #: ``probed``, or ``table`` for a guess from the port's number.
    method: Optional[str]
    conf: Optional[int]
    cpes: Optional[List[str]]
    identified_at: Optional[Moment]
    tls_cert_sha256: Optional[str]
    tls_not_after: Optional[Moment]
    tls: Optional[Dict[str, Any]]
    http: Optional[Dict[str, Any]]
    ssh_hostkeys: Optional[List[Dict[str, Any]]]
    first_seen_at: Moment
    last_seen_at: Moment
    gone_at: Optional[Moment]
    #: Those that count first.
    agents: List[AgentMatch] = []
    open_findings: Dict[str, int] = {}
    #: What Wazuh says of the software of the agents that count: ``listed`` when there is any vulnerability in it, ``none``
    #: when there isn't, ``unknown`` when none is known and not all of it could be looked at. Null without such an agent.
    vulnerable: Optional[Literal["listed", "none", "unknown"]] = None
    #: How many of each severity, each CVE once, and the highest EPSS score.
    vulnerabilities: Dict[str, int] = {}
    epss: Optional[float] = None


class FindingOut(Row):
    id: int
    customer_code: str
    asset: AssetRef
    service_id: Optional[int]
    transport: Optional[str]
    port: Optional[int]
    rule: str
    title: str
    remediation: str
    severity: str
    status: str
    evidence: Optional[Dict[str, Any]]
    first_seen_at: Moment
    opened_at: Moment
    last_seen_at: Moment
    resolved_at: Optional[Moment]
    #: The agents behind its port.
    agents: List[AgentMatch] = []


class AssetDetail(AssetOut):
    #: ``{"seed": {"kind", "value"}, "steps": [{"step", "clue", ...}]}``: how it was found.
    discovery: Dict[str, Any]
    network: Optional[Dict[str, Any]]
    port_states: Optional[Dict[str, Any]]
    all_ports_checked_at: Optional[Moment]
    dismissed_reason: Optional[str]
    dismissed_by_username: Optional[str]
    dismissed_at: Optional[Moment]
    criticality_by_username: Optional[str]
    criticality_at: Optional[Moment]
    triage_note: Optional[str]
    triage_by_username: Optional[str]
    triage_at: Optional[Moment]
    services: List[ServiceOut] = []
    findings: List[FindingOut] = []
    #: What people said about its agents.
    agent_decisions: List[AgentDecisionOut] = []
    #: An address's names, or a name's addresses.
    related: List[AssetRef] = []
    #: The last job of its last re-check.
    last_recheck: Optional[ScanOut] = None


class ServiceDetail(ServiceOut):
    #: Every script that ran, with its outcome and what it said.
    scripts: Optional[List[Dict[str, Any]]]
    #: Whether CoPilot has CISA's list as it was within the last month. True, too, when no vulnerability is listed here.
    has_kev: bool = True


class EventOut(Row):
    id: int
    customer_code: str
    asset: AssetRef
    service_id: Optional[int]
    #: The port of the service it is about, read when listed: a change or an exposure names none of its own.
    transport: Optional[str]
    port: Optional[int]
    scan_id: Optional[int]
    kind: str
    baseline: bool
    detail: Optional[Dict[str, Any]]
    #: Of the finding it is about.
    title: Optional[str]
    actor_username: Optional[str]
    observed_at: Moment
    recorded_at: Moment


class AssetListResponse(Answer):
    assets: List[AssetOut]
    total: int


class AssetResponse(Answer):
    asset: AssetDetail


class ServiceListResponse(Answer):
    services: List[ServiceOut]
    total: int


class ServiceResponse(Answer):
    service: ServiceDetail


class RuleCount(BaseModel):
    rule: str
    title: str
    count: int


class FindingListResponse(Answer):
    findings: List[FindingOut]
    total: int
    #: What there is to filter by, whichever severity and rule are picked.
    severities: Dict[str, int]
    rules: List[RuleCount]


class FixPlace(BaseModel):
    """An open port on which something is to be fixed."""

    service_id: int
    transport: str
    port: int
    asset: AssetRef
    triage_status: str
    triage_assignee: Optional[str]
    #: The exposure there. Null when it is the software that has to be fixed.
    severity: Optional[str] = None
    evidence: Optional[Dict[str, Any]] = None
    opened_at: Optional[Moment] = None


class FixAgent(BaseModel):
    agent: AgentRef
    #: ``matched`` counts. ``suggested``, when no agent counts, waits for a person.
    state: str


class FixSoftware(BaseModel):
    #: Several for the parts of Windows, which one update fixes together.
    names: List[str]
    version: Optional[str]
    #: Null for parts of Windows, whose version is Windows' own.
    packages: Optional[List[Dict[str, Any]]]
    #: How much Wazuh lists in it, and how much of that is on CISA's list of known exploited vulnerabilities.
    vulnerabilities: Dict[str, int]
    kev: int
    #: The first of it: what was searched for, or else what the row's start goes by, which is what is known to be exploited, the
    #: likeliest to be, or the worst. The worst, too, while no score can be read.
    listed: List[VulnerabilityOut]
    listed_by: Literal["kev", "epss", "severity", "search"]


class FixOut(BaseModel):
    """One thing to fix on one server, and why it is this urgent (``utils/fixes.py``)."""

    #: With the kind, it says which row this is, until the first of what it is about is fixed.
    id: int
    kind: Literal["exposure", "software"]
    customer_code: str
    customer_name: Optional[str]
    priority: Priority
    #: Where it started, and what that goes by: CISA's list, the EPSS score or the severity.
    start: Priority
    basis: Literal["kev", "epss", "severity"]
    #: That of an exposure, or the worst in the software.
    severity: str
    #: The highest in the software, as last stored. Null for an exposure, and when nothing in it has a score.
    epss: Optional[float]
    #: Whether what it is on is so critical, or so little, that it moved a step: ``raised`` or ``lowered``.
    change: Optional[str]
    #: The highest level of what it is on. Not set is null, and comes between Medium and Low. And the address or the name that
    #: has it: null when that is the first of its agents.
    criticality: Optional[str]
    criticality_of: Optional[str]
    #: An agent whose level doesn't count here, since a rule gave it for facing the internet: everything here does.
    facing: Optional[AgentRef]
    #: The rule of an exposure, and its words.
    rule: Optional[str]
    title: Optional[str]
    software: Optional[FixSoftware]
    remediation: str
    #: The most critical one, then those that were searched for. And how many there are.
    agents: List[FixAgent]
    agents_total: int
    #: Those that the filters ask for first, then addresses before names. And how many open ports there are.
    places: List[FixPlace]
    places_total: int
    #: How many of its ports are on an address or a name with each triage status. It moves nothing.
    triage: Dict[str, int]


class FixListResponse(Answer):
    fixes: List[FixOut]
    total: int
    #: How many of each priority there are to pick from, whichever is picked.
    priorities: Dict[str, int]
    #: The open ports of these customers, and those of which CoPilot can't tell whether they are vulnerable. Beside them there
    #: are those that no scan has looked at for long: what is there isn't in the list.
    open_ports: int
    unknown_ports: int
    unscanned_ports: int
    #: Whether any of the vulnerable software has an EPSS score, and whether CoPilot has CISA's list as it was within the last
    #: month. True, too, when there is no such software.
    has_epss: bool
    has_kev: bool


class EventListResponse(Answer):
    events: List[EventOut]
    more: bool


# --- what people decide about an asset --------------------------------------------------------------


class Decision(Body):
    #: The asset's version the caller read.
    expected_version: StrictInt = Field(ge=1)


class TriageUpdate(Decision):
    """All of an asset's triage. A field left out is refused, never reset."""

    status: TriageStatus
    #: A username. Null is nobody.
    assignee: Optional[str] = Field(max_length=256)
    note: Optional[str]

    @field_validator("note")
    @classmethod
    def _one_line(cls, value: Optional[str]) -> Optional[str]:
        return one_line(value, TEXT_MAX)


class CriticalityUpdate(Decision, CriticalityBody):
    pass


class Dismissal(Decision):
    reason: str

    @field_validator("reason")
    @classmethod
    def _said(cls, value: str) -> str:
        reason = one_line(value, TEXT_MAX)
        if reason is None:
            raise ValueError(NO_REASON)
        return reason


class AgentSaid(Body):
    """An agent by its Wazuh id and host name, and whether it answers."""

    agent_id: str = Field(min_length=1, max_length=256)
    hostname: str = Field(min_length=1, max_length=256)
    is_match: StrictBool


class AgentsUpdate(Decision):
    """All that is said of the agents behind one port, or behind every port when both are null. Nobody named leaves it
    to CoPilot again."""

    transport: Optional[Transport]
    port: Optional[Port]
    agents: List[AgentSaid] = Field(max_length=MAX_AGENTS)

    @model_validator(mode="after")
    def _makes_sense(self) -> "AgentsUpdate":
        if (self.transport is None) != (self.port is None):
            raise ValueError(HALF_A_PORT)
        if len({(agent.agent_id, agent.hostname) for agent in self.agents}) < len(self.agents):
            raise ValueError(SAME_AGENT_TWICE)
        return self
