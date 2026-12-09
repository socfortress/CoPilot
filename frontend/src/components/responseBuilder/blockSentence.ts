// DE-7: a logic block read as a sentence ("If vt_1 · last_analysis_stats.malicious is greater than “0”"), as pure
// functions (no Vue, no I/O). The card, the Configure header, the run timeline and the debugger all build their line
// here, so they never disagree. Words are fixed text; every operand (a run input, a block output, the current item, a
// typed value) is untrusted text the renderer puts in its own <bdi>, whole; an operator the builder has no label for
// is shown as its raw key, as code. Nothing is cut: `text` is every part joined, for search, the collapse and tests.
import type { InputRow, NodeDefLike } from "./blockView"
import type { RoutedEdge } from "./edgeRouting"
import type { PlaybookNodeInputDef } from "@/types/playbooks.d"
import { bindingText, compactValue, launchedInputs, own } from "./blockView"
import { normalizeBranch } from "./edgeRouting"
import { END_ID } from "./graphView"
import { knownOptionLabel } from "./labels"

export type OperandSource = "entity" | "block" | "item" | "literal" | "field" | "unset" | "missing"

export type SentencePart =
	| { kind: "word"; text: string }
	| { kind: "operand"; text: string; source: OperandSource; mono: boolean }
	| { kind: "code"; text: string }

export interface BlockSentence {
	type: string
	parts: SentencePart[]
	/** Every part's text joined: the whole sentence, for search, the "Show all" collapse and tests. */
	text: string
}

/** The block types read as a sentence. */
export const SENTENCE_TYPES: ReadonlySet<string> = new Set(["decision", "filter", "extract", "format", "merge", "join"])
/** Operators that compare nothing: the sentence has no "compare to" part. */
export const UNARY_OPERATORS: ReadonlySet<string> = new Set(["is_present", "is_empty"])

export const JOIN_SENTENCE = "Runs once every incoming branch has settled, if any reached it"
export const UNSET_OPERAND = "(not set)"
export const UNSET_CONDITION = "(condition not set)"
export const UNSET_KIND = "(kind not set)"
export const NO_FORMAT_VALUES = " (no values bound)"
/** A Decision branch with no block on it. */
export const BRANCH_EMPTY = "not connected"
export const BRANCH_HINT = "Drag from the True / False handle"
/** Format's slots ({{1}} … {{6}}), as nodes.py _FORMAT_SLOTS. */
export const FORMAT_SLOTS = 6

type Bindings = Readonly<Record<string, unknown>>
type InputLike = Pick<PlaybookNodeInputDef, "name"> & Partial<Pick<PlaybookNodeInputDef, "kind" | "required" | "options" | "option_labels">>

function word(text: string): SentencePart {
	return { kind: "word", text }
}

