// The shape of a block's result, as pure functions (no Vue, no DOM): which lists it holds, the table
// a list makes (every row, the union of every row's keys), datapaths, search and comparison. The
// result viewer (ResultViewer, ResultTable, JsonTree) reads everything through here, so nothing is
// cut: every row, column and value stays reachable, and nested values read as "{6 keys}" chips.
// When a block itself cut a list it says so (R46's `data.truncated`), and that note replaces the
// reportedTotal inference for the list it names.
import type { TruncatedNote } from "@/types/playbooks.d"
import { compactValue, own } from "./blockView"
import { hasHiddenChars, visibleText } from "./untrustedText"

export type PathPart = string | number
export type ValueType = "string" | "number" | "boolean" | "null" | "object" | "list"

/** Items (array entries or object keys) a tree container or table shows before "Show next". */
export const PAGE_SIZE = 200

/** List fields offered first, in this order; any other list of records follows in document order. */
export const PREFERRED_LIST_FIELDS = ["events", "packages", "vulnerabilities", "policies", "results", "responses", "iocs", "cases", "comments", "items"]

/** The deepest list `listFields` finds: data.x, data.a.x and data.a.b.x. */
const LIST_MAX_PARTS = 3

export function isRecord(x: unknown): x is Record<string, unknown> {
	return !!x && typeof x === "object" && !Array.isArray(x)
}

/** The value's JSON type, in the vocabulary of the datapath picker's type pills. */
export function typeOf(v: unknown): ValueType {
	if (v === null || v === undefined) return "null"
	if (Array.isArray(v)) return "list"
	if (typeof v === "object") return "object"
	if (typeof v === "number" || typeof v === "bigint") return "number"
	if (typeof v === "boolean") return "boolean"
	return "string"
}

/** A path as a stable key (a JSON array): two different paths never share one. */
export function pathKey(parts: readonly PathPart[]): string {
	return JSON.stringify(parts)
}

/** A path as the engine reads it: parts joined by ".", list indices as numbers ("events.0.agent_name"). */
export function datapathOf(parts: readonly PathPart[]): string {
	return parts.map(String).join(".")
}

/** A datapath with its block, as a binding names it ("event_search_1:events.0.agent_name"). */
export function qualifiedDatapath(label: string, parts: readonly PathPart[]): string {
	return `${label}:${datapathOf(parts)}`
}

/**
 * Whether the engine can follow this path: it splits a datapath on ".", so a key that contains "."
 * cannot be named, and a path of one empty key reads as the whole output.
 */
export function isReachable(parts: readonly PathPart[]): boolean {
	if (parts.length === 1 && parts[0] === "") return false
	return !parts.some(p => typeof p === "string" && p.includes("."))
}

/** The value at a path: own properties and in-range indices only; undefined when it is not there. */
export function valueAt(data: unknown, parts: readonly PathPart[]): unknown {
	let cur: unknown = data
	for (const p of parts) {
		if (Array.isArray(cur)) {
			const i = typeof p === "number" ? p : /^\d+$/.test(p) ? Number(p) : Number.NaN
			if (!Number.isInteger(i) || i < 0 || i >= cur.length) return undefined
			cur = cur[i]
		} else if (isRecord(cur)) {
			cur = own(cur, String(p))
		} else {
			return undefined
		}
	}
	return cur
}

const COUNT_FORMAT = new Intl.NumberFormat("en-US")

/** A count with thousands separators, the same in every locale ("1,284"). */
export function formatCount(n: number): string {
	return COUNT_FORMAT.format(n)
}

function plural(n: number, one: string, many: string): string {
	return `${formatCount(n)} ${n === 1 ? one : many}`
}

/** A container's chip: "{6 keys}", "{1 key}", "[1,284 items]", "[1 item]", "[0 items]". */
export function countLabel(v: unknown): string {
	if (Array.isArray(v)) return `[${plural(v.length, "item", "items")}]`
	if (isRecord(v)) return `{${plural(Object.keys(v).length, "key", "keys")}}`
	return ""
}

