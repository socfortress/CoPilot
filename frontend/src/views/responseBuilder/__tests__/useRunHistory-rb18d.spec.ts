/**
 * RB-18D: the run history store over a mocked API: the first page, then "Load older" with the stored cursor exactly
 * and the same scope, appending each run once and paging on through short or empty pages (to OLDER_TARGET_ROWS new
 * runs, at most MAX_PAGES_PER_LOAD requests, never on a cursor that doesn't move); a failure keeps the runs listed and
 * says why (Retry resumes from the same cursor); a refused cursor loads again from the start and says so; a load wins
 * over an older read still in flight.
 */
import type { RunHistoryItem } from "@/types/playbooks.d"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { BAD_RUNS_CURSOR, HISTORY_RESTARTED, MAX_PAGES_PER_LOAD } from "@/components/responseBuilder/runHistory"
import { useRunHistory } from "../useRunHistory"

const api = vi.hoisted(() => ({ runHistory: vi.fn() }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))

function run(id: string): RunHistoryItem {
	return { run_id: id, status: "completed", dry_run: false, mode: "live", simulated: false, node_count: 1, ok_count: 1 }
}
function runs(prefix: string, n: number): RunHistoryItem[] {
	return Array.from({ length: n }, (_v, i) => run(`${prefix}${i}`))
}
function page(rows: RunHistoryItem[], next: string | null = null) {
	return { data: { success: true, message: "", runs: rows, has_more: next !== null, next_cursor: next } }
}
function refusal(status: number, message: string) {
	return Object.assign(new Error("refused"), { response: { status, data: { success: false, message } } })
}
function ids(h: ReturnType<typeof useRunHistory>): string[] {
	return h.runs.value.map(r => r.run_id)
}

beforeEach(() => {
	api.runHistory.mockReset()
})

describe("useRunHistory (RB-18D)", () => {
	it("loads the newest page with no cursor and stores the cursor and has_more", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a"), run("b")], "c1"))
		const h = useRunHistory()
		await h.load()
		expect(api.runHistory).toHaveBeenCalledWith(30, undefined, undefined)
		expect(ids(h)).toEqual(["a", "b"])
		expect(h.state).toMatchObject({ loaded: true, loading: false, hasMore: true, cursor: "c1", error: null })
	})

	it("loads older runs with the stored cursor exactly and the same scope, appending each run once", async () => {
		api.runHistory.mockResolvedValueOnce(page(runs("a", 12), "c1/+="))
		const h = useRunHistory("decidable")
		await h.load()
		expect(api.runHistory).toHaveBeenLastCalledWith(30, "decidable", undefined)
		api.runHistory.mockResolvedValueOnce(page([run("a11"), ...runs("b", 11)], null))
		await h.loadOlder()
		expect(api.runHistory).toHaveBeenLastCalledWith(30, "decidable", "c1/+=")
		expect(ids(h)).toHaveLength(23)
		expect(new Set(ids(h)).size).toBe(23)
		expect(ids(h).slice(12)).toEqual(runs("b", 11).map(r => r.run_id))
		expect(h.state).toMatchObject({ hasMore: false, cursor: null, loadingOlder: false })
	})

	it("pages on through short or empty pages until enough new runs were added", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a")], "c1"))
		const h = useRunHistory("decidable")
		await h.load()
		api.runHistory
			.mockResolvedValueOnce(page([], "c2"))
			.mockResolvedValueOnce(page(runs("b", 3), "c3"))
			.mockResolvedValueOnce(page(runs("d", 8), "c4"))
		await h.loadOlder()
		expect(api.runHistory.mock.calls.slice(1).map(c => c[2])).toEqual(["c1", "c2", "c3"])
		expect(ids(h)).toHaveLength(12)
		expect(h.state).toMatchObject({ hasMore: true, cursor: "c4" })
	})

	it("stops after MAX_PAGES_PER_LOAD requests, and on a cursor that doesn't move", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a")], "c0"))
		const h = useRunHistory("decidable")
		await h.load()
		let n = 0
		api.runHistory.mockImplementation(async () => page([], `k${++n}`))
		await h.loadOlder()
		expect(api.runHistory).toHaveBeenCalledTimes(1 + MAX_PAGES_PER_LOAD)
		expect(h.state.hasMore).toBe(true)

		api.runHistory.mockReset()
		const stuck = useRunHistory()
		api.runHistory.mockResolvedValueOnce(page([run("a")], "same"))
		await stuck.load()
		api.runHistory.mockResolvedValue(page([], "same"))
		await stuck.loadOlder()
		expect(api.runHistory).toHaveBeenCalledTimes(2)
		expect(stuck.state).toMatchObject({ hasMore: false, cursor: null })
	})

	it("pages on through empty first pages on a load", async () => {
		api.runHistory.mockResolvedValueOnce(page([], "c1")).mockResolvedValueOnce(page([run("x")], "c2"))
		const h = useRunHistory("decidable")
		await h.load()
		expect(api.runHistory).toHaveBeenCalledTimes(2)
		expect(ids(h)).toEqual(["x"])
		expect(h.state.cursor).toBe("c2")
	})

	it("a failed first load says why with the server's message and keeps the runs it had (never empties the list)", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a")], null))
		const h = useRunHistory()
		await h.load()
		api.runHistory.mockRejectedValueOnce(refusal(500, "Database unavailable"))
		await h.load()
		expect(h.state.error).toBe("Database unavailable")
		expect(ids(h)).toEqual(["a"])
		expect(h.state.loading).toBe(false)
		api.runHistory.mockResolvedValueOnce(page([run("b")], null))
		await h.load()
		expect(h.state.error).toBeNull()
		expect(ids(h)).toEqual(["b"])
	})

	it("an older read's failure keeps the runs, and Retry resumes from the same cursor", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a")], "c1"))
		const h = useRunHistory()
		await h.load()
		api.runHistory.mockRejectedValueOnce(refusal(502, "Upstream failed"))
		await h.loadOlder()
		expect(h.state.olderError).toBe("Upstream failed")
		expect(ids(h)).toEqual(["a"])
		expect(h.state).toMatchObject({ hasMore: true, cursor: "c1", loadingOlder: false })
		api.runHistory.mockResolvedValueOnce(page([run("b")], null))
		await h.loadOlder()
		expect(api.runHistory).toHaveBeenLastCalledWith(30, undefined, "c1")
		expect(h.state.olderError).toBeNull()
		expect(ids(h)).toEqual(["a", "b"])
	})

	it("a refused cursor (400 BAD_RUNS_CURSOR) loads again from the start and says so", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a")], "stale"))
		const h = useRunHistory("mine")
		await h.load()
		api.runHistory.mockRejectedValueOnce(refusal(400, BAD_RUNS_CURSOR)).mockResolvedValueOnce(page([run("n"), run("a")], "fresh"))
		await h.loadOlder()
		expect(api.runHistory).toHaveBeenLastCalledWith(30, "mine", undefined)
		expect(ids(h)).toEqual(["n", "a"])
		expect(h.state).toMatchObject({ notice: HISTORY_RESTARTED, olderError: null, cursor: "fresh", hasMore: true })
	})

	it("another 400 is an older error, not a restart", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a")], "c1"))
		const h = useRunHistory()
		await h.load()
		api.runHistory.mockRejectedValueOnce(refusal(400, "limit must be at most 100"))
		await h.loadOlder()
		expect(api.runHistory).toHaveBeenCalledTimes(2)
		expect(h.state.olderError).toBe("limit must be at most 100")
		expect(h.state.notice).toBeNull()
	})

	it("a load during an older read wins: the late older page is discarded", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a")], "c1"))
		const h = useRunHistory()
		await h.load()
		let release: (v: unknown) => void = () => {}
		api.runHistory.mockImplementationOnce(() => new Promise(resolve => (release = resolve)))
		const older = h.loadOlder()
		expect(h.state.loadingOlder).toBe(true)
		api.runHistory.mockResolvedValueOnce(page([run("z")], null))
		await h.load()
		expect(h.state.loadingOlder).toBe(false)
		release(page([run("late")], "c9"))
		await older
		expect(ids(h)).toEqual(["z"])
		expect(h.state).toMatchObject({ hasMore: false, cursor: null })
	})

	it("loadOlder does nothing while loading or when nothing older is left", async () => {
		const h = useRunHistory()
		await h.loadOlder()
		expect(api.runHistory).not.toHaveBeenCalled()
		let release: (v: unknown) => void = () => {}
		api.runHistory.mockImplementationOnce(() => new Promise(resolve => (release = resolve)))
		const first = h.load()
		h.state.hasMore = true
		h.state.cursor = "c1"
		await h.loadOlder()
		expect(api.runHistory).toHaveBeenCalledTimes(1)
		release(page([run("a")], null))
		await first
		expect(h.state.hasMore).toBe(false)
	})
})