function isObject(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

function pathOf(v: unknown): string {
	if (v === null || v === undefined) return ""
	return typeof v === "string" ? v : compactValue(v)
}

function inputOf(def: Pick<NodeDefLike, "inputs">, name: string): InputLike {
	return (def.inputs || []).find(i => i.name === name) ?? { name }
}

/**
 * One operand as the sentence shows it: a run input as "input:<name>" (the card rows' form), a block output as "name · path", a missing block as
 * "missing block id · path", the current item as "current item · path", a typed value in quotes, an unset input as
 * "(not set)" (an unset input the block needs reads the same as one it can do without). Kinds and the known-input /
 * missing-block rules are bindingText's.
 */
export function operandPart(
	binding: unknown,
	labels: Readonly<Record<string, string>>,
	entities: Readonly<Record<string, string>>
): SentencePart {
	const view = bindingText(binding, { ...labels }, { ...entities }, { required: true })
	switch (view.kind) {
		case "entity":
			// the card rows' own form ("input:host"), so a run input never reads like a field name
			return { kind: "operand", text: view.text, source: "entity", mono: true }
		case "entity-unknown":
			return { kind: "operand", text: `unknown run input ${isObject(binding) ? pathOf(binding.entity) : view.text}`, source: "missing", mono: true }
		case "node":
		case "node-missing": {
			const id = isObject(binding) ? pathOf(binding.node) : ""
			const path = isObject(binding) ? pathOf(binding.path) : ""
			const name = view.kind === "node" ? (own(labels, id) ?? id) : `missing block ${id}`
			return { kind: "operand", text: path ? `${name} · ${path}` : name, source: view.kind === "node" ? "block" : "missing", mono: true }
		}
		case "item": {
			const path = isObject(binding) ? pathOf(binding.item) : ""
			return { kind: "operand", text: path ? `current item · ${path}` : "current item", source: "item", mono: true }
		}
		case "empty":
			return { kind: "operand", text: UNSET_OPERAND, source: "unset", mono: false }
		default:
			return { kind: "operand", text: `“${view.text}”`, source: "literal", mono: false }
	}
}

/**
 * A select input's value as the sentence shows it: its readable label (the backend's `option_labels`, else the
 * fallback) when it is one of the input's options, else the raw key as code; an unset value says so.
 */
export function operatorParts(raw: unknown, input: InputLike, unset = UNSET_CONDITION): SentencePart {
	if (typeof raw !== "string" || !raw.trim()) return { kind: "operand", text: unset, source: "unset", mono: false }
	const options = input.options || []
	if (options.length && !options.includes(raw)) return { kind: "code", text: raw }
	const label = knownOptionLabel(raw, input.option_labels)
	return label === null ? { kind: "code", text: raw } : word(label)
}

/** A declared option with a known label: a select whose options load at runtime (Shuffle apps, artifacts) never is. */
function isKnownOption(raw: string, input: InputLike): boolean {
	const options = input.options || []
	if (!options.length || !options.includes(raw)) return false
	return knownOptionLabel(raw, input.option_labels) !== null
}

/** "Domain" reads "domain" mid-sentence; "IPv4 address", "URL", "SHA-256 hash" and "CVE id" keep their capitals. */
export function midSentence(label: string): string {
	if (label.length < 2) return label
	const second = label.charAt(1)
	return second !== second.toUpperCase() ? label.charAt(0).toLowerCase() + label.substring(1) : label
}

function joinList(items: SentencePart[]): SentencePart[] {
	const out: SentencePart[] = []
	items.forEach((it, i) => {
		if (i) out.push(word(i === items.length - 1 ? " and " : ", "))
		out.push(it)
	})
	return out
}

/** Merge's de-duplication switch, read as nodes.py merge_items reads it. */
export function dedupOn(v: unknown): boolean {
	return typeof v === "string" && ["on", "true", "yes", "1"].includes(v.trim().toLowerCase())
}

function finish(type: string, parts: SentencePart[]): BlockSentence {
	return { type, parts, text: parts.map(p => p.text).join("") }
}

/** The comparison: " is greater than “0”", or " is present" for an operator that compares nothing. */
function comparison(def: NodeDefLike, b: Bindings, labels: Readonly<Record<string, string>>, entities: Readonly<Record<string, string>>): SentencePart[] {
	const raw = own(b, "operator")
	const op = operatorParts(raw, inputOf(def, "operator"))
	const parts: SentencePart[] = [word(" "), op]
	if (typeof raw === "string" && UNARY_OPERATORS.has(raw)) return parts
	parts.push(word(" "), operandPart(own(b, "compare"), labels, entities))
	return parts
}

/** A logic block's sentence, or null for any other block type. */
export function blockSentence(
	def: NodeDefLike,
	bindings: Bindings | null | undefined,
	labels: Readonly<Record<string, string>>,
	entities: Readonly<Record<string, string>>
): BlockSentence | null {
	const b: Bindings = bindings ?? {}
	const type = def.type
	switch (type) {
		case "decision":
			return finish(type, [word("If "), operandPart(own(b, "value"), labels, entities), ...comparison(def, b, labels, entities)])
		case "filter": {
			const field = own(b, "field")
			let fieldPart: SentencePart
			if (field === null || field === undefined || (typeof field === "string" && !field.trim())) fieldPart = word("the item")
			else if (typeof field === "string") fieldPart = { kind: "operand", text: field, source: "field", mono: true }
			else fieldPart = operandPart(field, labels, entities)
			return finish(type, [
				word("Keep items of "),
				operandPart(own(b, "source"), labels, entities),
				word(" where "),
				fieldPart,
				...comparison(def, b, labels, entities)
			])
		}
		case "extract": {
			const kind = operatorParts(own(b, "kind"), inputOf(def, "kind"), UNSET_KIND)
			const shown = kind.kind === "word" ? word(midSentence(kind.text)) : kind
			return finish(type, [word("First "), shown, word(" in "), operandPart(own(b, "value"), labels, entities)])
		}
		case "format": {
			const mode = own(b, "mode")
			const parts: SentencePart[] = [word(mode === "json" ? "Fill the JSON template" : "Fill the template")]
			const template = own(b, "template")
			if (typeof template === "string" && template.trim()) {
				parts.push(word(" "), { kind: "operand", text: `“${template}”`, source: "literal", mono: true })
			}
			if (typeof mode === "string" && mode.trim() && mode !== "json" && mode !== "text") {
				parts.push(word(" (mode "), { kind: "code", text: mode }, word(")"))
			}
			const slots: SentencePart[][] = []
			for (let i = 1; i <= FORMAT_SLOTS; i++) {
				const v = own(b, `value${i}`)
				const empty = v === null || v === undefined || (typeof v === "string" && !v.trim())
				if (!empty) slots.push([word(`{{${i}}} ← `), operandPart(v, labels, entities)])
			}
			if (!slots.length) return finish(type, [...parts, word(NO_FORMAT_VALUES)])
			parts.push(word(" with "))
			slots.forEach((s, i) => {
				if (i) parts.push(word(", "))
				parts.push(...s)
			})
			return finish(type, parts)
		}
		case "merge": {
			const names = (def.inputs || []).map(i => i.name).filter(n => /^source\d+$/.test(n))
			const sources = names.length ? names : ["source1", "source2", "source3", "source4"]
			const bound: SentencePart[] = []
			for (const n of sources) {
				const v = own(b, n)
				const empty = v === null || v === undefined || (typeof v === "string" && !v.trim())
				if (!empty) bound.push(operandPart(v, labels, entities))
			}
			if (!bound.length) bound.push(operandPart(undefined, labels, entities))
			const parts: SentencePart[] = [word("Merge "), ...joinList(bound), word(" into one list")]
			if (dedupOn(own(b, "dedup"))) parts.push(word(", dropping exact duplicates"))
			return finish(type, parts)
		}
		case "join":
			return finish(type, [word(JOIN_SENTENCE)])
		default:
			return null
	}
}

/**
 * The sentence a card (or the Configure header, the timeline, the debugger) shows for a block: from the inputs a run
 * recorded when it has them, else the canvas bindings. A reopened run that kept no bindings has no sentence (it would
 * claim every input is unset), except a Join, which has no inputs.
 */
export function sentenceForNode(
	def: NodeDefLike,
	bindings: Bindings | null | undefined,
	result: { data?: unknown; target_snapshot?: unknown } | null | undefined,
	labels: Readonly<Record<string, string>>,
	entities: Readonly<Record<string, string>>
): BlockSentence | null {
	if (!SENTENCE_TYPES.has(def.type)) return null
	const launched = launchedInputs(result)
	if (launched) return blockSentence(def, launched, labels, entities)
	const b = bindings ?? {}
	if (def.type !== "join" && result && !Object.keys(b).length && (def.inputs || []).length) return null
	return blockSentence(def, b, labels, entities)
}

/** A Decision's recorded result as bindings ({value, operator, compare}, the strings it compared), or null. */
function decisionDataBindings(data: unknown): Record<string, string> | null {
	if (!isObject(data) || typeof own(data, "operator") !== "string") return null
	const out: Record<string, string> = {}
	for (const k of ["value", "operator", "compare"]) {
		const v = own(data, k)
		if (typeof v === "string") out[k] = v
	}
	return out
}

export interface SentenceCanvasNode {
	id: string
	def: NodeDefLike
	bindings?: Bindings | null
	result?: { data?: unknown; target_snapshot?: unknown } | null
}

export interface RecordedGraphLike {
	nodes?: readonly { id: string; type: string; inputs?: Readonly<Record<string, unknown>> | null; name?: string | null }[] | null
}

/**
 * Each logic block's sentence for a run's timeline rows and log entries, built from what the run evaluated rather
 * than the canvas, which stays editable after launch: the graph the run recorded (D08: its bindings, sub-playbook
 * blocks inlined as `sp/x`) when it has the block, else a Decision's own result (the value, operator and compare it
 * compared), else the canvas (a block the run never recorded). A run row that isn't on the canvas (a sub-playbook's
 * inner block) is read from the recorded graph by its type's definition. Recorded block names extend `labels`, so an
 * inner block's reference reads by its name, never "missing block".
 */
export function runSentences(opts: {
	canvas: readonly SentenceCanvasNode[]
	recorded: RecordedGraphLike | null | undefined
	rows: readonly { node_id: string; node_type?: string | null; data?: unknown }[]
	defs: Readonly<Record<string, NodeDefLike>>
	labels: Readonly<Record<string, string>>
	entities: Readonly<Record<string, string>>
}): Map<string, BlockSentence> {
	const out = new Map<string, BlockSentence>()
	const recorded = new Map((opts.recorded?.nodes ?? []).map(n => [n.id, n]))
	// own data properties only (fromEntries), so an id like __proto__ is a name like any other; canvas names win
	const recordedNames = [...recorded.values()].map((n): [string, string] => [n.id, typeof n.name === "string" && n.name.trim() ? n.name : n.id])
	const labels: Record<string, string> = Object.fromEntries([...recordedNames, ...Object.entries(opts.labels)])
	const fromRun = (def: NodeDefLike, id: string, data: unknown): BlockSentence | null => {
		const rec = recorded.get(id)
		if (rec && rec.type === def.type) return blockSentence(def, rec.inputs ?? {}, labels, opts.entities)
		const decided = def.type === "decision" ? decisionDataBindings(data) : null
		return decided ? blockSentence(def, decided, labels, opts.entities) : null
	}
	const onCanvas = new Set<string>()
	for (const n of opts.canvas) {
		onCanvas.add(n.id)
		if (!SENTENCE_TYPES.has(n.def.type)) continue
		const s = fromRun(n.def, n.id, n.result?.data) ?? sentenceForNode(n.def, n.bindings ?? {}, n.result ?? null, labels, opts.entities)
		if (s) out.set(n.id, s)
	}
	for (const r of opts.rows) {
		if (onCanvas.has(r.node_id) || out.has(r.node_id) || typeof r.node_type !== "string") continue
		const def = own(opts.defs, r.node_type)
		if (!def || !SENTENCE_TYPES.has(def.type)) continue
		const s = def.type === "join" ? blockSentence(def, {}, labels, opts.entities) : fromRun(def, r.node_id, r.data)
		if (s) out.set(r.node_id, s)
	}
	return out
}

/**
 * The card's input rows with each fixed choice shown by its label ("is greater than", "Last 24 hours", "Open") rather
 * than its raw key; a value that isn't one of the input's declared options keeps its key. Only a row whose text is
 * still the stored value is relabelled: a row a display name already replaced (a Shuffle app or credential) and a
 * select whose options load at runtime are left alone, as are param, run-input and block-output rows. The stored
 * value never changes.
 */
export function labelSelectRows<T extends { rows: InputRow[] }>(def: Pick<NodeDefLike, "inputs">, view: T, bindings: Bindings | null | undefined): T {
	const b: Bindings = bindings ?? {}
	const rows = view.rows.map(row => {
		if (row.param || row.kind !== "literal") return row
		const raw = own(b, row.name)
		if (typeof raw !== "string" || raw !== row.text) return row
		const input = (def.inputs || []).find(i => i.name === row.name)
		if (!input || input.kind !== "select" || !isKnownOption(raw, input)) return row
		const label = knownOptionLabel(row.text, input.option_labels)
		return label === null ? row : { ...row, text: label }
	})
	return { ...view, rows }
}

export type BranchKey = "true" | "false" | "failure" | "always"

export interface BranchGroup {
	branch: BranchKey
	word: string
	targets: string[]
}

// A plain edge out of a Decision is taken when the Decision ran (executor _edge_taken: a false Decision is
// "blocked", which defers it), so it reads by what the engine does, never "Always".
export const PLAIN_BRANCH_WORD = "Plain (runs when met)"
const BRANCH_WORD: Readonly<Record<BranchKey, string>> = { true: "True", false: "False", failure: "On failure", always: PLAIN_BRANCH_WORD }

/**
 * Where a Decision's branches lead, by its outgoing edges in order: True and False always (empty when nothing is on
 * them), then "On failure" and the plain edges ("Plain (runs when met)") only when such an edge exists. A branch value other than true, false or
 * failure is a plain edge (normalizeBranch). Targets are named by `nameOf`; End reads "End".
 */
export function decisionBranches(id: string, edges: readonly RoutedEdge[], nameOf: (id: string) => string): BranchGroup[] {
	const groups = new Map<BranchKey, string[]>([
		["true", []],
		["false", []],
		["failure", []],
		["always", []]
	])
	for (const e of edges) {
		if (e.source !== id) continue
		const key: BranchKey = normalizeBranch(e.branch) ?? "always"
		groups.get(key)?.push(e.target === END_ID ? "End" : nameOf(e.target))
	}
	const out: BranchGroup[] = []
	for (const [branch, targets] of groups) {
		if (branch === "true" || branch === "false" || targets.length) out.push({ branch, word: BRANCH_WORD[branch], targets })
	}
	return out
}
