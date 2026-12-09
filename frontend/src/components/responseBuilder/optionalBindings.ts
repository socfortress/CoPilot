// CF-8: optional bindings with a default (a block-output binding that may read a block that didn't run), as pure
// functions (no Vue, no I/O). One module for the client copies of the backend's rules, so the binding editor, the
// datapath picker, the card, the issues list and the run view can never disagree:
//
// - schema/playbooks.py: `NodeRef.optional` / `default`, `BINDING_DEFAULT_MAX`;
// - validate.py: `binding_default_problem`, `_optional_issues`, `_optional_reach_issues` and their fixed texts, verbatim;
// - executor.py: `_dependency_map` + `change_ancestors` (the blocks whose output or outcome can reach a change action).
//
// The client checks are advisory: the server's /validate stays authoritative (its Unicode tables may differ from the
// browser's). Nothing here cuts or rewrites a value: a default is stored exactly as typed.
//
// A for-each list is never optional on the canvas: the builder offers no switch there, and every way a graph reaches
// the canvas (loadPlaybook, openRun, undo / redo, paste) rebuilds `foreach` as `{node, path}`, so an imported list's
// `optional` / `default` is dropped on load (the list then waits for its block, which is what the server requires).
// The server's `optional_foreach_list` can therefore only come from /validate, never from these client checks.
import type { PlaybookNodeRef } from "@/types/playbooks.d"
import { isDeepMetaPath, isMetaPath } from "./failurePaths"
import { isTerminalId, isVirtualEdge } from "./graphView"

/** The longest default an optional binding may carry, in code points (schema/playbooks.py BINDING_DEFAULT_MAX). */
export const BINDING_DEFAULT_MAX = 1000

/** The backend's fixed texts for the CF-8 checks (validate.py FIXED_MESSAGES), verbatim. */
export const OPTIONAL_TEXTS = {
	optional_not_allowed_on_change: "A change action's inputs can't be optional: an endpoint action never runs on a default value.",
	default_without_optional: "A default value is set only on an optional binding (one that may read a block that didn't run).",
	invalid_optional_flag: "An optional binding's 'optional' setting must be true or false.",
	invalid_binding_default:
		"An optional binding's default must be plain single-line text of at most 1,000 characters with " +
		"no control or formatting characters, a number, or true/false.",
	optional_foreach_list: "A for-each list can't be optional: bind it to a block that always runs.",
	optional_reaches_change:
		"This block feeds a change action (its data or its flow reaches one), so its inputs can't be optional: an " +
		"endpoint action never runs on, or because of, a default value.",
	optional_meta_path:
		"block_status and block_error resolve for a block that ran or failed; a block that was skipped or decided still " +
		"closes this reader, and 'optional' doesn't change that."
} as const

/** What the switch does, shown beside it. */
export const OPTIONAL_HELP =
	"Uses the default when the block was skipped, denied, withdrawn or failed, or its approval expired; still waits while " +
	"it is pending; never on a block that feeds a change action, and never after a Prompt that expired unanswered: that " +
	"closes this block instead."

/** Why stray keys on an input the server never lets be optional (a Prompt's question, a choice) should be cleared. */
export const OPTIONAL_NOT_OFFERED = "This input doesn't take an optional binding: clear its optional setting."

/** The switch's label: what it does, so it never reads like the field header's "Optional" (not required). */
export const OPTIONAL_SWITCH_LABEL = "Use a default if the block didn't run"

/** The run view's tag on an input whose binding was optional when it ran (as the server recorded it). */
export const OPTIONAL_RUN_TAG = "default if not run"

/** Why the default field refused what was typed or pasted (the field keeps its value). */
export function refusedInputText(max: number): string {
	return (
		`Not entered: a default is one line of at most ${max.toLocaleString("en-US")} characters, ` +
		"with no tabs, line breaks or hidden characters."
	)
}

/** The run view's mark on an input that read its default. */
export const DEFAULT_USED_TEXT = "default used: the source block didn't run"

