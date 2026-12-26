/**
 * Attack Surface (#1468) rows as the API answers them, for the tests. Documentation addresses and example
 * names only (RFC 5737, RFC 3849, RFC 2606).
 */
import type {
	AgentDecision,
	AgentMatch,
	AssetRef,
	AttackSurfaceAsset,
	AttackSurfaceAssetDetail,
	AttackSurfaceCustomer,
	AttackSurfaceEvent,
	AttackSurfaceExclusion,
	AttackSurfaceFinding,
	AttackSurfaceFix,
	AttackSurfaceScan,
	AttackSurfaceScanDetail,
	AttackSurfaceSeed,
	AttackSurfaceService,
	AttackSurfaceServiceDetail,
	AttackSurfaceSettings,
	AttackSurfaceSettingsResponse,
	AttackSurfaceWindows,
	ExposedAgent,
	FixListResponse,
	FixPlace,
	FixSoftware,
	PortSoftware,
	PortVulnerability,
	SeverityCounts,
	VulnerabilityRatingCounts
} from "@/types/attack-surface"

export const APPROVAL_TEXT =
	"Always seek approval from the end customer before setting up external scanning. Scanning sends probes to every address and name listed for this customer, on the schedule below, and can take a fragile service down."

/** A page title a hostile host could send: markup, and a right-to-left override that turns `txt.exe` around. */
export const HOSTILE_TITLE = "<img src=x onerror=alert(1)> Welcome \u202Etxt.exe"

export function counts(over: Partial<SeverityCounts> = {}): SeverityCounts {
	return { critical: 0, high: 0, medium: 0, low: 0, informational: 0, ...over }
}

export function rated(over: Partial<VulnerabilityRatingCounts> = {}): VulnerabilityRatingCounts {
	return { critical: 0, high: 0, medium: 0, low: 0, unrated: 0, ...over }
}

export function windows(over: Partial<AttackSurfaceWindows> = {}): AttackSurfaceWindows {
	return { timezone: "UTC", daily: { start: "01:00", hours: 6 }, weekly: { weekday: 4, start: "22:00", hours: 48 }, ...over }
}

export function settings(over: Partial<AttackSurfaceSettings> = {}): AttackSurfaceSettings {
	return {
		customer_code: "ACME",
		enabled: true,
		acknowledgement: { text_version: 1, username: "admin", at: "2026-12-11T10:00:00Z" },
		daily_enabled: true,
		weekly_enabled: true,
		udp_enabled: false,
		ssl_enum_ciphers: false,
		extra_ports: [8443, 9000],
		max_rate: null,
		windows: windows(),
		version: 3,
		updated_at: "2026-12-11T10:00:00Z",
		updated_by_username: "admin",
		...over
	}
}

export function settingsResponse(over: Partial<AttackSurfaceSettingsResponse> = {}): AttackSurfaceSettingsResponse {
	return {
		success: true,
		message: "",
		settings: settings(),
		approval: { version: 1, text: APPROVAL_TEXT },
		needs_acknowledgement: false,
		blocked_by: [],
		runner_configured: true,
		...over
	}
}

/** A customer nobody has set up: what the backend answers before the first save. */
export function unsavedResponse(): AttackSurfaceSettingsResponse {
	return settingsResponse({
		settings: settings({ enabled: false, acknowledgement: null, extra_ports: [], version: 0, updated_at: null, updated_by_username: null }),
		needs_acknowledgement: true,
		blocked_by: ["customer_off", "not_acknowledged"]
	})
}

export function scan(over: Partial<AttackSurfaceScan> = {}): AttackSurfaceScan {
	return {
		id: 11,
		customer_code: "ACME",
		run_id: "run-1",
		kind: "scan",
		stage: "scan",
		profile: "daily",
		trigger_type: "schedule",
		requested_by_username: null,
		recheck_asset_id: null,
		status: "completed",
		stopping: false,
		error_code: null,
		error: null,
		progress: null,
		queued_at: "2026-12-20T19:05:00Z",
		started_at: "2026-12-20T19:06:00Z",
		finished_at: "2026-12-20T19:25:00Z",
		ended_at: "2026-12-20T19:26:00Z",
		warnings: [],
		changes: {},
		...over
	}
}