/** A key as shown: quoted when it is empty or starts or ends with whitespace, so it can be seen. */
export function keyText(k: PathPart): string {
	if (typeof k === "number") return String(k)
	return k === "" || k !== k.trim() ? JSON.stringify(k) : k
}

// --- lists and tables ------------------------------------------------------------------------------

export interface ListField {
	parts: PathPart[]
	/** pathKey(parts): the field's identity in the viewer. */
	key: string
	/** The datapath, or "(output)" when the whole output is the list. */
	label: string
	/** Every item in the list, records or not. */
	count: number
	depth: number
}

function preferredRank(parts: PathPart[]): number {
	const last = parts[parts.length - 1]
	const i = typeof last === "string" ? PREFERRED_LIST_FIELDS.indexOf(last) : -1
	return i < 0 ? PREFERRED_LIST_FIELDS.length : i
}

/**
 * Every list of records in a result, at depth 0–2 (data.x, data.a.x, data.a.b.x; or the whole output
 * when it is a list), with its full count. Lists inside list items are not separate tables: they are
 * nested cells of their row.
 */
export function listFields(data: unknown): ListField[] {
	const out: ListField[] = []
	if (Array.isArray(data)) {
		if (data.some(isRecord)) out.push({ parts: [], key: pathKey([]), label: "(output)", count: data.length, depth: 0 })
		return out
	}
	if (!isRecord(data)) return out
	const queue: { value: Record<string, unknown>; parts: PathPart[] }[] = [{ value: data, parts: [] }]
	for (let q = 0; q < queue.length; q++) {
		const { value, parts } = queue[q]
		for (const k of Object.keys(value)) {
			const v = value[k]
			const child = [...parts, k]
			if (Array.isArray(v)) {
				if (v.some(isRecord)) {
					out.push({ parts: child, key: pathKey(child), label: datapathOf(child), count: v.length, depth: child.length - 1 })
				}
			} else if (isRecord(v) && child.length < LIST_MAX_PARTS) {
				queue.push({ value: v, parts: child })
			}
		}
	}
	return out
		.map((f, i) => ({ f, i, rank: preferredRank(f.parts) }))
		.sort((a, b) => a.rank - b.rank || a.i - b.i)
		.map(x => x.f)
}

export interface TableRow {
	/** The item's index in the list: its datapath index, and the table's row key. */
	i: number
	/** The item when it is a record, else null. */
	rec: Record<string, unknown> | null
	raw: unknown
}

export interface TableModel {
	/** The union of every record's keys, in first-seen order. */
	columns: string[]
	/** One row per list item, records or not. */
	rows: TableRow[]
	/** Whether any item is not a record: it is shown in an "(item)" column. */
	itemColumn: boolean
}

/** The union of keys across all rows, in first-seen order. */
export function columnsOf(rows: readonly unknown[]): string[] {
	const seen = new Set<string>()
	for (const r of rows) {
		if (isRecord(r)) {
			for (const k of Object.keys(r)) seen.add(k)
		}
	}
	return [...seen]
}

/** A list as a table: every item a row (wrapped, so a record's own keys are never read as table options). */
export function tableModel(list: unknown): TableModel {
	if (!Array.isArray(list)) return { columns: [], rows: [], itemColumn: false }
	const rows: TableRow[] = list.map((raw, i) => ({ i, rec: isRecord(raw) ? raw : null, raw }))
	return { columns: columnsOf(list), rows, itemColumn: rows.some(r => !r.rec) }
}

/** A cell's value: the record's own property, or (column null) the item itself when it is not a record. */
export function cellValue(row: TableRow, col: string | null): unknown {
	if (col === null) return row.rec ? undefined : row.raw
	return row.rec ? own(row.rec, col) : undefined
}

/** A cell as full text: strings as they are, null as "null", containers as compact JSON. */
export function cellText(v: unknown): string {
	if (v === undefined) return ""
	if (v === null) return "null"
	if (typeof v === "string") return v
	if (typeof v === "number" || typeof v === "boolean" || typeof v === "bigint") return String(v)
	return compactValue(v)
}

function isBlank(v: unknown): boolean {
	return v === undefined || v === null || v === ""
}

