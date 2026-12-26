// External attack surface (#1468): each customer's scan setup, its scans and what they found. The shapes of
// backend/app/attack_surface/schema/attack_surface.py and schema/inventory.py. Times are ISO 8601 with an
// offset (UTC). Names, products, page titles, certificates and script output are what the scanned hosts sent:
// text to show, never markup or a link.
import type { FlaskBaseResponse } from "./flask"

/** Why a customer isn't scanned now. */
export type AttackSurfaceBlock = "customer_off" | "not_acknowledged" | "deployment_off"
export type SeedKind = "domain" | "host" | "range"
export type ExclusionKind = "range" | "name"
export type SeedSource = "manual" | "knowledge" | "waf"
export type ImportSource = "knowledge" | "waf"
export type EntraMatch = "match" | "differs" | "not_recorded" | "no_tenant"

export type AssetKind = "ip" | "dns_domain"
export type AssetScope = "in_scope" | "candidate" | "dismissed"
export type TriageStatus = "untriaged" | "investigating" | "expected" | "accepted_risk" | "not_ours"
export type ExposureSeverity = "critical" | "high" | "medium" | "low" | "informational"
export type FindingStatus = "open" | "resolved"
export type ServiceState = "open" | "gone"
export type Transport = "tcp" | "udp"
export type EventKind =
	| "asset_found"
	| "asset_gone"
	| "service_found"
	| "service_changed"
	| "service_gone"
	| "scope_changed"
	| "triage_changed"
	| "criticality_changed"
	| "finding_opened"
	| "finding_resolved"
	/** The agent CoPilot takes a port for changed, and a person said which it is. */
	| "agents_changed"
	| "agents_set"

/** What a run scans: a customer's first run is a sample. */
export type ScanProfile = "sample" | "daily" | "weekly" | "udp"
/** What a person may start. */
export type StartableProfile = "daily" | "weekly" | "udp"
export type ScanStage = "discover" | "scan" | "names" | "probe"
export type ScanKind = "discover" | "scan" | "probe"
export type ScanTrigger = "schedule" | "manual" | "recheck"
export type ScanStatus = "queued" | "starting" | "running" | "ingesting" | "completed" | "partial" | "failed" | "cancelled"
export type RunOutcome = "active" | "done" | "failed" | "cancelled" | "void"

// --- setup ---------------------------------------------------------------------------------------------

export interface AttackSurfaceWindows {
	/** An IANA time zone: the windows' times are local to it. */
	timezone: string
	daily: { start: string; hours: number }
	/** 0 is Monday. */
	weekly: { weekday: number; start: string; hours: number }
}

export interface AttackSurfaceAcknowledgement {
	text_version: number
	username: string | null
	at: string | null
}

export interface AttackSurfaceSettings {
	customer_code: string
	enabled: boolean
	acknowledgement: AttackSurfaceAcknowledgement | null
	daily_enabled: boolean
	weekly_enabled: boolean
	udp_enabled: boolean
	ssl_enum_ciphers: boolean
	extra_ports: number[]
	/** Packets a second. Null is the runner's share of its budget. */
	max_rate: number | null
	windows: AttackSurfaceWindows
	/** 0 while nobody has saved any. */
	version: number
	updated_at: string | null
	updated_by_username: string | null
}

export interface AttackSurfaceSettingsResponse extends FlaskBaseResponse {
	settings: AttackSurfaceSettings
	approval: { version: number; text: string }
	/** Nobody has confirmed this version of the approval text for this customer. */
	needs_acknowledgement: boolean
	/** Why this customer isn't scanned now. Empty when it may be. */
	blocked_by: AttackSurfaceBlock[]
	/** Whether this CoPilot has a runner to scan with. */
	runner_configured: boolean
}

/** Every setting, every time: a field left out is refused, never reset. */
export interface AttackSurfaceSettingsUpdate {
	expected_version: number
	enabled: boolean
	/** The version of the approval text the admin confirmed. Only when switching on. */
	acknowledge_text_version?: number
	daily_enabled: boolean
	weekly_enabled: boolean
	udp_enabled: boolean
	ssl_enum_ciphers: boolean
	extra_ports: number[]
	max_rate: number | null
	windows: AttackSurfaceWindows
}

export interface AttackSurfaceGlobalResponse extends FlaskBaseResponse {
	scanning_enabled: boolean
	updated_at: string | null
	updated_by_username: string | null
}

