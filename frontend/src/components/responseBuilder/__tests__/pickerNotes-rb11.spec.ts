/**
 * RB-11: the pick lists keep the server's `truncated` and `unavailable` names, and a picker says what its list is: no
 * customer yet (every picker, assignees included), a list that couldn't be loaded (never "none yet"; Retry only where
 * the panel can ask again), an empty one, or one cut at the server's cap. Pure.
 */
import type { Pickers } from "../pickerNotes"
import { describe, expect, it, vi } from "vitest"
import { SHUFFLE_CUSTOMER_WHERE } from "../catalog"
import { emptyPickers, NO_PICKER_CUSTOMER, pickerNote, pickerPlaceholder, pickersFailed, pickersFailure, pickersFromResponse } from "../pickerNotes"

function pick(over: Partial<Pickers> = {}): Pickers {
	return {
		event_sources: [{ name: "office365", enabled: true }],
		assignees: [{ username: "jane", role: "analyst" }],
		tags: ["malware"],
		truncated: [],
		unavailable: [],
		loading: false,
		error: "",
		customerCode: "ACME",
		...over
	}
}

describe("pickersFromResponse", () => {
	it("keeps the three lists and the truncated / unavailable names", () => {
		const p = pickersFromResponse(
			{
				event_sources: [{ name: "a", enabled: true }],
				assignees: [{ username: "u", role: "admin" }],
				tags: ["t"],
				truncated: ["event_sources", "tags"],
				unavailable: ["assignees"]
			},
			"ACME"
		)
		expect(p.event_sources).toEqual([{ name: "a", enabled: true }])
		expect(p.assignees).toEqual([{ username: "u", role: "admin" }])
		expect(p.tags).toEqual(["t"])
		expect(p.truncated).toEqual(["event_sources", "tags"])
		expect(p.unavailable).toEqual(["assignees"])
		expect(p.customerCode).toBe("ACME")
		expect(p.loading).toBe(false)
		expect(p.error).toBe("")
	})

	it("drops unknown names and non-arrays; an answer without them gives []", () => {
		const odd = pickersFromResponse({ truncated: ["bogus", "tags", 3], unavailable: "assignees", tags: "x" }, "ACME")
		expect(odd.truncated).toEqual(["tags"])
		expect(odd.unavailable).toEqual([])
		expect(odd.tags).toEqual([])
		const old = pickersFromResponse({ event_sources: [], assignees: [], tags: [] }, "ACME")
		expect(old.truncated).toEqual([])
		expect(old.unavailable).toEqual([])
		expect(pickersFromResponse(null, "ACME").unavailable).toEqual([])
	})
})

describe("pickersFailed and emptyPickers", () => {
	it("a failed request: every list empty and unavailable, with the error", () => {
		const p = pickersFailed("ACME", "Customer not found")
		expect(p.event_sources).toEqual([])
		expect(p.assignees).toEqual([])
		expect(p.tags).toEqual([])
		expect(p.unavailable).toEqual(["event_sources", "assignees", "tags"])
		expect(p.error).toBe("Customer not found")
		expect(p.customerCode).toBe("ACME")
	})

	it("emptyPickers names the customer, with nothing cut or missing", () => {
		expect(emptyPickers("")).toEqual({
			event_sources: [],
			assignees: [],
			tags: [],
			truncated: [],
			unavailable: [],
			loading: false,
			error: "",
			customerCode: ""
		})
	})
})

describe("pickerNote", () => {
	it("no customer: every picker, the assignee included, asks for the run's customer first", () => {
		const p = pick({ customerCode: "", event_sources: [], assignees: [], tags: [] })
		for (const [kind, noun] of [
			["event_source", "event sources"],
			["assignee", "analysts"],
			["alert_tag", "alert tags"]
		] as const) {
			const note = pickerNote(kind, p, 0)
			expect(note?.text).toBe(`${NO_PICKER_CUSTOMER} to list its ${noun}: ${SHUFFLE_CUSTOMER_WHERE}`)
			expect(note?.text.startsWith("Pick the run's customer first")).toBe(true)
			expect(note?.tone).toBe("help")
			expect(note?.retry).toBe(false)
		}
	})

	it("an unavailable list says it couldn't be loaded, never 'none yet', with the error and a Retry only when reload is set", () => {
		const p = pick({ event_sources: [], unavailable: ["event_sources"], error: "the indexer timed out" })
		const note = pickerNote("event_source", p, 0)
		expect(note?.text).toBe("Couldn't load the event sources for ACME: the indexer timed out. Type one")
		expect(note?.text).not.toContain("No event sources for ACME yet")
		expect(note?.tone).toBe("warn")
		expect(note?.retry).toBe(false)
		const withRetry = pickerNote("event_source", { ...p, reload: vi.fn() }, 0)
		expect(withRetry?.retry).toBe(true)
		expect(withRetry?.text).toBe("Couldn't load the event sources for ACME: the indexer timed out. Type one, or retry")
		const assignee = pickerNote("assignee", pick({ assignees: [], unavailable: ["assignees"], reload: vi.fn() }), 0)
		expect(assignee).toEqual({ text: "Couldn't load the analysts for ACME", tone: "warn", retry: true })
	})

	it("a truncated list says how many it shows", () => {
		const p = pick({ truncated: ["event_sources", "tags", "assignees"] })
		expect(pickerNote("event_source", p, 200)?.text).toBe("Showing the first 200 event sources for ACME: type one to use another")
		expect(pickerNote("alert_tag", p, 500)?.text).toBe("Showing the 500 most used tags on ACME's alerts: type one to use another")
		expect(pickerNote("assignee", p, 500)?.text).toBe("Showing the first 500 analysts who can see ACME; the rest aren't listed")
		expect(pickerNote("assignee", p, 500)?.tone).toBe("help")
	})

	it("an empty list, loading, an untruncated list and no lists handed at all", () => {
		expect(pickerNote("assignee", pick({ assignees: [] }), 0)?.text).toBe("No analyst, responder or admin can see ACME")
		expect(pickerNote("event_source", pick({ event_sources: [] }), 0)?.text).toBe("No event sources for ACME yet: type one")
		expect(pickerNote("alert_tag", pick({ tags: [] }), 0)?.text).toBe("No tags used on ACME's alerts yet: type one")
		expect(pickerNote("assignee", pick({ loading: true, customerCode: "" }), 0)).toBeNull()
		expect(pickerNote("event_source", pick(), 1)).toBeNull()
		expect(pickerNote("event_source", null, 0)?.text).toBe("No event sources yet: type one")
		expect(pickerNote("alert_tag", undefined, 0)?.text).toBe("No tags yet: type one")
		expect(pickerNote("assignee", null, 0)).toBeNull()
		expect(pickerNote("other", pick(), 0)).toBeNull()
	})
})

