/**
 * External attack surface (#1468): labels, order and wording shared by the Exposure → Attack Surface page
 * and the customer's Attack Surface section. Pure: no Vue, no API.
 *
 * Whatever a scanned host sent (names, products, versions, page titles, certificates) is untrusted text. The
 * sentences here keep it apart as `untrusted` segments, which the components put inside `<bdi>`, as text.
 */
import type {
	AssetKind,
	AssetScope,
	AttackSurfaceBlock,
	AttackSurfaceCustomer,
	AttackSurfaceEvent,
	AttackSurfaceScan,
	AttackSurfaceService,
	AttackSurfaceWindows,
	DiscoveryStep,
	EventKind,
	ExposureSeverity,
	RunOutcome,
	ScanProfile,
	ScanStage,
	ScanStatus,
	ScanTrigger,
	SeedKind,
	SeverityCounts,
	StartableProfile,
	TriageStatus,
	VulnerabilityRating,
	VulnerabilityRatingCounts
} from "@/types/attack-surface"
import { criticalityLabel } from "@/components/agents/assetContext/criticality"

export type TagType = "default" | "error" | "warning" | "info" | "success"

/** A piece of a sentence: CoPilot's own words, or what a scanned host or a person wrote. */
export interface Segment {
	text: string
	untrusted?: boolean
}

/** The parts of a sentence: CoPilot's words as they are, and text that a host or a person wrote in an object. */
export function sentence(...parts: (string | { said: string })[]): Segment[] {
	return parts.map(part => (typeof part === "string" ? { text: part } : { text: part.said, untrusted: true }))
}

/** "web-01, web-02 and web-03", each a host's own text. */
export function listOf(names: string[], last: "and" | "or" = "and"): Segment[] {
	return names.flatMap((name, index) => {
		const left = names.length - 1 - index
		return left ? sentence({ said: name }, left > 1 ? ", " : ` ${last} `) : sentence({ said: name })
	})
}

/** " (nginx)", when the process is known. */
export function inBrackets(process: string | null | undefined): Segment[] {
	return process ? sentence(" (", { said: process }, ")") : []
}

/** Invisible and direction-changing characters (Unicode's Cf): a right-to-left override turns `txt.exe` around. */
const HIDDEN = /\p{Cf}/gu

/** "U+202E" for a character. */
export function codeOf(char: string): string {
	return `U+${(char.codePointAt(0) ?? 0).toString(16).toUpperCase().padStart(4, "0")}`
}

/** Text a host sent, as plain runs and its hidden characters, which are shown as `⟨U+202E⟩` and never applied. */
export function hiddenSegments(text: string): { text: string; hidden?: boolean }[] {
	const out: { text: string; hidden?: boolean }[] = []
	let last = 0
	for (const match of text.matchAll(HIDDEN)) {
		const start = match.index ?? 0
		if (start > last) out.push({ text: text.slice(last, start) })
		out.push({ text: `⟨${codeOf(match[0])}⟩`, hidden: true })
		last = start + match[0].length
	}
	if (last < text.length) out.push({ text: text.slice(last) })
	return out
}

// --- setup ---------------------------------------------------------------------------------------------

export const BLOCK_TEXT: Record<AttackSurfaceBlock, string> = {
	customer_off: "Scanning is switched off for this customer.",
	not_acknowledged: "Nobody has confirmed that the end customer approved scanning.",
	deployment_off: "External scanning is switched off for this CoPilot."
}

export const SEED_KIND_LABELS: Record<SeedKind, string> = {
	domain: "Domain",
	host: "Host name",
	range: "Address or range"
}

export const SEED_KIND_HINTS: Record<SeedKind, string> = {
	domain: "The name and every name under it. Public sources are searched for those.",
	host: "That one name, nothing under it.",
	range: "A public address or range, at most a /16 or a /48."
}

export const SEED_SOURCE_LABELS: Record<string, string> = {
	manual: "Added by hand",
	knowledge: "Customer Knowledge",
	waf: "WAF"
}

