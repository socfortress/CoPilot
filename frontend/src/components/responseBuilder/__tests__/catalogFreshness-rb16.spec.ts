/**
 * RB-16: when a catalogue was read, said beside its app ("Read 4 min ago", local time, UTC in the title); a stale CoPilot
 * Actions inventory said plainly; the customer's Shuffle as this browser received it (Shuffle gives no read time); and
 * "Re-read from source" offered to an admin only, never while reading, for an unconfigured inventory, a refused shared
 * org or without a customer. Pure.
 */
import type { ShuffleSourceState } from "../catalog"
import type { CopilotActionCatalogResponse, ShuffleStatusResponse } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { clockText } from "../blockView"
import { actionsFreshness, canRefresh, headNotes, shuffleFreshness } from "../catalogFreshness"

const FETCHED = "2026-12-01T10:00:00.123456+00:00"
const FETCHED_MS = Date.parse("2026-12-01T10:00:00.123Z")
const FOUR_MIN = 4 * 60 * 1000

function actions(over: Partial<CopilotActionCatalogResponse> = {}): CopilotActionCatalogResponse {
	return { success: true, message: "ok", actions: [], status: "ok", status_reason: null, fetched_at: FETCHED, total: 0, ...over }
}

function status(over: Partial<ShuffleStatusResponse> = {}): ShuffleStatusResponse {
	return {
		success: true,
		message: "",
		available: true,
		reason: null,
		apps_count: 3,
		runs_blocked: false,
		runs_blocked_reason: null,
		shared: false,
		shared_reason: null,
		...over
	}
}

function shuffle(over: Partial<ShuffleSourceState> = {}, st: Partial<ShuffleStatusResponse> = {}): ShuffleSourceState {
	return {
		data: {
			customer: "acme",
			status: status(st),
			catalogue: null,
			workflows: null,
			catalogueError: null,
			workflowsError: null
		},
		loading: false,
		error: null,
		customer: "acme",
		requested: true,
		...over
	}
}

describe("actionsFreshness", () => {
	it("reads a Python time (microseconds, +00:00): 'Read 4 min ago (<local>)', UTC in the title", () => {
		const local = clockText(new Date(FETCHED_MS).toISOString())?.local
		const view = actionsFreshness(actions(), { refreshedAt: 0 }, FETCHED_MS + FOUR_MIN)
		expect(view?.text).toBe(`Read 4 min ago (${local})`)
		expect(view?.title).toBe("Read at 2026-12-01T10:00:00.123Z (UTC)")
		expect(view?.stale).toBeNull()
	})

	it("says 'Re-read from the source' after an admin's re-read", () => {
		expect(actionsFreshness(actions(), { refreshedAt: 5 }, FETCHED_MS + 1000)?.text.startsWith("Re-read from the source just now")).toBe(true)
	})

	it("says a stale inventory plainly (status ok with a reason)", () => {
		const view = actionsFreshness(actions({ status_reason: "Serving the last good inventory" }), null, FETCHED_MS + FOUR_MIN)
		expect(view?.stale).toBe("Stale copy, read 4 min ago: the last re-read of the CoPilot Action service failed")
	})

	it("nothing for an unavailable or unconfigured inventory, or one without a readable time", () => {
		expect(actionsFreshness(actions({ status: "unavailable" }), null, FETCHED_MS)).toBeNull()
		expect(actionsFreshness(actions({ status: "not_configured" }), null, FETCHED_MS)).toBeNull()
		expect(actionsFreshness(actions({ fetched_at: null }), null, FETCHED_MS)).toBeNull()
		expect(actionsFreshness(actions({ fetched_at: "yesterday" }), null, FETCHED_MS)).toBeNull()
		expect(actionsFreshness(null, null, FETCHED_MS)).toBeNull()
	})
})