export interface SeedRegistration {
	registry: string
	handle?: string | null
	name?: string | null
	organisation?: string | null
	country?: string | null
	start?: string | null
	end?: string | null
}

/** Signs that a seed isn't the customer's, or is. They inform and block nothing. */
export interface SeedHints {
	checked_at?: string | null
	registration?: SeedRegistration | null
	entra_tenant_id?: string | null
	entra?: EntraMatch | null
	/** Another customer declares some of the same addresses or names. Null for a caller who can't see every customer. */
	claimed_elsewhere?: boolean | null
}

export interface AttackSurfaceSeed {
	id: number
	kind: SeedKind
	value: string
	family: number | null
	source: SeedSource
	source_ref: string | null
	/** The fact it came from is gone or names something else now, or its WAF is gone. */
	source_gone: boolean
	note: string | null
	hints: SeedHints
	created_at: string
	created_by_username: string | null
}

export interface SeedListResponse extends FlaskBaseResponse {
	seeds: AttackSurfaceSeed[]
	limit: number
	/** False when this CoPilot asks no outside service about seeds. */
	lookups_enabled: boolean
}

export interface SeedSuggestion {
	source: ImportSource
	source_ref: string
	/** The WAF's name. Null for Customer Knowledge. */
	source_name: string | null
	/** What the source calls it: a fact's note, a site's name. */
	label: string | null
	kind: SeedKind
	value: string
	added: boolean
	/** Why it can't be a seed. */
	problem: string | null
}

export interface SuggestionListResponse extends FlaskBaseResponse {
	suggestions: SeedSuggestion[]
	unread_wafs: { waf_id: number; name: string; reason: string }[]
}

export interface SeedImportItem {
	source: ImportSource
	source_ref: string
	value: string
}

export interface SeedImportResult {
	source: ImportSource
	source_ref: string
	value: string
	outcome: "added" | "already" | "refused"
	problem?: string | null
}

export interface AttackSurfaceExclusion {
	id: number
	kind: ExclusionKind
	target: string
	reason: string
	expires_at: string | null
	/** Past its expiry: it no longer applies. */
	expired: boolean
	created_at: string
	created_by_username: string | null
}

export interface ExclusionListResponse extends FlaskBaseResponse {
	exclusions: AttackSurfaceExclusion[]
	limit: number
}

export interface ExclusionCreate {
	kind: ExclusionKind
	target: string
	reason: string
	expires_at?: string | null
}

// --- the runner and its scans --------------------------------------------------------------------------

export interface AttackSurfaceNotice {
	code: string
	/** Null for a code this CoPilot doesn't know. */
	text: string | null
	count: number
}

export interface AttackSurfaceRunner {
	runner_version: string | null
	nmap_version: string | null
	running: number
	max_concurrent: number | null
	packet_budget: number | null
	process_rate: number | null
	/** Where its probes come from. */
	public_addresses: string[]
	warnings: AttackSurfaceNotice[]
}

export interface AttackSurfaceRunnerResponse extends FlaskBaseResponse {
	/** Why no scan can start now. */
	problem: string | null
	runner: AttackSurfaceRunner | null
}

export interface ScanProgress {
	step?: string
	chunk?: number
	chunks?: number
	family?: number
	percent?: number
}

/** One job given to the runner. */
export interface AttackSurfaceScan {
	id: number
	customer_code: string
	run_id: string
	kind: ScanKind
	stage: ScanStage
	profile: ScanProfile
	trigger_type: ScanTrigger
	requested_by_username: string | null
	recheck_asset_id: number | null
	status: ScanStatus
	/** Someone, or CoPilot itself, is stopping it. */
	stopping: boolean
	error_code: string | null
	error: string | null
	progress: ScanProgress | null
	queued_at: string
	/** copilot-easm's times. `finished_at` is null for a job it didn't finish: one that was cancelled, say. */
	started_at: string | null
	finished_at: string | null
	/** When it ended, however it did. Null until then. */
	ended_at: string | null
	warnings: AttackSurfaceNotice[]
	/** How much of each kind of change it brought. */
	changes: { news?: Partial<Record<EventKind, number>>; baseline?: Partial<Record<EventKind, number>> }
}

export interface AttackSurfaceScanDetail extends AttackSurfaceScan {
	runner_version: string | null
	nmap_version: string | null
	/** What the runner was sent. */
	request: Record<string, unknown>
	summary: Record<string, unknown>
}