export const ENTRA_TEXT: Record<string, { text: string; type: TagType }> = {
	match: { text: "Its Microsoft Entra tenant is the one Customer Knowledge records", type: "success" },
	differs: { text: "Its Microsoft Entra tenant isn't the one Customer Knowledge records", type: "warning" },
	not_recorded: { text: "It has a Microsoft Entra tenant; Customer Knowledge records none", type: "default" },
	no_tenant: { text: "No Microsoft Entra tenant uses it", type: "default" }
}

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

/** An hour as a window's start is written: 1 → `01:00`. */
export function hourText(hour: number): string {
	return `${String(hour).padStart(2, "0")}:00`
}

export const HOUR_OPTIONS = Array.from({ length: 24 }, (_, hour) => ({ label: hourText(hour), value: hourText(hour) }))

function hours(count: number): string {
	return `${count} hour${count === 1 ? "" : "s"}`
}

/** "Every day from 01:00 for 6 hours". */
export function dailyText(windows: AttackSurfaceWindows): string {
	return `Every day from ${windows.daily.start} for ${hours(windows.daily.hours)}`
}

/** "Fridays from 22:00 for 48 hours". */
export function weeklyText(windows: AttackSurfaceWindows): string {
	const day = WEEKDAYS[windows.weekly.weekday] ?? "?"
	return `${day}s from ${windows.weekly.start} for ${hours(windows.weekly.hours)}`
}

// --- the customers -------------------------------------------------------------------------------------

export interface CustomerState {
	label: string
	type: TagType
	icon: string
}

/**
 * A word or two for where a customer stands, worst reason first: short enough for a table cell. Where
 * there's room, `BLOCK_TEXT` says why beside it.
 */
export function customerState(customer: Pick<AttackSurfaceCustomer, "set_up" | "blocked_by" | "scanning">): CustomerState {
	if (customer.scanning) return { label: "Scanning now", type: "info", icon: "carbon:radar" }
	if (!customer.set_up) return { label: "Not set up", type: "default", icon: "carbon:circle-dash" }
	if (customer.blocked_by.includes("customer_off")) return { label: "Off", type: "default", icon: "carbon:pause-outline" }
	if (customer.blocked_by.includes("not_acknowledged")) {
		return { label: "Needs approval", type: "warning", icon: "carbon:warning-alt" }
	}
	if (customer.blocked_by.includes("deployment_off")) {
		return { label: "Paused", type: "warning", icon: "carbon:pause-outline" }
	}
	// On: nothing stops its scans in their windows (whether one has run yet is the last scan's to say).
	return { label: "On", type: "success", icon: "carbon:checkmark-outline" }
}

/** An exposure's. */
export const SEVERITIES: ExposureSeverity[] = ["critical", "high", "medium", "low", "informational"]

/** An exposure's or a vulnerability's: only an exposure can be informational, only a vulnerability unrated. */
export type Severity = ExposureSeverity | VulnerabilityRating
export type Counts = Partial<SeverityCounts & VulnerabilityRatingCounts> | null | undefined

export const SEVERITY_LABELS: Record<Severity, string> = {
	critical: "Critical",
	high: "High",
	medium: "Medium",
	low: "Low",
	informational: "Informational",
	unrated: "Unrated"
}

export const SEVERITY_TAGS: Record<Severity, TagType> = {
	critical: "error",
	high: "error",
	medium: "warning",
	low: "info",
	informational: "default",
	unrated: "default"
}

/** Every severity, worst first. */
export const WORST_FIRST: Severity[] = [...SEVERITIES, "unrated"]

/** The severities that have any, worst first. */
export function severityEntries(counts: Counts): { severity: Severity; count: number }[] {
	return WORST_FIRST.map(severity => ({ severity, count: counts?.[severity] ?? 0 })).filter(entry => entry.count > 0)
}

export function totalOf(counts: Counts): number {
	return severityEntries(counts).reduce((sum, entry) => sum + entry.count, 0)
}

// --- assets --------------------------------------------------------------------------------------------

