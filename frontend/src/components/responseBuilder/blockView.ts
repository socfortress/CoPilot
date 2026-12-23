import type { PlaybookBinding, PlaybookNodeRun, PlaybookNodeType, PlaybookRunStatusResponse, RunHistoryItem } from "@/types/playbooks.d"
// What a Response Builder block card shows, as pure functions (no Vue, no I/O): the block's category,
// how each input is bound, the real identifier it runs, its badges and its run status. Everything here
// returns full text: nothing is cut, and nothing renders as "[object Object]".
import { isExpiredPrompt, PROMPT_EXPIRED_STOP_REASON, PROMPT_EXPIRED_STOP_WORD, PROMPT_EXPIRED_WORD } from "./promptExpiry"
import { anyToolCategory, categoryActionText, parseCategoryRef, parseLabelRef, VALUE_ARG_INPUT } from "./shuffleCategories"
import { shuffleValueLabel, shuffleWorkflowName } from "./shuffleLabels"
import {
	isShuffleStoppedAtInput,
	isShuffleWaiting,
	onlyWaitsForShuffleInput,
	STOPPED_AT_INPUT_VIEW,
	WAITING_CARD_ACTION,
	WAITING_CARD_ACTION_NO_CHECK,
	WAITING_IN_FLIGHT,
	WAITING_INPUT_VIEW
} from "./shuffleWaiting"
import { visibleText } from "./untrustedText"

/** SB-6: "Recent runs of a Shuffle workflow" (shuffleForeach.ts SHUFFLE_RUNS_TYPE; repeated here, which it imports). */
const SHUFFLE_RUNS_CARD_TYPE = "shuffle_workflow_runs"

export type BlockCategory = "investigate" | "write" | "change" | "logic" | "prompt" | "playbook"
export type Tone = "primary" | "success" | "warning" | "error" | "info" | "muted"
/** The node-type fields the card reads; `taint` arrives on node types with D03. */
export type NodeDefLike = Pick<PlaybookNodeType, "type" | "category" | "risk" | "inputs"> & {
	taint?: string
	egress?: string | null
	egress_to?: readonly string[] | null
}
export type BindingKind = "entity" | "entity-unknown" | "node" | "node-missing" | "item" | "literal" | "empty" | "unstored"

export interface BindingView {
	kind: BindingKind
	text: string
	/** The run input's current value, for an entity binding. */
	value?: string
	warning?: string
	/** CF-8: a block-output binding marked optional (it reads `fallback` when its block didn't run). */
	optional?: boolean
	/** CF-8: an optional binding's default as text, whole ('' = empty text). */
	fallback?: string
}

export interface IdentifierView {
	input: string
	kind: BindingKind
	text: string
	prompt: string
}

export interface InputRow {
	name: string
	label: string
	kind: BindingKind
	text: string
	value?: string
	warning?: string
	/** An action or artifact parameter, read from the `parameters` JSON. */
	param?: boolean
	/** CF-8: an optional block-output binding, and its default as text (whole). */
	optional?: boolean
	fallback?: string
}

export interface Badge {
	key: string
	icon: string
	word: string
	tone: Tone
}

export interface StatusView {
	word: string
	icon: string
	tone: Tone
	/** SBD-11: a muted line saying what the word can't (fixed CoPilot text, never data). */
	hint?: string
}

type ForeachRef = { node: string; path?: string | null } | null | undefined

// Fallback only: taintOf prefers the `taint` /node-types sends (D03). Kept equal to the backend's untrusted set
// (nodes.OUTPUT_TAINT through effective_taint), which verify_D01 checks against the live registry.
export const UNTRUSTED_TYPES: ReadonlySet<string> = new Set([
	"virustotal_ioc",
	"opencti_ioc",
	"socfortress_intel",
	"epss_cve",
	"event_search",
	"agent_info",
	"agent_vulnerabilities",
	"agent_sca",
	"agent_packages",
	"alert_details",
	"alert_comments",
	"host_cases",
	"velociraptor_collect",
	// D03: a sub-playbook's output has no known provenance before launch, so it reads untrusted (fail closed)
	"subplaybook",
	// D13: a change action's output is the endpoint's own answer, so it is untrusted too
	"velociraptor_command",
	"copilot_action",
	"velociraptor_quarantine"
])

/** Blocks whose output the customer reads in their portal. */
export const VISIBLE_TO_CUSTOMER_TYPES: ReadonlySet<string> = new Set(["alert_comment", "case_comment"])
/** Blocks whose unset optional inputs are slots, not omissions: they are left out silently. */
export const SILENT_OPTIONAL_TYPES: ReadonlySet<string> = new Set(["format", "merge"])
/** Blocks whose parameters are one JSON object input shown as one row per parameter, by the input's name. */
export const PARAM_INPUT: Readonly<Record<string, string>> = {
	copilot_action: "parameters",
	velociraptor_collect: "parameters",
	// SH2: a Shuffle action's schema arguments, one typed JSON object literal
	shuffle_action_read: "arguments",
	shuffle_action_write: "arguments",
	shuffle_action_change: "arguments"
}
/** Blocks whose parameters input (PARAM_INPUT) is a JSON object shown as one row per parameter. */
export const PARAM_TYPES: ReadonlySet<string> = new Set(Object.keys(PARAM_INPUT))

/** The input that names what a block really runs, and what to say while it is unset. */
export const IDENTIFIER_INPUT: Readonly<Record<string, { input: string; prompt: string }>> = {
	velociraptor_collect: { input: "artifact_name", prompt: "Choose an artifact" },
	copilot_action: { input: "action_name", prompt: "Choose an action" },
	velociraptor_command: { input: "shell", prompt: "Choose a shell" },
	velociraptor_quarantine: { input: "action", prompt: "Choose quarantine or release" },
	subplaybook: { input: "playbook", prompt: "Choose a playbook" },
	// SH2: a Shuffle action names the action it runs, a workflow block the workflow
	shuffle_action_read: { input: "action", prompt: "Choose a Shuffle action" },
	shuffle_action_write: { input: "action", prompt: "Choose a Shuffle action" },
	shuffle_action_change: { input: "action", prompt: "Choose a Shuffle action" },
	shuffle_workflow: { input: "workflow_id", prompt: "Choose a Shuffle workflow" },
	shuffle_workflow_read: { input: "workflow_id", prompt: "Choose a Shuffle workflow" },
	shuffle_workflow_write: { input: "workflow_id", prompt: "Choose a Shuffle workflow" },
	shuffle_workflow_change: { input: "workflow_id", prompt: "Choose a Shuffle workflow" }
}

export const NOT_SET = "Required · not set"
/** A reopened run keeps results, not the bindings it was launched with (until D08). */
export const NOT_STORED = "Not stored with a reopened run"

/** The run inputs a block can bind to (the builder's Run inputs panel). */
export const KNOWN_ENTITY_TYPES: ReadonlySet<string> = new Set(["ip", "host", "user", "hash", "domain", "url", "cve"])

/** What an executed change block reports it ran, by block type: the identifier of a reopened run. */
export const EXECUTED_IDENTIFIER: Readonly<Record<string, string>> = {
	copilot_action: "action",
	velociraptor_collect: "artifact",
	velociraptor_command: "shell",
	velociraptor_quarantine: "action"
}

/** `record[key]` only when it is the record's own property: a saved graph may name "constructor". */
export function own<T>(record: Readonly<Record<string, T>> | null | undefined, key: string): T | undefined {
	return record && Object.hasOwn(record, key) ? record[key] : undefined
}
export const COLLAPSE_LINES = 4
export const COLLAPSE_CHARS = 240
/** Past this length a text is rendered as one node instead of one per break point. */
export const BREAKABLE_MAX = 2000