export function scanDetail(over: Partial<AttackSurfaceScanDetail> = {}): AttackSurfaceScanDetail {
	return { ...scan(), runner_version: "0.2.0", nmap_version: "7.993", request: {}, summary: {}, ...over }
}

export function customer(over: Partial<AttackSurfaceCustomer> = {}): AttackSurfaceCustomer {
	return {
		customer_code: "ACME",
		customer_name: "Acme Corp",
		set_up: true,
		blocked_by: [],
		scanning: false,
		last_scan: scan(),
		next_window_at: "2026-12-22T01:00:00Z",
		timezone: "UTC",
		addresses: 6,
		names: 3,
		open_ports: 12,
		ports_matched: 9,
		ports_suggested: 1,
		exposed_agents: 5,
		vulnerable_ports: rated({ critical: 1, high: 2 }),
		open_findings: counts({ high: 4, medium: 4, low: 2 }),
		candidates: 1,
		changes: 5,
		...over
	}
}

export function ref(over: Partial<AssetRef> = {}): AssetRef {
	return { id: 1, kind: "ip", value: "192.0.2.10", scope: "in_scope", criticality: null, ...over }
}

export function asset(over: Partial<AttackSurfaceAsset> = {}): AttackSurfaceAsset {
	return {
		id: 1,
		customer_code: "ACME",
		kind: "ip",
		value: "192.0.2.10",
		scope: "in_scope",
		scope_reason: "declared_range",
		confidence: 100,
		excluded: false,
		edge: null,
		edge_provider: null,
		criticality: null,
		triage_status: "untriaged",
		triage_assignee: null,
		version: 1,
		first_seen_at: "2026-12-18T20:05:00Z",
		last_seen_at: "2026-12-20T19:10:00Z",
		last_checked_at: "2026-12-20T19:10:00Z",
		last_check_result: "answered",
		gone_at: null,
		open_ports: 2,
		open_findings: counts({ high: 2 }),
		...over
	}
}

export function exposedAgent(over: Partial<ExposedAgent> = {}): ExposedAgent {
	return {
		agent_id: "014",
		hostname: "web-01",
		os: "Ubuntu 22.04",
		criticality: "High",
		last_seen: "2026-12-20T19:00:00Z",
		...over
	}
}

export function vulnerability(over: Partial<PortVulnerability> = {}): PortVulnerability {
	return {
		cve: "CVE-2026-1001",
		severity: "high",
		cvss: 7.5,
		epss: 0.12345,
		kev: null,
		package_name: "nginx",
		package_version: "1.24.0-2ubuntu7",
		fixed_in: "1.24.0-2ubuntu7.4",
		description: "A crafted request can crash a worker process of the example web server.",
		detected_at: "2026-12-01T08:00:00Z",
		...over
	}
}

export function software(over: Partial<PortSoftware> = {}): PortSoftware {
	return {
		id: 7,
		name: "NGINX",
		version: "1.24.0-2ubuntu7",
		packages: [{ name: "nginx", version: "1.24.0-2ubuntu7" }],
		method: "name",
		evidence: { process: "nginx" },
		problem: null,
		vulnerabilities: rated(),
		epss: null,
		checked_at: "2026-12-20T20:30:00Z",
		listed: null,
		...over
	}
}

/** What CoPilot couldn't find, and why. */
export function untraced(problem: PortSoftware["problem"], evidence: PortSoftware["evidence"] = {}): PortSoftware {
	return software({ id: null, name: null, version: null, packages: null, method: null, problem, evidence, checked_at: null })
}

export function agentMatch(over: Partial<AgentMatch> = {}): AgentMatch {
	return {
		agent: exposedAgent(),
		state: "matched",
		method: "address",
		evidence: { address: "192.0.2.10", listening: true, process: "nginx" },
		matched_at: "2026-12-18T20:30:00Z",
		confirmed_at: "2026-12-20T19:30:00Z",
		software: [],
		...over
	}
}