export const KIND_LABELS: Record<AssetKind, string> = { ip: "Address", dns_domain: "Name" }
export const KIND_ICONS: Record<AssetKind, string> = { ip: "carbon:ip", dns_domain: "carbon:dns-services" }

export const SCOPE_LABELS: Record<AssetScope, string> = {
	in_scope: "In scope",
	candidate: "Candidate",
	dismissed: "Dismissed"
}

export const SCOPE_TAGS: Record<AssetScope, TagType> = { in_scope: "info", candidate: "warning", dismissed: "default" }

/** Why an asset is in scope, or a candidate. A reason this CoPilot doesn't know shows as it came. */
export const SCOPE_REASON_TEXT: Record<string, string> = {
	declared_range: "In a declared range",
	declared_name: "A declared host name",
	declared_domain: "Under a declared domain",
	resolved: "A name in scope resolves to it",
	seed_removed: "Its seed was removed",
	undeclared_domain: "Under a domain nobody declared",
	outside_ranges: "Outside the declared ranges"
}

export function scopeReasonText(reason: string | null | undefined): string {
	return reason ? (SCOPE_REASON_TEXT[reason] ?? reason) : ""
}

export const TRIAGE_STATUSES: TriageStatus[] = ["untriaged", "investigating", "expected", "accepted_risk", "not_ours"]

export const TRIAGE_LABELS: Record<TriageStatus, string> = {
	untriaged: "Untriaged",
	investigating: "Investigating",
	expected: "Expected",
	accepted_risk: "Accepted risk",
	not_ours: "Not the customer's"
}

export const TRIAGE_TAGS: Record<TriageStatus, TagType> = {
	untriaged: "default",
	investigating: "info",
	expected: "success",
	accepted_risk: "warning",
	not_ours: "default"
}

export function triageLabel(status: string | null | undefined): string {
	return status ? (TRIAGE_LABELS[status as TriageStatus] ?? status) : ""
}

/** What the last look at an asset found. */
export const CHECK_RESULT_TEXT: Record<string, string> = {
	answered: "Answered",
	no_answer: "Didn't answer",
	timed_out: "Ran out of time",
	no_route: "No route to it",
	no_result: "No result",
	too_many_ports: "Answered on too many ports to look at each",
	resolved: "Resolved",
	no_address: "Resolved to no address"
}

export function checkResultText(result: string | null | undefined): string {
	return result ? (CHECK_RESULT_TEXT[result] ?? result) : ""
}

export const EDGE_LABELS: Record<string, string> = {
	waf: "Behind a WAF",
	cdn: "On a CDN",
	cloud: "In a public cloud",
	saas: "On a vendor's platform"
}

/** "On a CDN" and whose: the provider is what a service said, so it stays its own segment. */
export function edgeSegments(edge: string | null | undefined, provider: string | null | undefined): Segment[] {
	if (!edge) return []
	const parts: Segment[] = [{ text: EDGE_LABELS[edge] ?? edge }]
	if (provider) parts.push({ text: ": " }, { text: provider, untrusted: true })
	return parts
}

export const STEP_LABELS: Record<string, string> = {
	certificate_transparency: "Certificate Transparency",
	passive_source: "A public source",
	dns: "DNS",
	reverse_dns: "Reverse DNS",
	certificate: "A certificate",
	scan: "A port scan"
}

export function stepLabel(step: DiscoveryStep): string {
	return STEP_LABELS[step.step] ?? step.step
}

/** The public sources names are looked up in. ScanMalware's terms ask to be named where a result of its is shown. */
export const SOURCES: Record<string, { label: string; url: string }> = {
	crtsh: { label: "crt.sh", url: "https://crt.sh" },
	scanmalware: { label: "ScanMalware", url: "https://scanmalware.com" },
	commoncrawl: { label: "Common Crawl", url: "https://commoncrawl.org" }
}

// --- services ------------------------------------------------------------------------------------------

export function portText(service: { port: number | null; transport: string | null }): string {
	return service.port === null ? "" : `${service.port}/${service.transport ?? "tcp"}`
}