describe("shuffleFreshness", () => {
	it("nothing before a read", () => {
		expect(shuffleFreshness(null, 0)).toBeNull()
		expect(shuffleFreshness({ loadedAt: 0, refreshedAt: 0, refreshing: false, loading: true }, 0)).toBeNull()
	})

	it("'Re-read from Shuffle' after an admin's re-read, else 'Listed' with the copy CoPilot keeps", () => {
		const at = FETCHED_MS
		const local = clockText(new Date(at).toISOString())?.local
		const again = shuffleFreshness({ loadedAt: at, refreshedAt: at, refreshing: false, loading: false }, at + FOUR_MIN)
		expect(again?.text).toBe(`Re-read from Shuffle 4 min ago (${local})`)
		expect(again?.title).toBe(`Received at ${new Date(at).toISOString()} (UTC)`)
		const listed = shuffleFreshness({ loadedAt: at, refreshedAt: 0, refreshing: false, loading: false }, at + FOUR_MIN)
		expect(listed?.text).toBe(`Listed 4 min ago (${local}): CoPilot may answer from a copy it keeps for a few minutes`)
		expect(listed?.stale).toBeNull()
	})
})

describe("canRefresh", () => {
	const ok = { actions: { data: actions(), loading: false }, shuffle: shuffle() }

	it("an admin with a read inventory or an available Shuffle", () => {
		expect(canRefresh("actions", true, ok)).toBe(true)
		expect(canRefresh("shuffle", true, ok)).toBe(true)
	})

	it("never for a non-admin, while reading, for an unconfigured inventory, a refused shared org or no customer", () => {
		expect(canRefresh("actions", false, ok)).toBe(false)
		expect(canRefresh("shuffle", false, ok)).toBe(false)
		expect(canRefresh("actions", true, { actions: { data: actions(), loading: true } })).toBe(false)
		expect(canRefresh("actions", true, { actions: { data: actions({ status: "not_configured" }), loading: false } })).toBe(false)
		expect(canRefresh("actions", true, { actions: { data: null, loading: false } })).toBe(false)
		expect(canRefresh("shuffle", true, { shuffle: shuffle({ loading: true }) })).toBe(false)
		expect(canRefresh("shuffle", true, { shuffle: shuffle({ customer: null }) })).toBe(false)
		expect(canRefresh("shuffle", true, { shuffle: shuffle({ customer: "other" }) })).toBe(false)
		expect(canRefresh("shuffle", true, { shuffle: shuffle({}, { available: false, reason: "Shuffle isn't configured" }) })).toBe(false)
		const shared = shuffle({}, { available: false, shared: true, reason: "shared org", shared_reason: "shared org" })
		expect(canRefresh("shuffle", true, { shuffle: shared })).toBe(false)
	})
})

describe("actionsFreshness after a failed re-read (RB-16 review)", () => {
	const STALE = "The last re-read of the CoPilot Action service failed; showing the inventory from the previous read"

	it("a re-read answered with the old copy is never said as a re-read that happened", () => {
		const refreshedAt = FETCHED_MS + 45 * 60 * 1000
		const view = actionsFreshness(actions({ status_reason: STALE }), { refreshedAt }, refreshedAt + 1000)
		expect(view?.text.startsWith("Read 45 min ago")).toBe(true)
		expect(view?.text).not.toContain("Re-read from the source")
		expect(view?.stale).toBe("The re-read just now failed: showing the copy read 45 min ago")
	})

	it("a re-read that worked still says so, with no stale line", () => {
		const view = actionsFreshness(actions(), { refreshedAt: FETCHED_MS }, FETCHED_MS + FOUR_MIN)
		expect(view?.text.startsWith("Re-read from the source 4 min ago")).toBe(true)
		expect(view?.stale).toBeNull()
	})
})

describe("headNotes (RB-16 review)", () => {
	const STALE = "The last re-read of the CoPilot Action service failed; showing the inventory from the previous read"

	it("leaves the stale reason to the freshness row on the CoPilot Actions head, keeping the other notes", () => {
		const notes = ["Couldn't refresh: boom", STALE]
		expect(headNotes(notes, "actions", actions({ status_reason: STALE }))).toEqual(["Couldn't refresh: boom"])
	})

	it("keeps it where the freshness row can't say it (no readable time), and on any other app", () => {
		expect(headNotes([STALE], "actions", actions({ status_reason: STALE, fetched_at: null }))).toEqual([STALE])
		expect(headNotes([STALE], "shuffle", actions({ status_reason: STALE }))).toEqual([STALE])
		expect(headNotes([STALE], null, actions({ status_reason: STALE }))).toEqual([STALE])
		expect(headNotes(["a"], "actions", null)).toEqual(["a"])
	})
})
