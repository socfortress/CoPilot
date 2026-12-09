// A pure TypeScript port of the engine's datapath resolution, so the datapath picker (D16) resolves a
// `{node, path}` binding exactly the way the backend will at run time. It MIRRORS, field for field:
//   - executor._path_into (walk a dotted path into dict/list data; a missing step → not found),
//   - executor._resolve_node_ref (the whole data, or a path into it, as a string),
//   - executor._scalar_str (None → "", bool → "true"/"false", dict/list → compact JSON, else str).
// Paths are dotted DICT KEYS and numeric LIST INDICES only — the engine never resolves a "*" segment, so
// the picker never writes one. A dict key is checked BEFORE a numeric index, so `{"0": …}` reads its key,
// not an index (the backend's `part in cur` is tried first). Pure: no Vue, no I/O, imports nothing from app.
import type { PlaybookOutputType } from "@/types/playbooks.d"

/** The value types the picker labels a leaf with: the backend's output types plus an explicit `null`. */
export type LeafType = PlaybookOutputType | "null"

/** A numeric list-index path segment: an optional minus and digits (the engine's int() parse, single-sign). */
export function isIndex(part: string): boolean {
	return /^-?\d+$/.test(part)
}

function isObject(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

/**
 * Walk a dotted path into dict/list data, mirroring executor `_path_into`. An empty path is the whole data.
 * At each step a dict KEY is taken first (the engine's `part in cur`), then a numeric LIST INDEX in range
 * (negative wraps from the end), else the walk stops. A genuine `null` leaf is found; a missing step is not.
 */
export function resolvePath(data: unknown, path: string): { found: boolean; value: unknown } {
	let cur: unknown = data
	if (!path) return { found: true, value: cur }
	for (const part of path.split(".")) {
		if (isObject(cur) && Object.hasOwn(cur, part)) {
			cur = cur[part]
		} else if (Array.isArray(cur) && isIndex(part)) {
			const n = Number.parseInt(part, 10)
			const at = n < 0 ? cur.length + n : n
			if (at < 0 || at >= cur.length) return { found: false, value: undefined }
			cur = cur[at]
		} else {
			return { found: false, value: undefined }
		}
	}
	return { found: true, value: cur }
}

/** One value as a string for a bound input — mirrors executor `_scalar_str`. */
export function scalarStr(value: unknown): string {
	if (value === null || value === undefined) return ""
	if (typeof value === "boolean") return value ? "true" : "false"
	if (typeof value === "string") return value
	if (typeof value === "number" || typeof value === "bigint") return String(value)
	try {
		const s = JSON.stringify(value)
		return s === undefined ? String(value) : s
	} catch {
		return String(value)
	}
}

/**
 * The string an engine `{node, path}` ref resolves to — mirrors executor `_resolve_node_ref`: the whole
 * data, or a dotted path into it, run through `scalarStr`; a missing step (or missing data) is "".
 * NOTE: `scalarStr` uses JavaScript's `JSON.stringify`, which is byte-identical to Python's compact
 * `json.dumps` only for ASCII, integer data (ensure_ascii / float formatting differ). This matters for
 * DISPLAY only — the stored binding carries the PATH, never the value.
 */
export function asText(data: unknown, path: string): string {
	const r = resolvePath(data, path)
	return r.found ? scalarStr(r.value) : ""
}

/** The value a path resolves to, or `undefined` when it does not resolve. */
export function pathInto(data: unknown, path: string): unknown {
	const r = resolvePath(data, path)
	return r.found ? r.value : undefined
}

/** Whether `path` resolves in `data`, and (when it does) the value it reaches, as a string. */
export function validate(data: unknown, path: string): { resolves: boolean; value: string } {
	const r = resolvePath(data, path)
	return { resolves: r.found, value: r.found ? scalarStr(r.value) : "" }
}

/** A value's leaf type: `list` for an array, `null` for null, `object` for a plain object, else the primitive. */
export function valueType(value: unknown): LeafType {
	if (value === null || value === undefined) return "null"
	if (Array.isArray(value)) return "list"
	if (typeof value === "boolean") return "boolean"
	if (typeof value === "number" || typeof value === "bigint") return "number"
	if (typeof value === "string") return "string"
	return "object"
}

/** An indicator kind the "Matching type only" filter checks observed values against. */
export type IndicatorKind = "ip" | "domain" | "hash" | "url" | "cve"

const INDICATOR_RE: Record<IndicatorKind, RegExp> = {
	ip: /^(?:\d{1,3}\.){3}\d{1,3}$|^(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}$/i,
	domain: /^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$/i,
	hash: /^(?:[a-f0-9]{32}|[a-f0-9]{40}|[a-f0-9]{64})$/i,
	url: /^https?:\/\/\S+$/i,
	cve: /^cve-\d{4}-\d{4,}$/i
}

/** Whether an observed value looks like an indicator of `kind` (a heuristic for the picker's type filter). */
export function matchesIndicator(value: unknown, kind: IndicatorKind): boolean {
	const s = (typeof value === "string" ? value : scalarStr(value)).trim()
	if (!s) return false
	return INDICATOR_RE[kind].test(s)
}
