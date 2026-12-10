// RB-18D: the run history's paging, as a pure model (no Vue, no I/O). `GET /playbooks/runs` answers a page of runs,
// newest first, with `has_more` and an opaque `next_cursor` to read the next, older page with the same scope. A
// decidable page can be short, even empty, while more exist (the server filters each page), so "Load older" pages on.
// A cursor the server refuses (400, BAD_RUNS_CURSOR) reloads from the start; any other failure says it couldn't load,
// never an empty "No runs yet." Every server string is untrusted and shown as text (visibleText).
import type { RunHistoryItem } from "@/types/playbooks.d"
import { visibleText } from "./untrustedText"

/** Mirrors routes/playbooks.py `BAD_RUNS_CURSOR` (RB-18): the live check compares the two. */
export const BAD_RUNS_CURSOR = "The run history can't continue from this point. Load it again from the start."
/** How many runs one request asks for. */
export const HISTORY_PAGE_LIMIT = 30
/** "Load older" pages on until this many new runs were added (or nothing older is left). */
export const OLDER_TARGET_ROWS = 10
/** The most requests one load (or one "Load older") sends. */
export const MAX_PAGES_PER_LOAD = 5

export const HISTORY_LOAD_FAILED = "Couldn't load the recent runs"
export const HISTORY_RESTARTED = "The run history couldn't continue from where it was, so it was loaded again from the newest run."
export const HISTORY_EMPTY = "No runs yet."
/** Nothing listed on the newest pages read, while older runs may exist (a decidable page can be empty). */
export const HISTORY_NONE_YET = "No runs on the newest pages read. Older runs may still be listed: load older runs to look further."
export const HISTORY_LOADING = "Loading recent runs."
export const HISTORY_LOAD_OLDER = "Load older runs"
export const HISTORY_OLDER_FAILED_PREFIX = "Couldn't load older runs"
/** After "Load older" read the oldest page: nothing older is left. */
export const HISTORY_END = "All runs are listed: there are no older runs."
/** A "Load older" that read pages but found no run not already listed. */
export const HISTORY_OLDER_NONE_ADDED = "No older runs found on the pages read."

/** What one "Load older" added, said where the runs went ("the list", "the Recent runs menu"). */
export function olderAddedText(added: number, where: string): string {
	if (added <= 0) return HISTORY_OLDER_NONE_ADDED
	return added === 1 ? `Added 1 older run to ${where}.` : `Added ${added} older runs to ${where}.`
}

/**
 * A failure line that always says what couldn't load: the prefix, then the server's reason when there is one (a
 * reason that is only the fixed fallback adds nothing, so the prefix stands alone). Null without a failure.
 */
