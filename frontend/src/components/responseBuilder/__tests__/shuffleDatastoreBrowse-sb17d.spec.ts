/**
 * SB-17D: the datastore browser's pure model. Its constants and fixed texts mirror domain/shuffle.py (read from the
 * backend's source); the categories a purpose offers (a write only writable ones, a delete only deletable ones; a null
 * count is "not seen", never 0); a key's row for a purpose (unreadable, undeletable, a key a write can't name, a hidden
 * value); a page's notes, each once and in order; what a failure means (the body's `message` first, then its `code`,
 * then the status; a rate limit's wait); and what "use this key" does to the selected block.
 */
import type { BrowseKey } from "../shuffleDatastoreBrowse"
import { describe, expect, it } from "vitest"
import { DATASTORE_VALUE_HIDDEN, DATASTORE_WRITE_KEY_INVALID } from "../shuffleDatastore"
import {
	agoText,
	BROWSE_RETRY_AFTER_SECONDS,
	browseCategoriesCache,
	browseCategoryOf,
	browseFailure,
	categoriesView,
	categoryLabel,
	categoryOptions,
	COUNT_UNAVAILABLE_TEXT,
	COUNTS_NONE_TEXT,
	countsCompleteText,
	countsNoteText,
	DATASTORE_BROWSE_CURSOR_INVALID,
	DATASTORE_BROWSE_RATE_LIMITED,
	datastoreKeyUse,
	DEFAULT_BROWSE_LIMIT,
	editedClock,
	isCanceled,
	keyRowView,
	keysPage,
	listedByShuffleText,
	MAX_BROWSE_LIMIT,
	newestReadText,
	NOT_SEEN_TEXT,
	pageNotes,
	READ_BY_NAME_TEXT,
	tooLargeText,
	UNCATEGORISED_LABEL,
	useKeyBindings
} from "../shuffleDatastoreBrowse"
import { REQUEST_TIMEOUT_MS } from "../useCatalog"
import { pyText, SHUFFLE_PY } from "./fixtures/backendTexts"

function pyInt(name: string): number {
	const m = new RegExp(`^${name}\\s*=\\s*(\\d+)\\s*$`, "m").exec(SHUFFLE_PY)
	if (!m) throw new Error(`${name} not found`)
	return Number(m[1])
}

function refusal(status: number, data: Record<string, unknown>, headers: Record<string, string> = {}): Error {
	return Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data, headers } })
}

function key(over: Partial<BrowseKey> = {}): BrowseKey {
	return {
		key: "seen:1",
		keyTruncated: false,
		edited: 1_700_000_000,
		valueBytes: 1234,
		preview: "{\"a\": 1}",
		previewTruncated: false,
		valueKind: "json_object",
		valueRedacted: false,
		readable: true,
		readProblem: null,
		deletable: true,
		deleteProblem: null,
		...over
	}
}

describe("mirrors of domain/shuffle.py (SB-17D)", () => {
	it("the page sizes and the rate limit's default wait", () => {
		expect(MAX_BROWSE_LIMIT).toBe(50)
		expect(DEFAULT_BROWSE_LIMIT).toBe(25)
		expect(MAX_BROWSE_LIMIT).toBe(pyInt("MAX_BROWSE_LIMIT"))
		expect(DEFAULT_BROWSE_LIMIT).toBe(pyInt("DEFAULT_BROWSE_LIMIT"))
		expect(BROWSE_RETRY_AFTER_SECONDS).toBe(pyInt("BROWSE_RETRY_AFTER_SECONDS"))
	})

	it("the cursor and rate-limit texts, word for word", () => {
		expect(DATASTORE_BROWSE_CURSOR_INVALID).toBe(pyText("DATASTORE_BROWSE_CURSOR_INVALID"))
		expect(DATASTORE_BROWSE_RATE_LIMITED).toBe(pyText("DATASTORE_BROWSE_RATE_LIMITED"))
	})

	it("the too-large text already says to read the key by name", () => {
		const text = pyText("DATASTORE_BROWSE_TOO_LARGE")
		expect(tooLargeText(text)).toBe(text)
		expect(tooLargeText("too big")).toBe(`too big; ${READ_BY_NAME_TEXT}`)
	})
})