/** Ascending order of two non-blank cells: numbers numerically, false before true, else text. */
export function compareValues(a: unknown, b: unknown): number {
	if (typeof a === "number" && typeof b === "number") return a - b
	if (typeof a === "boolean" && typeof b === "boolean") return Number(a) - Number(b)
	return cellText(a).localeCompare(cellText(b), "en", { numeric: true, sensitivity: "base" })
}

export type SortOrder = "ascend" | "descend" | false
/** Sort by the row's index (its original order) rather than a cell. */
export const BY_INDEX: unique symbol = Symbol("index")

/**
 * Rows sorted by a column (null: the item column), stable; blank cells (missing, null, "") last in
 * both directions. BY_INDEX, or no order, gives the list's own order.
 */
export function sortRows(rows: readonly TableRow[], col: string | null | typeof BY_INDEX, order: SortOrder): TableRow[] {
	if (!order || col === BY_INDEX) {
		const dir = order === "descend" && col === BY_INDEX ? -1 : 1
		return [...rows].sort((a, b) => (a.i - b.i) * dir)
	}
	const dir = order === "descend" ? -1 : 1
	const decorated = rows.map((row, pos) => ({ row, pos, v: cellValue(row, col) }))
	decorated.sort((a, b) => {
		const ab = isBlank(a.v)
		const bb = isBlank(b.v)
		if (ab !== bb) return ab ? 1 : -1
		if (!ab) {
			const c = compareValues(a.v, b.v)
			if (c) return c * dir
		}
		return a.pos - b.pos
	})
	return decorated.map(d => d.row)
}

export interface Matcher {
	test: (text: string) => boolean
	/** The text cut at each hit; the segments rejoin to the text. */
	segments: (text: string) => { text: string; hit: boolean }[]
}

function escapeRegExp(s: string): string {
	return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
}

/** A case-insensitive literal search; null for a blank query. One pattern tests and highlights. */
export function queryMatcher(q: string | null | undefined): Matcher | null {
	const query = (q ?? "").trim()
	if (!query) return null
	const source = escapeRegExp(query)
	const once = new RegExp(source, "iu")
	return {
		test: text => once.test(text),
		segments: text => {
			const out: { text: string; hit: boolean }[] = []
			let at = 0
			for (const m of text.matchAll(new RegExp(source, "giu"))) {
				const start = m.index ?? 0
				if (start > at) out.push({ text: text.substring(at, start), hit: false })
				out.push({ text: m[0], hit: true })
				at = start + m[0].length
			}
			if (at < text.length) out.push({ text: text.substring(at), hit: false })
			return out
		}
	}
}

/** Rows with a visible cell (as shown, hidden characters as markers) that matches. */
export function filterRows(rows: readonly TableRow[], visibleCols: readonly string[], itemColumn: boolean, matcher: Matcher | null): TableRow[] {
	if (!matcher) return [...rows]
	return rows.filter(row => {
		for (const c of visibleCols) {
			if (matcher.test(visibleText(cellText(cellValue(row, c))))) return true
		}
		return itemColumn && matcher.test(visibleText(cellText(cellValue(row, null))))
	})
}

/** "1,284 rows · 23 columns", or "37 of 1,284 rows · 12 of 23 columns" when filtered. */
export function tableCaption(shownRows: number, totalRows: number, shownCols: number, totalCols: number): string {
	const rows = shownRows === totalRows ? plural(totalRows, "row", "rows") : `${formatCount(shownRows)} of ${plural(totalRows, "row", "rows")}`
	const cols =
		shownCols === totalCols ? plural(totalCols, "column", "columns") : `${formatCount(shownCols)} of ${plural(totalCols, "column", "columns")}`
	return `${rows} · ${cols}`
}

export function columnsButtonLabel(shown: number, total: number): string {
	return shown === total ? `Columns (${formatCount(total)})` : `Columns (${formatCount(shown)} of ${formatCount(total)})`
}

/** The block's own `total` / `count` beside a list, when it reports more items than the list holds. */
export function reportedTotal(data: unknown, field: Pick<ListField, "parts" | "count">): { key: string; value: number } | null {
	if (!field.parts.length) return null
	const parent = valueAt(data, field.parts.slice(0, -1)) // rb-allow-slice: the list's parent path
	if (!isRecord(parent)) return null
	for (const key of ["total", "count"]) {
		const v = own(parent, key)
		if (typeof v === "number" && Number.isFinite(v) && v > field.count) return { key, value: v }
	}
	return null
}