export interface AttackSurfaceRun {
	/** Its first job. */
	id: number
	run_id: string
	customer_code: string
	profile: ScanProfile
	trigger_type: ScanTrigger
	requested_by_username: string | null
	recheck_asset_id: number | null
	queued_at: string
	ended_at: string | null
	outcome: RunOutcome
	jobs: AttackSurfaceScan[]
}

export interface RunListResponse extends FlaskBaseResponse {
	runs: AttackSurfaceRun[]
	more: boolean
}

export interface ScanResponse extends FlaskBaseResponse {
	scan: AttackSurfaceScanDetail
}

// --- the customers -------------------------------------------------------------------------------------

export type SeverityCounts = Record<ExposureSeverity, number>

export interface AttackSurfaceCustomer {
	customer_code: string
	customer_name: string | null
	/** Someone has saved its scan settings. */
	set_up: boolean
	blocked_by: AttackSurfaceBlock[]
	/** A scan is waiting or under way. */
	scanning: boolean
	/** Its last port scan that ended, re-checks aside. */
	last_scan: AttackSurfaceScan | null
	next_window_at: string | null
	/** The IANA time zone its windows are set in. Null while nobody has saved its settings. */
	timezone: string | null
	addresses: number
	names: number
	open_ports: number
	/** Of those, the ones whose agent is known, and the ones with a suggestion only. And how many agents that is. */
	ports_matched: number
	ports_suggested: number
	exposed_agents: number
	/** Its open ports with a vulnerability that Wazuh lists in their software, by the worst of each. */
	vulnerable_ports: VulnerabilityRatingCounts
	open_findings: SeverityCounts
	candidates: number
	/** What scans found, lost or saw change in the last `changes_days`. */
	changes: number
}

export interface OverviewResponse extends FlaskBaseResponse {
	customers: AttackSurfaceCustomer[]
	changes_days: number
}

// --- the inventory -------------------------------------------------------------------------------------

export interface AssetRef {
	id: number
	kind: AssetKind
	value: string
	scope: AssetScope
	criticality: string | null
}

/** An address or a name. */
export interface AttackSurfaceAsset {
	id: number
	customer_code: string
	kind: AssetKind
	value: string
	scope: AssetScope
	scope_reason: string
	confidence: number
	/** Nothing is sent to it: it is excluded, or every name that leads to it is excluded or dismissed. */
	excluded: boolean
	edge: string | null
	edge_provider: string | null
	criticality: string | null
	triage_status: TriageStatus
	triage_assignee: string | null
	version: number
	first_seen_at: string
	last_seen_at: string
	last_checked_at: string | null
	last_check_result: string | null
	gone_at: string | null
	open_ports: number
	open_findings: SeverityCounts
}

export interface DiscoveryStep {
	step: string
	source?: string
	clue?: string
	sha256?: string
}

/** A Wazuh agent of the customer's. Another customer's can have the same id. */
export interface ExposedAgent {
	agent_id: string
	hostname: string
	os: string | null
	criticality: string | null
	/** When Wazuh last heard of it. */
	last_seen: string
}

/** `matched` counts. `suggested` waits for a person. */
export type AgentMatchState = "matched" | "suggested"
/** How CoPilot knows, the surest first. */
export type AgentMatchMethod = "manual" | "host_name" | "address" | "connects_from" | "same_address" | "banner"

/** What a match goes by: which of these it has depends on the method. Names and processes are a host's text. */
export interface AgentMatchEvidence {
	/** Who said it by hand, when, and whether of every port. */
	by?: string
	at?: string
	every_port?: boolean
	/** The computer's name as the port gave it, where it was read, and what Wazuh's inventory has. */
	name?: string
	source?: string
	inventory_name?: string
	/** The scanned address on the agent's network card, or the one it connects from. */
	address?: string
	seen_by?: string
	/** Whether Wazuh lists something of the agent's listening on the port. Left out when it can't tell. */
	listening?: boolean
	process?: string
	/** Only the first 15 characters of the two names are the same: Windows cuts a name off there. */
	cut?: boolean
	/** The port calls itself this, and no agent is called that. */
	other_name?: string
	/** The other port of the address that the agent answers on. */
	transport?: string
	port?: number
	/** Of a name's port: the address the agent was found at. */
	via?: string
}

/** How bad Wazuh rates a vulnerability. `unrated`: it has no rating for it yet. */
export type VulnerabilityRating = "critical" | "high" | "medium" | "low" | "unrated"
/** An exposure's or a vulnerability's: only an exposure can be informational, only a vulnerability unrated. */
export type Severity = ExposureSeverity | VulnerabilityRating
export type VulnerabilityRatingCounts = Record<VulnerabilityRating, number>