export function historyErrorLine(prefix: string, reason: string | null | undefined): string | null {
	if (reason == null) return null
	const r = reason.trim()
	if (!r || r === HISTORY_LOAD_FAILED) return `${prefix}.`
	return `${prefix}: ${r}`
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

/** A run row the lists can show: a plain object with a non-empty string `run_id` and a string `status`. */
export function isRunItem(v: unknown): v is RunHistoryItem {
	return isPlainObject(v) && typeof v.run_id === "string" && v.run_id.trim() !== "" && typeof v.status === "string"
}

export interface HistoryPage {
	runs: RunHistoryItem[]
	nextCursor: string | null
	hasMore: boolean
}

/** A page as the server answered it: its rows (each run once), and whether (and from where) older runs can be read. */
export function readHistoryPage(data: unknown): HistoryPage {
	const body = isPlainObject(data) ? data : {}
	const list = Array.isArray(body.runs) ? body.runs : []
	const seen = new Set<string>()
	const runs: RunHistoryItem[] = []
	for (const raw of list) {
		if (!isRunItem(raw) || seen.has(raw.run_id)) continue
		seen.add(raw.run_id)
		runs.push(raw)
	}
	const cursor = typeof body.next_cursor === "string" && body.next_cursor !== "" ? body.next_cursor : null
	const hasMore = body.has_more === true && cursor !== null
	return { runs, nextCursor: hasMore ? cursor : null, hasMore }
}

/** The runs already listed, in their order, then the new ones (a run already listed keeps its first place). */
export function mergeRuns(existing: readonly RunHistoryItem[], incoming: readonly RunHistoryItem[]): RunHistoryItem[] {
	const seen = new Set(existing.map(r => r.run_id))
	const out = [...existing]
	for (const r of incoming) {
		if (seen.has(r.run_id)) continue
		seen.add(r.run_id)
		out.push(r)
	}
	return out
}

function refusal(err: unknown): { status: number | null; text: string } {
	const response = isPlainObject(err) && isPlainObject(err.response) ? err.response : null
	const status = response && typeof response.status === "number" ? response.status : null
	const data = response && isPlainObject(response.data) ? response.data : null
	const pick = (v: unknown) => (typeof v === "string" ? v.trim() : "")
	const text = data ? pick(data.message) || pick(data.detail) : ""
	return { status, text }
}

/** Why the history couldn't be read: the server's `message` first, then `detail`, else a fixed line. */
export function historyErrorText(err: unknown): string {
	const { text } = refusal(err)
	return text ? visibleText(text) : HISTORY_LOAD_FAILED
}

/** A 400 whose text (message first) is the server's BAD_RUNS_CURSOR: the cursor can't be continued from. */
export function isBadCursorRefusal(err: unknown): boolean {
	const { status, text } = refusal(err)
	return status === 400 && text === BAD_RUNS_CURSOR
}

export interface RunHistoryState {
	/** A first load finished (well or not). */
	loaded: boolean
	loading: boolean
	loadingOlder: boolean
	/** Why the first page couldn't be read (the last good runs are kept). */
	error: string | null
	/** Why older runs couldn't be read (the runs listed are kept; Retry continues from the same cursor). */
	olderError: string | null
	/** A one-line status (the history was loaded again from the start). */
	notice: string | null
	hasMore: boolean
	cursor: string | null
	/** How many runs the last successful "Load older" added (null: none since the last load). */
	olderAdded: number | null
	/** A "Load older" read the oldest page: nothing older is left (cleared by a load). */
	endReached: boolean
}

export function emptyHistoryState(): RunHistoryState {
	return {
		loaded: false,
		loading: false,
		loadingOlder: false,
		error: null,
		olderError: null,
		notice: null,
		hasMore: false,
		cursor: null,
		olderAdded: null,
		endReached: false
	}
}

export interface HistoryView {
	/** Say HISTORY_EMPTY: loaded, nothing listed, nothing older, no error. */
	empty: boolean
	/** Say HISTORY_NONE_YET: loaded, nothing listed yet, but older runs may exist. */
	noneYet: boolean
	/** The first page is being read and nothing is listed yet. */
	loadingFirst: boolean
	/** The whole first-load failure line ("Couldn't load the recent runs: <reason>"), or null. */
	error: string | null
	notice: string | null
	canLoadOlder: boolean
	loadingOlder: boolean
	/** The whole older-runs failure line ("Couldn't load older runs: <reason>"), or null. */
	olderError: string | null
	/** How many runs the last "Load older" added, or null. */
	olderAdded: number | null
	/** Say HISTORY_END: a "Load older" reached the oldest run, runs are listed, no failure. */
	end: boolean
}

/**
 * What a Recent runs list shows around its rows. No state (an older context) reads as loaded, without error and with
 * nothing older, so it says "No runs yet." exactly as before.
 */
export function historyView(state: RunHistoryState | null | undefined, count: number): HistoryView {
	if (!state) {
		return {
			empty: count === 0,
			noneYet: false,
			loadingFirst: false,
			error: null,
			notice: null,
			canLoadOlder: false,
			loadingOlder: false,
			olderError: null,
			olderAdded: null,
			end: false
		}
	}
	const loading = state.loading
	return {
		empty: count === 0 && state.loaded && !state.error && !state.hasMore && !loading,
		noneYet: count === 0 && state.loaded && !state.error && state.hasMore && !loading,
		loadingFirst: loading && count === 0,
		error: historyErrorLine(HISTORY_LOAD_FAILED, state.error),
		notice: state.notice,
		canLoadOlder: state.hasMore && !!state.cursor && !state.error,
		loadingOlder: state.loadingOlder,
		olderError: historyErrorLine(HISTORY_OLDER_FAILED_PREFIX, state.olderError),
		olderAdded: state.loadingOlder ? null : (state.olderAdded ?? null),
		end: state.endReached && !state.hasMore && count > 0 && !state.error && !loading && !state.loadingOlder
	}
}
