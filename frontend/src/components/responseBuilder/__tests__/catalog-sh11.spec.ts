/**
 * SH11 in the models. A row's badges (rowBadges): an "any tool" action that doesn't resolve shows only its risk (plus a
 * hidden-characters warning); every other row, and the documentation (entryBadges), keep every badge. Each app is in
 * exactly one of Ready and Needs setup, so the two tabs add up to All. A Shuffle status naming no customer says where
 * one comes from and marks itself (needsCustomer). Each unresolved state has its one status line. The library answer's
 * size and partial flag are read defensively, and the partial line says how much of the library the copy covers.
 */
import type { CatalogEntry } from "../catalog"
import { describe, expect, it } from "vitest"
import {
	appBucket,
	appTabCounts,
	buildCatalog,
	categoryAppState,
	entryBadges,
	NO_SHUFFLE_CUSTOMER,
	rowBadges,
	SHUFFLE_CUSTOMER_WHERE,
	shuffleAppState,
	UNRESOLVED_RISK_BADGE
} from "../catalog"
import { unresolvedWording } from "../shuffleCategories"
import { LIBRARY_PARTIAL_REASON, libraryPage, partialLibraryText } from "../shuffleLibrary"
import { fixtureSources } from "./fixtures/catalogSources"
import { categorySources, CUSTOMER, ISOLATE_KEY, shuffleSources, shuffleState } from "./fixtures/shuffle"

function entry(key: string): CatalogEntry {
	const e = buildCatalog(categorySources()).byKey.get(key)
	if (!e) throw new Error(`no entry ${key}`)
	return e
}

const UNRESOLVED = [
	`shuffle-any:${CUSTOMER}:network:block ip`,
	`shuffle-any:${CUSTOMER}:iam:disable user`,
	`shuffle-any:${CUSTOMER}:edr:list alerts`,
	`shuffle-any:${CUSTOMER}:edr:unisolate host`,
	`shuffle-any:${CUSTOMER}:intel:get ioc`
]

describe("rowBadges (SH11)", () => {
	it("an unresolved any-tool row shows only its risk; the documentation's badges are unchanged", () => {
		for (const key of UNRESOLVED) {
			const e = entry(key)
			expect(rowBadges(e), key).toEqual([UNRESOLVED_RISK_BADGE])
			expect(entryBadges(e).some(b => b.key === "unresolved"), key).toBe(true)
		}
		expect(UNRESOLVED_RISK_BADGE).toMatchObject({ word: "Risk unknown · needs approval", tone: "error", icon: "carbon:locked" })
		const blockIp = entry(UNRESOLVED[0])
		expect(entryBadges(blockIp).map(b => b.key)).toEqual(expect.arrayContaining(["approval", "egress", "unresolved"]))
	})

	it("keeps the hidden-characters badge", () => {
		const e = { ...entry(UNRESOLVED[0]), hiddenChars: true }
		expect(rowBadges(e).map(b => b.key)).toEqual(["approval", "hidden"])
	})

	it("a resolved any-tool row and a CoPilot row are exactly entryBadges", () => {
		const resolved = entry(ISOLATE_KEY)
		expect(rowBadges(resolved)).toEqual(entryBadges(resolved))
		for (const e of buildCatalog(fixtureSources()).entries.slice(0, 40)) expect(rowBadges(e)).toEqual(entryBadges(e)) // rb-allow-slice: test
	})
})

describe("appBucket and appTabCounts (SH11)", () => {
	it("ready and simulated are Ready; every other status is Needs setup", () => {
		expect(appBucket({ status: "ready" })).toBe("ready")
		expect(appBucket({ status: "simulated" })).toBe("ready")
		for (const status of ["not_configured", "degraded", "unknown", "idle", "loading", "error"] as const) {
			expect(appBucket({ status }), status).toBe("needs_setup")
		}
	})

	it("ready + needs setup = all, with the customer's Shuffle not read yet (Shuffle and the ten any-tool apps)", () => {
		const m = buildCatalog(shuffleSources({ data: null, requested: false }))
		const shuffle = m.apps.find(a => a.id === "shuffle")
		expect(shuffle?.status).toBe("idle")
		const counts = appTabCounts(m.apps)
		expect(counts.ready + counts.needs_setup).toBe(counts.all)
		const anyTool = m.apps.filter(a => a.id.startsWith("shuffle_any:"))
		expect(anyTool).toHaveLength(10)
		for (const a of [shuffle, ...anyTool]) expect(a && appBucket(a)).toBe("needs_setup")
	})
})