function isWhole(v: unknown): v is number {
	return typeof v === "number" && Number.isSafeInteger(v) && v >= 0
}

/**
 * R46: a block's own note that it cut a list, `{field, kept, total}`. Null for anything else, the
 * comment write-backs' boolean `truncated` included (the comment was cut, not a list).
 */
export function truncationNote(data: unknown): TruncatedNote | null {
	if (!isRecord(data)) return null
	const t = own(data, "truncated")
	if (!isRecord(t)) return null
	const field = own(t, "field")
	const kept = own(t, "kept")
	const total = own(t, "total")
	if (typeof field !== "string" || !field || !isWhole(kept) || !isWhole(total) || total <= kept) return null
	return { field, kept, total }
}

/**
 * A for-each's output: `items` (each item's data) beside `results` (each item's status row), both built from
 * the items that ran, so a cut of `items` cuts `results` in step. Same test as the executor's (`results` and
 * `count`), plus both lists.
 */
export function isForEachShape(data: unknown): boolean {
	return isRecord(data) && Array.isArray(own(data, "items")) && Array.isArray(own(data, "results")) && own(data, "count") !== undefined
}

/**
 * The note when `parts` is exactly the top-level list it names (never a nested list of the same name). Given
 * the block's data, a for-each's note on `items` also covers its `results`, cut in step.
 */
export function noteForPath(note: TruncatedNote | null, parts: readonly PathPart[], data?: unknown): TruncatedNote | null {
	if (!note || parts.length !== 1) return null
	if (parts[0] === note.field) return note
	return note.field === "items" && parts[0] === "results" && isForEachShape(data) ? note : null
}

/**
 * The note's text for the list at `parts` holding `shown` entries. A for-each's `results` may carry one more
 * row than ran (the cap's note), so it says what the block kept, never a mismatch.
 */
export function listNoteText(note: TruncatedNote, parts: readonly PathPart[], shown: number): string {
	return parts.length === 1 && parts[0] === note.field ? truncationText(note, shown) : truncationText(note)
}

/** "Showing 100 of 412 results"; when the list on screen holds another count than `kept`, it says so. */
export function truncationText(note: TruncatedNote, shown: number = note.kept): string {
	const name = visibleText(keyText(note.field))
	return shown === note.kept
		? `Showing ${formatCount(note.kept)} of ${formatCount(note.total)} ${name}`
		: `The block kept ${formatCount(note.kept)} of ${formatCount(note.total)} ${name}; this list holds ${formatCount(shown)}`
}

// --- RB-29D: a result cut to its stored size ---------------------------------------------------

/**
 * Mirrors result_bounds.py `RESULT_CUT_NOTE`: shown only when a cut result's own note is missing (the server's
 * note, such as its unstorable one, is shown as sent).
 */
export const RESULT_CUT_NOTE = "Part of this result was left out to keep the stored result under its size limit"

/** RB-29's `result_cut` marker, read without trusting its shape. */
export interface ResultCut {
	/** The server's fixed note, else RESULT_CUT_NOTE. */
	note: string
	/** The limit the result was cut to, in bytes; null when it isn't a whole number above 0. */
	limitBytes: number | null
	/** The limit in human units ("2 MB", "64 KB"), or "" without one. */
	limitText: string
	/** How many values were shortened or left out; null when it isn't a whole number. */
	shortened: number | null
	/** A for-each's `items` list cut for size (`{field, kept, of}`), when the marker names one. */
	list: { field: string; kept: number; of: number } | null
}

/** A byte count in binary units, as the builder's other limits read: 2097152 → "2 MB", 65536 → "64 KB", 1500 → "1,500 bytes". */
export function byteLimitText(n: number): string {
	if (n > 0 && n % 1048576 === 0) return `${formatCount(n / 1048576)} MB`
	if (n > 0 && n % 1024 === 0) return `${formatCount(n / 1024)} KB`
	return `${formatCount(n)} ${n === 1 ? "byte" : "bytes"}`
}