/** "https · nginx 1.25.3": what answers, as Nmap named it. Untrusted. */
export function serviceText(service: Pick<AttackSurfaceService, "name" | "product" | "version">): string {
	const product = [service.product, service.version].filter(Boolean).join(" ")
	return [service.name, product].filter(Boolean).join(" · ")
}

/** Nmap named it only by its port's number. */
export function isGuess(service: Pick<AttackSurfaceService, "method">): boolean {
	return service.method === "table"
}

export type ExpiryState = "expired" | "soon" | "valid" | "none"

/** How a certificate's expiry reads now: expired, within 30 days, or later. */
export function certificateState(notAfter: string | null | undefined, now = Date.now()): ExpiryState {
	if (!notAfter) return "none"
	const ends = Date.parse(notAfter)
	if (Number.isNaN(ends)) return "none"
	if (ends <= now) return "expired"
	return ends - now <= 30 * 24 * 3600 * 1000 ? "soon" : "valid"
}

// --- scans ---------------------------------------------------------------------------------------------

export const PROFILE_LABELS: Record<ScanProfile, string> = {
	sample: "First sample",
	daily: "Daily",
	weekly: "Weekly",
	udp: "UDP"
}

export const STARTABLE_PROFILES: { value: StartableProfile; label: string; description: string }[] = [
	{ value: "daily", label: "Daily", description: "The ports that matter most, on everything in scope." },
	{ value: "weekly", label: "Weekly", description: "Every TCP port. It takes hours." },
	{ value: "udp", label: "UDP", description: "The UDP ports that matter most." }
]

export const STAGE_LABELS: Record<ScanStage, string> = {
	discover: "Discovery",
	scan: "Port scan",
	names: "Names from certificates",
	probe: "Web probe"
}

export const TRIGGER_LABELS: Record<ScanTrigger, string> = {
	schedule: "Scheduled",
	manual: "Started by hand",
	recheck: "Re-check"
}

export const SCAN_STATUS_LABELS: Record<ScanStatus, string> = {
	queued: "Queued",
	starting: "Starting",
	running: "Running",
	ingesting: "Storing results",
	completed: "Completed",
	partial: "Partly done",
	failed: "Failed",
	cancelled: "Cancelled"
}

export const SCAN_STATUS_TAGS: Record<ScanStatus, TagType> = {
	queued: "default",
	starting: "info",
	running: "info",
	ingesting: "info",
	completed: "success",
	partial: "warning",
	failed: "error",
	cancelled: "default"
}

export const ACTIVE_STATUSES: ScanStatus[] = ["queued", "starting", "running", "ingesting"]

export function isActiveScan(status: string | null | undefined): boolean {
	return ACTIVE_STATUSES.includes(status as ScanStatus)
}

export const OUTCOME_LABELS: Record<RunOutcome, string> = {
	active: "Under way",
	done: "Done",
	failed: "Failed",
	cancelled: "Cancelled",
	void: "Started over"
}

export const OUTCOME_TAGS: Record<RunOutcome, TagType> = {
	active: "info",
	done: "success",
	failed: "error",
	cancelled: "default",
	void: "default"
}

/** "Chunk 2 of 5, 40%": how far a job has come, as the runner says. */
export function progressText(scan: Pick<AttackSurfaceScan, "progress">): string {
	const progress = scan.progress
	if (!progress) return ""
	const parts: string[] = []
	if (progress.chunks && progress.chunk) parts.push(`chunk ${progress.chunk} of ${progress.chunks}`)
	if (typeof progress.percent === "number") parts.push(`${progress.percent}%`)
	return parts.join(", ")
}

export const EVENT_KINDS: EventKind[] = [
	"asset_found",
	"asset_gone",
	"service_found",
	"service_changed",
	"service_gone",
	"finding_opened",
	"finding_resolved",
	"agents_changed",
	"agents_set",
	"scope_changed",
	"triage_changed",
	"criticality_changed"
]

