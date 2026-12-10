// SB-27D: Shuffle's use-cases offered as starter templates (GET /playbooks/shuffle/usecases), as pure functions (no Vue,
// no I/O): the answer read defensively, the "SIEM → Cases" labels, where CoPilot cut a text, the footer lines, the
// category chips, what a failure means and the per-builder session cache. Every use-case string is Shuffle's (untrusted):
// shown as a text node, never markup, never cut here.
import type { BrowseFailureKind } from "./shuffleDatastoreBrowse"
import type { PlaybookSavedGraph, PlaybookSummary, ShuffleCategory, ShuffleUsecaseNotOffered, ShuffleUsecaseRef, ShuffleUsecaseTemplate } from "@/types/playbooks.d"
import { isoMs } from "./blockView"
import { categoryDisplay, libraryMissingCategories, libraryShuffleView } from "./shuffle"
import { browseFailure } from "./shuffleDatastoreBrowse"
import { sourceErrorText } from "./useCatalog"

// interim: mirrors of the backend's fixed texts and codes (domain/shuffle_usecases.py), word for word. Only fallbacks:
// the server's own `message` always wins.
/** A use-case template's id prefix: never a /library id. */
export const USECASE_ID_PREFIX = "shuffle-usecase:"
/** A starter template's id prefix (a `based_on` or a `suggested_template`). */
export const STARTER_ID_PREFIX = "template:"
export const USECASES_CODES = { unsupported: "shuffle_usecases_unsupported", tooLarge: "shuffle_usecases_too_large", failed: "shuffle_failed" } as const
export const USECASES_RATE_LIMITED = "Shuffle is rate-limiting this organization; its use-cases were not read"
export const USECASES_UNSUPPORTED = "This Shuffle has no use-case list"
export const USECASES_TOO_LARGE = "Shuffle's use-case list is too large for CoPilot to read"
/** Said when a failure carries no text of its own. */
export const USECASES_FAILED_TEXT = "Shuffle's use-cases could not be read for this customer"
/** How long the server remembers a failed read (a retry inside it gets the same answer without asking Shuffle). */
export const REMEMBERED_SECONDS = 30
export const REMEMBERED_TEXT = `CoPilot doesn't ask Shuffle again for ${REMEMBERED_SECONDS} s; a retry before then gets the same answer`
/** Said for a cached answer whose time can't be read. */
export const CACHED_TEXT = "Served from CoPilot's copy of Shuffle's list, kept 5 minutes"
export const SOURCE_TAG = "From Shuffle's use-cases"
export const EMPTY_TEXT = "Shuffle's use-cases map to none of CoPilot's templates"
export const NOT_GIVEN = "not given"
/** The most groups and use-cases CoPilot reads of one answer (the server's USECASE_GROUPS_MAX / USECASES_SCAN_MAX). */
export const USECASE_GROUPS_MAX = 20
export const USECASES_SCAN_MAX = 200

/** Shuffle's tool categories (its `type` / `last`, compared exact and lower case) as CoPilot names them. */
export const KIND_LABELS: Readonly<Record<string, string>> = {
	siem: "SIEM",
	edr: "EDR",
	iam: "IAM",
	communication: "Communication",
	assets: "Assets",
	cases: "Cases",
	network: "Network",
	intel: "Intel"
}

export type UsecaseField = "name" | "group" | "description" | "type" | "last"

/** The answer as the section shows it (malformed rows dropped). */
export interface UsecasesView {
	templates: ShuffleUsecaseTemplate[]
	notOffered: ShuffleUsecaseNotOffered[]
	listed: number
	dropped: number
	duplicates: number
	truncated: boolean
	cached: boolean
	note: string
	checkedAt: string | null
	textLimits: Record<string, number>
}

function isObj(v: unknown): v is Record<string, unknown> {
	return typeof v === "object" && v !== null && !Array.isArray(v)
}
function str(v: unknown): string {
	return typeof v === "string" ? v : ""
}
function optStr(v: unknown): string | null {
	return typeof v === "string" && v !== "" ? v : null
}
function count(v: unknown): number {
	return typeof v === "number" && Number.isFinite(v) && v > 0 ? Math.floor(v) : 0
}
function strList(v: unknown): string[] {
	return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []
}
function starterId(v: unknown): string | null {
	return typeof v === "string" && v.startsWith(STARTER_ID_PREFIX) && v.length > STARTER_ID_PREFIX.length ? v : null
}