describe("categories (SB-17D)", () => {
	const view = categoriesView({
		categories: [
			{ name: "default", keys_seen: 3, writable: false, deletable: false, values_hidden: false, uncategorised: true },
			{ name: "copilot", keys_seen: null, writable: true, deletable: true, values_hidden: false },
			{ name: "copilot_old", keys_seen: 0, writable: false, deletable: true, values_hidden: false },
			{ name: "api_tokens", keys_seen: 1200, writable: false, deletable: false, values_hidden: true },
			{ keys_seen: 4 },
			"junk"
		],
		counts_note: "counts note",
		hidden_categories: 2,
		truncated: true
	})

	it("reads the answer defensively: an entry without a name is dropped", () => {
		expect(view.categories.map(c => c.name)).toEqual(["default", "copilot", "copilot_old", "api_tokens"])
		expect(view.countsNote).toBe("counts note")
		expect(view.hiddenCategories).toBe(2)
		expect(view.truncated).toBe(true)
		expect(categoriesView(null).categories).toEqual([])
	})

	it("a write offers only writable categories, a delete only deletable ones, a read or browse all", () => {
		expect(categoryOptions(view.categories, "write").map(o => o.value)).toEqual(["copilot"])
		expect(categoryOptions(view.categories, "delete").map(o => o.value)).toEqual(["copilot", "copilot_old"])
		expect(categoryOptions(view.categories, "read")).toHaveLength(4)
		expect(categoryOptions(view.categories, "browse")).toHaveLength(4)
	})

	it("a null count reads not seen, never 0; the default category its own label; values hidden tagged", () => {
		const opts = categoryOptions(view.categories, "browse")
		expect(opts[0]).toMatchObject({ value: "default", label: UNCATEGORISED_LABEL, seenText: "3 seen" })
		expect(opts[1].seenText).toBe(NOT_SEEN_TEXT)
		expect(opts[1].seenText).not.toContain("0")
		expect(opts[2].seenText).toBe("0 seen")
		expect(opts[3]).toMatchObject({ seenText: `${(1200).toLocaleString()} seen`, valuesHidden: true })
	})

	it("counts not available (nothing was read): every count says so, never not seen or 0", () => {
		expect(view.countsAvailable).toBe(true)
		const uncounted = categoriesView({
			categories: [
				{ name: "copilot", keys_seen: null, writable: true, deletable: true },
				{ name: "ops", keys_seen: null }
			],
			counts_available: false,
			counts_note: "Key counts are not available"
		})
		expect(uncounted.countsAvailable).toBe(false)
		const opts = categoryOptions(uncounted.categories, "browse", uncounted.countsAvailable)
		expect(opts.map(o => o.seenText)).toEqual([COUNT_UNAVAILABLE_TEXT, COUNT_UNAVAILABLE_TEXT])
		for (const o of opts) {
			expect(o.seenText).not.toBe(NOT_SEEN_TEXT)
			expect(o.seenText).not.toContain("0")
		}
	})

	it("names Shuffle's uncategorised category the same way wherever it is shown", () => {
		expect(categoryLabel("default", view.categories)).toBe(UNCATEGORISED_LABEL)
		expect(categoryLabel("copilot", view.categories)).toBe("copilot")
		// before the categories are read: Shuffle's name for it
		expect(categoryLabel("default", null)).toBe(UNCATEGORISED_LABEL)
		expect(categoryLabel("ops", null)).toBe("ops")
	})
})

