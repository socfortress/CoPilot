// SB-17D: browsing this customer's Shuffle datastore from the builder (read only), as pure functions: no Vue, no I/O.
// The backend's two GET routes (/playbooks/shuffle/datastore/categories and .../keys, SB-17) list the org's categories
// with how many of the newest keys each holds, and one page of a category's keys (newest first) with a short preview.
// These read their answers defensively, say what a failure means (the body's `message` first, then its `code`, then the
// status) and decide what "use this key" does to a block. Every string they return is untrusted (Shuffle's): the
// caller shows it through mustache and visibleText, never as markup.
import { readApproveRefusal } from "@/views/responseBuilder/approvals"
import { clockText } from "./blockView"
import { SHARED_ORG_CODE, SHARED_ORG_TEXT, sharedOrgRefusal, SHUFFLE_DATASTORE_TYPE } from "./shuffle"
import { DATASTORE_DEFAULT_CATEGORY, DATASTORE_MODE_LIST, DATASTORE_READ_CATEGORY_RE, DATASTORE_VALUE_HIDDEN, keyProblem } from "./shuffleDatastore"
import { sourceErrorText } from "./useCatalog"

// interim: mirrors domain/shuffle.py MAX_BROWSE_LIMIT and DEFAULT_BROWSE_LIMIT (the keys route's page size)
export const MAX_BROWSE_LIMIT = 50
export const DEFAULT_BROWSE_LIMIT = 25
// interim: mirrors domain/shuffle.py BROWSE_RETRY_AFTER_SECONDS (what a rate-limited browse waits when no wait is sent)
export const BROWSE_RETRY_AFTER_SECONDS = 30

// interim: the backend's fixed texts (domain/shuffle.py), word for word; the drift spec checks each one. Fallbacks only:
// the server's own `message` always wins.
export const DATASTORE_BROWSE_CURSOR_INVALID = "This page can't be continued; start again from the first page"
export const DATASTORE_BROWSE_RATE_LIMITED = "Shuffle is rate-limiting this organization; its datastore was not read"

// interim: mirrors the refusal codes of the two browse routes (routes/playbooks.py and domain/shuffle.py)
export const BROWSE_CODES = {
	shared: SHARED_ORG_CODE,
	noShuffle: "no_shuffle",
	unconfirmed: "shuffle_org_unconfirmed",
	failed: "shuffle_failed",
	rateLimited: "shuffle_rate_limited",
	cursorInvalid: "shuffle_datastore_cursor_invalid",
	tooLarge: "shuffle_datastore_too_large",
	categoryInvalid: "shuffle_datastore_category_invalid",
	categoryRestricted: "shuffle_datastore_category_restricted",
	customer: "customer_refused"
} as const

/** Where the browser is shown: the Apps page (any category, to use a key in a read block) or a datastore block's config. */
export type BrowsePurpose = "browse" | "read" | "write" | "delete"

/** Said when a failure carries no text of its own. */
export const BROWSE_FAILED_TEXT = "this customer's Shuffle datastore could not be read"
/** Said for the default category Shuffle names `default` (keys stored with no category). */
export const UNCATEGORISED_LABEL = "default (no category)"
/** A category whose key count is null: not among the newest keys read (never shown as 0: it may hold older keys). */
export const NOT_SEEN_TEXT = "not seen"
/** Every category's count when Shuffle's answer was too large to count (no key was read: "not seen" would be wrong). */
export const COUNT_UNAVAILABLE_TEXT = "count not available"
/** Under a preview the server cut. */
export const PREVIEW_CUT_TEXT = "Showing the first 500 characters"
/** Beside a key whose name is longer than the server shows. */
export const KEY_CUT_TAG = "Name longer than shown"
/** A row whose edited time Shuffle didn't send. */
export const NO_EDITED_TEXT = "edited time not given"
/** The write block's list heading: what is listed already exists. */
export const WRITE_KEYS_HEADING = "Existing keys; a write would replace one"
/** Added to a too-large page's text when the server's own text doesn't say it already. */
export const READ_BY_NAME_TEXT = "read the key you need by name in a datastore read block"