/**
 * The characters a default may never hold: control, format, surrogate, private use, line and paragraph separators
 * (a newline and a tab included), and sanitize.py's fillers (Hangul fillers, Khmer inherent vowels, the Braille
 * blank, the combining grapheme joiner). Spaces (Zs) are allowed.
 */
export const UNSAFE_DEFAULT_CATEGORIES = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Zl}\p{Zp}]/u
/** sanitize.py `_FILLERS`, by code point: characters that render as nothing but aren't in the categories above. */
export const DEFAULT_FILLERS: ReadonlySet<number> = new Set([0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0, 0x034F])

/** Whether one character (a code point) may not be in a default. */
function unsafeChar(ch: string): boolean {
	return UNSAFE_DEFAULT_CATEGORIES.test(ch) || DEFAULT_FILLERS.has(ch.codePointAt(0) ?? -1)
}

/** A text's length as Python's len() counts it: code points (a lone surrogate is one). */
export function codePoints(s: string): number {
	return Array.from(s).length
}

/** How many unsafe characters a text holds. */
export function unsafeCount(s: string): number {
	return Array.from(s).filter(unsafeChar).length
}

/** Whether a text holds any character a default may not (a tab, a newline, a format or filler character...). */
export function hasUnsafe(s: string): boolean {
	return Array.from(s).some(unsafeChar)
}

/**
 * validate.py `binding_default_problem`: whether a value can't be an optional binding's default. Fine: null or
 * absent, a bool, a finite number whose text is at most `max` characters, a string of at most `max` code points with
 * no unsafe character. Anything else (an object, a list, NaN, too long, an unsafe character) is a problem.
 */
export function defaultProblem(v: unknown, max: number = BINDING_DEFAULT_MAX): boolean {
	if (v === null || v === undefined || typeof v === "boolean") return false
	if (typeof v === "number") return !Number.isFinite(v) || codePoints(String(v)) > max
	if (typeof v === "string") return codePoints(v) > max || hasUnsafe(v)
	return true
}

/** A block-output binding as the checks read it: its own keys, read from `unknown`. */
export interface OptionalRef {
	node: string
	path: string | null
	/** Whether the binding has its own `optional` key, and its value (any JSON, checked by the callers). */
	hasOptional: boolean
	optional: unknown
	/** Whether the binding has its own `default` key, and its value. */
	hasDefault: boolean
	default: unknown
}

function isRecord(v: unknown): v is Record<string, unknown> {
	return v !== null && typeof v === "object" && !Array.isArray(v)
}

/** The binding as a block-output reference (an object with a string `node`), else null. */
export function refOf(b: unknown): OptionalRef | null {
	if (!isRecord(b) || !Object.hasOwn(b, "node") || typeof b.node !== "string") return null
	const hasOptional = Object.hasOwn(b, "optional")
	const hasDefault = Object.hasOwn(b, "default")
	return {
		node: b.node,
		path: typeof b.path === "string" ? b.path : null,
		hasOptional,
		optional: hasOptional ? b.optional : undefined,
		hasDefault,
		default: hasDefault ? b.default : undefined
	}
}

/** Whether a binding is a block-output reference marked optional (exactly `optional: true`). */
export function isOptionalRef(b: unknown): boolean {
	return refOf(b)?.optional === true
}

/**
 * A binding's own `optional` / `default` keys, copied exactly as stored (invalid values included, so the server still
 * judges them: an imported graph may hold any JSON there); {} for anything that is not a block-output reference.
 */
export function optionalKeys(b: unknown): Pick<PlaybookNodeRef, "optional" | "default"> {
	const ref = refOf(b)
	if (!ref) return {}
	const out: Pick<PlaybookNodeRef, "optional" | "default"> = {}
	if (ref.hasOptional) out.optional = ref.optional as PlaybookNodeRef["optional"]
	if (ref.hasDefault) out.default = ref.default as PlaybookNodeRef["default"]
	return out
}

/**
 * The reference with the switch turned on (`optional: true`) or off (both keys removed, every other key kept in its
 * order), so a binding turned off again serializes exactly as before it was turned on.
 */
export function withOptional(ref: PlaybookNodeRef, on: boolean): PlaybookNodeRef {
	if (on) return { ...ref, optional: true }
	const { optional: _optional, default: _default, ...rest } = ref
	return rest
}

