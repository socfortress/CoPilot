import type { ExpiryState, Segment, TagType } from "./attackSurface"
/**
 * A service's details, and a scan job's, as labelled facts for their drawers (#1468). Pure.
 *
 * The labels are CoPilot's. Everything a scanned host sent (names, products, certificates, page titles,
 * locations, script output) is an `untrusted` segment, shown as text, never as markup or a link.
 */
import type { AttackSurfaceScanDetail, AttackSurfaceService, ServiceScript } from "@/types/attack-surface"
import { certificateState } from "./attackSurface"

export interface Fact {
	key: string
	label: string
	segments: Segment[]
	/** A fingerprint or a hash: monospaced, broken anywhere. */
	mono?: boolean
}

/** How many items of a list a fact shows; the rest are counted. */
export const MAX_LISTED = 20

/** A single value a host sent, as text. Anything but a string or a number is left out. */
export function hostText(value: unknown): string | null {
	if (typeof value === "string") return value.trim() ? value : null
	if (typeof value === "number" && Number.isFinite(value)) return String(value)
	return null
}

/** A list a host sent: each item its own untrusted piece, the first `MAX_LISTED`, then how many more. */
export function listSegments(value: unknown, total?: unknown): Segment[] {
	const items = (Array.isArray(value) ? value : [value]).map(hostText).filter((item): item is string => item !== null)
	if (!items.length) return []
	const shown = items.slice(0, MAX_LISTED)
	const all = typeof total === "number" && Number.isSafeInteger(total) && total > items.length ? total : items.length
	const segments: Segment[] = []
	shown.forEach((item, index) => {
		if (index) segments.push({ text: ", " })
		segments.push({ text: item, untrusted: true })
	})
	if (all > shown.length) segments.push({ text: ` and ${all - shown.length} more` })
	return segments
}

function said(value: unknown): Segment[] {
	const text = hostText(value)
	return text === null ? [] : [{ text, untrusted: true }]
}

function fact(list: Fact[], key: string, label: string, segments: Segment[], mono = false): void {
	if (segments.length) list.push(mono ? { key, label, segments, mono } : { key, label, segments })
}

function record(value: unknown): Record<string, unknown> {
	return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {}
}

// --- identification ------------------------------------------------------------------------------------

/** How Nmap told what answers. */
export const METHOD_TEXT: Record<string, string> = {
	probed: "Probed: Nmap asked the service and read its answer",
	table: "Guessed from the port's number: nothing more was learnt"
}

/** What Nmap learnt of a port, beyond its name and product. */
export function identityFacts(service: AttackSurfaceService): Fact[] {
	const list: Fact[] = []
	if (service.method) {
		const how = METHOD_TEXT[service.method] ?? service.method
		fact(list, "method", "How it was told", [{ text: typeof service.conf === "number" ? `${how} (confidence ${service.conf} of 10)` : how }])
	}
	fact(list, "extra", "Extra information", said(service.extra_info))
	fact(list, "host", "Computer name", said(service.host_name))
	fact(list, "os", "Operating system", said(service.os_type))
	fact(list, "device", "Device", said(service.device_type))
	fact(list, "tunnel", "Wrapped in", service.tunnel === "ssl" ? [{ text: "TLS" }] : said(service.tunnel))
	fact(list, "cpe", "CPE", listSegments(service.cpes), true)
	return list
}

// --- the certificate -----------------------------------------------------------------------------------

export const EXPIRY_TEXT: Record<ExpiryState, { text: string; type: TagType } | null> = {
	expired: { text: "Expired", type: "error" },
	soon: { text: "Expires within 30 days", type: "warning" },
	valid: null,
	none: null
}