describe("a key's row (SB-17D)", () => {
	it("an unreadable key can't be picked for a read or the Apps page, and says why", () => {
		const row = key({ readable: false, readProblem: "can't be read by name" })
		for (const p of ["read", "browse"] as const) {
			const v = keyRowView(row, p, "copilot")
			expect(v.usable).toBe(false)
			expect(v.problem).toBe("can't be read by name")
		}
		expect(keyRowView(row, "delete", "copilot").usable).toBe(true)
	})

	it("an undeletable key can't be picked for a delete, and says why", () => {
		const v = keyRowView(key({ deletable: false, deleteProblem: "can't be deleted by name" }), "delete", "copilot")
		expect(v.usable).toBe(false)
		expect(v.problem).toBe("can't be deleted by name")
	})

	it("a write can't name a key holding _ (the local check's text)", () => {
		const v = keyRowView(key({ key: "seen_1" }), "write", "copilot")
		expect(v.usable).toBe(false)
		expect(v.problem).toBe(DATASTORE_WRITE_KEY_INVALID)
		expect(keyRowView(key({ key: "seen:1" }), "write", "copilot").usable).toBe(true)
		// a name longer than shown can never be named
		expect(keyRowView(key({ keyTruncated: true }), "write", "copilot").usable).toBe(false)
	})

	it("a write never offers a key whose shown name isn't the stored one (the server's exact-name verdict)", () => {
		// " abc" passes the local check once trimmed, but a write would land on "abc": another entry
		const v = keyRowView(key({ key: " abc", readable: false, readProblem: "A datastore read can't name this key exactly" }), "write", "copilot")
		expect(v.usable).toBe(false)
		expect(v.problem).toBe("A datastore read can't name this key exactly")
		expect(keyRowView(key({ key: "abc", readable: false, readProblem: null }), "write", "copilot")).toMatchObject({
			usable: false,
			problem: "A datastore write can't name this key"
		})
	})

	it("a hidden value shows the fixed reason and its size, never a preview", () => {
		const v = keyRowView(key({ valueRedacted: true, preview: "", previewTruncated: true }), "read", "api_tokens")
		expect(v.hidden).toEqual({ reason: DATASTORE_VALUE_HIDDEN, sizeText: `${(1234).toLocaleString()} bytes` })
		expect(v.preview).toBe("")
		expect(v.previewTruncated).toBe(false)
	})

	it("kinds, sizes and times", () => {
		expect(keyRowView(key({ valueKind: "json_array" }), "read", "c").kindText).toBe("JSON array")
		expect(keyRowView(key({ valueKind: "text" }), "read", "c").kindText).toBe("Text")
		expect(keyRowView(key({ valueKind: "empty" }), "read", "c").kindText).toBe("Empty")
		expect(keyRowView(key({ valueKind: null }), "read", "c").kindText).toBe("Unknown kind")
		expect(keyRowView(key({ valueKind: "json_object" }), "read", "c").kindText).toBe("JSON object")
		expect(keyRowView(key({ edited: null }), "read", "c").edited).toBeNull()
		const t = editedClock(1_700_000_000)
		expect(t?.utc).toBe("2023-11-14T22:13:20.000Z")
		expect(editedClock(1e20)).toBeNull()
		expect(agoText(0, 90_000)).toBe("1 min ago")
		expect(agoText(0, 3 * 3600_000)).toBe("3 h ago")
		expect(agoText(0, 5 * 86400_000)).toBe("5 days ago")
		expect(agoText(0, 10_000)).toBe("just now")
		expect(agoText(10 * 60_000, 0)).toBe("in the future")
	})
})

describe("a keys page (SB-17D)", () => {
	const page = keysPage({
		category: "copilot",
		keys: [{ key: "a", value_bytes: 2, readable: true }, { value_bytes: 1 }, { key: "b", value_bytes: 3, readable: false, read_problem: "no" }],
		next_cursor: "tok_A=",
		more: true,
		skipped: 3,
		depth_limited: true,
		depth_note: "depth",
		category_note: "category",
		end_uncertain: true,
		end_note: "end",
		page_shortened: true,
		page_note: "page",
		order_note: "order"
	})

	it("keeps the cursor as sent and drops a row without a key", () => {
		expect(page.rows.map(r => r.key)).toEqual(["a", "b"])
		expect(page.nextCursor).toBe("tok_A=")
		expect(page.more).toBe(true)
	})

	it("says each note once, in order, the skipped entries first (neutral)", () => {
		expect(pageNotes(page)).toEqual(["3 listed entries were not this category's and aren't shown", "depth", "category", "end", "page", "order"])
		expect(pageNotes({ ...page, skipped: 1, depthNote: "order", categoryNote: null, endNote: null, pageNote: null })[0]).toBe(
			"1 listed entry was not this category's and isn't shown"
		)
		expect(pageNotes({ ...page, skipped: 0, depthNote: "order", categoryNote: null, endNote: null, pageNote: null })).toEqual(["order"])
	})

	it("a note whose flag is off isn't said", () => {
		const p = keysPage({ category: "c", keys: [], depth_note: "depth", end_note: "end", page_note: "page", order_note: "order" })
		expect(pageNotes(p)).toEqual(["order"])
	})
})