const VALUE_KINDS: Readonly<Record<string, string>> = {
	json_object: "JSON object",
	json_array: "JSON array",
	text: "Text",
	empty: "Empty"
}

function isObj(v: unknown): v is Record<string, unknown> {
	return typeof v === "object" && v !== null && !Array.isArray(v)
}
function str(v: unknown): string {
	return typeof v === "string" ? v : ""
}
function optStr(v: unknown): string | null {
	return typeof v === "string" && v.trim() ? v : null
}
function count(v: unknown): number | null {
	return typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : null
}

export interface BrowseCategory {
	name: string
	keysSeen: number | null
	writable: boolean
	deletable: boolean
	valuesHidden: boolean
	uncategorised: boolean
}

export interface CategoriesView {
	categories: BrowseCategory[]
	countsNote: string | null
	/** False when nothing was counted (Shuffle's answer too large): every count is unknown, never "not seen". */
	countsAvailable: boolean
	hiddenCategories: number
	truncated: boolean
	/** RB-25: how many of this org's keys were counted; null when the answer didn't say (an older backend). */
	scanned: number | null
	/** RB-25: true when the read stopped at its cap (more keys exist), false when every key Shuffle returned was counted. */
	scanFull: boolean
	/** RB-25: how many of the categories Shuffle itself listed (the others are named by its keys); null when not said. */
	listedByShuffle: number | null
	/** RB-25: the category a blank category reads (the server's); null when the answer didn't say or it isn't a category. */
	defaultCategory: string | null
}

/** The server's default category, trimmed and lowercased, kept only when it is a category a read may name. */
function defaultCategoryOf(v: unknown): string | null {
	const t = optStr(v)?.trim().toLowerCase() ?? ""
	return t && DATASTORE_READ_CATEGORY_RE.test(t) ? t : null
}

/** A categories answer read defensively: an entry without a string `name` is dropped; a count is a whole number or null. */
export function categoriesView(data: unknown): CategoriesView {
	const d = isObj(data) ? data : {}
	const raw = Array.isArray(d.categories) ? d.categories : []
	const categories: BrowseCategory[] = []
	for (const c of raw) {
		if (!isObj(c) || typeof c.name !== "string") continue
		categories.push({
			name: c.name,
			keysSeen: count(c.keys_seen),
			writable: c.writable === true,
			deletable: c.deletable === true,
			valuesHidden: c.values_hidden === true,
			uncategorised: c.uncategorised === true
		})
	}
	return {
		categories,
		countsNote: optStr(d.counts_note),
		countsAvailable: d.counts_available !== false,
		hiddenCategories: count(d.hidden_categories) ?? 0,
		truncated: d.truncated === true,
		scanned: count(d.scanned),
		scanFull: d.scan_full === true,
		listedByShuffle: count(d.listed_by_shuffle),
		defaultCategory: defaultCategoryOf(d.default_category)
	}
}

/**
 * RB-25: the counts note when the read counted no key. `scanned` counts only this org's keys in the categories listed
 * here (a parent org's keys and keys in a restricted or hidden category are never counted), so this never claims Shuffle
 * returned no key at all.
 */
export const COUNTS_NONE_TEXT = "No key in the categories listed here was returned, so no category has a count"
/**
 * RB-25: the counts note when every key of the listed categories was counted (the read never reached its cap): the
 * server's fixed "may hold more" doesn't apply then. Shuffle's 30-minute list cache (domain/shuffle.py
 * DATASTORE_BROWSE_COUNTS_NOTE) still can hide a key written since. Interim: restates the backend's caveat.
 */