export function agentDecision(over: Partial<AgentDecision> = {}): AgentDecision {
	return {
		agent: exposedAgent(),
		transport: "tcp",
		port: 443,
		is_match: true,
		decided_by_username: "ana",
		decided_at: "2026-12-20T20:00:00Z",
		...over
	}
}

export function service(over: Partial<AttackSurfaceService> = {}): AttackSurfaceService {
	return {
		id: 2,
		customer_code: "ACME",
		asset: ref(),
		transport: "tcp",
		port: 443,
		state: "open",
		name: "http",
		product: "nginx",
		version: "1.24.0",
		extra_info: null,
		os_type: null,
		device_type: null,
		host_name: null,
		host_name_source: null,
		tunnel: "ssl",
		method: "probed",
		conf: 10,
		cpes: ["cpe:/a:igor_sysoev:nginx:1.24.0"],
		identified_at: "2026-12-18T20:30:00Z",
		tls_cert_sha256: "39298b821e4c2a628f98ec60f7166a5e9e6cd180dbe9d9b5bbc1f77d47ab8091",
		tls_not_after: "2027-10-31T00:00:00Z",
		tls: {
			subject: "www.example.com",
			issuer: "Example CA",
			names: ["www.example.com", "example.com"],
			names_total: 2,
			not_before: "2026-10-31T00:00:00Z",
			key: { type: "rsa", bits: 2048 },
			signature: "sha256WithRSAEncryption",
			self_signed: false,
			version: "tls13"
		},
		http: { scheme: "https", status_code: 200, title: "Welcome", server: "nginx/1.24.0" },
		ssh_hostkeys: null,
		first_seen_at: "2026-12-18T20:05:00Z",
		last_seen_at: "2026-12-20T19:10:00Z",
		gone_at: null,
		agents: [],
		open_findings: counts(),
		vulnerable: null,
		vulnerabilities: rated(),
		epss: null,
		...over
	}
}

export function serviceDetail(over: Partial<AttackSurfaceServiceDetail> = {}): AttackSurfaceServiceDetail {
	return { ...service(), scripts: [], has_kev: true, ...over }
}

export function finding(over: Partial<AttackSurfaceFinding> = {}): AttackSurfaceFinding {
	return {
		id: 5,
		customer_code: "ACME",
		asset: ref(),
		service_id: 3,
		transport: "tcp",
		port: 3389,
		rule: "exposed_rdp",
		title: "Remote Desktop is open to the internet",
		remediation: "Put it behind a VPN.",
		severity: "high",
		status: "open",
		evidence: { port: 3389 },
		first_seen_at: "2026-12-18T20:05:00Z",
		opened_at: "2026-12-18T20:05:00Z",
		last_seen_at: "2026-12-20T19:10:00Z",
		resolved_at: null,
		agents: [],
		...over
	}
}

export function fixPlace(over: Partial<FixPlace> = {}): FixPlace {
	return {
		service_id: 3,
		transport: "tcp",
		port: 3389,
		asset: ref(),
		triage_status: "untriaged",
		triage_assignee: null,
		severity: "high",
		evidence: { port: 3389 },
		opened_at: "2026-12-18T20:05:00Z",
		...over
	}
}

/** An exposure on one server that nobody has given a level. */
export function fix(over: Partial<AttackSurfaceFix> = {}): AttackSurfaceFix {
	return {
		id: 5,
		kind: "exposure",
		customer_code: "ACME",
		customer_name: "Acme Corp",
		priority: "P2",
		start: "P2",
		basis: "severity",
		severity: "high",
		epss: null,
		change: null,
		criticality: null,
		criticality_of: null,
		facing: null,
		rule: "exposed_rdp",
		title: "Remote Desktop is open to the internet",
		software: null,
		remediation: "Put it behind a VPN.",
		agents: [{ agent: exposedAgent({ criticality: null }), state: "matched" }],
		agents_total: 1,
		places: [fixPlace()],
		places_total: 1,
		triage: { untriaged: 1 },
		...over
	}
}

