// What a block ran with (R21, debugger step 1), pure so a spec pins it without mounting: the run status gives each
// node `resolved_inputs` ({name: value}, redacted and capped at 4 KB server-side: a capped value is
// {truncated: true, preview, bytes}), `input_sources` ({name: {kind, entity_type?, node?, path?, untrusted}}) and
// `duration_ms` (with `duration_precision`, both now declared on PlaybookNodeRun). The inputs are read from `unknown`,
// defensively: an older run (or backend) has none of them and the result panel shows nothing new. RB-19: durations are
// formatted only by blockView.durationText (with nodeDurationPrecision), never here.
import { own } from "./blockView"

export type InputSourceKind = "literal" | "entity" | "node" | "item"

/** Where one input's value came from, as the server recorded it. */
export interface InputSource {
	kind: InputSourceKind
	entity_type?: string
	node?: string
	path?: string
	untrusted: boolean
	/** CF-8: the binding was optional; kept only when exactly true. */
	optional?: boolean
	/** CF-8: the input read its default because the source block didn't run; kept only when exactly true. */
	default_used?: boolean
}

/** A value the server cut at its 4 KB cap: the first characters of the redacted text and the whole value's size. */
export interface CappedValue {
	truncated: true
	preview: string
	bytes: number | null
}

/** One row of a block's "Inputs" section, all text (the template binds it with visibleText, never as HTML). */
export interface InputRowView {
	name: string
	/** The value as text, whole (a capped value: its preview). */
	value: string
	/** "(cut · whole value is N bytes)" for a capped value, else ''. */
	cut: string
	/** The provenance chip: "Literal", "Alert entity: ip", "← block.path", "item.path"; '' when unrecorded. */
	chip: string
	kind: InputSourceKind | null
	untrusted: boolean
	/** CF-8: the binding was optional when the block ran, as the server recorded it (never the canvas's binding). */
	optional: boolean
	/** CF-8: the block ran on this input's default (the source block didn't run). */
	defaultUsed: boolean
}

const KINDS: readonly InputSourceKind[] = ["literal", "entity", "node", "item"]

function isRecord(v: unknown): v is Record<string, unknown> {
	return v !== null && typeof v === "object" && !Array.isArray(v)
}

function field(result: unknown, key: string): unknown {
	return isRecord(result) ? own(result, key) : undefined
}

function str(v: unknown): string | undefined {
	return typeof v === "string" ? v : undefined
}

/** The node's `resolved_inputs` as a plain record, or null when absent or not an object. */
export function resolvedInputsOf(result: unknown): Record<string, unknown> | null {
	const v = field(result, "resolved_inputs")
	return isRecord(v) ? v : null
}

/** The node's `input_sources`, each entry checked (an unknown kind or a non-object entry is dropped). */
export function inputSourcesOf(result: unknown): Record<string, InputSource> {
	const v = field(result, "input_sources")
	const out: Record<string, InputSource> = {}
	if (!isRecord(v)) return out
	for (const [name, raw] of Object.entries(v)) {
		if (!isRecord(raw)) continue
		const kind = KINDS.find(k => k === raw.kind)
		if (!kind) continue
		const src: InputSource = {
			kind,
			entity_type: str(raw.entity_type),
			node: str(raw.node),
			path: str(raw.path),
			untrusted: raw.untrusted === true
		}
		if (raw.optional === true) src.optional = true
		if (raw.default_used === true) src.default_used = true
		out[name] = src
	}
	return out
}

/**
 * CF-8: the inputs a block ran (or, in a dry run, would run) on their optional binding's default: every
 * `input_sources` entry with `default_used`, and the string entries of a dry run's `data.defaulted_inputs`; each
 * name once, sorted. Never inferred from statuses: only what the server recorded.
 */
export function defaultedInputsOf(result: unknown): string[] {
	const names = new Set<string>()
	for (const [name, src] of Object.entries(inputSourcesOf(result))) {
		if (src.default_used) names.add(name)
	}
	const data = field(result, "data")
	const listed = isRecord(data) ? own(data, "defaulted_inputs") : undefined
	if (Array.isArray(listed)) {
		for (const n of listed) {
			if (typeof n === "string") names.add(n)
		}
	}
	return [...names].sort()
}

/** A capped value ({truncated: true, preview: string, bytes}), else null. */
export function cappedValue(v: unknown): CappedValue | null {
	if (!isRecord(v) || v.truncated !== true || typeof v.preview !== "string") return null
	const bytes = typeof v.bytes === "number" && Number.isFinite(v.bytes) && v.bytes >= 0 ? v.bytes : null
	return { truncated: true, preview: v.preview, bytes }
}

/** A value as text, whole: a string as it is, anything else as JSON; a capped value is its preview plus a cut note. */
export function inputValueText(v: unknown): { value: string; cut: string } {
	const capped = cappedValue(v)
	if (capped) {
		const cut = capped.bytes == null ? "(cut)" : `(cut · whole value is ${capped.bytes.toLocaleString("en-US")} bytes)`
		return { value: capped.preview, cut }
	}
	if (typeof v === "string") return { value: v, cut: "" }
	if (v === undefined) return { value: "", cut: "" }
	try {
		return { value: JSON.stringify(v) ?? String(v), cut: "" }
	} catch {
		return { value: String(v), cut: "" }
	}
}

/** The provenance chip's text; an upstream block reads by its label (`labels`), else its node id. */
export function sourceChip(src: InputSource | null | undefined, labels: Readonly<Record<string, string>> = {}): string {
	if (!src) return ""
	if (src.kind === "literal") return "Literal"
	if (src.kind === "entity") return src.entity_type ? `Alert entity: ${src.entity_type}` : "Alert entity"
	if (src.kind === "item") return src.path ? `item.${src.path}` : "item"
	const node = src.node ?? ""
	const name = (node && own(labels, node)) || node || "an upstream block"
	return src.path ? `← ${name}.${src.path}` : `← ${name}`
}

/**
 * One row per resolved input, in the server's order; [] when the node recorded none (an older run). CF-8: `optional`
 * and `defaultUsed` are only what the server recorded for this run, never the canvas's (editable) binding: a default
 * the run read is already the row's value.
 */
export function inputRowsOf(result: unknown, labels: Readonly<Record<string, string>> = {}): InputRowView[] {
	const resolved = resolvedInputsOf(result)
	if (!resolved) return []
	const sources = inputSourcesOf(result)
	const defaulted = new Set(defaultedInputsOf(result))
	return Object.entries(resolved).map(([name, raw]) => {
		const src = own(sources, name) ?? null
		const { value, cut } = inputValueText(raw)
		const row: InputRowView = {
			name,
			value,
			cut,
			chip: sourceChip(src, labels),
			kind: src?.kind ?? null,
			untrusted: src?.untrusted === true,
			optional: src?.optional === true,
			defaultUsed: defaulted.has(name)
		}
		return row
	})
}

/** The node's `duration_ms` (a finite, non-negative number), else null. */
export function durationMsOf(result: unknown): number | null {
	const v = field(result, "duration_ms")
	return typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : null
}