export const EVENT_LABELS: Record<EventKind, string> = {
	asset_found: "Found",
	asset_gone: "Gone",
	service_found: "Port opened",
	service_changed: "Service changed",
	service_gone: "Port closed",
	scope_changed: "Scope",
	triage_changed: "Triage",
	criticality_changed: "Criticality",
	agents_changed: "Agent changed",
	agents_set: "Agent set by hand",
	finding_opened: "Exposure opened",
	finding_resolved: "Exposure resolved"
}

export const EVENT_TAGS: Record<EventKind, TagType> = {
	asset_found: "info",
	asset_gone: "default",
	service_found: "warning",
	service_changed: "info",
	service_gone: "default",
	scope_changed: "default",
	triage_changed: "default",
	criticality_changed: "default",
	agents_changed: "info",
	agents_set: "default",
	finding_opened: "error",
	finding_resolved: "success"
}

/** "3 ports opened, 1 exposure opened": what a job brought, its first looks aside. */
export function changesText(changes: AttackSurfaceScan["changes"] | null | undefined): string {
	const news = changes?.news ?? {}
	const NOUNS: Partial<Record<EventKind, [string, string]>> = {
		asset_found: ["asset found", "assets found"],
		asset_gone: ["asset gone", "assets gone"],
		service_found: ["port opened", "ports opened"],
		service_changed: ["service changed", "services changed"],
		service_gone: ["port closed", "ports closed"],
		finding_opened: ["exposure opened", "exposures opened"],
		finding_resolved: ["exposure resolved", "exposures resolved"],
		scope_changed: ["scope change", "scope changes"]
	}
	const parts = EVENT_KINDS.filter(kind => (news[kind] ?? 0) > 0 && NOUNS[kind]).map(kind => {
		const count = news[kind] ?? 0
		const [one, many] = NOUNS[kind] as [string, string]
		return `${count} ${count === 1 ? one : many}`
	})
	return parts.join(", ")
}

/** How many things a job's first looks found. */
export function baselineCount(changes: AttackSurfaceScan["changes"] | null | undefined): number {
	return Object.values(changes?.baseline ?? {}).reduce((sum: number, count) => sum + (count ?? 0), 0)
}

// --- the journal ---------------------------------------------------------------------------------------

function record(value: unknown): Record<string, unknown> {
	return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {}
}

function text(value: unknown): string | null {
	return typeof value === "string" && value ? value : typeof value === "number" ? String(value) : null
}

const COMPARED: Record<string, string> = {
	name: "service",
	product: "product",
	version: "version",
	tls_cert_sha256: "certificate"
}

/** The strings in a list, whatever else it holds. */
function texts(value: unknown): string[] {
	return Array.isArray(value) ? value.map(text).filter(item => item !== null) : []
}

/** "443/tcp", or null when there is no port. */
function portOf(port: unknown, transport: unknown): string | null {
	return text(port) ? `${text(port)}/${text(transport) ?? "tcp"}` : null
}

