// RB-31: what the playbook library's read left, as a pure model (no Vue, no I/O): the Library drawer's Templates and
// Saved tabs and the sub-playbook picker show it. A read that failed with nothing held says why (the server's message,
// as text) with Retry, never "No saved playbooks yet."; a failed re-read over a list still held says it couldn't
// refresh; only a successful answer can be empty. Mirrors runHistory.ts's historyView for the Recent runs tab.
import { visibleText } from "./untrustedText"

/** The catalogue's fixed reason when the library read failed without a message of the server's (useCatalog FALLBACK). */
export const LIBRARY_READ_FALLBACK = "the playbook library could not be read"
export const LIBRARY_LOAD_FAILED = "Couldn't load the playbook library"
export const LIBRARY_REFRESH_FAILED = "Couldn't refresh the playbook library"
export const LIBRARY_STALE_NOTE = "The list shown is from the last successful read."

/** The library source as the catalogue holds it: an answer held, a read in flight, the last read's error. */
export interface LibraryLoadState {
	held: boolean
	loading: boolean
	error: string | null
}

export interface LibraryLoadView {
	/** The first read is in flight, nothing is held and no failure is being retried. */
	loadingFirst: boolean
	/** The whole failure line ("Couldn't load the playbook library: <reason>") while nothing is held, or null. */
	error: string | null
	/** A list is held but its last re-read failed: the couldn't-refresh line, or null. */
	stale: string | null
	/** A successful answer is held: only then may a list say it is empty. */
	answered: boolean
	/**
	 * A read is in flight while a failure is still said: the note stays (its Retry keeps the focus it holds and shows
	 * it is working) until the read settles, like Recent runs' Load older.
	 */
	retrying: boolean
}

/** Ends a line with a full stop unless it already ends in one (or ! or ?), so the next sentence never runs into it. */
export function asSentence(line: string): string {
	return /[.!?]$/.test(line) ? line : `${line}.`
}

/** The prefix, then the server's reason as text; a reason that is only the fixed fallback adds nothing. */
export function libraryLoadLine(prefix: string, reason: string | null | undefined): string {
	const r = typeof reason === "string" ? reason.trim() : ""
	if (!r || r === LIBRARY_READ_FALLBACK) return `${prefix}.`
	return `${prefix}: ${visibleText(r)}`
}

/**
 * What a library list shows around its rows. No state (an older builder context) reads as answered without an error,
 * so the lists say exactly what they said before.
 */
export function libraryLoadView(state: LibraryLoadState | null | undefined): LibraryLoadView {
	if (!state) return { loadingFirst: false, error: null, stale: null, answered: true, retrying: false }
	const { held, loading, error } = state
	return {
		loadingFirst: loading && !held && !error,
		error: !held && error ? libraryLoadLine(LIBRARY_LOAD_FAILED, error) : null,
		stale: held && error ? `${asSentence(libraryLoadLine(LIBRARY_REFRESH_FAILED, error))} ${LIBRARY_STALE_NOTE}` : null,
		answered: held,
		retrying: loading && !!error
	}
}