function usecaseRef(v: unknown): ShuffleUsecaseRef | null {
	if (!isObj(v) || typeof v.name !== "string") return null
	return {
		name: v.name,
		group: str(v.group),
		description: str(v.description),
		type: optStr(v.type),
		last: optStr(v.last),
		name_cut: v.name_cut === true,
		group_cut: v.group_cut === true,
		description_cut: v.description_cut === true,
		type_cut: v.type_cut === true,
		last_cut: v.last_cut === true
	}
}

function template(v: unknown): ShuffleUsecaseTemplate | null {
	if (!isObj(v) || typeof v.id !== "string" || !v.id.startsWith(USECASE_ID_PREFIX) || typeof v.name !== "string") return null
	const graph = v.graph
	if (!isObj(graph) || !Array.isArray(graph.nodes) || !Array.isArray(graph.edges)) return null
	const usecases: ShuffleUsecaseRef[] = []
	for (const u of Array.isArray(v.usecases) ? v.usecases : []) {
		const ref = usecaseRef(u)
		if (ref) usecases.push(ref)
	}
	const t: ShuffleUsecaseTemplate = {
		id: v.id,
		name: v.name,
		description: str(v.description),
		tags: strList(v.tags),
		customer_code: null,
		enabled: true,
		is_template: true,
		node_count: typeof v.node_count === "number" && Number.isFinite(v.node_count) ? v.node_count : graph.nodes.length,
		requires_shuffle_apps: strList(v.requires_shuffle_apps),
		requires_shuffle_categories: strList(v.requires_shuffle_categories),
		shuffle_missing_categories: Array.isArray(v.shuffle_missing_categories) ? strList(v.shuffle_missing_categories) : null,
		// checked above: an object with nodes and edges arrays (each block is read again where it is placed)
		graph: v.graph as PlaybookSavedGraph,
		source: "shuffle_usecase",
		based_on: starterId(v.based_on),
		usecases
	}
	if (Array.isArray(v.shuffle_missing_apps)) t.shuffle_missing_apps = strList(v.shuffle_missing_apps)
	if (typeof v.shuffle_available === "boolean") t.shuffle_available = v.shuffle_available
	return t
}

function notOffered(v: unknown): ShuffleUsecaseNotOffered | null {
	if (!isObj(v) || typeof v.name !== "string" || typeof v.reason !== "string") return null
	return {
		name: v.name,
		group: str(v.group),
		type: optStr(v.type),
		last: optStr(v.last),
		name_cut: v.name_cut === true,
		group_cut: v.group_cut === true,
		type_cut: v.type_cut === true,
		last_cut: v.last_cut === true,
		code: str(v.code),
		reason: v.reason,
		suggested_template: starterId(v.suggested_template)
	}
}

/**
 * The answer read defensively: a template only with a `shuffle-usecase:` id, a name and a graph holding nodes and edges; a
 * `based_on` / `suggested_template` only when it is a starter's id (`template:`); malformed rows dropped; counts 0 when
 * absent. Null when the answer isn't an object. Pure.
 */
export function usecasesView(data: unknown): UsecasesView | null {
	if (!isObj(data)) return null
	const templates: ShuffleUsecaseTemplate[] = []
	for (const t of Array.isArray(data.templates) ? data.templates : []) {
		const parsed = template(t)
		if (parsed) templates.push(parsed)
	}
	const rows: ShuffleUsecaseNotOffered[] = []
	for (const n of Array.isArray(data.not_offered) ? data.not_offered : []) {
		const parsed = notOffered(n)
		if (parsed) rows.push(parsed)
	}
	const textLimits: Record<string, number> = {}
	if (isObj(data.text_limits)) {
		for (const [k, v] of Object.entries(data.text_limits)) {
			if (typeof v === "number" && Number.isFinite(v) && v > 0) textLimits[k] = v
		}
	}
	return {
		templates,
		notOffered: rows,
		listed: count(data.listed),
		dropped: count(data.dropped),
		duplicates: count(data.duplicates),
		truncated: data.truncated === true,
		cached: data.cached === true,
		note: str(data.note),
		checkedAt: optStr(data.checked_at),
		textLimits
	}
}

/** A tool category as CoPilot names it ("SIEM"); one it doesn't know is Shuffle's text as sent; none: "not given". */
export function kindLabel(v: string | null | undefined): string {
	if (typeof v !== "string" || !v) return NOT_GIVEN
	// an own key only: Shuffle's text is never matched against an inherited name ("constructor", "__proto__")
	const k = v.toLowerCase()
	return Object.hasOwn(KIND_LABELS, k) ? KIND_LABELS[k] : v
}