describe("useRunHistory (RB-18D review fixes)", () => {
	it("a restart whose reload fails shows the load error and no restart notice", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a")], "stale"))
		const h = useRunHistory()
		await h.load()
		api.runHistory.mockRejectedValueOnce(refusal(400, BAD_RUNS_CURSOR)).mockRejectedValueOnce(refusal(500, "Database unavailable"))
		await h.loadOlder()
		expect(h.state.error).toBe("Database unavailable")
		expect(h.state.notice).toBeNull()
		expect(ids(h)).toEqual(["a"])
	})

	it("a restart superseded by a newer load says nothing about restarting", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a")], "stale"))
		const h = useRunHistory()
		await h.load()
		let release: (v: unknown) => void = () => {}
		api.runHistory
			.mockRejectedValueOnce(refusal(400, BAD_RUNS_CURSOR))
			.mockImplementationOnce(() => new Promise(resolve => (release = resolve)))
		const older = h.loadOlder()
		await vi.waitFor(() => expect(api.runHistory).toHaveBeenCalledTimes(3))
		api.runHistory.mockResolvedValueOnce(page([run("z")], null))
		await h.load()
		release(page([run("late")], "c9"))
		await older
		expect(h.state.notice).toBeNull()
		expect(ids(h)).toEqual(["z"])
	})

	it("records how many runs a Load older added, and that the oldest run was reached", async () => {
		api.runHistory.mockResolvedValueOnce(page([run("a")], "c1"))
		const h = useRunHistory()
		await h.load()
		expect(h.state).toMatchObject({ olderAdded: null, endReached: false })
		api.runHistory.mockResolvedValueOnce(page([run("a"), run("b"), run("c")], null))
		await h.loadOlder()
		expect(h.state).toMatchObject({ olderAdded: 2, endReached: true, hasMore: false })
		api.runHistory.mockResolvedValueOnce(page([run("z")], "c2"))
		await h.load()
		expect(h.state).toMatchObject({ olderAdded: null, endReached: false })
	})
})