describe("what a failure means (SB-17D)", () => {
	it("reads message before code, and the code before the status", () => {
		const f = browseFailure(refusal(502, { success: false, message: "Shuffle failed here", code: "shuffle_failed", detail: "ignored" }))
		expect(f).toEqual({ kind: "failed", message: "Shuffle failed here", retryable: true, retryAfterSeconds: null })
		// a coded 503 that isn't a rate limit keeps its code's kind
		expect(browseFailure(refusal(503, { message: "x", code: "shuffle_org_unconfirmed" })).kind).toBe("unconfirmed")
	})

	it("a rate limit waits retry_after_seconds, else Retry-After, else 30 s", () => {
		expect(browseFailure(refusal(503, { message: "slow down", code: "shuffle_rate_limited", retry_after_seconds: 12 }))).toEqual({
			kind: "rate_limited",
			message: "slow down",
			retryable: true,
			retryAfterSeconds: 12
		})
		expect(browseFailure(refusal(503, { code: "shuffle_rate_limited" }, { "retry-after": "7" })).retryAfterSeconds).toBe(7)
		const plain = browseFailure(refusal(503, { code: "shuffle_rate_limited" }))
		expect(plain.retryAfterSeconds).toBe(30)
		expect(plain.message).toBe(DATASTORE_BROWSE_RATE_LIMITED)
		expect(browseFailure(refusal(429, {})).kind).toBe("rate_limited")
		// a 503 that says how long to wait is a rate limit even without its code
		expect(browseFailure(refusal(503, { retry_after_seconds: 9 }))).toMatchObject({ kind: "rate_limited", retryAfterSeconds: 9 })
		expect(browseFailure(refusal(503, {}, { "retry-after": "4" }))).toMatchObject({ kind: "rate_limited", retryAfterSeconds: 4 })
	})

	it("any other 503 (a proxy's while the backend restarts) is a plain failure, not Shuffle rate-limiting", () => {
		const f = browseFailure(refusal(503, {}))
		expect(f).toEqual({ kind: "failed", message: "this customer's Shuffle datastore could not be read", retryable: true, retryAfterSeconds: null })
		expect(f.message).not.toBe(DATASTORE_BROWSE_RATE_LIMITED)
		expect(browseFailure(refusal(503, { message: "Service Unavailable" }))).toMatchObject({ kind: "failed", message: "Service Unavailable" })
	})

	it("a shared org: the server's text, no retry", () => {
		const f = browseFailure(refusal(409, { success: false, message: "Shared, said by the server", code: "shuffle_org_shared" }))
		expect(f).toEqual({ kind: "shared", message: "Shared, said by the server", retryable: false, retryAfterSeconds: null })
	})

	it("each other code", () => {
		expect(browseFailure(refusal(409, { message: "no shuffle", code: "no_shuffle" }))).toMatchObject({ kind: "no_shuffle", retryable: false })
		expect(browseFailure(refusal(502, { message: "unconfirmed", code: "shuffle_org_unconfirmed" }))).toMatchObject({ kind: "unconfirmed", retryable: true })
		expect(browseFailure(refusal(400, { code: "shuffle_datastore_cursor_invalid" }))).toMatchObject({
			kind: "cursor_invalid",
			message: DATASTORE_BROWSE_CURSOR_INVALID,
			retryable: false
		})
		expect(browseFailure(refusal(400, { message: "restricted", code: "shuffle_datastore_category_restricted" }))).toMatchObject({ kind: "category", retryable: false })
		expect(browseFailure(refusal(400, { message: "invalid", code: "shuffle_datastore_category_invalid" }))).toMatchObject({ kind: "category", retryable: false })
		expect(browseFailure(refusal(502, { message: "too large", code: "shuffle_datastore_too_large" }))).toMatchObject({ kind: "too_large", retryable: false })
		expect(browseFailure(refusal(403, { message: "not yours", code: "customer_refused" }))).toMatchObject({ kind: "customer", message: "not yours", retryable: false })
		expect(browseFailure(refusal(500, {}))).toMatchObject({ kind: "failed", retryable: true })
	})

	it("a timeout says so; a cancelled request is told apart", () => {
		expect(browseFailure({ code: "ECONNABORTED" }).message).toBe(`Timed out after ${REQUEST_TIMEOUT_MS / 1000} s`)
		expect(isCanceled({ code: "ERR_CANCELED" })).toBe(true)
		expect(isCanceled({ name: "CanceledError" })).toBe(true)
		expect(isCanceled(refusal(500, {}))).toBe(false)
		expect(isCanceled(null)).toBe(false)
	})
})