/**
 * Section 7.4: every status is an icon plus a word. Read it only through `statusView`, never directly: a dry run's
 * `ok` (DE-3) reads "Would run", not "OK", and that rule lives in statusView alone.
 */
export const STATUS_VIEW = {
	pending: { word: "Pending", icon: "carbon:circle-dash", tone: "muted" },
	running: { word: "Running", icon: "carbon:circle-dash", tone: "info" },
	ok: { word: "OK", icon: "carbon:checkmark-filled", tone: "success" },
	empty: { word: "No data", icon: "carbon:subtract-alt", tone: "muted" },
	error: { word: "Error", icon: "carbon:warning-filled", tone: "error" },
	awaiting_approval: { word: "Awaiting approval", icon: "carbon:locked", tone: "warning" },
	awaiting_prompt: { word: "Waiting for answer", icon: "carbon:help-filled", tone: "warning" },
	denied: { word: "Denied", icon: "carbon:close-outline", tone: "muted" },
	// only a Decision whose condition was false ends `blocked`: it ran and took its False branch. DE-4 keeps "Not
	// taken" for edges alone, so the card never reads like the True branch it rejected.
	blocked: { word: "Took False", icon: "carbon:arrow-shift-down", tone: "muted" },
	skipped: { word: "Skipped", icon: "carbon:skip-forward", tone: "muted" },
	expired: { word: "Approval expired", icon: "carbon:time", tone: "muted" },
	withdrawn: { word: "Withdrawn", icon: "carbon:close-outline", tone: "muted" },
	cancelled: { word: "Cancelled", icon: "carbon:close-outline", tone: "muted" },
	interrupted: { word: "Interrupted", icon: "carbon:warning-alt", tone: "warning" },
	dismissed: { word: "Dismissed", icon: "carbon:close-outline", tone: "muted" }
} satisfies Record<PlaybookNodeRun["status"], StatusView>

/** The block family that colours the card: what the block does, not where it sits in the palette. */
export function categoryOf(def: Pick<NodeDefLike, "type" | "category" | "risk">): BlockCategory {
	if (def.type === "subplaybook") return "playbook"
	if (def.risk === "change" || def.category === "response") return "change"
	if (def.risk === "write" || def.category === "action") return "write"
	if (def.risk === "prompt" || def.category === "prompt") return "prompt"
	if (def.category === "logic") return "logic"
	return "investigate"
}

/** The output taint: the node type's own when the backend sends it, else the interim copy. */
export function taintOf(def: Pick<NodeDefLike, "type"> & { taint?: string }): string {
	if (def.taint) return def.taint
	return UNTRUSTED_TYPES.has(def.type) ? "untrusted" : "other"
}

/** What leaves CoPilot when a block runs (R08): what is sent, and the third parties it goes to. */
export interface EgressView {
	what: string
	to: string[]
	/** The service it goes through on the way ("Shuffle"), when not sent directly. */
	via?: string
}

const EGRESS_WHAT: Readonly<Record<string, string>> = { indicator: "indicators", content: "content" }
/** Said when a block declares egress but names no destination: something still leaves (fail closed). */
export const UNNAMED_DESTINATION = "an unnamed service"

/**
 * A node type's egress, or null when nothing leaves CoPilot. Destinations are kept exactly as the backend
 * sends them (untrusted text, shown through `visibleText`), empty ones dropped, each named once, first
 * seen first. An unknown kind reads "data"; an egress with no named destination reads "an unnamed service".
 */
export function egressOf(def: { egress?: string | null; egress_to?: readonly unknown[] | null }): EgressView | null {
	const named = Array.isArray(def.egress_to) ? def.egress_to.filter((d): d is string => typeof d === "string" && d.trim() !== "") : []
	const kind = typeof def.egress === "string" ? def.egress : ""
	if (!kind && !named.length) return null
	return { what: own(EGRESS_WHAT, kind) ?? "data", to: named.length ? [...new Set(named)] : [UNNAMED_DESTINATION] }
}

/** "Sends indicators to: VirusTotal, OpenCTI", every destination with its hidden characters marked. */
export function egressText(e: EgressView): string {
	const to = e.to.map(d => visibleText(d)).join(", ")
	return e.via ? `Sends ${e.what} to ${to} via ${visibleText(e.via)}` : `Sends ${e.what} to: ${to}`
}

/** Any value as full, readable text: strings as they are, everything else as compact JSON. */
export function compactValue(v: unknown): string {
	if (v === null || v === undefined || v === "") return ""
	if (typeof v === "string") return v
	if (typeof v === "number" || typeof v === "boolean" || typeof v === "bigint") return String(v)
	try {
		const s = JSON.stringify(v)
		return s === undefined ? String(v) : s
	} catch {
		return "(unreadable value)"
	}
}

