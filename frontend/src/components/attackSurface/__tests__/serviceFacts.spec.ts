/**
 * A service's and a scan job's details as labelled facts (#1468): every value a scanned host sent is its own
 * untrusted piece, a location is shown and never linked, and a job's counts read in one order.
 */
import type { Fact } from "../serviceFacts"
import { describe, expect, it } from "vitest"
import {
	certificateFacts,
	expiryOf,
	hasCertificate,
	hasWeb,
	hostKeySegments,
	hostText,
	identityFacts,
	listSegments,
	MAX_LISTED,
	namesFound,
	scanFacts,
	scriptOutcome,
	scriptText,
	targetsText,
	validFrom,
	webFacts
} from "../serviceFacts"
import { HOSTILE_TITLE, scanDetail, service } from "./fixtures"

function read(fact: Fact | undefined): string {
	return (fact?.segments ?? []).map(segment => (segment.untrusted ? `[${segment.text}]` : segment.text)).join("")
}

function byKey(facts: Fact[]): Record<string, Fact> {
	return Object.fromEntries(facts.map(fact => [fact.key, fact]))
}

describe("values a host sent", () => {
	it("takes strings and numbers, nothing else", () => {
		expect(hostText("nginx")).toBe("nginx")
		expect(hostText("  ")).toBeNull()
		expect(hostText(443)).toBe("443")
		expect(hostText({ name: "x" })).toBeNull()
		expect(hostText(Number.NaN)).toBeNull()
	})

	it("lists each item apart and counts what it leaves out", () => {
		expect(listSegments(["a.example.com", "b.example.com"])).toEqual([
			{ text: "a.example.com", untrusted: true },
			{ text: ", " },
			{ text: "b.example.com", untrusted: true }
		])
		const names = Array.from({ length: 25 }, (_, index) => `n${index}.example.com`)
		const segments = listSegments(names, 120)
		expect(segments.filter(segment => segment.untrusted)).toHaveLength(MAX_LISTED)
		expect(segments.at(-1)).toEqual({ text: " and 100 more" })
		expect(listSegments([])).toEqual([])
	})
})

describe("a service", () => {
	it("says how Nmap told what answers, and what else it learnt", () => {
		const facts = byKey(
			identityFacts(service({ method: "table", conf: 3, host_name: "WEB01", tunnel: "ssl", cpes: ["cpe:/a:x"] }))
		)
		expect(read(facts.method)).toBe("Guessed from the port's number: nothing more was learnt (confidence 3 of 10)")
		expect(read(facts.host)).toBe("[WEB01]")
		expect(read(facts.tunnel)).toBe("TLS")
		expect(facts.cpe?.mono).toBe(true)
		expect(facts.os).toBeUndefined()
	})

	it("reads its certificate, each name apart", () => {
		const facts = byKey(certificateFacts(service({ tls: { subject: "www.example.com", names: ["www.example.com", "shop.example.org"], names_total: 3, self_signed: true, key: { type: "rsa", bits: 1024 } } })))
		expect(read(facts.subject)).toBe("[www.example.com]")
		expect(read(facts.names)).toBe("[www.example.com], [shop.example.org] and 1 more")
		expect(read(facts.self_signed)).toBe("Yes: it vouches for itself")
		expect(read(facts.key)).toBe("[rsa, 1024 bits]")
		expect(facts.sha256?.mono).toBe(true)
		expect(hasCertificate(service({ tls_cert_sha256: null, tls: null }))).toBe(false)
		expect(validFrom(service())).toBe("2026-10-31T00:00:00Z")
		expect(expiryOf(service(), Date.parse("2027-10-15T00:00:00Z"))).toBe("soon")
	})

	it("shows a web answer as text: a hostile title stays a title, a location is never a link", () => {
		const facts = byKey(
			webFacts(
				service({
					http: { scheme: "https", status_code: 302, title: HOSTILE_TITLE, location: "https://login.example.net/", content_length: 12345 }
				})
			)
		)
		expect(facts.title?.segments).toEqual([{ text: HOSTILE_TITLE, untrusted: true }])
		expect(read(facts.location)).toBe("[https://login.example.net/]")
		expect(read(facts.status)).toBe("302")
		expect(read(facts.length)).toBe("12,345 bytes")
		expect(hasWeb(service({ http: null }))).toBe(false)
	})

	it("names a host key and a script's outcome", () => {
		expect(hostKeySegments({ type: "ssh-ed25519", bits: 256 })).toEqual([
			{ text: "ssh-ed25519", untrusted: true },
			{ text: ", 256 bits" }
		])
		expect(hostKeySegments({})).toEqual([{ text: "A key", untrusted: false }])
		expect(scriptOutcome({ id: "ssl-cert", outcome: "timeout" }).text).toBe("Ran out of time")
		expect(scriptOutcome({ id: "x", outcome: "new" }).text).toBe("new")
		expect(scriptText({ id: "x", output: "  ", data: { a: 1 } })).toBe('{\n  "a": 1\n}')
		expect(scriptText({ id: "x", output: "ok" })).toBe("ok")
		expect(scriptText({ id: "x" })).toBe("")
	})
})

describe("a scan job", () => {
	it("says what a port scan was given", () => {
		expect(targetsText({ ipv4: 12, ipv6: 3, excluded: 2 })).toBe("12 IPv4 and 3 IPv6 addresses, 2 left out by exclusions")
		expect(targetsText({ ipv4: 1 })).toBe("1 IPv4 address")
		expect(targetsText({ ipv6: 2 })).toBe("2 IPv6 addresses")
		expect(targetsText({})).toBeNull()
	})

	it("lists a job's counts in one order, whatever order the summary has them in", () => {
		const facts = scanFacts(
			scanDetail({
				summary: {
					source: { ipv4: "198.51.100.7" },
					rate: 300,
					chunks: { total: 4, done: 3 },
					counts: { reverse: 0, edges: 0, zebra: 1, addresses: 2, names: 4, resolved: 3, wildcard: 0 }
				}
			})
		)
		expect(facts.map(fact => fact.label)).toEqual([
			"Sent from",
			"Rate",
			"Chunks done",
			"Names looked up",
			"Names that resolved",
			"Wildcard names",
			"Addresses",
			"Addresses on a CDN, WAF or cloud",
			"Reverse DNS names",
			"Zebra",
			"copilot-easm",
			"Nmap"
		])
		const shown = byKey(facts)
		expect(read(shown.rate)).toBe("300 packets a second")
		expect(read(shown.chunks)).toBe("3 of 4")
		expect(shown.source?.mono).toBe(true)
	})

	it("keeps only names from the names a job found", () => {
		expect(namesFound(scanDetail({ summary: { names_found: ["shop.example.org", 7, null, { x: 1 }, " "] } }))).toEqual([
			"shop.example.org",
			"7"
		])
		expect(namesFound(scanDetail({ summary: {} }))).toEqual([])
	})
})