/** What the port's certificate says. `notAfter` and `sha256` are columns, the rest its `tls` record. */
export function certificateFacts(service: AttackSurfaceService): Fact[] {
	const tls = record(service.tls)
	const list: Fact[] = []
	fact(list, "subject", "Issued to", said(tls.subject))
	fact(list, "issuer", "Issued by", said(tls.issuer))
	fact(list, "names", "Names it is for", listSegments(tls.names, tls.names_total))
	fact(list, "self_signed", "Self-signed", tls.self_signed === true ? [{ text: "Yes: it vouches for itself" }] : [])
	const key = record(tls.key)
	const keyText = [hostText(key.type), typeof key.bits === "number" ? `${key.bits} bits` : null].filter(Boolean).join(", ")
	fact(list, "key", "Key", keyText ? [{ text: keyText, untrusted: true }] : [])
	fact(list, "signature", "Signature", said(tls.signature))
	fact(list, "version", "TLS version", said(tls.version))
	fact(list, "sha256", "SHA-256", service.tls_cert_sha256 ? [{ text: service.tls_cert_sha256 }] : [], true)
	return list
}

export function hasCertificate(service: AttackSurfaceService): boolean {
	return Boolean(service.tls_cert_sha256 || Object.keys(record(service.tls)).length)
}

export function expiryOf(service: AttackSurfaceService, now = Date.now()): ExpiryState {
	return certificateState(service.tls_not_after, now)
}

/** When the certificate starts and stops being valid: its `not_before`, and the column. */
export function validFrom(service: AttackSurfaceService): string | null {
	return hostText(record(service.tls).not_before)
}

// --- the web probe -------------------------------------------------------------------------------------

/** "12,345 bytes". */
export function bytesText(value: unknown): string | null {
	return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? `${value.toLocaleString("en-US")} bytes` : null
}

/** What a web request to the port answered. A location is shown, never followed or linked. */
export function webFacts(service: AttackSurfaceService): Fact[] {
	const http = record(service.http)
	const list: Fact[] = []
	fact(list, "scheme", "Scheme", said(http.scheme))
	fact(list, "status", "Status", typeof http.status_code === "number" ? [{ text: String(http.status_code) }] : [])
	fact(list, "title", "Page title", said(http.title))
	fact(list, "server", "Server", said(http.server))
	fact(list, "location", "Sends to", said(http.location))
	fact(list, "type", "Content type", said(http.content_type))
	const length = bytesText(http.content_length)
	fact(list, "length", "Length", length ? [{ text: length }] : [])
	fact(list, "technologies", "Technologies", listSegments(http.technologies))
	fact(list, "cname", "CNAME", listSegments(http.cname))
	const cdn = record(http.cdn)
	const cdnText = [hostText(cdn.name), hostText(cdn.type)].filter(Boolean).join(", ")
	fact(list, "cdn", "CDN", cdnText ? [{ text: cdnText, untrusted: true }] : [])
	fact(list, "body", "Page SHA-256", http.body_sha256 ? said(http.body_sha256) : [], true)
	fact(list, "headers", "Headers SHA-256", http.header_sha256 ? said(http.header_sha256) : [], true)
	return list
}

export function hasWeb(service: AttackSurfaceService): boolean {
	return Object.keys(record(service.http)).length > 0
}

/** "ssh-ed25519, 256 bits": the type is what the host sent. */
export function hostKeySegments(key: { type?: string; bits?: number }): Segment[] {
	const segments: Segment[] = [{ text: hostText(key.type) ?? "A key", untrusted: hostText(key.type) !== null }]
	if (typeof key.bits === "number") segments.push({ text: `, ${key.bits} bits` })
	return segments
}

// --- scripts -------------------------------------------------------------------------------------------

export const SCRIPT_OUTCOMES: Record<string, { text: string; type: TagType }> = {
	output: { text: "Answered", type: "info" },
	empty: { text: "Found nothing", type: "default" },
	failed: { text: "Failed", type: "warning" },
	timeout: { text: "Ran out of time", type: "warning" }
}

export function scriptOutcome(script: ServiceScript): { text: string; type: TagType } {
	return script.outcome ? (SCRIPT_OUTCOMES[script.outcome] ?? { text: script.outcome, type: "default" }) : { text: "Ran", type: "default" }
}