function isObject(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

function pathText(path: unknown): string {
	if (path === null || path === undefined) return ""
	return typeof path === "string" ? path : compactValue(path)
}

const STAR_WARNING = "The engine can't resolve '*' — use For each"

/** CF-8: an optional binding's default as text, whole: '' when unset (the engine then reads an empty text). */
function fallbackText(v: unknown): string {
	if (v === null || v === undefined) return ""
	if (typeof v === "string") return v
	return compactValue(v)
}

/** How one input is bound, as the text a card or picker shows. */
export function bindingText(
	binding: PlaybookBinding | unknown,
	labels: Record<string, string>,
	entities: Record<string, string>,
	opts: { required?: boolean } = {}
): BindingView {
	const empty: BindingView = { kind: "empty", text: opts.required === false ? "" : NOT_SET }
	if (binding === null || binding === undefined) return empty
	if (typeof binding === "string") return binding.trim() ? { kind: "literal", text: binding } : empty
	if (typeof binding === "number" || typeof binding === "boolean") return { kind: "literal", text: String(binding) }
	if (isObject(binding)) {
		if ("entity" in binding) {
			const e = pathText(binding.entity)
			if (!KNOWN_ENTITY_TYPES.has(e)) {
				return { kind: "entity-unknown", text: `input:${e}`, warning: "Not a run input: the engine reads it as empty" }
			}
			const raw = own(entities, e)
			const value = typeof raw === "string" ? raw.trim() : ""
			return value ? { kind: "entity", text: `input:${e}`, value } : { kind: "entity", text: `input:${e}` }
		}
		if ("node" in binding) {
			const id = pathText(binding.node)
			const path = pathText(binding.path)
			const known = !!id && Object.hasOwn(labels, id)
			const view: BindingView = known
				? { kind: "node", text: `← ${labels[id]}:${path}` }
				: { kind: "node-missing", text: `← missing block ${id}:${path}` }
			if (path.includes("*")) view.warning = STAR_WARNING
			// CF-8: an optional binding says what it reads when its block didn't run
			if (binding.optional === true) {
				view.optional = true
				view.fallback = fallbackText(binding.default)
			}
			return view
		}
		if ("item" in binding) {
			const path = pathText(binding.item)
			const view: BindingView = { kind: "item", text: `← item:${path}` }
			if (path.includes("*")) view.warning = STAR_WARNING
			return view
		}
	}
	return { kind: "literal", text: compactValue(binding) }
}

/** The real thing a block runs (action, artifact, shell, quarantine action, playbook), in full. */
export function actionIdentifier(
	node: { def: Pick<NodeDefLike, "type">; bindings: Record<string, PlaybookBinding | unknown> },
	labels: Record<string, string> = {},
	entities: Record<string, string> = {}
): IdentifierView | null {
	const id = own(IDENTIFIER_INPUT, node.def.type)
	if (!id) return null
	const raw = node.bindings?.[id.input]
	// SH10: an "any tool" block reads "Any EDR · Isolate host", never its two raw references
	if (node.def.type.startsWith("shuffle_action_") && typeof raw === "string") {
		const key = parseCategoryRef(node.bindings?.app_id)?.key
		const display = key ? anyToolCategory(key)?.display : null
		const label = parseLabelRef(raw)
		if (display && label) return { input: id.input, kind: "literal", text: categoryActionText(display, label.label), prompt: id.prompt }
	}
	if (typeof raw === "string") {
		// SH6: a Shuffle workflow named by `name:<Workflow>` reads as that name (matched at launch), never the raw ref
		const named = node.def.type.startsWith("shuffle_") ? shuffleValueLabel(id.input, raw) : null
		return raw.trim()
			? { input: id.input, kind: "literal", text: named ?? raw, prompt: id.prompt }
			: { input: id.input, kind: "empty", text: "", prompt: id.prompt }
	}
	if (raw === null || raw === undefined) return { input: id.input, kind: "empty", text: "", prompt: id.prompt }
	const view = bindingText(raw, labels, entities)
	return { input: id.input, kind: view.kind, text: view.kind === "empty" ? "" : view.text, prompt: id.prompt }
}

/**
 * The inputs a run recorded for a change block awaiting approval (`pending_inputs`): the values
 * "Approve & run" runs, which can differ from the canvas once it is edited after launch.
 */
export function launchedInputs(result: { data?: unknown; target_snapshot?: unknown } | null | undefined): Record<string, string> | null {
	const d = result?.data
	if (!isObject(d)) return null
	const pending = own(d, "pending_inputs")
	if (!isObject(pending)) return null
	const out: Record<string, string> = {}
	for (const [k, v] of Object.entries(pending)) out[k] = compactValue(v)
	// SH4 polish: a Shuffle action's app and credential ids read with the names the server recorded for them
	// (the id stays, since it is exactly what runs)
	const snap = result?.target_snapshot
	if (isObject(snap) && own(snap, "kind") === "shuffle_action") {
		const named = (key: string, idKey: string, nameKey: string) => {
			const id = own(snap, idKey)
			const name = own(snap, nameKey)
			if (typeof out[key] === "string" && typeof id === "string" && out[key] === id && typeof name === "string" && name.trim()) {
				out[key] = `${name} · ${id}`
			}
		}
		named("app_id", "app_id", "app_name")
		named("credential_id", "credential_id", "credential")
	}
	return out
}

/**
 * The identifier a card shows: from its bindings, else what the executed block reports it ran,
 * else (a reopened run, whose bindings are not kept) a plain "not stored" note, never the "Choose an action" prompt.
 */
export function cardIdentifier(
	def: Pick<NodeDefLike, "type">,
	bindings: Record<string, PlaybookBinding | unknown>,
	result: { data?: unknown } | null | undefined,
	labels: Record<string, string>,
	entities: Record<string, string>,
	opts: { stored: boolean }
): IdentifierView | null {
	const view = actionIdentifier({ def, bindings }, labels, entities)
	if (!view || view.kind !== "empty") return view
	const field = own(EXECUTED_IDENTIFIER, def.type)
	const d = result?.data
	if (field && isObject(d)) {
		const ran = compactValue(own(d, field))
		if (ran) return { ...view, kind: "literal", text: ran }
	}
	if (!opts.stored) return { ...view, kind: "unstored", text: NOT_STORED }
	return view
}

/** Segments that rejoin to the text, each ending at a natural break point (. _ - / : and backslash). */
export function breakable(text: unknown): string[] {
	const s = text === null || text === undefined ? "" : String(text)
	if (!s) return []
	return s.split(/(?<=[._\-/:\\])/)
}

export interface MarkSegment {
	text: string
	mark: boolean
}

/**
 * The text cut into pieces that rejoin to it exactly, the pieces matching any token (case-insensitive,
 * overlapping hits merged) marked, for a search highlight built as text nodes. When lower-casing would
 * change the text's length (offsets would no longer line up), the text comes back unmarked.
 */
export function highlightSegments(text: string, tokens: readonly string[]): MarkSegment[] {
	if (!text) return []
	const lower = text.toLowerCase()
	const words = tokens.map(t => t.toLowerCase()).filter(Boolean)
	if (lower.length !== text.length || !words.length) return [{ text, mark: false }]
	const marked = Array.from({ length: text.length }).fill(false) as boolean[]
	for (const w of words) {
		for (let at = lower.indexOf(w); at !== -1; at = lower.indexOf(w, at + 1)) {
			for (let i = at; i < at + w.length; i++) marked[i] = true
		}
	}
	const out: MarkSegment[] = []
	let start = 0
	for (let i = 1; i <= text.length; i++) {
		if (i === text.length || marked[i] !== marked[start]) {
			out.push({ text: text.substring(start, i), mark: marked[start] })
			start = i
		}
	}
	return out
}

/** A `parameters` binding as one row per parameter. */
export function paramEntries(
	type: string,
	raw: PlaybookBinding | unknown,
	labels: Record<string, string> = {},
	entities: Record<string, string> = {}
): { name: string; value: string; kind: BindingKind }[] {
	const whole = own(PARAM_INPUT, type) ?? "parameters"
	if (raw === null || raw === undefined) return []
	if (typeof raw !== "string") {
		const view = bindingText(raw, labels, entities)
		return [{ name: whole, value: view.text, kind: view.kind }]
	}
	if (!raw.trim()) return []
	let parsed: unknown
	try {
		parsed = JSON.parse(raw)
	} catch {
		return [{ name: whole, value: raw, kind: "literal" }]
	}
	if (type === "velociraptor_collect" && isObject(parsed) && Array.isArray(parsed.env)) {
		return parsed.env.map((e: unknown) =>
			isObject(e)
				? { name: compactValue(e.key), value: compactValue(e.value), kind: "literal" as const }
				: { name: whole, value: compactValue(e), kind: "literal" as const }
		)
	}
	if (isObject(parsed)) {
		return Object.entries(parsed).map(([name, v]) => ({ name, value: compactValue(v), kind: "literal" as const }))
	}
	return [{ name: whole, value: raw, kind: "literal" }]
}

/** The card's input rows: one per required input and per optional input that has a value. */
export function inputRows(
	def: NodeDefLike,
	bindings: Record<string, PlaybookBinding | unknown>,
	labels: Record<string, string>,
	entities: Record<string, string>
): { rows: InputRow[]; optionalUnset: number } {
	const rows: InputRow[] = []
	let optionalUnset = 0
	const identifier = own(IDENTIFIER_INPUT, def.type)?.input
	for (const inp of def.inputs || []) {
		if (inp.name === identifier) continue
		const b = bindings?.[inp.name]
		if (PARAM_TYPES.has(def.type) && inp.name === PARAM_INPUT[def.type]) {
			const params = paramEntries(def.type, b, labels, entities)
			if (!params.length && !SILENT_OPTIONAL_TYPES.has(def.type)) optionalUnset++
			for (const p of params) {
				rows.push({ name: `${inp.name}.${p.name}`, label: p.name, kind: p.kind, text: p.value, param: true })
			}
			continue
		}
		const view = bindingText(b, labels, entities, { required: inp.required })
		if (view.kind === "empty") {
			if (inp.required) rows.push({ name: inp.name, label: inp.label, kind: "empty", text: NOT_SET })
			else if (!SILENT_OPTIONAL_TYPES.has(def.type)) optionalUnset++
			continue
		}
		const row: InputRow = { name: inp.name, label: inp.label, kind: view.kind, text: view.text }
		// SH2 polish: a Shuffle block names its app and saved credential instead of showing their raw ids
		const named = def.type.startsWith("shuffle_") && typeof b === "string" ? shuffleValueLabel(inp.name, b) : null
		// SB-6: a "Recent runs" block names the workflow it lists (its raw id until the workflows are read)
		const runsName = def.type === SHUFFLE_RUNS_CARD_TYPE && inp.name === "workflow_id" && typeof b === "string" ? shuffleWorkflowName(b) : null
		const shown = named ?? runsName
		if (shown) row.text = shown
		if (view.value) row.value = view.value
		if (view.warning) row.warning = view.warning
		if (view.optional) {
			row.optional = true
			row.fallback = view.fallback ?? ""
		}
		rows.push(row)
	}
	// SH2: a Shuffle action's arguments bound one by one (`arg.<name>`), which no declared input lists
	if (own(PARAM_INPUT, def.type) === "arguments") {
		for (const [name, b] of Object.entries(bindings || {})) {
			if (!name.startsWith("arg.")) continue
			const view = bindingText(b, labels, entities, { required: false })
			// SH10: an "any tool" block's value, which the backend gives to the one input of the chosen tool that takes it
			const label = name === VALUE_ARG_INPUT ? "Value" : name.substring(4) // rb-allow-slice: strips the `arg.` prefix
			const row: InputRow = { name, label, kind: view.kind, text: view.text, param: true }
			if (view.value) row.value = view.value
			if (view.warning) row.warning = view.warning
			if (view.optional) {
				row.optional = true
				row.fallback = view.fallback ?? ""
			}
			rows.push(row)
		}
	}
	return { rows, optionalUnset }
}

/** Footer badges, in a fixed order; each is an icon plus a word. */
export function blockBadges(def: NodeDefLike, foreach: ForeachRef, labels: Record<string, string>): Badge[] {
	const out: Badge[] = []
	const cat = categoryOf(def)
	if (cat === "change") out.push({ key: "approval", icon: "carbon:locked", word: "Needs approval", tone: "error" })
	if (cat === "write") {
		// a Shuffle write lands in the customer's tools through Shuffle, never in CoPilot
		const word = def.type.startsWith("shuffle_") ? "Writes via Shuffle" : "Writes to CoPilot"
		out.push({ key: "write", icon: "carbon:edit", word, tone: "primary" })
	}
	if (VISIBLE_TO_CUSTOMER_TYPES.has(def.type)) {
		out.push({ key: "customer", icon: "carbon:view", word: "Visible to customer", tone: "warning" })
	}
	if (cat === "prompt") out.push({ key: "prompt", icon: "carbon:help", word: "Asks analyst", tone: "warning" })
	if (taintOf(def) === "untrusted") {
		out.push({ key: "untrusted", icon: "carbon:warning-alt", word: "Untrusted output", tone: "muted" })
	}
	const egress = egressOf(def)
	if (egress) out.push({ key: "egress", icon: "carbon:data-share", word: egressText(egress), tone: "warning" })
	if (foreach && foreach.node !== undefined) {
		const node = pathText(foreach.node)
		const name = own(labels, node) ?? node
		out.push({ key: "foreach", icon: "carbon:repeat", word: `For each: ${name}:${pathText(foreach.path)}`, tone: "info" })
	}
	return out
}

/** `data[key]` when data is a plain (non-array) object holding `key` as its own property; undefined otherwise. */
function ownDataValue(data: unknown, key: string): unknown {
	if (data === null || typeof data !== "object" || Array.isArray(data) || !Object.hasOwn(data, key)) return undefined
	return (data as Record<string, unknown>)[key]
}

/** DE-3: a block result the executor saved in a dry run (`data.dry_run === true`, a real boolean, its own property). */
export function isDryRunData(data: unknown): boolean {
	return ownDataValue(data, "dry_run") === true
}

/** DE-3: a dry run's preview of a block that would be refused (`data.would_refuse`, the executor's reason). */
export function wouldRefuse(data: unknown): boolean {
	const v = ownDataValue(data, "would_refuse")
	return v !== undefined && v !== null && v !== "" && v !== false
}

/** DE-3: what a dry run's executed (`ok`) block reads: it ran nothing, so never a green "OK". */
export const DRY_RUN_OK_VIEW: StatusView = { word: "Would run", icon: "carbon:play-outline", tone: "info" }
/** DE-3: a dry run's `ok` block whose preview says the real run would refuse it. */
export const DRY_RUN_REFUSED_VIEW: StatusView = { word: "Would be refused", icon: "carbon:warning-alt", tone: "warning" }

/** SBD-11: a dry run's Shuffle block whose name or category reference wasn't resolved (`data.shuffle_unchecked`, a real `true`). */
export function isShuffleUnchecked(data: unknown): boolean {
	return ownDataValue(data, "shuffle_unchecked") === true
}
export const DRY_RUN_UNCHECKED_HINT =
	"CoPilot couldn't resolve this block's Shuffle name or category reference (this customer's Shuffle wasn't read yet), so the dry run didn't check it against Shuffle."
/** SBD-11: what such a block reads: never the plain "Would run", which claims more than the server checked. */
export const DRY_RUN_UNCHECKED_VIEW: StatusView = {
	word: "Would run (not checked against Shuffle)",
	icon: "carbon:play-outline",
	tone: "info",
	hint: DRY_RUN_UNCHECKED_HINT
}

export const DRY_RUN_UNCHECKED_ROLLUP_HINT =
	"CoPilot couldn't resolve the Shuffle name or category reference of a block inside this sub-playbook (this customer's Shuffle wasn't read yet), so the dry run didn't check it against Shuffle. Its row says which."
/** SBD-11: a dry run's sub-playbook rollup with an inner Shuffle block not checked: the same word, a hint naming the inside. */
export const DRY_RUN_UNCHECKED_ROLLUP_VIEW: StatusView = { ...DRY_RUN_UNCHECKED_VIEW, hint: DRY_RUN_UNCHECKED_ROLLUP_HINT }

/**
 * A dry run's preview: refused first (the executor can set both), then not checked against Shuffle (the block's own
 * data, or `rollupUnchecked`: a sub-playbook rollup with an inner block not checked), then "Would run".
 */
function dryRunView(data: unknown, refused: boolean, rollupUnchecked = false): StatusView {
	if (refused) return { ...DRY_RUN_REFUSED_VIEW }
	if (isShuffleUnchecked(data)) return { ...DRY_RUN_UNCHECKED_VIEW }
	if (rollupUnchecked) return { ...DRY_RUN_UNCHECKED_ROLLUP_VIEW }
	return { ...DRY_RUN_OK_VIEW }
}

/**
 * DE-3: whether a block status is a dry run's preview of a block (`ok` that executed nothing): the block's own data
 * says so, or the caller knows the whole run is a dry run (`opts.dryRun`).
 */
export function isDryRunOk(s: string | null | undefined, data?: unknown, opts?: { dryRun?: boolean }): boolean {
	return s === "ok" && (opts?.dryRun === true || isDryRunData(data))
}

/**
 * A status as an icon plus a word. With the block's `data` (D34): an interrupted block whose data says it may have run
 * (`may_have_run === true`, R17/R18; RB-5: or that the engine crashed while it ran, `engine_error === true`) reads
 * "Interrupted — may have run"; any other interrupted block reads "Interrupted".
 * DE-3: a dry run's `ok` reads "Would run" (info), or "Would be refused" (warning) when its preview says so; every
 * other status, a dry run's skipped blocks included, keeps its own view.
 * SB-15: a Shuffle write or change parked at a User Input step (`shuffle_waiting`) reads "Waiting for User Input in
 * Shuffle", and a read stopped at one (`shuffle_stopped_at_input`) "Stopped at User Input", both in the warning tone:
 * never "Interrupted — may have run", "Failed" or a timeout.
 */
export function statusView(s: string, data?: unknown, opts?: { dryRun?: boolean; nodeType?: string | null }): StatusView {
	if (isDryRunOk(s, data, opts)) return dryRunView(data, wouldRefuse(data))
	const view = own(STATUS_VIEW as Record<string, StatusView>, s) ?? { word: s, icon: "carbon:circle-dash", tone: "muted" }
	if (isShuffleWaiting(s, data)) return { ...WAITING_INPUT_VIEW }
	if (isShuffleStoppedAtInput(s, data)) return { ...STOPPED_AT_INPUT_VIEW }
	// PB-5: a prompt nobody answered in time expired; "Approval expired" is a change action's word. Its data may have been
	// cut by the run read's budget, so the block's type (`opts.nodeType`) says it too
	if (isExpiredPrompt({ status: s, data, node_type: opts?.nodeType })) return { ...view, word: PROMPT_EXPIRED_WORD }
	if (s === "interrupted" && data !== null && typeof data === "object" && !Array.isArray(data) && Object.hasOwn(data, "may_have_run")) {
		const flag: unknown = (data as Record<string, unknown>).may_have_run
		if (flag === true) return { ...view, word: "Interrupted — may have run" }
	}
	// RB-5: a write or change the engine crashed on while it ran (`engine_error`) may have had its effect
	if (s === "interrupted" && data !== null && typeof data === "object" && !Array.isArray(data) && Object.hasOwn(data, "engine_error")) {
		const flag: unknown = (data as Record<string, unknown>).engine_error
		if (flag === true) return { ...view, word: "Interrupted — may have run" }
	}
	// CF-7: an error after which the block may still have had its side effect (block_status "unknown"): said plainly
	if (s === "error" && data !== null && typeof data === "object" && !Array.isArray(data) && Object.hasOwn(data, "may_have_run")) {
		const flag: unknown = (data as Record<string, unknown>).may_have_run
		if (flag === true) return { ...view, word: "Error — may have run" }
	}
	return view
}

// --- DE-9: one vocabulary for a whole run's status ---------------------------------------------------------

/**
 * DE-9: a run's status as an icon plus a word, the one vocabulary every surface showing a run's status uses (the Data
 * pane, the Build pane's End view, Recent runs, the debugger's run picker). The statuses a run shares with its blocks
 * are the very same views as STATUS_VIEW's, so "Awaiting approval" reads amber with a lock wherever it is shown. Read it
 * through `runStatusView`, which applies the dry-run, Shuffle-waiting and partial-success rules.
 */
export const RUN_STATUS_VIEW = {
	running: STATUS_VIEW.running,
	completed: { word: "Completed", icon: "carbon:checkmark-filled", tone: "success" },
	failed: { word: "Failed", icon: "carbon:warning-filled", tone: "error" },
	awaiting_approval: STATUS_VIEW.awaiting_approval,
	awaiting_prompt: STATUS_VIEW.awaiting_prompt,
	cancelled: STATUS_VIEW.cancelled,
	interrupted: STATUS_VIEW.interrupted
} satisfies Record<PlaybookRunStatusResponse["status"] | "awaiting_prompt", StatusView>

/** DE-9: a status word the vocabulary doesn't know, said plainly: underscores as spaces, its first letter upper case. */
function plainStatusWord(status: string): string {
	const words = String(status ?? "").replace(/_/g, " ").trim()
	return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Unknown"
}

// --- RB-5 / RB-6: how a run ended when the status word alone can't say it ------------------------------------

/** RB-5: the summary the server settles a crashed run's open blocks with (mirrors runs.py ENGINE_FAILED_SUMMARY). */
export const ENGINE_FAILED_SUMMARY = "The run stopped: CoPilot hit an internal error"
/** RB-6: the summary of a block a resume skipped for a changed endpoint mode (mirrors executor.py MODE_CHANGED_SKIP_SUMMARY). */
export const MODE_CHANGED_SKIP_SUMMARY = "Not run: endpoint actions changed mode since this run was launched"
/** RB-5: the fixed reason a failed run shows beside its status (every 'failed' run comes from the engine-crash path). */
export const ENGINE_FAILED_REASON = `${ENGINE_FAILED_SUMMARY}. Nothing more on it runs; re-launch the playbook to act.`
/** RB-6: a live run that ended with blocks skipped because the endpoint mode changed: never a plain "Completed". */
export const MODE_CHANGED_STOP_VIEW: StatusView = { word: "Stopped: endpoint mode changed", icon: "carbon:warning-alt", tone: "warning" }
/** RB-6: the reason beside MODE_CHANGED_STOP_VIEW. */
export const MODE_CHANGED_STOP_REASON =
	"Blocks still waiting were not run: endpoint actions changed mode (live or simulated) since this run was launched. Re-launch the playbook to act under the current mode."
/** PB-5: a live run that completed because a prompt expired unanswered: never a plain "Completed". */
export const PROMPT_EXPIRED_STOP_VIEW: StatusView = { word: PROMPT_EXPIRED_STOP_WORD, icon: "carbon:warning-alt", tone: "warning" }

/** A run's block row, as the run-level views read it. */
export interface RunRowLike {
	status: string
	data?: unknown
	summary?: string | null
	node_type?: string | null
}

/** RB-6: whether a run's rows hold a block a resume skipped because the endpoint mode changed (MODE_CHANGED_SKIP_SUMMARY). */
export function stoppedForModeChange(nodes: readonly RunRowLike[] | null | undefined): boolean {
	return !!nodes?.some(n => n.status === "skipped" && n.summary === MODE_CHANGED_SKIP_SUMMARY)
}

/** PB-5: whether a run's rows hold a Prompt that expired unanswered (what closed the blocks after it). */
export function stoppedForExpiredPrompt(nodes: readonly RunRowLike[] | null | undefined): boolean {
	return !!nodes?.some(n => isExpiredPrompt(n))
}

/** RB-5 / RB-6: a finished run's status and the fixed reason it shows beside it. */
export interface RunEndNotice {
	view: StatusView
	reason: string
}

/**
 * RB-5 / RB-6: why a run ended, when it ended in a way its status word alone can't say: a failed run (the engine hit an
 * internal error; a dry run too) and a live run that completed with blocks skipped for a changed endpoint mode. Null
 * for every other run. The views are copies, so a caller never mutates the shared ones.
 */
export function runEndNotice(
	st: { status: string; dry_run?: boolean | null; nodes?: readonly RunRowLike[] | null } | null | undefined
): RunEndNotice | null {
	if (!st) return null
	if (st.status === "failed") return { view: { ...RUN_STATUS_VIEW.failed }, reason: ENGINE_FAILED_REASON }
	if (st.status === "completed" && st.dry_run !== true && stoppedForModeChange(st.nodes)) {
		return { view: { ...MODE_CHANGED_STOP_VIEW }, reason: MODE_CHANGED_STOP_REASON }
	}
	if (st.status === "completed" && st.dry_run !== true && stoppedForExpiredPrompt(st.nodes)) {
		return { view: { ...PROMPT_EXPIRED_STOP_VIEW }, reason: PROMPT_EXPIRED_STOP_REASON }
	}
	return null
}

/**
 * DE-9: the block statuses that make a completed run's outcome a warning. Never `ok`, `empty`, `blocked` or `skipped`:
 * a search that found nothing and a Decision's branches are how a clean run ends.
 */
export const RUN_PROBLEM_STATUSES: ReadonlySet<string> = new Set(["error", "denied", "expired", "withdrawn", "dismissed", "interrupted", "cancelled"])

/** DE-9: whether a run's block rows hold a problem (a RUN_PROBLEM_STATUSES row, an error that may have run included). */
export function runHasProblem(nodes: readonly RunRowLike[] | null | undefined): boolean {
	return !!nodes?.some(n => RUN_PROBLEM_STATUSES.has(n.status))
}

/**
 * Whether the only blocks waiting for a person are prompts: the server calls such a run `awaiting_approval` too, but
 * there is nothing to approve, only a question to answer.
 */
export function onlyWaitsForAnswer(nodes: readonly RunRowLike[] | null | undefined): boolean {
	return !!nodes?.some(n => n.status === "awaiting_prompt") && !nodes.some(n => n.status === "awaiting_approval")
}

/**
 * DE-9: a run's status view (a copy, so a caller never mutates the shared one). A finished dry run reads "Dry run
 * finished" in the info tone (it ran nothing); a live run waiting only for User Input answers in Shuffle reads as
 * waiting; a run awaiting nothing but answers to prompts reads "Waiting for answer"; a live run that completed with a
 * block in a problem state (RUN_PROBLEM_STATUSES, or an error that may have run) is "Completed" in the warning tone;
 * an unknown status is said plainly. The counts never decide that: the server's `ok_count` counts only `ok` rows, so a
 * Decision's False branch (`blocked`), its untaken branch (`skipped`) and an empty search (`empty`) are clean outcomes
 * it leaves out. Without block rows (a history item carries only the counts) a completed run is a success, and its
 * "N of M OK" fact says the rest.
 */
export function runStatusView(
	status: string,
	o: { dryRun?: boolean; okCount?: number | null; nodeCount?: number | null; nodes?: readonly RunRowLike[] | null } = {}
): StatusView {
	const dry = o.dryRun === true
	if (dry && status === "completed") return { word: "Dry run finished", icon: DRY_RUN_OK_VIEW.icon, tone: "info" }
	if (!dry && status === "interrupted" && onlyWaitsForShuffleInput(o.nodes)) return { ...WAITING_INPUT_VIEW }
	if (status === "awaiting_approval" && onlyWaitsForAnswer(o.nodes)) return { ...RUN_STATUS_VIEW.awaiting_prompt }
	const known = own(RUN_STATUS_VIEW as Record<string, StatusView>, status)
	if (!known) return { word: plainStatusWord(status), icon: "carbon:circle-dash", tone: "muted" }
	// RB-6: a live run whose waiting blocks a resume skipped for a changed endpoint mode stopped; it didn't finish its work
	if (!dry && status === "completed" && stoppedForModeChange(o.nodes)) return { ...MODE_CHANGED_STOP_VIEW }
	// PB-5: a prompt nobody answered closed the rest of the run: it stopped, it didn't finish its work
	if (!dry && status === "completed" && stoppedForExpiredPrompt(o.nodes)) return { ...PROMPT_EXPIRED_STOP_VIEW }
	if (!dry && status === "completed" && runHasProblem(o.nodes)) {
		return { word: "Completed", icon: "carbon:warning-alt", tone: "warning" }
	}
	return { ...known }
}

/** DE-9: a Recent runs row, as every list of past runs shows it: the playbook's name first, then its status and facts. */
export interface RecentRunRow {
	/** The saved playbook's name the run was launched from, else "Unsaved playbook". Untrusted text. */
	name: string
	view: StatusView
	/** "3 of 4 OK" (a dry run: "4 of 4 previewed"), "dry run" unless the status says so, "alert #12", who launched it. */
	meta: string[]
	runId: string
	/** When it was launched: local time without milliseconds, and the UTC ISO time for a title; null when unknown. */
	time: { local: string; utc: string } | null
}

/** DE-9: a run history item as a Recent runs row. */
export function recentRunRow(r: RunHistoryItem): RecentRunRow {
	const dry = r.dry_run === true
	const name = typeof r.playbook_name === "string" && r.playbook_name.trim() ? r.playbook_name : "Unsaved playbook"
	const view = runStatusView(r.status, { dryRun: dry, okCount: r.ok_count, nodeCount: r.node_count })
	const meta: string[] = [dry ? `${r.ok_count} of ${r.node_count} previewed` : `${r.ok_count} of ${r.node_count} OK`]
	if (dry && r.status !== "completed") meta.push("dry run")
	if (r.alert_id) meta.push(`alert #${r.alert_id}`)
	if (r.created_by) meta.push(r.created_by)
	return { name, view, meta, runId: r.run_id, time: clockText(r.created_at) }
}

/** DE-3: what a dry run would have done, counted from its block rows. */
export interface DryRunTally {
	/** Blocks the real run would run (`ok`, not refused). */
	wouldRun: number
	/** Blocks the real run would refuse (`ok` with `data.would_refuse`). */
	refused: number
	/** Blocks on a failure path (skipped: they run only if an upstream block fails). */
	failurePathSkipped: number
	/** Of those failure-path blocks, how many the real run would refuse if it reached them (`data.would_refuse`). */
	failurePathRefused: number
	/** Any other skipped block. */
	otherSkipped: number
}

/**
 * DE-3: a dry run's counts, from its block rows. Without rows (a run read before its blocks arrived) every `okCount`
 * block counts as would-run, so the sentence never claims fewer than the server's own count.
 */
export function dryRunTally(nodes: readonly { status: string; data?: unknown }[] | null | undefined, okCount: number): DryRunTally {
	const t: DryRunTally = { wouldRun: 0, refused: 0, failurePathSkipped: 0, failurePathRefused: 0, otherSkipped: 0 }
	if (!nodes || !nodes.length) return { ...t, wouldRun: Number.isFinite(okCount) && okCount > 0 ? okCount : 0 }
	for (const n of nodes) {
		if (n.status === "ok") {
			if (wouldRefuse(n.data)) t.refused++
			else t.wouldRun++
		} else if (n.status === "skipped") {
			if (ownDataValue(n.data, "failure_path") === true) {
				t.failurePathSkipped++
				if (wouldRefuse(n.data)) t.failurePathRefused++
			} else { t.otherSkipped++
}
		}
	}
	return t
}

/** DE-3: the parts after a dry run's "N would run", in order, each only when its count is above 0. */
export function dryRunExtras(t: DryRunTally): string[] {
	const out: string[] = []
	if (t.refused > 0) out.push(`${t.refused} would be refused`)
	if (t.failurePathSkipped > 0) {
		const refusedNote = t.failurePathRefused > 0 ? `, ${t.failurePathRefused} of them would be refused` : ""
		out.push(`${t.failurePathSkipped} skipped (failure path${refusedNote})`)
	}
	if (t.otherSkipped > 0) out.push(`${t.otherSkipped} skipped`)
	return out
}

/** DE-3: whether a dry run found a block the real run would refuse (on the main path or on a failure path). */
export function dryRunHasRefusals(t: DryRunTally): boolean {
	return t.refused > 0 || t.failurePathRefused > 0
}

/**
 * DE-3: a block result as the builder holds it, for the dry-run views. `dry_run_rollup` is set by the client only, on a
 * dry run's sub-playbook rollup (which carries no data of its own, so its data can't say it is a dry run).
 */
type DryRunResultLike = Pick<PlaybookNodeRun, "status" | "data" | "dry_run_rollup">

/** DE-3: a block result that is a dry run's preview of a block (`ok` that executed nothing), a sub-playbook rollup included. */
export function isDryRunResult(r: DryRunResultLike | null | undefined): boolean {
	if (!r || r.status !== "ok") return false
	return isDryRunData(r.data) || !!r.dry_run_rollup
}

/** DE-3: a dry-run preview the real run would refuse: its own data says so, or (a rollup) one of its inner blocks would be. */
export function dryRunResultRefused(r: DryRunResultLike | null | undefined): boolean {
	if (!isDryRunResult(r)) return false
	return wouldRefuse(r?.data) || (r?.dry_run_rollup?.refused ?? 0) > 0
}

/**
 * DE-3: a block result's status view, the one every surface showing a canvas block's own result uses. A dry run's
 * sub-playbook rollup reads "Would run" (or "Would be refused", or SBD-11's "not checked against Shuffle" when an inner
 * Shuffle block wasn't checked) like any other dry-run block; everything else is
 * statusView's view of the status and data.
 */
export function resultStatusView(r: DryRunResultLike): StatusView {
	if (isDryRunResult(r)) return dryRunView(r.data, dryRunResultRefused(r), (r.dry_run_rollup?.unchecked ?? 0) > 0)
	return statusView(r.status, r.data)
}

// --- DE-5: the card's action button --------------------------------------------------------------

/** What a block card's footer button does: review a pending approval, answer a prompt, or open the block's results. */
export type CardActionKind = "review" | "answer" | "recover" | "results"

export interface CardAction {
	kind: CardActionKind
	label: string
	icon: string
	tone: "warning" | "primary"
	/** The pane the button opens: the Build pane (left, the block's Configure tab with its decision card) or the Data pane (right). */
	pane: "left" | "right"
}

/**
 * DE-5: the one button a block card carries once a run has reached it (SOAR_BUILDER_DESIGN.md section 3.4 item 5).
 * Awaiting an approval: "Review approval"; awaiting an answer: "Answer" (both open the Build pane, where the decision
 * card sits); anything else, a dry run's "Would run" included: "View results" (the Data pane). There is no Approve or
 * Deny here: a decision is only ever taken on the approval card. SB-15: a block waiting for a User Input answer in
 * Shuffle: "Check or skip" (the Build pane, where its recovery card sits). Null before the block has an outcome (no
 * result, pending or running). RB-28D: `runGone`, the open run can no longer be read by this analyst: nothing is
 * decided from it any more, so a block awaiting a person reads "View results" (its last result) instead.
 */
export function cardAction(
	r: { status: string; data?: unknown; can_check_shuffle?: unknown } | null | undefined,
	opts: { runGone?: boolean } = {}
): CardAction | null {
	// Pending (marked at launch, or never reached by a stopped run) and running blocks have no outcome yet: no button,
	// so a run that just started doesn't fill the canvas with "View results" on blocks that have none.
	if (!r || r.status === "pending" || r.status === "running") return null
	if (opts.runGone) return { kind: "results", label: "View results", icon: "carbon:arrow-right", tone: "primary", pane: "right" }
	if (r.status === "awaiting_approval") {
		return { kind: "review", label: "Review approval", icon: "carbon:locked", tone: "warning", pane: "left" }
	}
	if (r.status === "awaiting_prompt") return { kind: "answer", label: "Answer", icon: "carbon:help", tone: "primary", pane: "left" }
	// SB-15: a block waiting for a User Input answer in Shuffle is settled from its recovery card (Check in Shuffle, Skip),
	// which sits in the Build pane: the button opens it there, never the Data pane, which has neither.
	if (isShuffleWaiting(r.status, r.data)) {
		const label = r.can_check_shuffle === true ? WAITING_CARD_ACTION : WAITING_CARD_ACTION_NO_CHECK
		return { kind: "recover", label, icon: WAITING_INPUT_VIEW.icon, tone: "warning", pane: "left" }
	}
	return { kind: "results", label: "View results", icon: "carbon:arrow-right", tone: "primary", pane: "right" }
}

/** What a started-but-unfinished block is doing, for the run timeline's duration column (its bar has no end yet). */
const IN_FLIGHT_LABEL: Readonly<Record<string, string>> = {
	awaiting_prompt: "waiting for an answer",
	awaiting_approval: "waiting for approval",
	running: "running",
	interrupted: "interrupted"
}

/** The label of a block that started and has not finished: its own phrase, else its status view's word. */
export function inFlightLabel(s: string, data?: unknown): string {
	// SB-15: a block parked at a User Input step in Shuffle is waiting for a person there, not "interrupted"
	if (isShuffleWaiting(s, data)) return WAITING_IN_FLIGHT
	return own(IN_FLIGHT_LABEL, s) ?? statusView(s, data).word
}

/** D34: how many times an interrupted block was run again (R18 `attempt`), as text; '' for 0 or anything not a count. */
export function attemptText(a: unknown): string {
	return typeof a === "number" && Number.isInteger(a) && a > 0 ? `Re-run attempt ${a}` : ""
}

export function lineCount(t: string | null | undefined): number {
	return t ? t.split("\n").length : 0
}

/** Over 4 lines or 240 characters, a card collapses the text behind a "Show all" toggle. */
export function needsCollapse(t: string | null | undefined): boolean {
	if (!t) return false
	return lineCount(t) > COLLAPSE_LINES || t.length > COLLAPSE_CHARS
}

export function collapseLabel(t: string): string {
	const lines = lineCount(t)
	if (lines > COLLAPSE_LINES) return `Show all (${lines.toLocaleString()} lines)`
	return `Show all (${t.length.toLocaleString()} characters)`
}

/** A run row's name: the block's label, a sub-playbook's inner block as "parent › type", else the type. */
export function timelineLabel(id: string, type: string, labels: Record<string, string>, typeLabels: Record<string, string>): string {
	const mine = own(labels, id)
	if (mine) return mine
	const slash = id.indexOf("/")
	if (slash > 0) {
		const parent = id.substring(0, slash) // rb-allow-slice: the parent block id, not display truncation
		return `${own(labels, parent) ?? parent} › ${own(typeLabels, type) ?? type}`
	}
	return own(typeLabels, type) ?? type
}

export function sameRecord(a: Record<string, unknown>, b: Record<string, unknown>): boolean {
	const ka = Object.keys(a)
	if (ka.length !== Object.keys(b).length) return false
	return ka.every(k => Object.hasOwn(b, k) && a[k] === b[k])
}

// --- interim placement (until D12 layout.ts measures cards) ---------------------------------------

/** The nominal box a card takes on the canvas, with room around it. */
export const CARD_BOX = { w: 336, h: 164 }
const COLUMN_SNAP = 40

/**
 * Spreads positions so no two cards overlap a nominal box. Push-only: columns (x within 40px) move
 * right, cards in a column move down, nothing moves left or up. Running it again changes nothing.
 */
export function spreadToFit(
	points: { id: string; x: number; y: number }[],
	box: { w: number; h: number } = CARD_BOX
): Record<string, { x: number; y: number }> {
	const sorted = [...points].sort((a, b) => a.x - b.x || a.y - b.y)
	const columns: { minX: number; items: { id: string; x: number; y: number }[] }[] = []
	for (const p of sorted) {
		const last = columns[columns.length - 1]
		if (last && p.x - last.minX <= COLUMN_SNAP) last.items.push(p)
		else columns.push({ minX: p.x, items: [p] })
	}
	const out: Record<string, { x: number; y: number }> = {}
	let prevMaxX = Number.NEGATIVE_INFINITY
	for (const col of columns) {
		const dx = Math.max(0, prevMaxX + box.w - col.minX)
		let prevY = Number.NEGATIVE_INFINITY
		let maxX = Number.NEGATIVE_INFINITY
		for (const p of [...col.items].sort((a, b) => a.y - b.y)) {
			const x = p.x + dx
			const y = Math.max(p.y, prevY + box.h)
			out[p.id] = { x, y }
			prevY = y
			maxX = Math.max(maxX, x)
		}
		prevMaxX = maxX
	}
	return out
}

function overlaps(a: { x: number; y: number }, b: { x: number; y: number }, box: { w: number; h: number }): boolean {
	return Math.abs(a.x - b.x) < box.w && Math.abs(a.y - b.y) < box.h
}

/** The first spot at or below `start` whose box touches no occupied box. */
export function freeSpot(
	start: { x: number; y: number },
	occupied: { x: number; y: number }[],
	box: { w: number; h: number } = CARD_BOX
): { x: number; y: number } {
	const spot = { x: start.x, y: start.y }
	for (let i = 0; i < 1000 && occupied.some(o => overlaps(spot, o, box)); i++) spot.y += box.h
	return spot
}

/** Whether any two points' nominal boxes overlap. */
export function anyOverlap(points: { x: number; y: number }[], box: { w: number; h: number } = CARD_BOX): boolean {
	for (let i = 0; i < points.length; i++) {
		for (let j = i + 1; j < points.length; j++) {
			if (overlaps(points[i], points[j], box)) return true
		}
	}
	return false
}

/**
 * A loaded graph's positions: left as they are when no two cards overlap, else spread (push-only),
 * with how many blocks moved so the builder can say so.
 */
export function spreadIfOverlapping(
	points: { id: string; x: number; y: number }[],
	box: { w: number; h: number } = CARD_BOX
): { positions: Record<string, { x: number; y: number }>; moved: number } {
	if (!anyOverlap(points, box)) {
		return { positions: Object.fromEntries(points.map(p => [p.id, { x: p.x, y: p.y }])), moved: 0 }
	}
	const positions = spreadToFit(points, box)
	const moved = points.filter(p => {
		const q = own(positions, p.id)
		return !!q && (q.x !== p.x || q.y !== p.y)
	}).length
	return { positions, moved }
}

// --- times (shared by the run timeline and the result viewer) --------------------------------------

/**
 * An ISO time as epoch milliseconds. The engine stores naive UTC (MySQL DATETIME), so a time without
 * "Z" or an offset is read as UTC. Empty or unreadable is NaN.
 */
export function isoMs(iso?: string | null): number {
	if (!iso) return Number.NaN
	const s = String(iso).trim()
	if (!s) return Number.NaN
	const zoned = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(s) || !s.includes("T") ? s : `${s}Z`
	const t = Date.parse(zoned)
	return Number.isNaN(t) ? Number.NaN : t
}

/** A time as a line says it: "today 10:31", else its date and time ("2026-12-20 10:31"); empty when unreadable. */
export function dayText(iso?: string | null, now = Date.now()): string {
	const at = clockText(iso)
	if (!at) return ""
	const [day, time = ""] = at.local.split(" ")
	const hm = time.split(":").slice(0, 2).join(":") // rb-allow-slice: hours and minutes of a time
	return clockText(new Date(now).toISOString())?.local.startsWith(day) ? `today ${hm}` : `${day} ${hm}`
}

/** How precise a stored duration is: whole seconds (MySQL DATETIME) or milliseconds. */
export type DurationPrecision = "s" | "ms"

/** Whether an ISO time carries no fraction of a second (none, or all zeros); null when unreadable. */
function wholeSecondIso(iso: string | null | undefined): boolean | null {
	if (!Number.isFinite(isoMs(iso))) return null
	const m = /T\d{2}:\d{2}:\d{2}(?:\.(\d+))?/.exec(String(iso))
	if (!m) return null
	return !m[1] || /^0+$/.test(m[1])
}

/**
 * RB-19: the precision of the given times: "s" when every readable one is a whole second (the backend writes
 * ".000Z" for a DATETIME), "ms" when any carries a fraction, null when none is readable.
 */
export function isoPrecision(...isos: (string | null | undefined)[]): DurationPrecision | null {
	let seen = false
	for (const iso of isos) {
		const whole = wholeSecondIso(iso)
		if (whole === null) continue
		seen = true
		if (!whole) return "ms"
	}
	return seen ? "s" : null
}

/**
 * RB-19: a block result's duration precision: the server's `duration_precision` when it sent one ("s" or "ms"),
 * else inferred from its started/finished times; null when neither tells.
 */
export function nodeDurationPrecision(
	n: { duration_precision?: unknown; started_at?: string | null; finished_at?: string | null } | null | undefined
): DurationPrecision | null {
	if (!n) return null
	if (n.duration_precision === "s" || n.duration_precision === "ms") return n.duration_precision
	return isoPrecision(n.started_at, n.finished_at)
}

/**
 * RB-19: the builder's one duration formatter (the timeline, the run log, the result viewer and the block's last
 * run all use it). Millisecond precision reads "412 ms", "1.3 s" or "2.1 min"; whole-second precision ("s": both
 * times were stored without fractions) never claims what it can't know: "under 1 s" below a second, then "3 s",
 * never "0 ms" or "3.0 s". Empty when it is not a finite, non-negative number.
 */
export function durationText(ms: number | null | undefined, precision: DurationPrecision | null = "ms"): string {
	if (ms == null || !Number.isFinite(ms) || ms < 0) return ""
	if (precision === "s") {
		if (ms < 1000) return "under 1 s"
		if (ms < 60000) return `${Math.round(ms / 1000)} s`
		return `${(ms / 60000).toFixed(1)} min`
	}
	if (ms < 1000) return `${Math.round(ms)} ms`
	if (ms < 60000) return `${(ms / 1000).toFixed(1)} s`
	return `${(ms / 60000).toFixed(1)} min`
}

function pad(n: number, width = 2): string {
	return String(n).padStart(width, "0")
}

/**
 * A time: local "YYYY-MM-DD HH:MM:SS" and the UTC ISO string (with its milliseconds, for a title or `datetime`); null
 * when unreadable. DE-9: human-facing times carry no milliseconds; `{ ms: true }` (the debugger's log, section 6.2)
 * adds them: "YYYY-MM-DD HH:MM:SS.mmm".
 */
export function clockText(iso?: string | null, opts: { ms?: boolean } = {}): { local: string; utc: string } | null {
	const ms = isoMs(iso)
	if (!Number.isFinite(ms)) return null
	const d = new Date(ms)
	const seconds = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
	const local = opts.ms === true ? `${seconds}.${pad(d.getMilliseconds(), 3)}` : seconds
	return { local, utc: d.toISOString() }
}
