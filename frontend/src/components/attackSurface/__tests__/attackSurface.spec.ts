/**
 * The Attack Surface page's words (#1468): where a customer stands, what an event says, ports typed as text,
 * and the invisible characters a scanned host's text may carry, shown rather than applied.
 */
import type { AttackSurfaceCustomer } from "@/types/attack-surface"
import { describe, expect, it } from "vitest"
import {
	baselineCount,
	certificateState,
	changesText,
	codeOf,
	customerState,
	dailyText,
	discoverySteps,
	edgeSegments,
	eventSegments,
	hiddenSegments,
	hourText,
	isActiveScan,
	isGuess,
	listOf,
	parsePorts,
	portText,
	progressText,
	serviceText,
	severityEntries,
	totalOf,
	weeklyText
} from "../attackSurface"
import { counts, event, rated, windows } from "./fixtures"

/** What the segments read as, untrusted pieces in brackets. */
function read(segments: { text: string; untrusted?: boolean }[]): string {
	return segments.map(segment => (segment.untrusted ? `[${segment.text}]` : segment.text)).join("")
}

describe("hidden characters", () => {
	it("leaves plain text as one piece", () => {
		expect(hiddenSegments("www.example.com")).toEqual([{ text: "www.example.com" }])
		expect(hiddenSegments("")).toEqual([])
	})

	it("shows each invisible or direction-changing character as its code point, never applies it", () => {
		expect(hiddenSegments("Welcome \u202Etxt.exe")).toEqual([
			{ text: "Welcome " },
			{ text: "⟨U+202E⟩", hidden: true },
			{ text: "txt.exe" }
		])
		expect(hiddenSegments("a\u200Bb\uFEFF")).toEqual([
			{ text: "a" },
			{ text: "⟨U+200B⟩", hidden: true },
			{ text: "b" },
			{ text: "⟨U+FEFF⟩", hidden: true }
		])
		// Tag characters sit beyond the Basic Multilingual Plane: one code point, not two halves.
		expect(hiddenSegments("x\u{E0041}")).toEqual([{ text: "x" }, { text: "⟨U+E0041⟩", hidden: true }])
	})

	it("writes a code point with at least four digits", () => {
		expect(codeOf("\u061C")).toBe("U+061C")
		expect(codeOf("\u{E0001}")).toBe("U+E0001")
	})
})

describe("where a customer stands", () => {
	const base: Pick<AttackSurfaceCustomer, "set_up" | "blocked_by" | "scanning"> = { set_up: true, blocked_by: [], scanning: false }

	it("says the worst reason first", () => {
		expect(customerState({ ...base, scanning: true, blocked_by: ["customer_off"] }).label).toBe("Scanning now")
		expect(customerState({ ...base, set_up: false }).label).toBe("Not set up")
		expect(customerState({ ...base, blocked_by: ["customer_off", "not_acknowledged"] }).label).toBe("Off")
		expect(customerState({ ...base, blocked_by: ["not_acknowledged"] }).label).toBe("Needs approval")
		expect(customerState({ ...base, blocked_by: ["deployment_off"] }).label).toBe("Paused")
	})

	it("calls a customer nothing stops On, never Scanned: whether one has run is the last scan's to say", () => {
		expect(customerState(base)).toMatchObject({ label: "On", type: "success" })
	})

	it("counts the open exposures worst first, leaving out the severities with none", () => {
		expect(severityEntries(counts({ low: 2, high: 1 }))).toEqual([
			{ severity: "high", count: 1 },
			{ severity: "low", count: 2 }
		])
		expect(severityEntries(null)).toEqual([])
		expect(totalOf(counts({ critical: 1, informational: 3 }))).toBe(4)
	})

	it("counts vulnerabilities the same way, the ones nobody rated last", () => {
		expect(severityEntries(rated({ unrated: 5, critical: 1, low: 2 })).map(entry => entry.severity)).toEqual([
			"critical",
			"low",
			"unrated"
		])
		expect(totalOf(rated({ unrated: 5, critical: 1 }))).toBe(6)
	})

	it("joins the names in a sentence, each kept apart", () => {
		expect(read(listOf(["web-01"]))).toBe("[web-01]")
		expect(read(listOf(["web-01", "web-02"]))).toBe("[web-01] and [web-02]")
		expect(read(listOf(["web-01", "web-02", "web-03"], "or"))).toBe("[web-01], [web-02] or [web-03]")
	})

	it("words the windows", () => {
		expect(hourText(1)).toBe("01:00")
		expect(dailyText(windows())).toBe("Every day from 01:00 for 6 hours")
		expect(weeklyText(windows({ weekly: { weekday: 0, start: "22:00", hours: 1 } }))).toBe("Mondays from 22:00 for 1 hour")
	})
})