/** RB-29: the `result_cut` marker of a stored block result, else null. Never cuts anything itself. */
export function resultCutOf(data: unknown): ResultCut | null {
	if (!isRecord(data)) return null
	const c = own(data, "result_cut")
	if (!isRecord(c)) return null
	const rawNote = own(c, "note")
	const note = typeof rawNote === "string" && rawNote.trim() ? rawNote : RESULT_CUT_NOTE
	const limit = own(c, "limit_bytes")
	const limitBytes = isWhole(limit) && limit > 0 ? limit : null
	const short = own(c, "shortened")
	const shortened = isWhole(short) ? short : null
	const field = own(c, "field")
	const kept = own(c, "kept")
	const of = own(c, "of")
	const list = typeof field === "string" && field && isWhole(kept) && isWhole(of) && kept < of ? { field, kept, of } : null
	return { note, limitBytes, limitText: limitBytes === null ? "" : byteLimitText(limitBytes), shortened, list }
}

/** The marker's list cut when `parts` is exactly the top-level list it names, else null. */
export function listCutFor(cut: ResultCut | null, parts: readonly PathPart[]): ResultCut["list"] {
	if (!cut?.list || parts.length !== 1 || parts[0] !== cut.list.field) return null
	return cut.list
}

/** "37 of 200 items kept within the stored result's 2 MB size limit"; without a limit it names no size. */
export function listCutText(list: NonNullable<ResultCut["list"]>, limitText: string): string {
	const name = visibleText(keyText(list.field))
	const limit = limitText ? `${limitText} size limit` : "size limit"
	return `${formatCount(list.kept)} of ${formatCount(list.of)} ${name} kept within the stored result's ${limit}`
}

/** A for-each's items that were each cut to their own limit (RB-29's 64 KiB per item), else null. */
export function itemsCutOf(data: unknown): { count: number; total: number; limitText: string } | null {
	if (!isRecord(data) || !isForEachShape(data)) return null
	const items = own(data, "items") as unknown[]
	let count = 0
	let limitText = ""
	for (const item of items) {
		if (!isRecord(item)) continue
		const cut = resultCutOf(item)
		if (!cut) continue
		count++
		if (!limitText) limitText = cut.limitText
	}
	return count ? { count, total: items.length, limitText } : null
}

function itemsCutText(items: { count: number; total: number; limitText: string }): string {
	const limit = items.limitText ? `their ${items.limitText} size limit` : "their size limit"
	return `${formatCount(items.count)} of ${formatCount(items.total)} ${items.total === 1 ? "item was" : "items were"} each cut to ${limit}`
}

/**
 * How many values a cut shortened or left out, as the details say it. The server counts the list it cut for size as one
 * of them: a list the marker names (a for-each's `items`) has its own sentence, so it is taken out of the count; a
 * single result's list carries D21's restamped note instead, which may or may not be the one counted, so the count then
 * says "values or lists". "" when nothing is left to count.
 */
function shortenedText(cut: ResultCut, data: unknown): string {
	if (cut.shortened === null) return ""
	const n = cut.list ? cut.shortened - 1 : cut.shortened
	if (n <= 0) return ""
	const lists = !cut.list && !isForEachShape(data) && truncationNote(data) !== null
	const one = lists ? "value or list" : "value"
	const many = lists ? "values or lists" : "values"
	return `${formatCount(n)} ${n === 1 ? one : many} shortened or left out`
}

/** A note as a sentence: the server's text as sent, with a full stop added when it ends without one. */
export function noteSentence(note: string): string {
	const t = note.trimEnd()
	return /[.!?]$/.test(t) ? t : `${t}.`
}

/** The details beside a cut result's note, one sentence each (no trailing stop): the limit, how much, the list, the items. */
export function resultCutDetails(data: unknown): string[] {
	const out: string[] = []
	const cut = resultCutOf(data)
	if (cut) {
		if (cut.limitText) out.push(`The limit is ${cut.limitText}`)
		const shortened = shortenedText(cut, data)
		if (shortened) out.push(shortened)
		if (cut.list) out.push(listCutText(cut.list, cut.limitText))
	}
	const items = itemsCutOf(data)
	if (items) out.push(itemsCutText(items))
	return out
}

