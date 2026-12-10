// SB-26D: what a failed GET /playbooks/shuffle/files means, as a pure function (no Vue, no I/O). Kept apart from
// shuffleFiles.ts, which catalog.ts imports: this one reads failures through the datastore browse's reader (which
// imports the catalogue's helpers), so keeping it here keeps the imports free of cycles.
import type { BrowseFailure } from "./shuffleDatastoreBrowse"
import { browseFailure } from "./shuffleDatastoreBrowse"
import { FILE_CODES, FILES_LIST_REFUSED, FILES_NAMESPACE_INVALID, FILES_RATE_LIMITED, FILES_TOO_LARGE, FILES_UNSUPPORTED } from "./shuffleFiles"
import { sourceErrorText } from "./useCatalog"

/** Said when a failure carries no text of its own. */
export const FILES_FAILED_TEXT = "this customer's Shuffle files could not be listed"

export type FilesFailureKind = BrowseFailure["kind"] | "refused" | "unsupported" | "namespace"

export interface FilesFailure {
	kind: FilesFailureKind
	message: string
	/** Offered Try again (a rate limit waits first). */
	retryable: boolean
	/** A rate limit's wait (seconds); null otherwise. */
	retryAfterSeconds: number | null
}

function isObj(v: unknown): v is Record<string, unknown> {
	return typeof v === "object" && v !== null && !Array.isArray(v)
}

/**
 * What a failed files request means. The text is always the body's `message` first (else `detail`, a timeout's own
 * words, or the code's fixed text). The files route's own codes: the listing refused (Try again: the key or its
 * user's role may be fixed meanwhile), too large and no files API (no retry), a namespace the server refused (no
 * retry: the browser offers every namespace instead). Everything else as the datastore browse reads it: a shared org
 * SB-1D's text with no retry, no Shuffle calm with no retry, an unconfirmed org retryable (SB-14D), a rate limit's wait
 * from `retry_after_seconds` (else Retry-After, else 30 s), a customer refusal with no retry, any other failure
 * retryable. Pure.
 */
export function filesFailure(err: unknown): FilesFailure {
	const response = isObj(err) && isObj(err.response) ? err.response : null
	const data = response && isObj(response.data) ? response.data : null
	const code = data && typeof data.code === "string" ? data.code : ""
	if (code === FILE_CODES.unsupported) return { kind: "unsupported", message: sourceErrorText(err, FILES_UNSUPPORTED), retryable: false, retryAfterSeconds: null }
	if (code === FILE_CODES.refused) return { kind: "refused", message: sourceErrorText(err, FILES_LIST_REFUSED), retryable: true, retryAfterSeconds: null }
	if (code === FILE_CODES.namespace) return { kind: "namespace", message: sourceErrorText(err, FILES_NAMESPACE_INVALID), retryable: false, retryAfterSeconds: null }
	if (code === FILE_CODES.tooLarge) return { kind: "too_large", message: sourceErrorText(err, FILES_TOO_LARGE), retryable: false, retryAfterSeconds: null }
	const f = browseFailure(err)
	if (f.kind === "shared") return f
	const fallback = f.kind === "rate_limited" ? FILES_RATE_LIMITED : FILES_FAILED_TEXT
	const kind: FilesFailureKind = f.kind === "cursor_invalid" || f.kind === "category" ? "failed" : f.kind
	const retryable = kind === "failed" || kind === "unconfirmed" || kind === "rate_limited"
	return { kind, message: sourceErrorText(err, fallback), retryable, retryAfterSeconds: f.retryAfterSeconds }
}

/** A failure that hides the list for this customer, said calmly with no retry (a shared org, no Shuffle). */
export function blocksBrowser(f: FilesFailure | null): boolean {
	return !!f && (f.kind === "shared" || f.kind === "no_shuffle")
}