/** How CoPilot knows which software answers. */
export type SoftwareMethod = "service" | "parent" | "name" | "system" | "scan"
/** Why it doesn't, or not all of it. `no_data`: it does, but not whether that software is vulnerable. */
export type SoftwareProblem =
	| "no_inventory"
	| "ambiguous"
	| "not_listening"
	| "no_process"
	| "container"
	| "hands_over"
	| "interpreter"
	| "no_services"
	| "no_package"
	| "no_data"

/** What CoPilot goes by. Processes, services and what the scan recognised are a host's text. */
export interface SoftwareEvidence {
	process?: string
	service?: string
	recognised?: string
	/** The port it listens on itself, when that is another one. */
	port?: number
	/** The scanned address is on one of the agent's own network cards. */
	own_address?: boolean
}

/** That attackers are known to exploit a vulnerability: it is on CISA's list. */
export interface KnownExploited {
	/** The day since when it is. */
	added: string
	/** Whether CISA knows of ransomware that used it. */
	ransomware: boolean
}

/** A vulnerability that Wazuh lists in the software of a port. */
export interface PortVulnerability {
	cve: string
	severity: VulnerabilityRating
	cvss: number | null
	/** 0 to 1. Null when it has none, or CoPilot has no scores: that isn't 0. */
	epss: number | null
	/** Null when it isn't on CISA's list of known exploited vulnerabilities, or CoPilot has no list. */
	kev: KnownExploited | null
	/** What Wazuh lists it for: a package, or Windows as a whole. */
	package_name: string
	package_version: string | null
	/** The version that no longer has it, when Wazuh says. */
	fixed_in: string | null
	description: string | null
	detected_at: string | null
}

/** What answers for an agent on a port. Without a name, `problem` says why that isn't known. */
export interface PortSoftware {
	id: number | null
	name: string | null
	version: string | null
	/** Null for a part of Windows, whose version is Windows' own. */
	packages: { name: string; version: string }[] | null
	method: SoftwareMethod | null
	evidence: SoftwareEvidence
	problem: SoftwareProblem | null
	vulnerabilities: VulnerabilityRatingCounts
	/** The highest of its vulnerabilities'. */
	epss: number | null
	/** The last time all of this was seen to hold: once a day at most. */
	checked_at: string | null
	/** What is known to be exploited first, then the likeliest to be. Only on a port's own page. */
	listed: PortVulnerability[] | null
}

/** An agent that answers on a port, or could. */
export interface AgentMatch {
	agent: ExposedAgent
	state: AgentMatchState
	method: AgentMatchMethod
	evidence: AgentMatchEvidence
	matched_at: string
	/** The last time it was seen to hold. */
	confirmed_at: string
	/** What answers for it there. Empty for a suggestion, and while CoPilot hasn't looked yet. */
	software: PortSoftware[]
}

/** What a person said of an agent: about one port, or about every port when both are null. */
export interface AgentDecision {
	agent: ExposedAgent
	transport: Transport | null
	port: number | null
	is_match: boolean
	decided_by_username: string | null
	decided_at: string
}

export interface AttackSurfaceService {
	id: number
	customer_code: string
	asset: AssetRef
	transport: Transport
	port: number
	state: ServiceState
	name: string | null
	product: string | null
	version: string | null
	extra_info: string | null
	os_type: string | null
	device_type: string | null
	/** The computer's own name, when the port gives it away, and where it was read: `banner` is only a greeting. */
	host_name: string | null
	host_name_source: string | null
	tunnel: string | null
	/** `probed`, or `table` for a guess from the port's number. */
	method: string | null
	conf: number | null
	cpes: string[] | null
	identified_at: string | null
	tls_cert_sha256: string | null
	tls_not_after: string | null
	tls: Record<string, unknown> | null
	http: Record<string, unknown> | null
	ssh_hostkeys: { type?: string; bits?: number; sha256?: string }[] | null
	first_seen_at: string
	last_seen_at: string
	gone_at: string | null
	/** Those that count first. */
	agents: AgentMatch[]
	open_findings: SeverityCounts
	/** What Wazuh says of the software behind it: `unknown` when nothing is listed and not all of it could be looked at. Null without an agent that counts. */
	vulnerable: "listed" | "none" | "unknown" | null
	/** Each CVE once. */
	vulnerabilities: VulnerabilityRatingCounts
	/** The highest of them. */
	epss: number | null
}