export function countsCompleteText(scanned: number): string {
	return `Key counts cover every key in the categories listed here (${scanned.toLocaleString()} key${scanned === 1 ? "" : "s"}); Shuffle can answer from a list it keeps for up to 30 minutes, so a key written since may not be counted yet`
}
/** RB-25: what is appended when Shuffle itself listed only some of the `total` categories shown (the others come from its keys). */
export function listedByShuffleText(listed: number, total: number): string {
	const others = total - listed
	return `; Shuffle itself listed ${listed.toLocaleString()} of these ${total.toLocaleString()} categories, the other ${others.toLocaleString()} ${others === 1 ? "is" : "are"} named only by their keys`
}
/** RB-25: what is appended to the server's note when the read stopped at its cap. */
export function newestReadText(scanned: number): string {
	return ` (the newest ${scanned.toLocaleString()} key${scanned === 1 ? " was" : "s were"} read)`
}

/**
 * RB-25: the counts note for a categories answer. Counts not available, or an older backend that didn't say how many
 * keys it read: the server's note as sent. A read that stopped at its cap: the server's note ("may hold more") with
 * how many keys were read. Every key counted: says so (none at all: says that), never "may hold more". Which categories
 * Shuffle itself listed is said only when it listed some but not all of those shown, and never for a cut list
 * (`truncated`: `listed_by_shuffle` then counts names not shown).
 */
export function countsNoteText(
	v: Pick<CategoriesView, "countsNote" | "countsAvailable" | "scanned" | "scanFull" | "listedByShuffle" | "truncated"> & {
		categories: readonly unknown[]
	}
): string | null {
	if (!v.countsAvailable || v.scanned === null) return v.countsNote
	if (v.scanFull) return v.countsNote ? `${v.countsNote}${newestReadText(v.scanned)}` : null
	if (v.scanned === 0) return COUNTS_NONE_TEXT
	const total = v.categories.length
	const listed = v.listedByShuffle
	const partly = !v.truncated && listed !== null && listed > 0 && listed < total
	return `${countsCompleteText(v.scanned)}${partly ? listedByShuffleText(listed, total) : ""}`
}

export interface BrowseKey {
	key: string
	keyTruncated: boolean
	edited: number | null
	valueBytes: number | null
	preview: string
	previewTruncated: boolean
	valueKind: string | null
	valueRedacted: boolean
	readable: boolean
	readProblem: string | null
	deletable: boolean
	deleteProblem: string | null
}

export interface KeysPage {
	category: string
	rows: BrowseKey[]
	/** The server's opaque next-page token, kept as sent (never read). */
	nextCursor: string | null
	more: boolean
	skipped: number
	depthNote: string | null
	orderNote: string | null
	categoryNote: string | null
	endNote: string | null
	pageNote: string | null
}

/** A keys answer read defensively: a row without a string `key` is dropped. */
export function keysPage(data: unknown): KeysPage {
	const d = isObj(data) ? data : {}
	const raw = Array.isArray(d.keys) ? d.keys : []
	const rows: BrowseKey[] = []
	for (const k of raw) {
		if (!isObj(k) || typeof k.key !== "string") continue
		const edited = k.edited
		rows.push({
			key: k.key,
			keyTruncated: k.key_truncated === true,
			edited: typeof edited === "number" && Number.isFinite(edited) ? edited : null,
			valueBytes: count(k.value_bytes),
			preview: str(k.preview),
			previewTruncated: k.preview_truncated === true,
			valueKind: typeof k.value_kind === "string" ? k.value_kind : null,
			valueRedacted: k.value_redacted === true,
			readable: k.readable === true,
			readProblem: optStr(k.read_problem),
			deletable: k.deletable === true,
			deleteProblem: optStr(k.delete_problem)
		})
	}
	const cursor = d.next_cursor
	return {
		category: str(d.category),
		rows,
		nextCursor: typeof cursor === "string" && cursor ? cursor : null,
		more: d.more === true,
		skipped: count(d.skipped) ?? 0,
		depthNote: d.depth_limited === true ? optStr(d.depth_note) : null,
		orderNote: optStr(d.order_note),
		categoryNote: optStr(d.category_note),
		endNote: d.end_uncertain === true ? optStr(d.end_note) : null,
		pageNote: d.page_shortened === true ? optStr(d.page_note) : null
	}
}