/** "SIEM → Cases": where a use-case starts and ends. */
export function kindPair(type: string | null | undefined, last: string | null | undefined): string {
	return `${kindLabel(type)} → ${kindLabel(last)}`
}

/** Where CoPilot cut a field: "Cut by CoPilot at N characters" (N from `text_limits`), else "Cut by CoPilot". */
export function cutNote(field: UsecaseField, limits: Readonly<Record<string, number>>): string {
	const n = limits[field]
	return typeof n === "number" && n > 0 ? `Cut by CoPilot at ${n} characters` : "Cut by CoPilot"
}

function plural(n: number, one: string, many: string): string {
	return n === 1 ? one : many
}

/** The lines under the list: what Shuffle listed, repeats, malformed ones, a cut list and the cache. `note` is apart. */
export function usecasesFooter(view: UsecasesView): string[] {
	const out = [`Shuffle listed ${view.listed} ${plural(view.listed, "use-case", "use-cases")}`]
	if (view.duplicates > 0) out.push(`${view.duplicates} repeated ${plural(view.duplicates, "use-case", "use-cases")} counted once`)
	if (view.dropped > 0) out.push(`${view.dropped} malformed ${plural(view.dropped, "use-case", "use-cases")} skipped`)
	if (view.truncated) {
		out.push(`Shuffle listed more than CoPilot reads: only the first ${USECASE_GROUPS_MAX} groups and ${USECASES_SCAN_MAX} use-cases were read`)
	}
	const read = readAtText(view)
	if (read) out.push(read)
	return out
}

/**
 * When the list was read, as a clock time (local) from the answer's `checked_at`, never a claim that goes stale while
 * the section stays open: "Read from Shuffle at 14:05", or for a cached answer "Read at 14:05 from CoPilot's copy of
 * Shuffle's list (kept 5 minutes)". "" for a fresh answer without a readable time. Pure.
 */