export interface ServiceScript {
	id: string
	outcome?: string
	reason?: string
	output?: string
	data?: unknown
}

export interface AttackSurfaceServiceDetail extends AttackSurfaceService {
	scripts: ServiceScript[] | null
	/** Whether CoPilot has a recent copy of CISA's list. True, too, when no vulnerability is listed here. */
	has_kev: boolean
}

export interface AttackSurfaceFinding {
	id: number
	customer_code: string
	asset: AssetRef
	service_id: number | null
	transport: Transport | null
	port: number | null
	rule: string
	title: string
	remediation: string
	severity: ExposureSeverity
	status: FindingStatus
	evidence: Record<string, unknown> | null
	first_seen_at: string
	opened_at: string
	last_seen_at: string
	resolved_at: string | null
	/** Those behind its port. */
	agents: AgentMatch[]
}

export interface AttackSurfaceAssetDetail extends AttackSurfaceAsset {
	/** How it was found: from a seed, step by step. */
	discovery: { seed?: { kind?: string; value?: string }; steps?: DiscoveryStep[] }
	network: Record<string, unknown> | null
	port_states: Record<string, unknown> | null
	all_ports_checked_at: string | null
	dismissed_reason: string | null
	dismissed_by_username: string | null
	dismissed_at: string | null
	criticality_by_username: string | null
	criticality_at: string | null
	triage_note: string | null
	triage_by_username: string | null
	triage_at: string | null
	services: AttackSurfaceService[]
	findings: AttackSurfaceFinding[]
	/** What people said about its agents. */
	agent_decisions: AgentDecision[]
	/** An address's names, or a name's addresses. */
	related: AssetRef[]
	last_recheck: AttackSurfaceScan | null
}

export interface AttackSurfaceEvent {
	id: number
	customer_code: string
	asset: AssetRef
	service_id: number | null
	/** The port of the service it is about, which a change or an exposure doesn't name itself. */
	transport: string | null
	port: number | null
	scan_id: number | null
	kind: EventKind
	/** What the first scan that looked somewhere found. */
	baseline: boolean
	detail: Record<string, unknown> | null
	/** Of the finding it is about. */
	title: string | null
	actor_username: string | null
	observed_at: string
	recorded_at: string
}

export interface AssetListResponse extends FlaskBaseResponse {
	assets: AttackSurfaceAsset[]
	total: number
}

export interface AssetResponse extends FlaskBaseResponse {
	asset: AttackSurfaceAssetDetail
}

export interface ServiceListResponse extends FlaskBaseResponse {
	services: AttackSurfaceService[]
	total: number
}

export interface ServiceResponse extends FlaskBaseResponse {
	service: AttackSurfaceServiceDetail
}

export interface FindingListResponse extends FlaskBaseResponse {
	findings: AttackSurfaceFinding[]
	total: number
	/** What there is to filter by, whichever severity and rule are picked. */
	severities: SeverityCounts
	rules: { rule: string; title: string; count: number }[]
}

export interface EventListResponse extends FlaskBaseResponse {
	events: AttackSurfaceEvent[]
	more: boolean
}

// --- what to fix first -------------------------------------------------------------------------------------

/** P1 is the most urgent. As an alert's. */
export type FixPriority = "P1" | "P2" | "P3" | "P4" | "P5"
export type FixKind = "exposure" | "software"

/** An open port on which something is to be fixed. */
export interface FixPlace {
	service_id: number
	transport: Transport
	port: number
	asset: AssetRef
	triage_status: TriageStatus
	triage_assignee: string | null
	/** The exposure there. Null when it is the software that has to be fixed. */
	severity: ExposureSeverity | null
	evidence: Record<string, unknown> | null
	opened_at: string | null
}

export interface FixSoftware {
	/** Several for the parts of Windows, which one update fixes together. */
	names: string[]
	version: string | null
	/** Null for parts of Windows, whose version is Windows' own. */
	packages: { name: string; version: string }[] | null
	vulnerabilities: VulnerabilityRatingCounts
	/** How many of them are on CISA's list. */
	kev: number
	/** The first of them: what was searched for, or else what the row's start goes by. */
	listed: PortVulnerability[]
	listed_by: "kev" | "epss" | "severity" | "search"
}