describe("services and scans", () => {
	it("names a port and what answers on it", () => {
		expect(portText({ port: 53, transport: "udp" })).toBe("53/udp")
		expect(portText({ port: null, transport: null })).toBe("")
		expect(serviceText({ name: "http", product: "nginx", version: "1.24.0" })).toBe("http · nginx 1.24.0")
		expect(serviceText({ name: null, product: null, version: null })).toBe("")
		expect(isGuess({ method: "table" })).toBe(true)
		expect(isGuess({ method: "probed" })).toBe(false)
	})

	it("reads a certificate's expiry: expired, within 30 days, later, or nothing to read", () => {
		const now = Date.parse("2026-12-20T00:00:00Z")
		expect(certificateState("2026-12-19T00:00:00Z", now)).toBe("expired")
		expect(certificateState("2027-01-10T00:00:00Z", now)).toBe("soon")
		expect(certificateState("2027-10-31T00:00:00Z", now)).toBe("valid")
		expect(certificateState(null, now)).toBe("none")
		expect(certificateState("not a date", now)).toBe("none")
	})

	it("says what a job brought, one and many, and leaves its first looks aside", () => {
		expect(changesText({ news: { service_found: 3, finding_opened: 1, triage_changed: 2 } })).toBe(
			"3 ports opened, 1 exposure opened"
		)
		expect(changesText({ news: {} })).toBe("")
		expect(changesText(null)).toBe("")
		expect(baselineCount({ baseline: { asset_found: 4, service_found: 6 } })).toBe(10)
	})

	it("says how far a job has come", () => {
		expect(progressText({ progress: { chunk: 2, chunks: 5, percent: 40 } })).toBe("chunk 2 of 5, 40%")
		expect(progressText({ progress: null })).toBe("")
		expect(isActiveScan("ingesting")).toBe(true)
		expect(isActiveScan("partial")).toBe(false)
	})

	it("keeps an edge's provider apart: a service said it", () => {
		expect(read(edgeSegments("cdn", "Example CDN"))).toBe("On a CDN: [Example CDN]")
		expect(edgeSegments(null, "x")).toEqual([])
	})

	it("reads only the discovery steps it can name", () => {
		expect(discoverySteps({ steps: [{ step: "dns", clue: "www.example.com" }, null as never] })).toEqual([
			{ step: "dns", clue: "www.example.com" }
		])
		expect(discoverySteps(null)).toEqual([])
	})
})

describe("ports typed as text", () => {
	it("takes commas, spaces and semicolons, and keeps each port once, in order", () => {
		expect(parsePorts("9000, 8443;8443  10000")).toEqual([8443, 9000, 10000])
		expect(parsePorts("")).toEqual([])
	})

	it("refuses anything that isn't a port", () => {
		for (const typed of ["0", "65536", "-1", "80a", "1.5", "123456"]) expect(parsePorts(typed)).toBeNull()
	})
})