/**
 * The block card's one line for a cut result: its note and limit, and the items cut; "" when nothing was cut. The note
 * is the server's text as sent: show it through visibleText.
 */
export function resultCutLine(data: unknown): string {
	const parts: string[] = []
	const cut = resultCutOf(data)
	if (cut) {
		const note = cut.note.trimEnd().replace(/\.$/, "")
		parts.push(cut.limitText ? `${note} (${cut.limitText} limit).` : `${note}.`)
	}
	const items = itemsCutOf(data)
	if (items) parts.push(`${itemsCutText(items)}.`)
	return parts.join(" ")
}

// --- tree helpers ----------------------------------------------------------------------------------

export interface PathEntry {
	/** The path with list indices as 0 (a template for any item). */
	parts: PathPart[]
	path: string
	/** How a picker shows it: lists as "name[]". */
	display: string
	type: ValueType
	/** A list's full length. */
	count?: number
	/** The path inside the nearest enclosing list's item, for For each bindings. */
	itemPath?: string
	reachable: boolean
	depth: number
}

/** A record standing for every record in a list: the union of their keys, each with its first value. */
function mergedRecord(list: readonly unknown[]): Record<string, unknown> | null {
	let merged: Record<string, unknown> | null = null
	for (const r of list) {
		if (!isRecord(r)) continue
		merged ??= Object.create(null) as Record<string, unknown> // a "__proto__" key stays a key
		for (const k of Object.keys(r)) {
			if (!Object.hasOwn(merged, k)) merged[k] = r[k]
		}
	}
	return merged
}

/**
 * Every datapath in a result, to `maxDepth` keys deep, in document order. A list shows as "name[]"
 * with its count, and the union of its records' keys as "name[].key" (path "name.0.key").
 */
export function discoverPaths(data: unknown, maxDepth = 6): PathEntry[] {
	const out: PathEntry[] = []
	interface Frame {
		value: unknown
		parts: PathPart[]
		display: string
		itemParts: PathPart[] | null
		depth: number
	}
	const children = (f: Frame): Frame[] => {
		if (f.depth >= maxDepth) return []
		const v = f.value
		if (Array.isArray(v)) {
			const merged = mergedRecord(v)
			if (!merged) return []
			const base = `${f.display}[]`
			return Object.keys(merged).map(k => ({
				value: merged[k],
				parts: [...f.parts, 0, k],
				display: `${base}.${k}`,
				itemParts: [k],
				depth: f.depth + 1
			}))
		}
		if (isRecord(v)) {
			return Object.keys(v).map(k => ({
				value: v[k],
				parts: [...f.parts, k],
				display: f.display ? `${f.display}.${k}` : k,
				itemParts: f.itemParts ? [...f.itemParts, k] : null,
				depth: f.depth + 1
			}))
		}
		return []
	}
	const stack: Frame[] = children({ value: data, parts: [], display: "", itemParts: null, depth: 0 }).reverse()
	while (stack.length) {
		const f = stack.pop() as Frame
		const type = typeOf(f.value)
		const entry: PathEntry = {
			parts: f.parts,
			path: datapathOf(f.parts),
			display: type === "list" ? `${f.display}[]` : f.display,
			type,
			reachable: isReachable(f.parts),
			depth: f.depth
		}
		if (Array.isArray(f.value)) entry.count = f.value.length
		if (f.itemParts) entry.itemPath = datapathOf(f.itemParts)
		out.push(entry)
		stack.push(...children(f).reverse())
	}
	return out
}

export interface SearchMatch {
	parts: PathPart[]
	/** The child's ordinal inside each enclosing container (key order, or index). */
	positions: number[]
	part: "key" | "value"
}

/** How a scalar reads in the tree, for search: null as "null"; containers are not text. */
function scalarText(v: unknown): string | null {
	if (v === null) return "null"
	if (v === undefined || typeof v === "object") return null
	return visibleText(String(v))
}