describe("pickerPlaceholder", () => {
	it("asks for the customer first, says an unavailable assignee list, else what it lists", () => {
		expect(pickerPlaceholder("assignee", pick({ customerCode: "" }))).toBe(NO_PICKER_CUSTOMER)
		expect(pickerPlaceholder("event_source", pick({ customerCode: "" }))).toBe(NO_PICKER_CUSTOMER)
		expect(pickerPlaceholder("assignee", pick({ unavailable: ["assignees"] }))).toBe("Couldn't load the analysts")
		expect(pickerPlaceholder("assignee", pick())).toBe("Pick an analyst")
		expect(pickerPlaceholder("event_source", pick())).toBe("Event sources on ACME, or type one")
		expect(pickerPlaceholder("alert_tag", pick())).toBe("Tags used on ACME's alerts")
		expect(pickerPlaceholder("event_source", null)).toBe("Pick an event source, or type one")
	})
})

describe("pickersFailure (RB-11 review)", () => {
	function err(status: number | null, data: Record<string, unknown> | null, code?: string) {
		return Object.assign(new Error("x"), status === null ? {} : { response: { status, data } }, code ? { code } : {})
	}

	it("reads the message before the detail and keeps every list unavailable", () => {
		const p = pickersFailure(err(502, { success: false, message: "Indexer down", detail: "other" }), "ACME")
		expect(p.error).toBe("Indexer down")
		expect(p.unavailable).toEqual(["event_sources", "assignees", "tags"])
		expect(p.customerCode).toBe("ACME")
		expect(p.retryable).toBe(true)
		expect(pickersFailure(err(500, { detail: "Only detail" }), "ACME").error).toBe("Only detail")
	})

	it("offers no Retry for CoPilot's fixed refusals (400, 403, 404), which answer the same every time", () => {
		for (const status of [400, 403, 404]) {
			const p = { ...pickersFailure(err(status, { success: false, message: "You do not have access to this customer" }), "ACME"), reload: vi.fn() }
			expect(p.retryable).toBe(false)
			const note = pickerNote("assignee", p, 0)
			expect(note?.text).toBe("Couldn't load the analysts for ACME: You do not have access to this customer")
			expect(note?.retry).toBe(false)
			// a typeable list still invites a typed value, never a retry that isn't offered
			expect(pickerNote("event_source", p, 0)?.text.endsWith(". Type one")).toBe(true)
		}
	})

	it("without a message says the cause, never 'Couldn't load' twice; no answer, a timeout, 408, 429 and 5xx may be retried", () => {
		const none = { ...pickersFailure(err(null, null), "ACME"), reload: vi.fn() }
		expect(none.error).toBe("no answer from CoPilot")
		expect(none.retryable).toBe(true)
		expect(pickerNote("event_source", none, 0)?.text).toBe("Couldn't load the event sources for ACME: no answer from CoPilot. Type one, or retry")
		expect(pickerNote("event_source", none, 0)?.retry).toBe(true)
		expect(pickersFailure(err(null, null, "ECONNABORTED"), "ACME").error).toBe("no answer from CoPilot in time")
		expect(pickersFailure(err(503, null), "ACME").error).toBe("CoPilot answered 503")
		for (const status of [408, 429, 500, 503]) expect(pickersFailure(err(status, {}), "ACME").retryable).toBe(true)
		expect(pickersFailure(err(422, {}), "ACME").retryable).toBe(false)
	})

	it("a list the server itself couldn't read (in a 200) may be retried", () => {
		const p = { ...pickersFromResponse({ unavailable: ["tags"] }, "ACME"), reload: vi.fn() }
		expect(pickerNote("alert_tag", p, 0)?.retry).toBe(true)
	})
})