/** The neutral line for entries the server read but didn't show (another org's or another category's). */
export function skippedText(n: number): string {
	return `${n.toLocaleString()} listed ${n === 1 ? "entry was" : "entries were"} not this category's and ${n === 1 ? "isn't" : "aren't"} shown`
}

/**
 * A keys page's notes, each said once, in this order: entries skipped (neutral), the depth limit, what the category's
 * listing means, a possibly incomplete end, a shortened page, then the order.
 */
export function pageNotes(page: Pick<KeysPage, "skipped" | "depthNote" | "categoryNote" | "endNote" | "pageNote" | "orderNote">): string[] {
	const out: string[] = []
	const add = (t: string | null) => {
		if (t && !out.includes(t)) out.push(t)
	}
	if (page.skipped > 0) add(skippedText(page.skipped))
	add(page.depthNote)
	add(page.categoryNote)
	add(page.endNote)
	add(page.pageNote)
	add(page.orderNote)
	return out
}

export interface CategoryOption {
	value: string
	label: string
	seenText: string
	valuesHidden: boolean
}

/**
 * The categories a purpose may pick: a write only writable ones, a delete only deletable ones, a read or browse all.
 * With `countsAvailable` false nothing was counted, so every count reads "count not available" (never "not seen", never 0).
 */
export function categoryOptions(cats: readonly BrowseCategory[], purpose: BrowsePurpose, countsAvailable = true): CategoryOption[] {
	return cats
		.filter(c => (purpose === "write" ? c.writable : purpose === "delete" ? c.deletable : true))
		.map(c => ({
			value: c.name,
			label: c.uncategorised ? UNCATEGORISED_LABEL : c.name,
			seenText: !countsAvailable ? COUNT_UNAVAILABLE_TEXT : c.keysSeen === null ? NOT_SEEN_TEXT : `${c.keysSeen.toLocaleString()} seen`,
			valuesHidden: c.valuesHidden
		}))
}

/** The longest time JavaScript dates hold (ms either way of 1970). */
const MAX_DATE_MS = 8.64e15

/** An edited time (epoch seconds) in full: local and UTC; null when absent or unreadable. */
export function editedClock(edited: number | null): { local: string; utc: string; ms: number } | null {
	if (edited === null || !Number.isFinite(edited)) return null
	const ms = edited * 1000
	if (Math.abs(ms) > MAX_DATE_MS) return null
	const c = clockText(new Date(ms).toISOString())
	return c ? { ...c, ms } : null
}

/** How long ago a time was, in words ("just now", "5 min ago", "3 h ago", "2 days ago"; "in the future" when ahead). */
export function agoText(ms: number, nowMs: number): string {
	const s = Math.round((nowMs - ms) / 1000)
	if (s < -60) return "in the future"
	if (s < 60) return "just now"
	const m = Math.floor(s / 60)
	if (m < 60) return `${m} min ago`
	const h = Math.floor(m / 60)
	if (h < 48) return `${h} h ago`
	const days = Math.floor(h / 24)
	return `${days.toLocaleString()} days ago`
}

/** The label a category is shown by: Shuffle's uncategorised one (its `default`) reads "default (no category)". */
export function categoryLabel(name: string, cats: readonly BrowseCategory[] | null | undefined): string {
	const known = cats?.find(c => c.name === name)
	return (known ? known.uncategorised : name === "default") ? UNCATEGORISED_LABEL : name
}

export interface KeyRowView {
	key: string
	keyTruncated: boolean
	edited: { local: string; utc: string; ms: number } | null
	sizeText: string
	kindText: string
	preview: string
	previewTruncated: boolean
	hidden: { reason: string; sizeText: string } | null
	/** The row can be picked for this purpose. */
	usable: boolean
	/** Why it can't (the server's text, or the local check's). */
	problem: string | null
}

/** Said beside a key a write can't name, when no check gives a reason. */
const KEY_NOT_WRITABLE = "A datastore write can't name this key"
/** Said beside a key the server didn't mark readable or deletable without a reason. */
const KEY_NOT_USABLE = "A datastore block can't name this key"