/** The reference with its default set as typed (never trimmed); an empty text removes the key. */
export function withDefault(ref: PlaybookNodeRef, text: string): PlaybookNodeRef {
	if (text === "") {
		const { default: _default, ...rest } = ref
		return rest
	}
	return { ...ref, default: text }
}

/** A default as the editor and the card show it: its text, '' when unset. */
export function defaultText(b: unknown): string {
	const v = refOf(b)?.default
	if (v === null || v === undefined) return ""
	if (typeof v === "string") return v
	if (typeof v === "number" || typeof v === "boolean") return String(v)
	try {
		return JSON.stringify(v) ?? String(v)
	} catch {
		return String(v)
	}
}

/** The block shape these checks read (a canvas block satisfies it). */
export interface OptionalNode {
	id: string
	data: {
		def: { type: string; risk?: string | null }
		bindings: Record<string, unknown>
		foreach?: unknown
	}
}

/** The edge shape these checks read. */
export interface OptionalEdge {
	id?: unknown
	source: string
	target: string
}

/**
 * executor.py `_dependency_map` + `change_ancestors`: every block a change block depends on, directly or further up
 * (its block-output sources, its for-each list and the blocks wired into it, on any branch). Start / End and derived
 * edges are not graph, and a reference to the block itself or to a block not drawn is ignored.
 */
export function changeAncestors(nodes: readonly OptionalNode[], edges: readonly OptionalEdge[]): Set<string> {
	const real = nodes.filter(n => !isTerminalId(n.id))
	const ids = new Set(real.map(n => n.id))
	const deps = new Map<string, Set<string>>(real.map(n => [n.id, new Set<string>()]))
	for (const n of real) {
		const mine = deps.get(n.id) as Set<string>
		for (const b of Object.values(n.data.bindings || {})) {
			const ref = refOf(b)
			if (ref && ids.has(ref.node) && ref.node !== n.id) mine.add(ref.node)
		}
		const fe = refOf(n.data.foreach)
		if (fe && ids.has(fe.node) && fe.node !== n.id) mine.add(fe.node)
	}
	for (const e of edges) {
		if (isVirtualEdge(e)) continue
		if (deps.has(e.target) && ids.has(e.source) && e.source !== e.target) deps.get(e.target)?.add(e.source)
	}
	const stack = real.filter(n => n.data.def.risk === "change").map(n => n.id)
	const seen = new Set<string>()
	while (stack.length) {
		const id = stack.pop() as string
		for (const dep of deps.get(id) ?? []) {
			if (!seen.has(dep)) {
				seen.add(dep)
				stack.push(dep)
			}
		}
	}
	return seen
}

/** The input definition fields the switch reads. */
export interface OptionalInputDef {
	name: string
	kind?: string
	optional_allowed?: boolean
}

/** What the Optional switch of one input shows. */
export interface OptionalSwitchState {
	/** The switch is offered (a block-output binding of an input the server allows to be optional). */
	show: boolean
	/** The binding is optional (exactly `optional: true`). */
	on: boolean
	/** The switch can't be turned on (a reason below); a switch already on can always be turned off. */
	disabled: boolean
	/** Why it can't (or why being optional changes nothing / is refused): a fixed text, '' when nothing applies. */
	reason: string
	/** The binding carries `optional` / `default` keys it shouldn't (hidden switch, a non-bool flag, an orphan default). */
	stray: boolean
	/** The fixed text of the stray keys' issue, '' when not stray. */
	strayText: string
}

/** Whether the server says this input can't be optional: `optional_allowed` exactly false, or a choice. */
function notOffered(input: OptionalInputDef | null | undefined): boolean {
	return !!input && (input.optional_allowed === false || input.kind === "select")
}