describe("what an event says", () => {
	it("says why something was found, and when it came back", () => {
		expect(read(eventSegments(event({ detail: { scope: "in_scope", reason: "declared_range" } })))).toBe(
			"Found: in a declared range"
		)
		expect(read(eventSegments(event({ detail: { scope: "candidate", reason: "undeclared_domain" } })))).toBe(
			"Found as a candidate: under a domain nobody declared"
		)
		expect(read(eventSegments(event({ detail: { returned: true } })))).toBe("Seen again after it was gone")
		expect(read(eventSegments(event({ detail: null })))).toBe("Found")
	})

	it("names the port of a change, an exposure or a closed port from its service", () => {
		const changed = event({
			kind: "service_changed",
			service_id: 4,
			transport: "tcp",
			port: 80,
			detail: { before: { version: "1.24.0" }, after: { version: "1.26.2" } }
		})
		expect(read(eventSegments(changed))).toBe("Port 80/tcp changed: version [1.24.0] → [1.26.2]")

		const opened = event({ kind: "finding_opened", service_id: 3, transport: "tcp", port: 23, title: "Telnet is open to the internet" })
		expect(read(eventSegments(opened))).toBe("Opened: Telnet is open to the internet on 23/tcp")

		const unnamed = event({ kind: "service_changed", detail: { before: { tls_cert_sha256: "a" }, after: { tls_cert_sha256: "b" } } })
		expect(read(eventSegments(unnamed))).toBe("What answers on a port changed: a new certificate")
	})

	it("keeps what a host said apart from CoPilot's words", () => {
		const found = event({ kind: "service_found", detail: { port: 23, transport: "tcp", name: "telnet", product: "Linux telnetd" } })
		expect(read(eventSegments(found))).toBe("Port 23/tcp open: [telnet · Linux telnetd]")
		expect(read(eventSegments(event({ kind: "service_found", detail: { port: 53, transport: "udp", returned: true } })))).toBe(
			"Port 53/udp open again"
		)
		expect(read(eventSegments(event({ kind: "service_gone", detail: { port: 8080, transport: "tcp" } })))).toBe("Port 8080/tcp closed")
		expect(read(eventSegments(event({ kind: "asset_gone", detail: { services: 2 } })))).toBe("Gone, with 2 open ports")
	})

	it("says a triage change, its assignee and its note, a person's words kept apart", () => {
		const triaged = event({
			kind: "triage_changed",
			actor_username: "admin",
			detail: {
				before: { status: "untriaged", assignee: null },
				after: { status: "investigating", assignee: "ana" },
				note: "Ticket CHG-1042: move RDP behind the VPN"
			}
		})
		expect(read(eventSegments(triaged))).toBe(
			"Untriaged → Investigating, assigned to [ana]. Note: [Ticket CHG-1042: move RDP behind the VPN]"
		)
		const cleared = event({
			kind: "triage_changed",
			detail: { before: { status: "investigating", assignee: "ana" }, after: { status: "expected", assignee: null }, note: null }
		})
		expect(read(eventSegments(cleared))).toBe("Investigating → Expected, nobody assigned. Note removed")
	})

	it("says which agent a port has now, the names kept apart", () => {
		const changed = (before: string[], after: string[]) =>
			read(eventSegments(event({ kind: "agents_changed", service_id: 3, transport: "tcp", port: 443, detail: { before, after } })))
		expect(changed([], ["web-01"])).toBe("Port 443/tcp: agent [web-01]")
		expect(changed(["web-01"], ["web-02", "web-03"])).toBe("Port 443/tcp: agent [web-01] → [web-02], [web-03]")
		expect(changed(["web-01"], [])).toBe("Port 443/tcp: agent [web-01] → none known")
	})

	it("says what a person said of a port's agents, or of every port's", () => {
		const set = (detail: Record<string, unknown>) => read(eventSegments(event({ kind: "agents_set", actor_username: "ana", detail })))
		const web01 = { agent: "web-01", is_match: true }
		const web02 = { agent: "web-02", is_match: false }
		expect(set({ transport: "tcp", port: 443, before: [], after: [web01, web02] })).toBe(
			"Port 443/tcp: [web-01] answers, [web-02] doesn't answer"
		)
		expect(set({ before: [web02], after: [web01] })).toBe("Every port: [web-01] answers")
		expect(set({ transport: "udp", port: 53, before: [web01], after: [] })).toBe("Port 53/udp: left to CoPilot again")
	})

	it("says a dismissal and why, and a criticality change", () => {
		const dismissed = event({
			kind: "scope_changed",
			detail: {
				before: { scope: "candidate", reason: "undeclared_domain" },
				after: { scope: "dismissed", reason: "undeclared_domain" },
				note: "Not ours: a supplier's"
			}
		})
		expect(read(eventSegments(dismissed))).toBe("Candidate → Dismissed. Why: [Not ours: a supplier's]")
		const restored = event({
			kind: "scope_changed",
			detail: { before: { scope: "dismissed", reason: "x" }, after: { scope: "in_scope", reason: "declared_name" } }
		})
		expect(read(eventSegments(restored))).toBe("Dismissed → In scope (a declared host name)")
		expect(read(eventSegments(event({ kind: "criticality_changed", detail: { before: null, after: "High" } })))).toBe(
			"Not set → High"
		)
	})
})
