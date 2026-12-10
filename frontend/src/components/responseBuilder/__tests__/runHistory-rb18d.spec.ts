/**
 * RB-18D: the run history's pure paging model: a page read without trusting its shape (rows with a run id, each once;
 * `has_more` only with a cursor), older pages appended without repeats, the refused-cursor test (a 400 whose message,
 * else detail, is BAD_RUNS_CURSOR), the error text message-first, and what a list shows around its rows (an older
 * context without state reads exactly as before: "No runs yet.").
 */
import type { RunHistoryState } from "../runHistory"
import type { RunHistoryItem } from "@/types/playbooks.d"
import { existsSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import {
	BAD_RUNS_CURSOR,
	emptyHistoryState,
	HISTORY_LOAD_FAILED,
	HISTORY_OLDER_FAILED_PREFIX,
	HISTORY_OLDER_NONE_ADDED,
	historyErrorLine,
	historyErrorText,
	historyView,
	isBadCursorRefusal,
	isRunItem,
	mergeRuns,
	olderAddedText,
	readHistoryPage
} from "../runHistory"

function run(id: string, over: Partial<RunHistoryItem> = {}): RunHistoryItem {
	return { run_id: id, status: "completed", dry_run: false, mode: "live", simulated: false, node_count: 1, ok_count: 1, ...over }
}

function refusal(status: number, data: Record<string, unknown>) {
	return Object.assign(new Error("refused"), { response: { status, data } })
}

function state(over: Partial<RunHistoryState> = {}): RunHistoryState {
	return { ...emptyHistoryState(), loaded: true, ...over }
}

describe("readHistoryPage", () => {
	it("drops entries without a string run id or status, and lists each run once", () => {
		const page = readHistoryPage({
			runs: [run("a"), null, "x", { run_id: 3, status: "ok" }, { run_id: "", status: "ok" }, { run_id: "b" }, run("a"), run("c")],
			has_more: true,
			next_cursor: "cur_1"
		})
		expect(page.runs.map(r => r.run_id)).toEqual(["a", "c"])
		expect(page).toMatchObject({ hasMore: true, nextCursor: "cur_1" })
		expect(isRunItem(run("z"))).toBe(true)
		expect(isRunItem([])).toBe(false)
	})

	it("reads has_more true with a missing or empty cursor as nothing older", () => {
		expect(readHistoryPage({ runs: [], has_more: true, next_cursor: null })).toEqual({ runs: [], nextCursor: null, hasMore: false })
		expect(readHistoryPage({ runs: [], has_more: true, next_cursor: "" })).toEqual({ runs: [], nextCursor: null, hasMore: false })
		expect(readHistoryPage({ runs: [], has_more: "yes", next_cursor: "c" })).toEqual({ runs: [], nextCursor: null, hasMore: false })
		expect(readHistoryPage(null)).toEqual({ runs: [], nextCursor: null, hasMore: false })
	})
})

describe("mergeRuns", () => {
	it("keeps the listed order, appends new runs, and ignores repeats", () => {
		const merged = mergeRuns([run("a"), run("b")], [run("b", { status: "failed" }), run("c"), run("c")])
		expect(merged.map(r => r.run_id)).toEqual(["a", "b", "c"])
		expect(merged[1].status).toBe("completed")
	})
})

describe("refusals", () => {
	it("is a refused cursor only for a 400 whose message (else detail) is the server's text", () => {
		expect(isBadCursorRefusal(refusal(400, { success: false, message: BAD_RUNS_CURSOR }))).toBe(true)
		expect(isBadCursorRefusal(refusal(400, { detail: BAD_RUNS_CURSOR }))).toBe(true)
		// message wins over detail
		expect(isBadCursorRefusal(refusal(400, { message: "Another problem", detail: BAD_RUNS_CURSOR }))).toBe(false)
		expect(isBadCursorRefusal(refusal(400, { message: "limit too large" }))).toBe(false)
		expect(isBadCursorRefusal(refusal(409, { message: BAD_RUNS_CURSOR }))).toBe(false)
		expect(isBadCursorRefusal(new Error("Network Error"))).toBe(false)
	})

	it("says why, message first, then detail, then a fixed line, as visible text", () => {
		expect(historyErrorText(refusal(500, { message: "Database unavailable", detail: "x" }))).toBe("Database unavailable")
		expect(historyErrorText(refusal(500, { detail: "Upstream timeout" }))).toBe("Upstream timeout")
		expect(historyErrorText(new Error("boom"))).toBe(HISTORY_LOAD_FAILED)
		expect(historyErrorText(refusal(500, { message: "bad‮txt" }))).not.toContain("‮")
	})
})

describe("historyView", () => {
	it("without a state, says 'No runs yet.' for an empty list exactly as before, and offers nothing older", () => {
		expect(historyView(undefined, 0)).toMatchObject({ empty: true, error: null, canLoadOlder: false, loadingFirst: false })
		expect(historyView(undefined, 3).empty).toBe(false)
	})

	it("is never empty with an error, and offers older runs while the server says they exist", () => {
		expect(historyView(state({ error: "Couldn't load the recent runs" }), 0)).toMatchObject({ empty: false, error: "Couldn't load the recent runs." })
		const more = historyView(state({ hasMore: true, cursor: "c1" }), 0)
		expect(more).toMatchObject({ empty: false, noneYet: true, canLoadOlder: true })
		expect(historyView(state({ hasMore: true, cursor: "c1" }), 4)).toMatchObject({ noneYet: false, canLoadOlder: true })
		expect(historyView(state(), 0).empty).toBe(true)
		expect(historyView(state({ loaded: false, loading: true }), 0)).toMatchObject({ empty: false, loadingFirst: true })
	})
})

describe("historyView failure lines and Load older results (review fixes)", () => {
	it("a first-load failure always says the recent runs couldn't load, with the server's reason after it", () => {
		expect(historyView(state({ error: "Database unavailable" }), 0).error).toBe(`${HISTORY_LOAD_FAILED}: Database unavailable`)
		expect(historyView(state({ error: HISTORY_LOAD_FAILED }), 0).error).toBe(`${HISTORY_LOAD_FAILED}.`)
		expect(historyView(state(), 0).error).toBeNull()
	})

	it("an older failure says older runs couldn't load, never the first-load line twice", () => {
		expect(historyView(state({ olderError: "Upstream failed" }), 2).olderError).toBe(`${HISTORY_OLDER_FAILED_PREFIX}: Upstream failed`)
		expect(historyView(state({ olderError: HISTORY_LOAD_FAILED }), 2).olderError).toBe(`${HISTORY_OLDER_FAILED_PREFIX}.`)
		expect(historyErrorLine("X", null)).toBeNull()
		expect(historyErrorLine("X", "  ")).toBe("X.")
	})

	it("reports what a Load older added, and the end only once it was reached with runs listed", () => {
		expect(historyView(state({ olderAdded: 3, endReached: true }), 4)).toMatchObject({ olderAdded: 3, end: true })
		expect(historyView(state({ olderAdded: 3, loadingOlder: true, hasMore: true, cursor: "c" }), 4).olderAdded).toBeNull()
		expect(historyView(state({ endReached: true }), 0).end).toBe(false)
		expect(historyView(state(), 4).end).toBe(false)
		expect(historyView(undefined, 4)).toMatchObject({ olderAdded: null, end: false })
	})

	it("olderAddedText words the count and where the runs went", () => {
		expect(olderAddedText(1, "the list")).toBe("Added 1 older run to the list.")
		expect(olderAddedText(10, "the Recent runs menu")).toBe("Added 10 older runs to the Recent runs menu.")
		expect(olderAddedText(0, "the list")).toBe(HISTORY_OLDER_NONE_ADDED)
	})
})

describe("bAD_RUNS_CURSOR mirror", () => {
	it("matches routes/playbooks.py's BAD_RUNS_CURSOR exactly", () => {
		const route = join(__dirname, "..", "..", "..", "..", "..", "backend", "app", "playbooks", "routes", "playbooks.py")
		expect(existsSync(route)).toBe(true)
		const m = readFileSync(route, "utf-8").match(/^BAD_RUNS_CURSOR = "([^"\r\n]*)"\r?$/m)
		expect(m?.[1]).toBe(BAD_RUNS_CURSOR)
	})
})