/** What a script said: its text, else its structured output as indented JSON. Shown in a <pre>, as text. */
export function scriptText(script: ServiceScript): string {
	if (typeof script.output === "string" && script.output.trim()) return script.output
	if (script.data !== undefined && script.data !== null) return JSON.stringify(script.data, null, 2)
	return ""
}

// --- a scan job ----------------------------------------------------------------------------------------

/** What a job counted, in the order they are shown; a count it adds later goes after these. */
const COUNT_LABELS: Record<string, string> = {
	names: "Names looked up",
	resolved: "Names that resolved",
	wildcard: "Wildcard names",
	addresses: "Addresses",
	edges: "Addresses on a CDN, WAF or cloud",
	reverse: "Reverse DNS names",
	web: "Web requests",
	web_ok: "Web answers",
	tls: "TLS handshakes",
	tls_ok: "TLS answers"
}

function count(value: unknown): number | null {
	return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : null
}

function counted(value: number): string {
	return value.toLocaleString("en-US")
}

/** "12 IPv4 and 3 IPv6 addresses, 2 left out": what a port scan was given. */
export function targetsText(value: unknown): string | null {
	const targets = record(value)
	const ipv4 = count(targets.ipv4) ?? 0
	const ipv6 = count(targets.ipv6) ?? 0
	const parts = [ipv4 ? `${counted(ipv4)} IPv4` : null, ipv6 ? `${counted(ipv6)} IPv6` : null].filter(Boolean)
	if (!parts.length) return null
	const excluded = count(targets.excluded)
	const noun = ipv4 + ipv6 === 1 ? "address" : "addresses"
	return `${parts.join(" and ")} ${noun}${excluded ? `, ${counted(excluded)} left out by exclusions` : ""}`
}

/** Facts from a job's summary: what it was given, from where and how fast. A key it lacks is left out. */
export function scanFacts(scan: Pick<AttackSurfaceScanDetail, "summary" | "runner_version" | "nmap_version">): Fact[] {
	const summary = record(scan.summary)
	const list: Fact[] = []
	const targets = targetsText(summary.targets)
	fact(list, "targets", "Targets", targets ? [{ text: targets }] : [])
	const source = record(summary.source)
	const from = [hostText(source.ipv4), hostText(source.ipv6)].filter((item): item is string => item !== null)
	fact(list, "source", "Sent from", from.length ? [{ text: from.join(", ") }] : [], true)
	const rate = count(summary.rate)
	fact(list, "rate", "Rate", rate ? [{ text: `${counted(rate)} packets a second` }] : [])
	const chunks = record(summary.chunks)
	const total = count(chunks.total)
	fact(list, "chunks", "Chunks done", total ? [{ text: `${counted(count(chunks.done) ?? 0)} of ${counted(total)}` }] : [])
	const order = Object.keys(COUNT_LABELS)
	const rank = (key: string) => (order.includes(key) ? order.indexOf(key) : order.length)
	const counts = Object.entries(record(summary.counts)).sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b))
	for (const [key, value] of counts) {
		const number = count(value)
		if (number !== null) {
			fact(list, `count-${key}`, COUNT_LABELS[key] ?? key.replace(/_/g, " ").replace(/^./, first => first.toUpperCase()), [
				{ text: counted(number) }
			])
		}
	}
	fact(list, "runner", "copilot-easm", scan.runner_version ? [{ text: scan.runner_version }] : [])
	fact(list, "nmap", "Nmap", scan.nmap_version ? [{ text: scan.nmap_version }] : [])
	return list
}

/** The names the job read off certificates and answers. Untrusted. */
export function namesFound(scan: Pick<AttackSurfaceScanDetail, "summary">): string[] {
	const names = record(scan.summary).names_found
	return Array.isArray(names) ? names.map(hostText).filter((name): name is string => name !== null) : []
}
