// RB-18D: the run history the Recent runs lists show (the Library's tab and the Debugger's select), paged by the
// server's cursor. `load` reads the newest runs (paging on through empty first pages, as a decidable read can give);
// `loadOlder` appends the next, older runs with the same scope, each run once, paging on through short or empty pages
// until OLDER_TARGET_ROWS new runs were added, nothing older is left, or MAX_PAGES_PER_LOAD requests were sent. A load
// supersedes an older read still in flight. A refused cursor (400 BAD_RUNS_CURSOR) loads again from the start and says
// so; any other failure keeps the runs already listed and says it couldn't load (Retry), never an empty list.
// No lifecycle hooks: it is created inside the builder's setup.
import type { RunHistoryState } from "@/components/responseBuilder/runHistory"
import type { PlaybookRunScope, RunHistoryItem } from "@/types/playbooks.d"
import { reactive, ref } from "vue"
import Api from "@/api"
import {
	emptyHistoryState,
	HISTORY_PAGE_LIMIT,
	HISTORY_RESTARTED,
	historyErrorText,
	isBadCursorRefusal,
	MAX_PAGES_PER_LOAD,
	mergeRuns,
	OLDER_TARGET_ROWS,
	readHistoryPage
} from "@/components/responseBuilder/runHistory"

interface Paged {
	runs: RunHistoryItem[]
	cursor: string | null
	hasMore: boolean
}

export function useRunHistory(scope?: PlaybookRunScope) {
	const runs = ref<RunHistoryItem[]>([])
	const state = reactive<RunHistoryState>(emptyHistoryState())
	let gen = 0

	/**
	 * Read pages from `before` (null: the newest) onto `base` until `target` new runs were added, nothing older is left,
	 * MAX_PAGES_PER_LOAD requests were sent, or the cursor doesn't move. Null when a newer load superseded this one; a
	 * failure throws (nothing is applied).
	 */
	async function pageOn(g: number, base: RunHistoryItem[], before: string | null, target: number): Promise<Paged | null> {
		let list = base
		let cursor = before
		let hasMore = false
		let added = 0
		for (let pages = 0; pages < MAX_PAGES_PER_LOAD; pages++) {
			const res = await Api.playbooks.runHistory(HISTORY_PAGE_LIMIT, scope, cursor ?? undefined)
			if (g !== gen) return null
			const page = readHistoryPage(res?.data)
			const next = mergeRuns(list, page.runs)
			added += next.length - list.length
			list = next
			const moved = page.nextCursor !== null && page.nextCursor !== cursor
			hasMore = page.hasMore && moved
			cursor = hasMore ? page.nextCursor : null
			if (!hasMore || added >= target) break
		}
		return { runs: list, cursor, hasMore }
	}

	/** Read the newest runs again (replacing what is listed). A failure keeps the last good runs and says so. */
	async function load(): Promise<void> {
		const g = ++gen
		state.loading = true
		state.loadingOlder = false
		state.olderError = null
		state.notice = null
		state.olderAdded = null
		state.endReached = false
		try {
			const got = await pageOn(g, [], null, 1)
			if (!got) return
			runs.value = got.runs
			state.cursor = got.cursor
			state.hasMore = got.hasMore
			state.error = null
			state.loaded = true
		} catch (err: unknown) {
			if (g !== gen) return
			state.error = historyErrorText(err)
			state.loaded = true
		} finally {
			if (g === gen) state.loading = false
		}
	}

	/** Append the next, older runs (same scope); a no-op while loading or when nothing older is left. */
	async function loadOlder(): Promise<void> {
		if (state.loading || state.loadingOlder || !state.hasMore || !state.cursor) return
		const g = gen
		state.loadingOlder = true
		state.olderError = null
		state.notice = null
		state.olderAdded = null
		let restart = false
		try {
			const before = runs.value.length
			const got = await pageOn(g, runs.value, state.cursor, OLDER_TARGET_ROWS)
			if (!got) return
			runs.value = got.runs
			state.cursor = got.cursor
			state.hasMore = got.hasMore
			state.olderAdded = got.runs.length - before
			state.endReached = !got.hasMore
		} catch (err: unknown) {
			if (g !== gen) return
			if (isBadCursorRefusal(err)) restart = true
			else state.olderError = historyErrorText(err)
		} finally {
			if (g === gen) state.loadingOlder = false
		}
		if (!restart) return
		await load()
		// said only when that load is still the newest and succeeded
		if (gen === g + 1 && !state.error) state.notice = HISTORY_RESTARTED
	}

	return { runs, state, load, loadOlder }
}

export type RunHistoryStore = ReturnType<typeof useRunHistory>