describe("using a key (SB-17D)", () => {
	function node(type: string, bindings: Record<string, unknown>, foreach: unknown = null) {
		return { data: { def: { type }, bindings, foreach } }
	}

	it("fills only a read still waiting for its key (blank key, typed category and mode, not listing)", () => {
		expect(datastoreKeyUse(node("shuffle_datastore_read", { mode: "key", key: "", category: "" }))).toBe("fill")
		expect(datastoreKeyUse(node("shuffle_datastore_read", { mode: "key", key: "  ", category: "ops" }))).toBe("fill")
		expect(datastoreKeyUse(node("shuffle_datastore_read", {}))).toBe("fill")
	})

	it("never replaces what the analyst configured: a typed key, a list-mode read or a bound mode adds a new read", () => {
		expect(datastoreKeyUse(node("shuffle_datastore_read", { mode: "key", key: "foo", category: "" }))).toBe("add")
		expect(datastoreKeyUse(node("shuffle_datastore_read", { mode: "list", key: "", category: "ops" }))).toBe("add")
		expect(datastoreKeyUse(node("shuffle_datastore_read", { mode: " list ", key: "" }))).toBe("add")
		expect(datastoreKeyUse(node("shuffle_datastore_read", { mode: { entity: "hostname" }, key: "" }))).toBe("add")
		expect(datastoreKeyUse(node("shuffle_datastore_read", { mode: { node: "a", path: "b" } }))).toBe("add")
	})

	it("adds a new read for a looping read, a bound key or category, another block, or none", () => {
		expect(datastoreKeyUse(node("shuffle_datastore_read", { key: "" }, { node: "x" }))).toBe("add")
		expect(datastoreKeyUse(node("shuffle_datastore_read", { key: { entity: "hostname" } }))).toBe("add")
		expect(datastoreKeyUse(node("shuffle_datastore_read", { key: "", category: { node: "a", path: "b" } }))).toBe("add")
		expect(datastoreKeyUse(node("shuffle_datastore_write", { key: "" }))).toBe("add")
		expect(datastoreKeyUse(null)).toBe("add")
	})

	it("sets one key, by name, in its category", () => {
		expect(useKeyBindings("seen:1", "copilot")).toEqual({ mode: "key", key: "seen:1", category: "copilot" })
		expect(browseCategoryOf("  ")).toBe("copilot")
		expect(browseCategoryOf(" ops ")).toBe("ops")
	})

	it("keeps one categories cache per catalogue handle", () => {
		const a = {}
		const b = {}
		browseCategoriesCache(a).set("acme", {
			categories: [],
			countsNote: null,
			countsAvailable: true,
			hiddenCategories: 0,
			truncated: false,
			scanned: 0,
			scanFull: false,
			listedByShuffle: 0,
			defaultCategory: "copilot"
		})
		expect(browseCategoriesCache(a).has("acme")).toBe(true)
		expect(browseCategoriesCache(b).has("acme")).toBe(false)
	})
})