/**
 * One key's row for a purpose. Browse and read use the server's `readable` / `read_problem`; a delete its `deletable` /
 * `delete_problem`; a write the server's exact-name verdict first (a key whose shown name isn't the stored one, say with a
 * leading space, would be written under another name), then the local key check (a write can't name a key holding `_`).
 */
export function keyRowView(row: BrowseKey, purpose: BrowsePurpose, category: string): KeyRowView {
	const sizeText = row.valueBytes !== null ? `${row.valueBytes.toLocaleString()} bytes` : "size not given"
	let usable: boolean
	let problem: string | null
	if (purpose === "delete") {
		usable = row.deletable
		problem = usable ? null : (row.deleteProblem ?? KEY_NOT_USABLE)
	} else if (purpose === "write") {
		const p = row.keyTruncated
			? KEY_NOT_WRITABLE
			: !row.readable
				? (row.readProblem ?? KEY_NOT_WRITABLE)
				: keyProblem(row.key, category, true, true)
		usable = p === null
		problem = p
	} else {
		usable = row.readable
		problem = usable ? null : (row.readProblem ?? KEY_NOT_USABLE)
	}
	return {
		key: row.key,
		keyTruncated: row.keyTruncated,
		edited: editedClock(row.edited),
		sizeText,
		kindText: row.valueKind ? (VALUE_KINDS[row.valueKind] ?? "Unknown kind") : "Unknown kind",
		preview: row.valueRedacted ? "" : row.preview,
		previewTruncated: !row.valueRedacted && row.previewTruncated,
		hidden: row.valueRedacted ? { reason: DATASTORE_VALUE_HIDDEN, sizeText } : null,
		usable,
		problem
	}
}

export type BrowseFailureKind = "shared" | "no_shuffle" | "unconfirmed" | "rate_limited" | "cursor_invalid" | "category" | "too_large" | "customer" | "failed"

export interface BrowseFailure {
	kind: BrowseFailureKind
	message: string
	/** Offered Retry (a rate limit waits first; a bad cursor starts again instead). */
	retryable: boolean
	/** A rate limit's wait (seconds); null otherwise. */
	retryAfterSeconds: number | null
}

/** Whether a request was aborted (superseded or the browser closed): ignored, never shown. */
export function isCanceled(err: unknown): boolean {
	if (!isObj(err)) return false
	return err.code === "ERR_CANCELED" || err.name === "CanceledError" || err.name === "AbortError"
}

const CODE_KINDS: Readonly<Record<string, BrowseFailureKind>> = {
	[BROWSE_CODES.shared]: "shared",
	[BROWSE_CODES.noShuffle]: "no_shuffle",
	[BROWSE_CODES.unconfirmed]: "unconfirmed",
	[BROWSE_CODES.failed]: "failed",
	[BROWSE_CODES.rateLimited]: "rate_limited",
	[BROWSE_CODES.cursorInvalid]: "cursor_invalid",
	[BROWSE_CODES.tooLarge]: "too_large",
	[BROWSE_CODES.categoryInvalid]: "category",
	[BROWSE_CODES.categoryRestricted]: "category",
	[BROWSE_CODES.customer]: "customer"
}

/**
 * What a failed browse request means. The text is the body's `message` first (else `detail`, a timeout's own words, or
 * the code's fixed text); the kind its `code`, else its status (a 429, or a 503 that says how long to wait: rate-limited;
 * any other 503, a proxy's while the backend restarts say, is a plain failure). A shared org, no Shuffle, a
 * category or customer refusal and a too-large page are not retried; a rate limit waits `retry_after_seconds` (else the
 * Retry-After header, else 30 s); a bad cursor starts again from the first page.
 */