/** One thing to fix on one server, or one certificate, and why it is this urgent. */
export interface AttackSurfaceFix {
	/** With the kind, it says which row this is. */
	id: number
	kind: FixKind
	customer_code: string
	customer_name: string | null
	priority: FixPriority
	/** Where it started, and what that goes by: CISA's list, the EPSS score or the severity. */
	start: FixPriority
	basis: "kev" | "epss" | "severity"
	/** That of an exposure, or the worst in the software. */
	severity: Severity
	/** The highest in the software, as last stored. Null for an exposure, and when nothing in it has a score. */
	epss: number | null
	/** Whether the criticality of what it is on moved it a step. */
	change: "raised" | "lowered" | null
	/** The highest level of what it is on, null for Not set. And the address or name that has it: null when its first agent does. */
	criticality: string | null
	criticality_of: string | null
	/** An agent whose level doesn't count here, since a rule gave it for facing the internet: everything here does. */
	facing: ExposedAgent | null
	/** Those of an exposure. */
	rule: string | null
	title: string | null
	software: FixSoftware | null
	remediation: string
	/** The most critical one, then those that were searched for. Suggested ones only when none counts. */
	agents: Pick<AgentMatch, "agent" | "state">[]
	agents_total: number
	/** Those that the filters ask for first, then addresses before names. */
	places: FixPlace[]
	places_total: number
	/** How many of its ports are on an address or a name with each triage status. It moves nothing. */
	triage: Partial<Record<TriageStatus, number>>
}

export interface FixListResponse extends FlaskBaseResponse {
	fixes: AttackSurfaceFix[]
	total: number
	/** How many of each priority there are to pick from, whichever is picked. */
	priorities: Record<FixPriority, number>
	/** The open ports of these customers, and those of which CoPilot can't tell whether they are vulnerable. */
	open_ports: number
	unknown_ports: number
	/** Beside them, those that no scan has looked at for weeks. What is there isn't in the list. */
	unscanned_ports: number
	/** Whether any of the vulnerable software has an EPSS score, and whether CoPilot has a recent copy of CISA's list. True, too, without such software. */
	has_epss: boolean
	has_kev: boolean
}

// --- queries -------------------------------------------------------------------------------------------

interface ListQuery {
	customer_codes?: string[]
	limit?: number
}

interface SearchQuery extends ListQuery {
	offset?: number
	q?: string
}

export interface AssetQuery extends SearchQuery {
	kind?: AssetKind
	scope?: AssetScope[]
	gone?: boolean
	/** A level, or `not_set`. */
	criticality?: string[]
	triage?: TriageStatus[]
	assignee?: string
	sort?: "exposure" | "criticality" | "newest" | "value"
}

export type AgentFilter = AgentMatchState | "none"

/** Ports with something critical, critical or high, or anything listed; with nothing listed; or where that isn't known. */
export type VulnerableFilter = "critical" | "high" | "any" | "none" | "unknown"

export interface ServiceQuery extends SearchQuery {
	asset_id?: number
	state?: ServiceState
	transport?: Transport
	port?: number[]
	certificate?: string
	/** Ports whose agent is known, that have a suggestion only, or that no agent is known for. */
	agent?: AgentFilter[]
	/** One agent's ports, suggested ones too: name both, since two customers' agents can share an id. */
	agent_id?: string
	hostname?: string
	vulnerable?: VulnerableFilter
	/** `vulnerability`: the highest EPSS score first, then the worst severity. */
	sort?: "port" | "newest" | "certificate" | "vulnerability"
}

export interface FindingQuery extends SearchQuery {
	asset_id?: number
	status?: FindingStatus
	severity?: ExposureSeverity[]
	rule?: string[]
}

export interface FixQuery extends SearchQuery {
	priority?: FixPriority[]
	kind?: FixKind
	/** What is on an address or a name with one of these. */
	triage?: TriageStatus[]
}

export interface EventQuery extends ListQuery {
	before?: number
	asset_id?: number
	kind?: EventKind[]
	baseline?: boolean
}

export interface RunQuery extends ListQuery {
	before?: number
}

// --- decisions -----------------------------------------------------------------------------------------

export interface TriageUpdate {
	expected_version: number
	status: TriageStatus
	assignee: string | null
	note: string | null
}

export interface AgentSaid {
	agent_id: string
	hostname: string
	is_match: boolean
}

/** All that is said of the agents behind one port, or behind every port when both are null: nobody leaves it to CoPilot. */
export interface AgentsUpdate {
	expected_version: number
	transport: Transport | null
	port: number | null
	agents: AgentSaid[]
}