describe("what the categories read counted (RB-25)", () => {
	const SERVER_NOTE = "Key counts are from the newest keys Shuffle returned, so a category may hold more"

	it("reads scanned, scan_full, listed_by_shuffle and default_category defensively", () => {
		const v = categoriesView({ categories: [], scanned: 12, scan_full: true, listed_by_shuffle: 3, default_category: " Copilot " })
		expect([v.scanned, v.scanFull, v.listedByShuffle, v.defaultCategory]).toEqual([12, true, 3, "copilot"])
		const bad = categoriesView({ scanned: -1, scan_full: "yes", listed_by_shuffle: 1.5, default_category: "no spaces allowed" })
		expect([bad.scanned, bad.scanFull, bad.listedByShuffle, bad.defaultCategory]).toEqual([null, false, null, null])
		const old = categoriesView({ categories: [] })
		expect([old.scanned, old.scanFull, old.listedByShuffle, old.defaultCategory]).toEqual([null, false, null, null])
		expect(categoriesView({ default_category: "" }).defaultCategory).toBeNull()
		expect(categoriesView({ default_category: 7 }).defaultCategory).toBeNull()
	})

	it("an older answer (no scanned) keeps the server's note", () => {
		expect(countsNoteText({ countsNote: SERVER_NOTE, countsAvailable: true, scanned: null, scanFull: false, listedByShuffle: null, categories: [1, 2, 3, 4], truncated: false })).toBe(SERVER_NOTE)
	})

	it("counts not available: the server's note as sent", () => {
		expect(countsNoteText({ countsNote: COUNT_UNAVAILABLE_TEXT, countsAvailable: false, scanned: 0, scanFull: false, listedByShuffle: 2, categories: [1, 2, 3, 4], truncated: false })).toBe(COUNT_UNAVAILABLE_TEXT)
	})

	it("a read that stopped at its cap: the server's note, with how many of the newest keys were read", () => {
		expect(countsNoteText({ countsNote: SERVER_NOTE, countsAvailable: true, scanned: 500, scanFull: true, listedByShuffle: 4, categories: [1, 2, 3, 4], truncated: false })).toBe(`${SERVER_NOTE}${newestReadText(500)}`)
		expect(newestReadText(500)).toBe(" (the newest 500 keys were read)")
		expect(newestReadText(1)).toBe(" (the newest 1 key was read)")
	})

	it("every key counted: says so, never 'may hold more'", () => {
		const t = countsNoteText({ countsNote: SERVER_NOTE, countsAvailable: true, scanned: 6, scanFull: false, listedByShuffle: 2, categories: [1, 2, 3, 4], truncated: false })
		expect(t).toBe(`${countsCompleteText(6)}${listedByShuffleText(2, 4)}`)
		expect(t).toContain("cover every key in the categories listed here (6 keys)")
		expect(t).toContain("Shuffle itself listed 2 of these 4 categories, the other 2 are named only by their keys")
		expect(t).not.toContain("may hold more")
		expect(listedByShuffleText(3, 4)).toContain("the other 1 is named only by their keys")
		expect(countsNoteText({ countsNote: SERVER_NOTE, countsAvailable: true, scanned: 1, scanFull: false, listedByShuffle: null, categories: [1, 2, 3, 4], truncated: false })).toBe(countsCompleteText(1))
		expect(countsCompleteText(1)).toContain("(1 key)")
	})

	it("no key at all: says no category has a count", () => {
		expect(countsNoteText({ countsNote: SERVER_NOTE, countsAvailable: true, scanned: 0, scanFull: false, listedByShuffle: 2, categories: [1, 2, 3, 4], truncated: false })).toBe(COUNTS_NONE_TEXT)
		// scanned counts only this org's keys in the listed categories: never "Shuffle returned no key"
		expect(COUNTS_NONE_TEXT).not.toMatch(/Shuffle returned no key/)
		expect(COUNTS_NONE_TEXT).toContain("categories listed here")
	})

	it("which categories Shuffle listed is said only when it listed some, not all, of those shown", () => {
		const base = { countsNote: SERVER_NOTE, countsAvailable: true, scanned: 6, scanFull: false }
		// Shuffle listed every category shown: no clause (there are no others)
		expect(countsNoteText({ ...base, listedByShuffle: 4, categories: [1, 2, 3, 4], truncated: false })).toBe(countsCompleteText(6))
		// none listed by Shuffle, or more than shown: no clause
		expect(countsNoteText({ ...base, listedByShuffle: 0, categories: [1, 2, 3, 4], truncated: false })).toBe(countsCompleteText(6))
		expect(countsNoteText({ ...base, listedByShuffle: 9, categories: [1, 2, 3, 4], truncated: false })).toBe(countsCompleteText(6))
		// a cut list: listed_by_shuffle counts names not shown, so nothing is claimed
		expect(countsNoteText({ ...base, listedByShuffle: 2, categories: [1, 2, 3, 4], truncated: true })).toBe(countsCompleteText(6))
		expect(countsNoteText({ ...base, listedByShuffle: 3, categories: [1, 2, 3, 4], truncated: false })).toBe(`${countsCompleteText(6)}${listedByShuffleText(3, 4)}`)
	})

	it("a blank category reads the server's default, else copilot", () => {
		expect(browseCategoryOf("", "copilot_x")).toBe("copilot_x")
		expect(browseCategoryOf("  ", null)).toBe("copilot")
		expect(browseCategoryOf(null, undefined)).toBe("copilot")
		expect(browseCategoryOf(" ops ", "copilot_x")).toBe("ops")
	})
})