export function fixSoftware(over: Partial<FixSoftware> = {}): FixSoftware {
	return {
		names: ["NGINX"],
		version: "1.24.0",
		packages: [{ name: "nginx", version: "1.24.0" }],
		vulnerabilities: rated({ high: 2, medium: 3 }),
		kev: 0,
		listed: [vulnerability({ epss: 0.042 })],
		listed_by: "epss",
		...over
	}
}

/** Vulnerable software on a Critical server. */
export function softwareFix(over: Partial<AttackSurfaceFix> = {}): AttackSurfaceFix {
	return fix({
		id: 7,
		kind: "software",
		priority: "P1",
		start: "P2",
		basis: "epss",
		severity: "high",
		epss: 0.042,
		change: "raised",
		criticality: "Critical",
		rule: null,
		title: null,
		software: fixSoftware(),
		remediation: "Update it to a version that no longer has these vulnerabilities.",
		agents: [{ agent: exposedAgent({ criticality: "Critical" }), state: "matched" }],
		places: [
			fixPlace({ service_id: 2, port: 443, severity: null, evidence: null, opened_at: null }),
			fixPlace({
				service_id: 4,
				port: 443,
				asset: ref({ id: 7, kind: "dns_domain", value: "www.example.com" }),
				severity: null,
				evidence: null,
				opened_at: null
			})
		],
		places_total: 2,
		triage: { untriaged: 2 },
		...over
	})
}

export function fixList(fixes: AttackSurfaceFix[] = [], over: Partial<FixListResponse> = {}): FixListResponse {
	const priorities = { P1: 0, P2: 0, P3: 0, P4: 0, P5: 0 }
	for (const one of fixes) priorities[one.priority]++
	return {
		success: true,
		message: "",
		fixes,
		total: fixes.length,
		priorities,
		open_ports: 12,
		unknown_ports: 0,
		unscanned_ports: 0,
		has_epss: true,
		has_kev: true,
		...over
	}
}

export function assetDetail(over: Partial<AttackSurfaceAssetDetail> = {}): AttackSurfaceAssetDetail {
	return {
		...asset(),
		discovery: { seed: { kind: "range", value: "192.0.2.0/28" }, steps: [{ step: "scan" }] },
		network: null,
		port_states: null,
		all_ports_checked_at: null,
		dismissed_reason: null,
		dismissed_by_username: null,
		dismissed_at: null,
		criticality_by_username: null,
		criticality_at: null,
		triage_note: null,
		triage_by_username: null,
		triage_at: null,
		services: [service({ id: 3, port: 3389, name: "ms-wbt-server", product: null, version: null, tunnel: null, tls: null, http: null })],
		findings: [finding()],
		agent_decisions: [],
		related: [],
		last_recheck: null,
		...over
	}
}

export function event(over: Partial<AttackSurfaceEvent> = {}): AttackSurfaceEvent {
	return {
		id: 1,
		customer_code: "ACME",
		asset: ref(),
		service_id: null,
		transport: null,
		port: null,
		scan_id: 11,
		kind: "asset_found",
		baseline: false,
		detail: null,
		title: null,
		actor_username: null,
		observed_at: "2026-12-20T19:10:00Z",
		recorded_at: "2026-12-20T19:10:00Z",
		...over
	}
}

export function seed(over: Partial<AttackSurfaceSeed> = {}): AttackSurfaceSeed {
	return {
		id: 1,
		kind: "domain",
		value: "example.com",
		family: null,
		source: "manual",
		source_ref: null,
		source_gone: false,
		note: null,
		hints: {},
		created_at: "2026-12-11T10:00:00Z",
		created_by_username: "admin",
		...over
	}
}

export function exclusion(over: Partial<AttackSurfaceExclusion> = {}): AttackSurfaceExclusion {
	return {
		id: 1,
		kind: "range",
		target: "192.0.2.15",
		reason: "A printer that falls over when scanned",
		expires_at: null,
		expired: false,
		created_at: "2026-12-11T10:00:00Z",
		created_by_username: "admin",
		...over
	}
}