/**
 * Every key and scalar value the matcher finds, in the order the tree renders them (keys in object
 * order, items in index order). Keys and values are read as shown (hidden characters as markers);
 * array indices are never matched.
 */
export function searchMatches(data: unknown, matcher: Matcher): SearchMatch[] {
	const out: SearchMatch[] = []
	interface Frame {
		value: unknown
		parts: PathPart[]
		positions: number[]
		key: string | null
	}
	const stack: Frame[] = [{ value: data, parts: [], positions: [], key: null }]
	while (stack.length) {
		const f = stack.pop() as Frame
		if (f.key !== null && matcher.test(visibleText(f.key))) out.push({ parts: f.parts, positions: f.positions, part: "key" })
		const v = f.value
		if (Array.isArray(v)) {
			for (let i = v.length - 1; i >= 0; i--) stack.push({ value: v[i], parts: [...f.parts, i], positions: [...f.positions, i], key: null })
		} else if (isRecord(v)) {
			const keys = Object.keys(v)
			for (let j = keys.length - 1; j >= 0; j--) {
				stack.push({ value: v[keys[j]], parts: [...f.parts, keys[j]], positions: [...f.positions, j], key: keys[j] })
			}
		} else {
			const text = scalarText(v)
			if (text !== null && matcher.test(text)) out.push({ parts: f.parts, positions: f.positions, part: "value" })
		}
	}
	return out
}

/** The pathKeys of every container above a path, root first. */
export function ancestorKeys(parts: readonly PathPart[]): string[] {
	const out: string[] = []
	for (let i = 0; i < parts.length; i++) out.push(pathKey(parts.slice(0, i))) // rb-allow-slice: path prefix
	return out
}

/** How many items a container must show for the item at `pos` to be on screen. */
export function pageToInclude(pos: number): number {
	return (Math.floor(pos / PAGE_SIZE) + 1) * PAGE_SIZE
}

// --- whole results ---------------------------------------------------------------------------------

/** Keys and string values that hold a hidden or direction-changing character. */
export function hiddenCount(data: unknown): number {
	let n = 0
	const stack: unknown[] = [data]
	while (stack.length) {
		const v = stack.pop()
		if (typeof v === "string") {
			if (hasHiddenChars(v)) n++
		} else if (Array.isArray(v)) {
			for (const x of v) stack.push(x)
		} else if (isRecord(v)) {
			for (const k of Object.keys(v)) {
				if (hasHiddenChars(k)) n++
				stack.push(v[k])
			}
		}
	}
	return n
}

function deepEqual(a: unknown, b: unknown): boolean {
	const stack: [unknown, unknown][] = [[a, b]]
	while (stack.length) {
		const [x, y] = stack.pop() as [unknown, unknown]
		if (Object.is(x, y)) continue
		if (Array.isArray(x)) {
			if (!Array.isArray(y) || x.length !== y.length) return false
			for (let i = 0; i < x.length; i++) stack.push([x[i], y[i]])
		} else if (isRecord(x)) {
			if (!isRecord(y)) return false
			const kx = Object.keys(x)
			if (kx.length !== Object.keys(y).length) return false
			for (const k of kx) {
				if (!Object.hasOwn(y, k)) return false
				stack.push([x[k], y[k]])
			}
		} else {
			return false
		}
	}
	return true
}

export interface ResultLike {
	status?: string
	summary?: string | null
	error?: string | null
	decided_by?: string | null
	started_at?: string | null
	finished_at?: string | null
	data?: unknown
}

/** Whether two polls of a block carry the same result, so the viewer keeps its state between them. */
export function sameResult(a: ResultLike | null | undefined, b: ResultLike | null | undefined): boolean {
	if (!a || !b) return a === b
	const fields = ["status", "summary", "error", "decided_by", "started_at", "finished_at"] as const
	if (fields.some(f => (a[f] ?? null) !== (b[f] ?? null))) return false
	return deepEqual(a.data, b.data)
}

/** A whole result as indented JSON. */
export function pretty(data: unknown): string {
	try {
		const s = JSON.stringify(data, null, 2)
		return s === undefined ? String(data) : s
	} catch {
		return String(data)
	}
}