/** What an event says, as segments. Its port is its own, else its service's (CoPilot reads it when it lists). */
export function eventSegments(event: AttackSurfaceEvent): Segment[] {
	const detail = record(event.detail)
	const before = record(detail.before)
	const after = record(detail.after)
	const named = portOf(detail.port, detail.transport) ?? portOf(event.port, event.transport)
	const parts: Segment[] = []
	const say = (words: string, untrusted = false) => parts.push({ text: words, untrusted })
	const list = (names: string[]) =>
		names.forEach((name, index) => {
			if (index) say(", ")
			say(name, true)
		})

	switch (event.kind) {
		case "asset_found": {
			const why = scopeReasonText(text(detail.reason))
			const reason = why ? `: ${why.charAt(0).toLowerCase()}${why.slice(1)}` : ""
			if (detail.returned) say("Seen again after it was gone")
			else if (detail.scope === "candidate") say(`Found as a candidate${reason}`)
			else say(`Found${reason}`)
			break
		}
		case "asset_gone": {
			const left = Number(detail.services ?? 0)
			say(left ? `Gone, with ${left} open port${left === 1 ? "" : "s"}` : "Gone")
			break
		}
		case "service_found": {
			say(`Port ${named ?? "?"} ${detail.returned ? "open again" : "open"}`)
			const what = serviceText({ name: text(detail.name), product: text(detail.product), version: null })
			if (what) {
				say(": ")
				say(what, true)
			}
			break
		}
		case "service_changed": {
			say(named ? `Port ${named} changed: ` : "What answers on a port changed: ")
			const keys = Object.keys(COMPARED).filter(key => key in before || key in after)
			keys.forEach((key, index) => {
				if (index) say("; ")
				if (key === "tls_cert_sha256") {
					say("a new certificate")
					return
				}
				say(`${COMPARED[key]} `)
				say(text(before[key]) ?? "none", true)
				say(" → ")
				say(text(after[key]) ?? "none", true)
			})
			break
		}
		case "service_gone":
			say(`Port ${named ?? "?"} closed`)
			break
		case "scope_changed": {
			const from = SCOPE_LABELS[text(before.scope) as AssetScope] ?? text(before.scope) ?? "?"
			const to = SCOPE_LABELS[text(after.scope) as AssetScope] ?? text(after.scope) ?? "?"
			say(`${from} → ${to}`)
			const reason = scopeReasonText(text(after.reason))
			if (after.scope !== "dismissed" && reason) say(` (${reason.toLowerCase()})`)
			const why = text(detail.note)
			if (why) {
				say(". Why: ")
				say(why, true)
			}
			break
		}
		case "triage_changed": {
			say(`${triageLabel(text(before.status))} → ${triageLabel(text(after.status))}`)
			const assignee = text(after.assignee)
			if (assignee !== text(before.assignee)) {
				if (assignee) {
					say(", assigned to ")
					say(assignee, true)
				} else {
					say(", nobody assigned")
				}
			}
			const note = text(detail.note)
			if (note) {
				say(". Note: ")
				say(note, true)
			} else if ("note" in detail) {
				say(". Note removed")
			}
			break
		}
		case "criticality_changed":
			say(`${criticalityLabel(detail.before)} → ${criticalityLabel(detail.after)}`)
			break
		case "agents_changed": {
			const was = texts(detail.before)
			const now = texts(detail.after)
			say(`Port ${named ?? "?"}: agent `)
			if (was.length) {
				list(was)
				say(" → ")
			}
			if (now.length) list(now)
			else say("none known")
			break
		}
		case "agents_set": {
			// Only a word on one port names it: the rest is of every port.
			const names = (Array.isArray(detail.after) ? detail.after : []).map(record)
			say(`${portOf(detail.port, detail.transport) ? `Port ${named}` : "Every port"}: `)
			names.forEach((item, index) => {
				if (index) say(", ")
				say(text(item.agent) ?? "?", true)
				say(item.is_match ? " answers" : " doesn't answer")
			})
			if (!names.length) say("left to CoPilot again")
			break
		}
		case "finding_opened":
		case "finding_resolved": {
			const verb = event.kind === "finding_resolved" ? "Resolved" : detail.returned ? "Back" : "Opened"
			say(`${verb}: ${event.title ?? text(detail.rule) ?? "an exposure"}`)
			if (named) say(` on ${named}`)
			break
		}
		default:
			say(String(event.kind))
	}
	return parts
}

/** The steps from an asset's seed to it, those this CoPilot can read. */
export function discoverySteps(discovery: { steps?: DiscoveryStep[] } | null | undefined): DiscoveryStep[] {
	return Array.isArray(discovery?.steps) ? discovery.steps.filter(step => step && typeof step.step === "string") : []
}

// --- forms ---------------------------------------------------------------------------------------------

/** Ports typed as text: "8443, 9443 10000" → [8443, 9443, 10000]; null when one isn't a port. */
export function parsePorts(value: string): number[] | null {
	const words = value.split(/[\s,;]+/).filter(Boolean)
	const ports: number[] = []
	for (const word of words) {
		if (!/^\d{1,5}$/.test(word)) return null
		const port = Number(word)
		if (port < 1 || port > 65535) return null
		ports.push(port)
	}
	return [...new Set(ports)].sort((a, b) => a - b)
}