export function readAtText(view: Pick<UsecasesView, "cached" | "checkedAt">): string {
	const ms = isoMs(view.checkedAt)
	if (!Number.isFinite(ms)) return view.cached ? CACHED_TEXT : ""
	const d = new Date(ms)
	const at = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`
	return view.cached ? `Read at ${at} from CoPilot's copy of Shuffle's list (kept 5 minutes)` : `Read from Shuffle at ${at}`
}

/** "Covers 1 Shuffle use-case" / "Covers 3 Shuffle use-cases". */
export function coversText(n: number): string {
	return `Covers ${n} Shuffle ${plural(n, "use-case", "use-cases")}`
}

/**
 * Whether a use-case template matches the library's search (as the starter rows match it: lower case, anywhere): its
 * name, description or tags, or a use-case's name or group. An empty search matches everything. Pure.
 */
export function usecaseTemplateMatches(t: ShuffleUsecaseTemplate, search: string | null | undefined): boolean {
	const q = (search ?? "").trim().toLowerCase()
	if (!q) return true
	const has = (v: string | null | undefined) => typeof v === "string" && v.toLowerCase().includes(q)
	return has(t.name) || has(t.description) || (t.tags ?? []).some(has) || t.usecases.some(u => has(u.name) || has(u.group))
}

/** Whether a not-offered use-case matches the library's search: its name or group. Pure. */
export function notOfferedMatches(n: ShuffleUsecaseNotOffered, search: string | null | undefined): boolean {
	const q = (search ?? "").trim().toLowerCase()
	if (!q) return true
	return n.name.toLowerCase().includes(q) || n.group.toLowerCase().includes(q)
}

/** One category chip of a use-case template: its display name and whether this customer's Shuffle has no tool for it. */
export interface UsecaseCategoryChip {
	name: string
	display: string
	missing: boolean
}

/**
 * A template's category chips, the missing ones marked as SH10 marks a library row (the server's
 * `shuffle_missing_categories`, else the customer's catalogue already read), plus the lines saying which tool each one needs. Pure.
 */
export function usecaseChips(t: ShuffleUsecaseTemplate, live: readonly ShuffleCategory[] | null): { chips: UsecaseCategoryChip[]; missingTools: string[] } {
	const missing = new Set(libraryMissingCategories(t, live))
	const seen = new Set<string>()
	const chips: UsecaseCategoryChip[] = []
	for (const name of t.requires_shuffle_categories ?? []) {
		if (!name || seen.has(name)) continue
		seen.add(name)
		chips.push({ name, display: categoryDisplay(name), missing: missing.has(name) })
	}
	return { chips, missingTools: libraryShuffleView(t, live)?.missingTools ?? [] }
}

/** A starter template's name, from the library listed (null when it isn't listed). */
export function starterName(id: string | null, templates: readonly Pick<PlaybookSummary, "id" | "name">[] | null | undefined): string | null {
	if (!id || !templates) return null
	return templates.find(t => t.id === id)?.name ?? null
}

// --- what a failed request means --------------------------------------------------------------------------------------

export type UsecasesFailureKind = Exclude<BrowseFailureKind, "cursor_invalid" | "category"> | "unsupported"

export interface UsecasesFailure {
	kind: UsecasesFailureKind
	message: string
	/** Offered Try again. */
	retryable: boolean
	/** How long before a retry can get another answer (a rate limit's wait, or the server's memory); null: at once. */
	holdSeconds: number | null
	/** The section has nothing to offer for this customer (a shared org, no Shuffle): said calmly, never retried. */
	blocks: boolean
}

/**
 * What a failed use-cases request means. The text is always the body's `message` first (else `detail`, a timeout's own
 * words, or the code's fixed text). The route's own codes: no use-case list and a list too large, retryable after the
 * server's 30 s memory. Everything else as the datastore browse reads it: a shared org SB-1D's text and no Shuffle block
 * the section with no retry; a customer refusal no retry; an unconfirmed org retryable at once (SB-14D: never
 * remembered by the server); a rate limit waits `retry_after_seconds` (else Retry-After, else 30 s); `shuffle_failed`
 * retryable after the server's 30 s memory; any other failure (a timeout, the network) retryable at once. Pure.
 */
export function usecasesFailure(err: unknown): UsecasesFailure {
	const response = isObj(err) && isObj(err.response) ? err.response : null
	const data = response && isObj(response.data) ? response.data : null
	const code = data && typeof data.code === "string" ? data.code : ""
	if (code === USECASES_CODES.unsupported) {
		return { kind: "unsupported", message: sourceErrorText(err, USECASES_UNSUPPORTED), retryable: true, holdSeconds: REMEMBERED_SECONDS, blocks: false }
	}
	if (code === USECASES_CODES.tooLarge) {
		return { kind: "too_large", message: sourceErrorText(err, USECASES_TOO_LARGE), retryable: true, holdSeconds: REMEMBERED_SECONDS, blocks: false }
	}
	const f = browseFailure(err)
	if (f.kind === "shared" || f.kind === "no_shuffle") return { kind: f.kind, message: f.message, retryable: false, holdSeconds: null, blocks: true }
	if (f.kind === "customer") return { kind: "customer", message: sourceErrorText(err, USECASES_FAILED_TEXT), retryable: false, holdSeconds: null, blocks: false }
	if (f.kind === "rate_limited") {
		return { kind: "rate_limited", message: sourceErrorText(err, USECASES_RATE_LIMITED), retryable: true, holdSeconds: f.retryAfterSeconds, blocks: false }
	}
	if (f.kind === "unconfirmed") return { kind: "unconfirmed", message: f.message, retryable: true, holdSeconds: null, blocks: false }
	return {
		kind: "failed",
		message: sourceErrorText(err, USECASES_FAILED_TEXT),
		retryable: true,
		holdSeconds: code === USECASES_CODES.failed ? REMEMBERED_SECONDS : null,
		blocks: false
	}
}

// --- the answers read, kept per builder and customer for the session ---------------------------------------------------

/** What the section holds for one customer: the list read, the block that hides it, or the last failure and its wait. */
export interface UsecasesEntry {
	view?: UsecasesView
	blocked?: { kind: UsecasesFailureKind; text: string }
	failure?: UsecasesFailure
	/** When (epoch ms) a retry can get another answer. */
	retryAt?: number
}

const caches = new WeakMap<object, Map<string, UsecasesEntry>>()

/** The use-case answers read so far for one builder (its catalogue handle), by customer: kept for the session. */
export function usecaseCache(owner: object): Map<string, UsecasesEntry> {
	let m = caches.get(owner)
	if (!m) {
		m = new Map()
		caches.set(owner, m)
	}
	return m
}