/** The Optional switch of `input` on `node`; `feeding` is changeAncestors of the whole canvas. */
export function optionalSwitchState(node: OptionalNode, input: OptionalInputDef | null | undefined, feeding: ReadonlySet<string>): OptionalSwitchState {
	const ref = input ? refOf(node.data.bindings?.[input.name]) : null
	const isChange = node.data.def.risk === "change"
	const show = !!ref && !!input && input.optional_allowed === true && !isChange && input.kind !== "select"
	const on = ref?.optional === true
	let reason = ""
	if (ref && (isMetaPath(ref.path) || isDeepMetaPath(ref.path))) reason = OPTIONAL_TEXTS.optional_meta_path
	else if (feeding.has(node.id)) reason = OPTIONAL_TEXTS.optional_reaches_change
	let strayText = ""
	if (ref && (ref.hasOptional || ref.hasDefault)) {
		const hasDef = ref.default !== null && ref.default !== undefined
		if (ref.hasOptional && typeof ref.optional !== "boolean") strayText = OPTIONAL_TEXTS.invalid_optional_flag
		else if (isChange && (ref.optional === true || hasDef)) strayText = OPTIONAL_TEXTS.optional_not_allowed_on_change
		else if (hasDef && ref.optional !== true) strayText = OPTIONAL_TEXTS.default_without_optional
		// keys on an input the server refuses to be optional (`optional_allowed: false`, or a choice): offer to clear them.
		// An absent `optional_allowed` is unknown, not a refusal (a client-built input def): no switch, no warning.
		else if (!show && notOffered(input) && (ref.optional === true || hasDef)) strayText = OPTIONAL_NOT_OFFERED
		// a default no text field can hold (an object or a list)
		else if (on && hasDef && !["string", "number", "boolean"].includes(typeof ref.default)) strayText = OPTIONAL_TEXTS.invalid_binding_default
	}
	return { show, on, disabled: !!reason && !on, reason, stray: !!strayText, strayText }
}

/** One client CF-8 issue: its kind (PlaybookIssue's) and the input it is on. */
export type OptionalIssueKind =
	| "invalid-optional-flag"
	| "invalid-binding-default"
	| "default-without-optional"
	| "optional-on-change"
	| "optional-reaches-change"

export interface OptionalIssue {
	kind: OptionalIssueKind
	input?: string
}

/** The backend code of each client CF-8 check. */
export const OPTIONAL_KIND_CODE: Record<OptionalIssueKind, keyof typeof OPTIONAL_TEXTS> = {
	"invalid-optional-flag": "invalid_optional_flag",
	"invalid-binding-default": "invalid_binding_default",
	"default-without-optional": "default_without_optional",
	"optional-on-change": "optional_not_allowed_on_change",
	"optional-reaches-change": "optional_reaches_change"
}

/**
 * validate.py `_optional_issues` and `_optional_reach_issues`, on one block, in the server's order per input (flag,
 * default, default without optional, change). The `optional_meta_path` warning is the server's alone (it changes
 * nothing, so the client has nothing to fix), and so is `optional_foreach_list` (a canvas for-each list never carries
 * the keys: see the header). `feeding` is changeAncestors of the canvas; `max` the catalogue's binding_default_max.
 */
export function optionalIssues(node: OptionalNode, feeding: ReadonlySet<string>, max: number = BINDING_DEFAULT_MAX): OptionalIssue[] {
	const out: OptionalIssue[] = []
	const isChange = node.data.def.risk === "change"
	const reaching: string[] = []
	for (const [input, b] of Object.entries(node.data.bindings || {})) {
		const ref = refOf(b)
		if (!ref) continue
		const opt = ref.hasOptional ? ref.optional : false
		const def = ref.hasDefault ? ref.default : null
		const hasDef = def !== null && def !== undefined
		if (typeof opt !== "boolean") out.push({ kind: "invalid-optional-flag", input })
		if (defaultProblem(def, max)) out.push({ kind: "invalid-binding-default", input })
		if (hasDef && opt !== true) out.push({ kind: "default-without-optional", input })
		if (isChange && (opt !== false || hasDef)) out.push({ kind: "optional-on-change", input })
		if (!isChange && opt === true && !isMetaPath(ref.path) && feeding.has(node.id)) reaching.push(input)
	}
	for (const input of reaching) out.push({ kind: "optional-reaches-change", input })
	return out
}