export function browseFailure(err: unknown): BrowseFailure {
	const response = isObj(err) && isObj(err.response) ? err.response : null
	const data = response && isObj(response.data) ? response.data : null
	const status = response && typeof response.status === "number" ? response.status : null
	const code = data && typeof data.code === "string" ? data.code : ""
	let kind: BrowseFailureKind = CODE_KINDS[code] ?? "failed"
	if (!CODE_KINDS[code] && (status === 429 || (status === 503 && readApproveRefusal(err).retryAfterSeconds !== null))) kind = "rate_limited"
	if (kind === "shared") {
		return { kind, message: sharedOrgRefusal(err) ?? optStr(data?.message) ?? SHARED_ORG_TEXT, retryable: false, retryAfterSeconds: null }
	}
	const fallback =
		kind === "rate_limited" ? DATASTORE_BROWSE_RATE_LIMITED : kind === "cursor_invalid" ? DATASTORE_BROWSE_CURSOR_INVALID : BROWSE_FAILED_TEXT
	const message = sourceErrorText(err, fallback)
	if (kind === "rate_limited") {
		const wait = readApproveRefusal(err).retryAfterSeconds
		return { kind, message, retryable: true, retryAfterSeconds: wait !== null ? Math.ceil(wait) : BROWSE_RETRY_AFTER_SECONDS }
	}
	const retryable = kind === "failed" || kind === "unconfirmed"
	return { kind, message, retryable, retryAfterSeconds: null }
}

/** A too-large page's text: the server's, with "read the key by name" added only when it doesn't say so already. */
export function tooLargeText(message: string): string {
	return /by name/i.test(message) ? message : `${message}; ${READ_BY_NAME_TEXT}`
}

// --- "Use in a read block" --------------------------------------------------------------------------------------------

/** A block as "use this key" reads it. */
export interface DatastoreUseTarget {
	data: { def: { type: string }; bindings: Readonly<Record<string, unknown>>; foreach?: unknown }
}

function typedOrUnset(v: unknown): boolean {
	return v === undefined || typeof v === "string"
}

function blankOrUnset(v: unknown): boolean {
	return v === undefined || (typeof v === "string" && !v.trim())
}

/**
 * What picking a key on the Apps page does: `fill` the selected block only when it is a datastore read still waiting
 * for its key (no loop, the key unset or blank, the mode typed or unset and not "list", the category typed or unset),
 * so nothing the analyst configured is replaced: no key already typed, no list-mode read, no entity, item or
 * block-output binding; else `add` a new read block. Pure.
 */
export function datastoreKeyUse(node: DatastoreUseTarget | null | undefined): "fill" | "add" {
	if (!node || node.data.def.type !== SHUFFLE_DATASTORE_TYPE.read || node.data.foreach) return "add"
	const b = node.data.bindings
	if (!blankOrUnset(b.key) || !typedOrUnset(b.category) || !typedOrUnset(b.mode)) return "add"
	return readListsCategory(b) ? "add" : "fill"
}

/** The bindings a picked key sets on a read block: one key, by name, in its category. */
export function useKeyBindings(key: string, category: string): { mode: string; key: string; category: string } {
	return { mode: "key", key, category }
}

/** Whether a read's bindings list its category (the key is then not used). */
export function readListsCategory(bindings: Readonly<Record<string, unknown>> | null | undefined): boolean {
	const mode = bindings?.mode
	return typeof mode === "string" && mode.trim() === DATASTORE_MODE_LIST
}

/**
 * The category a block's typed text names, as the keys route takes it. Blank: the default category, the server's own
 * (`default_category` of the categories answer, RB-25) when it said one, else DATASTORE_DEFAULT_CATEGORY.
 */
export function browseCategoryOf(text: string | null | undefined, serverDefault?: string | null): string {
	const t = typeof text === "string" ? text.trim() : ""
	const d = typeof serverDefault === "string" ? serverDefault.trim() : ""
	return t || d || DATASTORE_DEFAULT_CATEGORY
}

// --- the categories read, kept per catalogue and customer for the editor session --------------------------------------

const categoriesCache = new WeakMap<object, Map<string, CategoriesView>>()

/** The categories read so far for one catalogue handle, by customer (shared by the Apps page and the inspector). */
export function browseCategoriesCache(handle: object): Map<string, CategoriesView> {
	let m = categoriesCache.get(handle)
	if (!m) {
		m = new Map()
		categoriesCache.set(handle, m)
	}
	return m
}