describe("no customer (SH11)", () => {
	it("says where the customer comes from, and marks the Shuffle and any-tool apps", () => {
		expect(NO_SHUFFLE_CUSTOMER).toBe(
			"Pick a customer to see its Shuffle apps: it comes from the customer code in Start · run inputs, or from a single customer chosen in the sidebar's customer filter"
		)
		expect(NO_SHUFFLE_CUSTOMER).toContain(SHUFFLE_CUSTOMER_WHERE)
		const none = shuffleState({ customer: null, data: null })
		expect(shuffleAppState(none)).toMatchObject({ status: "not_configured", statusText: NO_SHUFFLE_CUSTOMER, needsCustomer: true })
		expect(categoryAppState(none, "edr")).toMatchObject({ statusText: NO_SHUFFLE_CUSTOMER, needsCustomer: true })
		const m = buildCatalog(shuffleSources({ customer: null }))
		expect(m.apps.find(a => a.id === "shuffle")?.needsCustomer).toBe(true)
		expect(m.apps.find(a => a.id === "shuffle_any:edr")?.needsCustomer).toBe(true)
	})

	it("a ready Shuffle carries no needsCustomer", () => {
		expect(shuffleAppState(shuffleState()).needsCustomer).toBeUndefined()
		expect(categoryAppState(shuffleState(), "edr").needsCustomer).toBeUndefined()
	})
})

describe("unresolvedWording's status line (SH11)", () => {
	it("one line per state", () => {
		expect(unresolvedWording("unset", null, "Network")?.statusLine).toBe("Not set up for this customer: no Network tool chosen in Shuffle")
		expect(unresolvedWording("unset", null, "Other")?.statusLine).toBe("Not set up for this customer: no tool chosen in Shuffle for Other")
		expect(unresolvedWording("not_installed", "Okta", "IAM")?.statusLine).toBe("Not set up for this customer: Okta isn't activated in this customer's Shuffle")
		expect(unresolvedWording("not_installed", null, "IAM")?.statusLine).toBe(
			"Not set up for this customer: the chosen tool isn't activated in this customer's Shuffle"
		)
		expect(unresolvedWording("ambiguous", "CrowdStrike", "EDR")?.statusLine).toBe("Ambiguous for this customer: several actions of CrowdStrike carry this label")
		expect(unresolvedWording("no_action", "CrowdStrike", "EDR")?.statusLine).toBe("No matching action: CrowdStrike has no action CoPilot can run for this label")
		expect(unresolvedWording("actions_unavailable", "MISP", "Intel")?.statusLine).toBe("Actions not read: MISP's actions couldn't be read just now")
		expect(unresolvedWording("unknown", null, "EDR")?.statusLine).toBe("Not listed for this customer: this customer's Shuffle doesn't list it")
		expect(unresolvedWording("resolved", "CrowdStrike", "EDR")).toBeNull()
	})
})

describe("the library's size and partial copy (SH11)", () => {
	it("reads library_total and library_partial defensively", () => {
		expect(libraryPage({ apps: [], library_total: 2345, library_partial: true })).toMatchObject({ libraryTotal: 2345, libraryPartial: true })
		for (const bad of ["x", -1, Number.NaN, 1.5, null, undefined]) {
			expect(libraryPage({ apps: [], library_total: bad }).libraryTotal, String(bad)).toBeNull()
		}
		expect(libraryPage({ apps: [] }).libraryTotal).toBeNull()
		for (const notTrue of ["true", 1, null, undefined, false]) {
			expect(libraryPage({ apps: [], library_partial: notTrue }).libraryPartial, String(notTrue)).toBe(false)
		}
	})

	it("says how much of the library the copy covers, only while it is partial", () => {
		const base = { partial: true, libraryTotal: 2345, held: 600, filtered: false }
		expect(partialLibraryText({ ...base, partial: false })).toBe("")
		expect(partialLibraryText({ ...base, libraryTotal: null })).toBe("")
		expect(partialLibraryText({ ...base, libraryTotal: 0 })).toBe("")
		expect(partialLibraryText(base)).toBe(
			"Showing 600 of the library's 2,345 apps: CoPilot is still reading Shuffle's library (it reads more about every 15 minutes)."
		)
		expect(partialLibraryText({ ...base, filtered: true })).toBe(`Search covers 600 of the library's 2,345 apps: ${LIBRARY_PARTIAL_REASON}`)
		// unfiltered with the copy's size unknown: nothing, never a sentence about a search that isn't in force
		expect(partialLibraryText({ ...base, held: null })).toBe("")
		expect(partialLibraryText({ ...base, held: 2345 })).toBe("")
		expect(partialLibraryText({ ...base, held: null, filtered: true })).toBe(`Search covers part of the library's 2,345 apps: ${LIBRARY_PARTIAL_REASON}`)
		expect(partialLibraryText({ ...base, held: 2345, filtered: true })).toBe(`Search covers part of the library's 2,345 apps: ${LIBRARY_PARTIAL_REASON}`)
		expect(partialLibraryText(base).endsWith("…")).toBe(false)
	})
})
