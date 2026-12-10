// Shuffle in the Response Builder (SH2; SHUFFLE_INTEGRATION.md, Phase 1), as pure functions: no Vue, no I/O.
// The customer whose Shuffle org a playbook uses, an action's risk from its declared risk and Shuffle's safety
// hints (fail closed), the block type that risk places, an action's JSON Schema as configure fields, the
// `arguments` literal those fields write, the issues a block shows, and a Shuffle run's output as a view.
//
// Everything Shuffle sends is untrusted text: callers show it through `visibleText` or mustache, never as markup.
import type { Badge } from "./blockView"
import type {
	PlaybookBinding,
	ShuffleActionHints,
	ShuffleCategory,
	ShuffleInputSchema,
	ShuffleRisk,
	ShuffleRunStep,
	ShuffleSchemaProperty
} from "@/types/playbooks.d"
import { clockText, NOT_SET } from "./blockView"
import { anyToolCategory, categoryKeyOf, categoryViews, missingCategories, toolNeededText } from "./shuffleCategories"
import { hasHiddenChars } from "./untrustedText"

/** The Apps & Actions app every Shuffle entry is listed under. */
export const SHUFFLE_APP_ID = "shuffle"
/** What a Shuffle entry's egress names as the way the data leaves ("Sends data to TheHive 5 via Shuffle"). */
export const SHUFFLE_EGRESS_VIA = "Shuffle"

export const SHUFFLE_RISKS: readonly ShuffleRisk[] = ["read", "write", "change"]

/** The action block type per risk (the server re-checks the action and refuses a weaker type). */
export const SHUFFLE_ACTION_TYPE: Readonly<Record<ShuffleRisk, string>> = {
	read: "shuffle_action_read",
	write: "shuffle_action_write",
	change: "shuffle_action_change"
}

/** The workflow block type per risk, when the backend splits it; else the one generic type below. */
export const SHUFFLE_WORKFLOW_TYPE: Readonly<Record<ShuffleRisk, string>> = {
	read: "shuffle_workflow_read",
	write: "shuffle_workflow_write",
	change: "shuffle_workflow_change"
}
export const SHUFFLE_WORKFLOW_GENERIC = "shuffle_workflow"

const ACTION_TYPES: ReadonlySet<string> = new Set(Object.values(SHUFFLE_ACTION_TYPE))
const WORKFLOW_TYPES: ReadonlySet<string> = new Set([...Object.values(SHUFFLE_WORKFLOW_TYPE), SHUFFLE_WORKFLOW_GENERIC])

export function isShuffleAction(type: unknown): boolean {
	return typeof type === "string" && ACTION_TYPES.has(type)
}
export function isShuffleWorkflow(type: unknown): boolean {
	return typeof type === "string" && WORKFLOW_TYPES.has(type)
}
export function isShuffleType(type: unknown): boolean {
	return isShuffleAction(type) || isShuffleWorkflow(type)
}

/** SB-5: the Shuffle datastore block types (backend domain/shuffle.py DATASTORE_TYPE): the org's key-value store. */
export const SHUFFLE_DATASTORE_TYPE = {
	read: "shuffle_datastore_read",
	write: "shuffle_datastore_write",
	delete: "shuffle_datastore_delete"
} as const
const DATASTORE_TYPES: ReadonlySet<string> = new Set(Object.values(SHUFFLE_DATASTORE_TYPE))

/**
 * SB-5: whether a block type is one of the Shuffle datastore blocks. Deliberately NOT part of isShuffleType: those
 * blocks use no app run and no workflow, so the catalogue's action / workflow builder, BlockConfig's Shuffle action
 * card, SB-4's runs-blocked warning and the Shuffle run summary must never see them.
 */
export function isShuffleDatastoreType(type: unknown): boolean {
	return typeof type === "string" && DATASTORE_TYPES.has(type)
}

/** The risk a Shuffle block type carries; null for the generic workflow type (its risk is the workflow's). */
export function riskOfShuffleType(type: string): ShuffleRisk | null {
	for (const r of SHUFFLE_RISKS) {
		if (SHUFFLE_ACTION_TYPE[r] === type || SHUFFLE_WORKFLOW_TYPE[r] === type) return r
	}
	return null
}

// --- the customer ------------------------------------------------------------------------------------

function code(v: unknown): string | null {
	return typeof v === "string" && v.trim() ? v.trim() : null
}

/** How long the typed run customer settles before Shuffle is asked for it (a free-text field). */
export const SHUFFLE_CUSTOMER_DEBOUNCE_MS = 400

/** Where the customer whose Shuffle is listed came from. */
export type ShuffleCustomerSource = "launch" | "run" | "alert" | "global"

const SOURCE_WORDS: Readonly<Record<Exclude<ShuffleCustomerSource, "launch">, string>> = {
	run: "the open run",
	alert: "the alert",
	global: "the customer filter"
}

export interface ShuffleScope {
	code: string | null
	source: ShuffleCustomerSource | null
	/** Said on the Shuffle app when the customer listed isn't the one a launch sends; null when it is. */
	note: string | null
}

/**
 * The customer whose Shuffle org the catalogue lists, from what the next launch sends first: the run's customer
 * (Run inputs, which the alert fills), else the open run's, else the alert's, else the global filter's only when it
 * holds exactly one customer; null when none is known (the catalogue then asks the analyst to pick one). Anything
 * but the launch's own customer comes with a note: a launch without it as the run's customer can't use Shuffle.
 */
export function resolveShuffleScope(o: {
	launch?: string | null
	run?: string | null
	alert?: string | null
	global?: readonly unknown[] | null
}): ShuffleScope {
	const launch = code(o.launch)
	if (launch) return { code: launch, source: "launch", note: null }
	const global = Array.isArray(o.global) && o.global.length === 1 ? code(o.global[0]) : null
	const found: [Exclude<ShuffleCustomerSource, "launch">, string | null][] = [
		["run", code(o.run)],
		["alert", code(o.alert)],
		["global", global]
	]
	for (const [source, c] of found) {
		if (!c) continue
		return {
			code: c,
			source,
			note: `Listing ${c}'s Shuffle from ${SOURCE_WORDS[source]}: a launch uses it only once ${c} is the run's customer in Run inputs`
		}
	}
	return { code: null, source: null, note: null }
}

/** The customer whose Shuffle org the catalogue lists (resolveShuffleScope's code). */
export function resolveShuffleCustomer(o: Parameters<typeof resolveShuffleScope>[0]): string | null {
	return resolveShuffleScope(o).code
}

// --- risk ---------------------------------------------------------------------------------------------

const RANK: Readonly<Record<ShuffleRisk, number>> = { read: 0, write: 1, change: 2 }

function worst(a: ShuffleRisk, b: ShuffleRisk): ShuffleRisk {
	return RANK[a] >= RANK[b] ? a : b
}

function isRisk(v: unknown): v is ShuffleRisk {
	return v === "read" || v === "write" || v === "change"
}

/**
 * An action's or workflow's risk: the declared risk (an unknown or absent one is `change`: fail closed), raised
 * by Shuffle's hints when they say worse (destructive → change; not marked read-only → at least write).
 */
export function shuffleRisk(risk: unknown, hints?: unknown): ShuffleRisk {
	const declared: ShuffleRisk = isRisk(risk) ? risk : "change"
	if (!hints || typeof hints !== "object" || Array.isArray(hints)) return declared
	const h = hints as ShuffleActionHints
	const fromHints: ShuffleRisk = h.destructive === true ? "change" : h.read_only === true ? "read" : "write"
	return worst(declared, fromHints)
}

/**
 * The block type an action or workflow of this risk places: its own type when the registry offers it, else the
 * next stronger one (a stronger type is safe; the server refuses a weaker one), and for a workflow the generic
 * `shuffle_workflow` last; null when the registry offers none.
 */
export function blockTypeFor(
	kind: "action" | "workflow",
	risk: ShuffleRisk,
	registry: ReadonlySet<string>,
	/** The type the server names for it: used when registered and of this kind, and never weaker than `risk`. */
	suggested?: unknown
): string | null {
	const table = kind === "action" ? SHUFFLE_ACTION_TYPE : SHUFFLE_WORKFLOW_TYPE
	if (typeof suggested === "string" && registry.has(suggested)) {
		const r = riskOfShuffleType(suggested)
		const ofKind = kind === "action" ? isShuffleAction(suggested) : isShuffleWorkflow(suggested)
		if (r && ofKind && RANK[r] >= RANK[risk]) return suggested
	}
	for (const r of SHUFFLE_RISKS) {
		if (RANK[r] < RANK[risk]) continue
		if (registry.has(table[r])) return table[r]
	}
	if (kind === "workflow" && registry.has(SHUFFLE_WORKFLOW_GENERIC)) return SHUFFLE_WORKFLOW_GENERIC
	return null
}

/**
 * SH6: whether a block of `type` can hold an action or workflow of `risk` (the server refuses a weaker type): the
 * generic workflow type takes the workflow's own risk, so it holds any.
 */
export function shuffleTypeHolds(type: string, risk: ShuffleRisk): boolean {
	const own = riskOfShuffleType(type)
	if (own === null) return isShuffleWorkflow(type)
	return RANK[own] >= RANK[risk]
}

/** SH6: what a library row says about the Shuffle apps (and, SH10, the "any tool" categories) a template needs. */
export interface LibraryShuffleView {
	/** "Uses Shuffle: IRIS_v2, TheHive 5, any EDR tool". */
	uses: string
	/** "This customer's Shuffle has no: IRIS_v2"; null when none is missing or it isn't known. */
	missing: string | null
	/** SH10: one chip per category with no usable tool ("Needs an EDR tool chosen in Shuffle"); [] when none or unknown. */
	missingTools: string[]
	/**
	 * SB-8D: the apps this customer's Shuffle has no saved credential for (the server's `shuffle_unready_apps`, every
	 * name whole); absent when none is listed or it isn't known.
	 */
	unready?: string
	/**
	 * SB-25D: the apps whose actions CoPilot didn't read for this customer (the server's `shuffle_unchecked_apps`, every
	 * name whole): a launch refuses their blocks; absent when none is listed or it isn't known.
	 */
	unchecked?: string
}

function nameList(v: unknown): string[] {
	if (!Array.isArray(v)) return []
	const out: string[] = []
	for (const x of v) {
		if (typeof x === "string" && x.trim() && !out.includes(x)) out.push(x)
	}
	return out
}

/** A category as the library names it: the mirror's display name for a known one, else as sent. */
export function categoryDisplay(name: string): string {
	const key = categoryKeyOf(name)
	return (key && anyToolCategory(key)?.display) || name
}

/** Whether the library answer made a per-customer claim about Shuffle (it was listed for a customer). */
function serverClaimed(p: { shuffle_missing_apps?: unknown; shuffle_available?: unknown }): boolean {
	return Array.isArray(p.shuffle_missing_apps) || typeof p.shuffle_available === "boolean"
}

/**
 * SH10: the "any tool" categories of a library row this customer's Shuffle has no usable tool for, by the names the row
 * sent: the server's `shuffle_missing_categories` when it sent a list; else, when given and the server made no
 * per-customer claim at all, from the customer's catalogue already read (`live`, the same customer's); else none (no
 * claim). Shared by the library rows and SB-27D's use-case templates. Pure.
 */
export function libraryMissingCategories(
	p: {
		requires_shuffle_categories?: unknown
		shuffle_missing_categories?: unknown
		shuffle_missing_apps?: unknown
		shuffle_available?: unknown
	},
	live?: readonly ShuffleCategory[] | null
): string[] {
	if (Array.isArray(p.shuffle_missing_categories)) return nameList(p.shuffle_missing_categories)
	// the live fallback only when the server made no claim for any customer: a row whose other Shuffle lines describe
	// the customer the library was listed for must never mix in chips about another one
	if (live && !serverClaimed(p)) return missingCategories(nameList(p.requires_shuffle_categories), categoryViews(live)) ?? []
	return []
}

/**
 * SH6: a library summary's Shuffle lines, every name whole and as sent (untrusted: shown as text); null when the
 * playbook uses no Shuffle app and no "any tool" category. `shuffle_missing_apps` null or absent is unknown: no
 * claim either way. SH10: the categories this customer's Shuffle has no usable tool for come from the server's
 * `shuffle_missing_categories` when it sent a list; else, when given and the server made no per-customer claim at
 * all, from the customer's catalogue already read (`live`, the same customer's); else no claim.
 */
export function libraryShuffleView(
	p: {
		requires_shuffle_apps?: unknown
		shuffle_missing_apps?: unknown
		shuffle_available?: unknown
		shuffle_unready_apps?: unknown
		shuffle_unchecked_apps?: unknown
		requires_shuffle_categories?: unknown
		shuffle_missing_categories?: unknown
	},
	live?: readonly ShuffleCategory[] | null
): LibraryShuffleView | null {
	const apps = nameList(p.requires_shuffle_apps)
	const categories = nameList(p.requires_shuffle_categories)
	if (!apps.length && !categories.length) return null
	const missing = nameList(p.shuffle_missing_apps)
	const missingCats = libraryMissingCategories(p, live)
	const unready = nameList(p.shuffle_unready_apps)
	const unchecked = nameList(p.shuffle_unchecked_apps)
	return {
		uses: `Uses Shuffle: ${[...apps, ...categories.map(c => `any ${categoryDisplay(c)} tool`)].join(", ")}`,
		missing: missing.length ? `This customer's Shuffle has no: ${missing.join(", ")}` : null,
		missingTools: missingCats.map(c => toolNeededText(categoryDisplay(c))),
		unready: unready.length ? `This customer's Shuffle has no saved credential for: ${unready.join(", ")}` : undefined,
		unchecked: unchecked.length
			? `CoPilot didn't load the actions of: ${unchecked.join(", ")} (this organization has more apps than CoPilot reads actions for)`
			: undefined
	}
}

/** A Shuffle entry's risk badge: an icon and a word. */
export const SHUFFLE_RISK_BADGE: Readonly<Record<ShuffleRisk, Badge>> = {
	read: { key: "read", icon: "carbon:view", word: "Read", tone: "success" },
	write: { key: "write", icon: "carbon:edit", word: "Writes", tone: "primary" },
	change: { key: "approval", icon: "carbon:locked", word: "Changes (needs approval)", tone: "error" }
}

export function shuffleRiskWord(risk: ShuffleRisk): string {
	return SHUFFLE_RISK_BADGE[risk].word
}

// --- the input schema as fields -----------------------------------------------------------------------

export type ShuffleFieldKind = "text" | "select" | "bool" | "number" | "json"

/** One configure field from a schema property (a PlaybookParamRow and a CatalogParamView, plus its control). */
export interface ShuffleField {
	name: string
	label: string
	required: boolean
	/** The schema's type, as sent (first non-"null" entry of a type list); null when it gives none. */
	type: string | null
	default: string | null
	description: string | null
	enum: string[] | null
	kind: ShuffleFieldKind
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

function asText(v: unknown): string | null {
	if (v === null || v === undefined) return null
	if (typeof v === "string") return v
	if (typeof v === "number" || typeof v === "boolean") return String(v)
	try {
		return JSON.stringify(v)
	} catch {
		return null
	}
}

function schemaType(t: unknown): string | null {
	if (typeof t === "string") return t || null
	if (Array.isArray(t)) {
		const first = t.find(x => typeof x === "string" && x !== "null")
		return typeof first === "string" ? first : null
	}
	return null
}

function kindOf(type: string | null, hasEnum: boolean): ShuffleFieldKind {
	if (hasEnum) return "select"
	if (type === "boolean") return "bool"
	if (type === "number" || type === "integer") return "number"
	if (type === "object" || type === "array") return "json"
	return "text"
}

/** An action's input schema as configure fields, in the schema's own order; [] for a malformed schema. */
export function schemaFields(schema: ShuffleInputSchema | null | undefined | unknown): ShuffleField[] {
	if (!isPlainObject(schema)) return []
	const props = schema.properties
	if (!isPlainObject(props)) return []
	const required = new Set(Array.isArray(schema.required) ? schema.required.filter((r): r is string => typeof r === "string") : [])
	const out: ShuffleField[] = []
	for (const name of Object.keys(props)) {
		if (!Object.hasOwn(props, name) || !name) continue
		const raw = props[name]
		const p: ShuffleSchemaProperty = isPlainObject(raw) ? (raw as ShuffleSchemaProperty) : {}
		const type = schemaType(p.type)
		const values = Array.isArray(p.enum) ? p.enum.map(asText).filter((x): x is string => x !== null) : []
		const title = typeof p.title === "string" && p.title.trim() ? p.title : name
		out.push({
			name,
			label: title,
			required: required.has(name),
			type,
			default: asText(p.default),
			description: typeof p.description === "string" && p.description ? p.description : null,
			enum: values.length ? values : null,
			kind: kindOf(type, values.length > 0)
		})
	}
	return out
}

/** The fields' defaults as text (what a new block starts with). */
export function fieldDefaults(fields: readonly ShuffleField[]): Record<string, string> {
	const out: Record<string, string> = {}
	for (const f of fields) {
		if (f.default !== null && f.default !== "") out[f.name] = f.default
	}
	return out
}

// --- the `arguments` literal --------------------------------------------------------------------------

function blank(v: unknown): boolean {
	return typeof v !== "string" || v.trim() === ""
}

function typedValue(value: string, field: ShuffleField | undefined): unknown {
	if (!field) return value
	const numeric = field.kind === "number" || (field.kind === "select" && (field.type === "number" || field.type === "integer"))
	if (numeric) {
		const n = Number(value.trim())
		return Number.isFinite(n) ? n : value
	}
	const boolean = field.kind === "bool" || (field.kind === "select" && field.type === "boolean")
	if (boolean) {
		if (value === "true") return true
		if (value === "false") return false
		return value
	}
	if (field.kind === "json") {
		try {
			return JSON.parse(value)
		} catch {
			return value
		}
	}
	return value
}

/**
 * A Shuffle action's `arguments`: one JSON object literal with each set value typed by its schema property
 * (a number, a boolean, parsed JSON; a value that doesn't parse stays its text, which the issues below name).
 * Blank values are left out; a value whose property the schema doesn't list is kept as text. "" when none is set.
 */
export function encodeArguments(values: Readonly<Record<string, string>>, fields: readonly ShuffleField[]): string {
	const byName = new Map(fields.map(f => [f.name, f]))
	const out: Record<string, unknown> = {}
	for (const [name, value] of Object.entries(values)) {
		if (blank(value)) continue
		out[name] = typedValue(value, byName.get(name))
	}
	return Object.keys(out).length ? JSON.stringify(out) : ""
}

/** The `arguments` literal back as one text per argument; {} for anything else (a bound or invalid value). */
export function decodeArguments(binding: PlaybookBinding | unknown): Record<string, string> {
	if (typeof binding !== "string" || !binding.trim()) return {}
	let parsed: unknown
	try {
		parsed = JSON.parse(binding)
	} catch {
		return {}
	}
	if (!isPlainObject(parsed)) return {}
	const out: Record<string, string> = {}
	for (const [name, v] of Object.entries(parsed)) {
		out[name] = v === null || v === undefined ? "" : (asText(v) ?? "")
	}
	return out
}

/** Whether `arguments` is bound to something other than a literal (a block output): the fields then can't edit it. */
export function argumentsBound(binding: PlaybookBinding | unknown): boolean {
	return binding !== null && binding !== undefined && typeof binding !== "string"
}

export interface ShuffleIssue {
	name: string
	text: string
}

/** Said of an argument the action's schema doesn't list (the server refuses the block). */
export const NOT_AN_INPUT = "Not one of this action's inputs: the run refuses it"

/**
 * What is wrong with the arguments as set: a required one not set (and with no default), a number or JSON that
 * doesn't parse, and a value set for a property the schema doesn't list.
 */
export function argumentIssues(values: Readonly<Record<string, string>>, fields: readonly ShuffleField[]): ShuffleIssue[] {
	const out: ShuffleIssue[] = []
	const known = new Set(fields.map(f => f.name))
	for (const name of Object.keys(values)) {
		if (!known.has(name)) out.push({ name, text: NOT_AN_INPUT })
	}
	for (const f of fields) {
		const v = Object.hasOwn(values, f.name) ? values[f.name] : ""
		if (blank(v)) {
			// a required argument left blank is sent with its schema default (as the server does)
			if (f.required && blank(f.default ?? "")) out.push({ name: f.name, text: NOT_SET })
			continue
		}
		if (f.kind === "number" && !Number.isFinite(Number(v.trim()))) out.push({ name: f.name, text: "Not a number" })
		if (f.kind === "json") {
			try {
				JSON.parse(v)
			} catch {
				out.push({ name: f.name, text: "Not valid JSON" })
			}
		}
	}
	return out
}

/**
 * The credential problem a Shuffle action block shows, or "" when there is none. With exactly one credential saved
 * for the app the run uses it when none is picked (as the server does); with several, one must be picked.
 */
export function credentialIssue(
	credentialRequired: boolean,
	credentials: readonly { id: string }[],
	picked: PlaybookBinding | unknown,
	appName: string
): string {
	// a credential id that isn't the app's is refused whether or not the app needs one
	if (typeof picked === "string" && picked.trim() && !credentials.some(c => c.id === picked.trim())) {
		return `This credential isn't one of ${appName}'s saved credentials`
	}
	if (!credentialRequired) return ""
	if (!credentials.length) return `${appName} needs a saved credential and this customer's Shuffle org has none`
	if (blank(picked) && credentials.length > 1) return `Pick a saved credential for ${appName}`
	return ""
}

/** Whether a literal is a JSON object (what a workflow's execution argument must be; empty sends none). */
export function isJsonObjectText(v: unknown): boolean {
	if (typeof v !== "string" || !v.trim()) return false
	try {
		return isPlainObject(JSON.parse(v))
	} catch {
		return false
	}
}

/** A per-value binding input of a Shuffle action (`arg.<property>`), as the backend accepts it. */
export const ARG_PREFIX = "arg."
const ARG_NAME = /^\w{1,64}$/

/** The `arg.<property>` input that binds one argument on its own; null for a name the backend wouldn't accept. */
export function argInputName(property: string): string | null {
	return ARG_NAME.test(property) ? `${ARG_PREFIX}${property}` : null
}

/**
 * The arguments a block holds for properties its action's schema doesn't list: keys of the `arguments` literal and
 * `arg.<name>` bindings, each once, in that order (a reopened playbook after Shuffle changed the action, a hand edit).
 */
export function unknownArguments(
	values: Readonly<Record<string, string>>,
	bindings: Readonly<Record<string, unknown>>,
	fields: readonly ShuffleField[]
): { name: string; bound: boolean }[] {
	const known = new Set(fields.map(f => f.name))
	const out: { name: string; bound: boolean }[] = []
	const seen = new Set<string>()
	for (const name of Object.keys(values)) {
		if (known.has(name) || seen.has(name)) continue
		seen.add(name)
		out.push({ name, bound: false })
	}
	for (const key of Object.keys(bindings)) {
		if (!key.startsWith(ARG_PREFIX)) continue
		const name = key.slice(ARG_PREFIX.length) // rb-allow-slice: strips the `arg.` prefix, never shown truncated
		if (!name || known.has(name) || seen.has(name)) continue
		seen.add(name)
		out.push({ name, bound: true })
	}
	return out
}

// --- catalogue keys -----------------------------------------------------------------------------------

/** A Shuffle action's catalogue key: per customer, so another customer's star never names it. */
export function shuffleEntryKey(customer: string, appId: string, action: string): string {
	return `shuffle:${customer}:app:${appId}:${action}`
}

export function shuffleWorkflowKey(customer: string, id: string): string {
	return `shuffle:${customer}:workflow:${id}`
}

/** SH10: an "any tool" action's catalogue key, per customer: `shuffle-any:<customer>:<category key>:<normalised label>`. */
export function shuffleCategoryEntryKey(customer: string, key: string, norm: string): string {
	return `shuffle-any:${customer}:${key}:${norm}`
}

// --- a run's output -----------------------------------------------------------------------------------

export interface ShuffleRunView {
	status: string | null
	executionId: string | null
	steps: { label: string; status: string }[]
	/** SBD-8: CoPilot cut the result it kept (`result_truncated`, a real `true` only). */
	resultTruncated: boolean
}

/** SBD-8: the most of a single Shuffle run's result CoPilot keeps (backend domain/shuffle.py MAX_RESULT_BYTES, 64 KB). */
export const SHUFFLE_RESULT_CAP_KB = 64
export const RESULT_CUT_BY_COPILOT = `Result cut at ${SHUFFLE_RESULT_CAP_KB} KB by CoPilot`
export const RESULT_CUT_BY_COPILOT_HINT = `CoPilot keeps the first ${SHUFFLE_RESULT_CAP_KB} KB of what Shuffle answered; the whole result is in Shuffle, under this run's execution id.`

/** SBD-8: whether a Shuffle block's output says CoPilot cut its result (`result_truncated: true`, nothing else). */
export function shuffleResultCut(data: unknown): boolean {
	return isPlainObject(data) && data.result_truncated === true
}

function textOrNull(v: unknown): string | null {
	if (typeof v === "string") return v.trim() ? v : null
	if (typeof v === "number" && Number.isFinite(v)) return String(v)
	return null
}

/** A Shuffle block's output (`{status, execution_id, result, steps}`) as a view, every field read defensively. */
export function shuffleRunView(data: unknown): ShuffleRunView {
	if (!isPlainObject(data)) return { status: null, executionId: null, steps: [], resultTruncated: false }
	const steps: ShuffleRunView["steps"] = []
	if (Array.isArray(data.steps)) {
		for (const s of data.steps as unknown[]) {
			if (!isPlainObject(s)) continue
			const step = s as ShuffleRunStep
			const label = textOrNull(step.label) ?? ""
			const status = textOrNull(step.status) ?? ""
			if (label || status) steps.push({ label, status })
		}
	}
	return { status: textOrNull(data.status), executionId: textOrNull(data.execution_id), steps, resultTruncated: data.result_truncated === true }
}

// --- SB-3: checking a Shuffle block that may have run in Shuffle ----------------------------------------------
// The server's fixed texts (backend domain/shuffle.py, word for word). Only fallbacks and test fixtures: the server's
// own message always wins.
export const CANT_TELL_YET = "Shuffle can't tell yet"
export const OUTCOME_SETTLED_OK = "Shuffle's record shows the run finished; the blocks after it were judged again"
export const OUTCOME_SETTLED_FAILED = "Shuffle's record shows the run failed before any step succeeded; its failure path runs"
export const NOT_A_SHUFFLE_BLOCK = "This is not a Shuffle block, so there is no Shuffle run to check"
export const NO_EXECUTION_RECORDED = "CoPilot has no record of this block's Shuffle run starting, so it can't check it in Shuffle"
export const OUTCOME_ALREADY_SETTLED = "This block's outcome is already settled, so there is nothing to check in Shuffle"
export const OUTCOME_BUSY = "This block is already being checked in Shuffle"
export const OUTCOME_ORG_CHANGED = "This customer's Shuffle organization changed since the run, so CoPilot won't read it"

/** The button that asks Shuffle's record once (nothing runs again). */
export const SHUFFLE_CHECK_LABEL = "Check in Shuffle"
/** The tag a block settled from Shuffle's record carries in its result view. */
export const SETTLED_FROM_RECORD = "Settled from Shuffle's record"
/** Said in a Shuffle block's result view when CoPilot asked Shuffle to stop the run (a timeout or a cancel). */
export const ABORT_REQUESTED_TEXT = "CoPilot asked Shuffle to stop this run"
/** What the recovery card says of an error the server offers to check in Shuffle. */
export const SHUFFLE_CHECK_DETAIL = "Shuffle's own record of this run can say whether it finished. Check in Shuffle reads it once; nothing runs again."
/** SB-3: an error card shown for its check's answer alone, once the server no longer offers the check. */
export const SHUFFLE_CHECK_UNAVAILABLE = "The check in Shuffle is no longer offered for this block. Check in Shuffle what it did."

/** A Shuffle execution id as the backend records it (`SHUFFLE_ID`): letters, digits and dashes, at most 64. */
const EXECUTION_ID_RE = /^[A-Z0-9-]{1,64}$/i

export interface ShuffleStartView {
	executionId: string
	startedAt: string | null
	kind: "action" | "workflow"
	risk: ShuffleRisk | null
	app: string | null
	action: string | null
	workflowName: string | null
}

/**
 * SB-3: the block's start record (`data.shuffle_run`) as a view, or null without a well-formed one. Copies only what is
 * shown: never the org reference nor the workflow id the record also carries. Every string is untrusted. Pure.
 */
export function shuffleStartRecord(data: unknown): ShuffleStartView | null {
	if (!isPlainObject(data) || !isPlainObject(data.shuffle_run)) return null
	const rec = data.shuffle_run
	const id = rec.execution_id
	if (typeof id !== "string" || !EXECUTION_ID_RE.test(id)) return null
	const risk = typeof rec.risk === "string" && (SHUFFLE_RISKS as readonly string[]).includes(rec.risk) ? (rec.risk as ShuffleRisk) : null
	return {
		executionId: id,
		startedAt: textOrNull(rec.started_at),
		kind: rec.kind === "workflow" ? "workflow" : "action",
		risk,
		app: textOrNull(rec.app),
		action: textOrNull(rec.action),
		workflowName: textOrNull(rec.workflow_name)
	}
}

export interface ShuffleCheckView {
	checkedBy: string
	checkedAt: string | null
	shuffleStatus: string
}

function checkView(raw: unknown): ShuffleCheckView | null {
	if (!isPlainObject(raw)) return null
	const checkedBy = textOrNull(raw.checked_by)
	const shuffleStatus = textOrNull(raw.shuffle_status)
	if (!checkedBy || !shuffleStatus) return null
	return { checkedBy, checkedAt: textOrNull(raw.checked_at), shuffleStatus }
}

/** SB-3: who settled this block from Shuffle's record, when, and what Shuffle said (`data.shuffle_outcome`); null otherwise. Pure. */
export function shuffleOutcomeRecord(data: unknown): ShuffleCheckView | null {
	return isPlainObject(data) ? checkView(data.shuffle_outcome) : null
}

/**
 * SB-3: a check that found Shuffle's record final but only partly done (`data.shuffle_checked` with `final: true`):
 * the block is unchanged and no longer offered for a check. Null otherwise. Pure.
 */
export function shuffleCheckedRecord(data: unknown): ShuffleCheckView | null {
	if (!isPlainObject(data) || !isPlainObject(data.shuffle_checked) || data.shuffle_checked.final !== true) return null
	return checkView(data.shuffle_checked)
}

/** SB-3: whether CoPilot asked Shuffle to stop this block's run (`data.abort_requested`). Pure. */
export function shuffleAbortRequested(data: unknown): boolean {
	return isPlainObject(data) && data.abort_requested === true
}

// --- SH4: runners, a workflow's steps, runs blocked and the approver's snapshot ------------------------------
// Every field below is read defensively: an older backend sends none of them, and every string is Shuffle's.

/** The Runner select's first option: no environment set, the server picks the runner. */
export const AUTOMATIC_RUNNER = "Automatic (the runner this customer's workflows use)"

/** One Shuffle runner (environment) of the customer, as the Runner picker shows it. */
export interface ShuffleRunnerView {
	name: string
	kind: "cloud" | "onprem" | null
	kindWord: "Cloud" | "On-prem" | "Type not stated"
	online: boolean | null
	stateWord: "Online" | "Offline" | "State unknown"
	stateIcon: "carbon:checkmark-filled" | "carbon:warning-alt-filled" | "carbon:help"
	isDefault: boolean
}

/** The customer's runners from `GET /shuffle/environments`: junk and blank names skipped, each name once. */
export function runnerViews(raw: unknown): ShuffleRunnerView[] {
	const list: unknown[] = Array.isArray(raw) ? raw : []
	const out: ShuffleRunnerView[] = []
	const seen = new Set<string>()
	for (const item of list) {
		if (!isPlainObject(item)) continue
		const name = typeof item.name === "string" ? item.name : ""
		if (!name.trim() || seen.has(name)) continue
		seen.add(name)
		const kind = item.type === "cloud" ? "cloud" : item.type === "onprem" ? "onprem" : null
		const online = item.online === true ? true : item.online === false ? false : null
		out.push({
			name,
			kind,
			kindWord: kind === "cloud" ? "Cloud" : kind === "onprem" ? "On-prem" : "Type not stated",
			online,
			stateWord: online === true ? "Online" : online === false ? "Offline" : "State unknown",
			stateIcon: online === true ? "carbon:checkmark-filled" : online === false ? "carbon:warning-alt-filled" : "carbon:help",
			isDefault: item.default === true
		})
	}
	return out
}

/** A runner as one line of text: its name, type and state in words (never colour alone). */
export function runnerOptionLabel(v: ShuffleRunnerView): string {
	return `${v.name} · ${v.kindWord} · ${v.stateWord}${v.isDefault ? " · default" : ""}`
}

/**
 * The Runner select's options: Automatic first (the empty value), then the runners. A set runner that isn't listed
 * is kept as its own option, so the select never silently drops what the block holds.
 */
export function runnerOptions(views: readonly ShuffleRunnerView[], current: string): { label: string; value: string }[] {
	const out = [{ label: AUTOMATIC_RUNNER, value: "" }, ...views.map(v => ({ label: runnerOptionLabel(v), value: v.name }))]
	if (current && !views.some(v => v.name === current)) out.push({ label: `${current} · not among this customer's runners now`, value: current })
	return out
}

/** What the Runner field warns of: an offline runner, or one the customer no longer has; '' otherwise. */
export function runnerWarning(views: readonly ShuffleRunnerView[], current: string, loaded = true): string {
	if (!current) return ""
	const v = views.find(x => x.name === current)
	if (v) return v.online === false ? `${current} is offline: a run on it fails until it is back online` : ""
	return loaded ? `${current} isn't among this customer's Shuffle runners now` : ""
}

/** One step of a workflow, as Shuffle described it (untrusted). */
export interface ShuffleStepView {
	label: string
	app: string | null
	action: string | null
	risk: ShuffleRisk
}

/** How a step Shuffle described with no label, app or action is named: it is still a step the workflow runs. */
export const UNNAMED_STEP = "Unnamed step (Shuffle gave no details)"

function stepText(v: unknown): string | null {
	return typeof v === "string" && v.trim() ? v : null
}

/**
 * A workflow's `steps_detail` (or a snapshot's `workflow_steps`): EVERY step is kept, in Shuffle's order, since the
 * backend reports a step it can't describe as a blank `change` step and hiding it would understate what runs. A step
 * with no label is named by its action or app, else UNNAMED_STEP; an unknown or missing risk reads as change.
 */
export function workflowSteps(raw: unknown): ShuffleStepView[] {
	const list: unknown[] = Array.isArray(raw) ? raw : []
	const out: ShuffleStepView[] = []
	for (const s of list) {
		const step: Record<string, unknown> = isPlainObject(s) ? s : {}
		const label = stepText(step.label)
		const app = stepText(step.app)
		const action = stepText(step.action)
		out.push({ label: label ?? action ?? app ?? UNNAMED_STEP, app, action, risk: isRisk(step.risk) ? step.risk : "change" })
	}
	return out
}

/** SB-16: every key a step reads under in `step_results` (backend domain/shuffle.py STEP_KEY): a safe path segment. */
export const STEP_KEY_RE = /^[A-Z]\w{0,63}$/i

/** SB-16: the key a listed workflow step reads under in a run block's `step_results`, with its label (untrusted). */
export interface ShuffleStepKeyView {
	key: string
	label: string
	/** Another step has the same label, so the keys are numbered `_2`, `_3` in the workflow's order. */
	duplicate: boolean
}

/**
 * SB-16: a workflow's `step_keys`, aligned by index with `steps_detail` (workflowSteps): every slot is kept, and an
 * entry that isn't an object or whose key isn't a step key (STEP_KEY_RE) is null, so index i still names step i. Pure.
 */
export function workflowStepKeys(raw: unknown): (ShuffleStepKeyView | null)[] {
	if (!Array.isArray(raw)) return []
	return raw.map((entry: unknown): ShuffleStepKeyView | null => {
		if (!isPlainObject(entry)) return null
		const key = entry.key
		if (typeof key !== "string" || !STEP_KEY_RE.test(key)) return null
		return { key, label: typeof entry.label === "string" ? entry.label : "", duplicate: entry.duplicate_label === true }
	})
}

/** A step's second line: "app · action", or the one that is set. */
export function stepSubline(s: Pick<ShuffleStepView, "app" | "action">): string {
	if (s.app && s.action) return `${s.app} · ${s.action}`
	return s.app ?? s.action ?? "App and action not stated"
}

/** The worst risk among a workflow's steps, or null when it lists none. */
export function stepsRisk(steps: readonly Pick<ShuffleStepView, "risk">[]): ShuffleRisk | null {
	let out: ShuffleRisk | null = null
	for (const s of steps) out = out ? worst(out, s.risk) : s.risk
	return out
}

/** The worse of two risks (`b` null: `a`). */
export function worstRisk(a: ShuffleRisk, b: ShuffleRisk | null): ShuffleRisk {
	return b ? worst(a, b) : a
}

/** A whole step count when one is given (Shuffle's own, or a snapshot's `step_count`); null otherwise. */
export function stepTotal(v: unknown): number | null {
	return typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : null
}

/**
 * The steps list's heading count: "N steps", or "first N of M steps (Shuffle lists at most N)" when the workflow runs
 * more steps than were listed (the backend lists at most 50), so a cut list never reads as the whole workflow.
 */
export function stepsCountText(listed: number, total?: number | null): string {
	const word = (n: number) => `${n.toLocaleString()} ${n === 1 ? "step" : "steps"}`
	if (typeof total === "number" && total > listed) return `first ${listed.toLocaleString()} of ${word(total)} (Shuffle lists at most ${listed.toLocaleString()})`
	return word(listed)
}

/** A dense catalogue row's one-line summary of a workflow's steps: "12 steps · 3 change · 2 write". */
export function stepsSummary(steps: readonly Pick<ShuffleStepView, "risk">[], total?: number | null): string {
	const change = steps.filter(s => s.risk === "change").length
	const write = steps.filter(s => s.risk === "write").length
	const parts = [stepsCountText(steps.length, total)]
	if (change) parts.push(`${change.toLocaleString()} change${change === 1 ? "" : "s"} (needs approval)`)
	if (write) parts.push(`${write.toLocaleString()} write${write === 1 ? "" : "s"}`)
	return parts.join(" · ")
}

/** Said under every runs-blocked warning: placing blocks is still fine. */
export const RUNS_BLOCKED_HINT = "Blocks can still be placed; a run fails until Shuffle accepts runs again."

/** SB-1: the refusal code of a customer whose Shuffle organization is shared with another customer. */
export const SHARED_ORG_CODE = "shuffle_org_shared"
/**
 * SB-1: what the server says of a shared organization (backend domain/shuffle.py SHARED_ORG, word for word). Only a
 * fallback: the server's own text always wins.
 */
export const SHARED_ORG_TEXT = "This customer's Shuffle organization is shared with other customers, so CoPilot won't use it for this customer"
/**
 * SB-1 (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG): a shared org's credentials may be another customer's, so the server never
 * picks "the app's only one" there (backend domain/shuffle.py SHARED_ORG_CREDENTIAL, word for word).
 */
export const SHARED_ORG_CREDENTIAL =
	"This customer's Shuffle organization is shared with other customers, so CoPilot won't choose a credential for this action; pick one in the block"
/** SB-1: the Shuffle app's status for such a customer (a setup matter, not an error). */
export const SHARED_ORG_STATUS = "Not available for this customer"

// interim: mirrors domain/validate.py FIXED_MESSAGES["shuffle_actions_unread"] (SB-25: a block on an app whose actions
// CoPilot didn't read; the server's own issue text is always the one shown, this is the Configure pane's copy)
export const SHUFFLE_ACTIONS_UNREAD_ISSUE =
	"CoPilot didn't read this app's actions: this customer's Shuffle organization has more apps, or larger ones, than CoPilot reads actions for at once, or answered too slowly, so none of its actions can be checked; choose another app."

// interim: mirrors domain/shuffle.py ORG_FAMILY_UNKNOWN (SB-14: Shuffle couldn't say whether the org has
// sub-organizations; retryable, never "no Shuffle")
export const ORG_FAMILY_UNKNOWN =
	"CoPilot couldn't confirm that this customer's Shuffle organization has no sub-organizations, so it won't use it right now; try again shortly"
// interim: mirrors the opening shared by domain/shuffle.py ORG_FAMILY_UNKNOWN and SHARED_ORG_UNCONFIRMED_ALLOWED
export const ORG_UNCONFIRMED_OPENING = "CoPilot couldn't confirm that this customer's Shuffle organization has no sub-organizations"
// interim: mirrors domain/shuffle.py SHARED_ORG_SUBORGS (SB-14: the org has sub-organizations, so it counts as shared;
// the remedy is mapping the customer to one of them, not removing another customer's mapping)
export const SHARED_ORG_SUBORGS =
	"This customer's Shuffle organization has sub-organizations, whose runners, credentials and workflows may serve other customers, so CoPilot won't use it for this customer; map this customer to one of its sub-organizations"
// interim: mirrors the opening shared by domain/shuffle.py SHARED_ORG_SUBORGS and SHARED_ORG_SUBORGS_ALLOWED
export const ORG_SUBORGS_OPENING = "This customer's Shuffle organization has sub-organizations"

/** SB-14D: whether a server text is one of SB-14's "the org has sub-organizations" texts (refused or opt-in). Pure. */
export function isOrgWithSuborgs(text: unknown): boolean {
	return typeof text === "string" && text.trim().startsWith(ORG_SUBORGS_OPENING)
}

/**
 * SB-14D: whether a server text (a status `reason` or `shared_reason`, an issue's or a refusal's `message`) is SB-14's
 * "couldn't confirm the org has no sub-organizations": a retryable notice, never a setup matter. The server sends no
 * code of its own for it, so its words are matched (from the start, whatever follows). Pure.
 */
export function isOrgUnconfirmed(text: unknown): boolean {
	return typeof text === "string" && text.trim().startsWith(ORG_UNCONFIRMED_OPENING)
}

/**
 * SB-1: the server's fixed text when `err` is a 409 refusing a shared organization (`code: "shuffle_org_shared"`);
 * null for any other failure. Pure.
 */
export function sharedOrgRefusal(err: unknown): string | null {
	if (!isPlainObject(err) || !isPlainObject(err.response) || err.response.status !== 409) return null
	const data = err.response.data
	if (!isPlainObject(data) || data.code !== SHARED_ORG_CODE) return null
	return typeof data.message === "string" && data.message.trim() ? data.message.trim() : SHARED_ORG_TEXT
}

/** The words every runs-blocked warning starts with (the backend's RUNS_BLOCKED, domain/shuffle.py, starts with them too). */
const RUNS_BLOCKED_PREFIX = "Shuffle is refusing runs"

/**
 * The runs-blocked warning from a status answer (`runs_blocked: true`), with its reason; null otherwise. SBD-6: a reason
 * that already starts with "Shuffle is refusing runs" (the server's own text) is shown as given, never prefixed twice.
 */
export function shuffleRunsBlocked(status: unknown): string | null {
	if (!isPlainObject(status) || status.runs_blocked !== true) return null
	const reason = typeof status.runs_blocked_reason === "string" ? status.runs_blocked_reason.trim() : ""
	if (!reason) return `${RUNS_BLOCKED_PREFIX} for this customer`
	// "shuffle is refusing runs": the server's text already says it
	if (reason.toLowerCase().startsWith(RUNS_BLOCKED_PREFIX.toLowerCase())) return reason
	return `${RUNS_BLOCKED_PREFIX}: ${reason}`
}

/** Shuffle's safety hints in words; [] when none is set. */
export function hintWords(hints: unknown): string[] {
	if (!isPlainObject(hints)) return []
	const out: string[] = []
	if (hints.destructive === true) out.push("Destructive")
	if (hints.idempotent === false) out.push("Not idempotent: running it again may act again")
	if (hints.open_world === true) out.push("Reaches outside Shuffle (open world)")
	if (hints.read_only === true) out.push("Read-only")
	return out
}

/** Said for a field the run's record of the queued change doesn't carry: unknown, never "none". */
export const NOT_RECORDED = "not recorded"

// --- SBD-2: a queued workflow's routes (SB-2 `dest_keys`) and Shuffle's edited stamp ------------------

// interim: mirrors domain/shuffle.py DEST_MORE_ROUTES (the last route line when more were found than are kept)
export const DEST_MORE_ROUTES = "more routes not shown"
// interim: mirrors domain/shuffle.py MAX_FLOW_ROUTES (the most route lines a workflow's record keeps)
export const MAX_FLOW_ROUTES = 50
/** The heading of a workflow's routes on the approval card. */
export const ROUTES_LABEL = "Sends CoPilot's data to"
/**
 * Said for a recorded empty list of routes. The doubt is stated, not hinted: the backend also records none for a
 * workflow too large for it to read (`_OVER_CAP_DATAFLOW`) and can't see routes Shuffle template code builds, and the
 * snapshot carries neither flag, so the card can't tell those apart from a workflow that sends nothing.
 */
export const NO_ROUTES_TEXT =
	"CoPilot found no step that sends CoPilot's arguments to an address, recipient, URL or header. A workflow too large for CoPilot to read, or one that runs Shuffle template code, can still send them."
/** Said under the routes when the record kept only the first MAX_FLOW_ROUTES. */
export const MORE_ROUTES_TEXT = `More routes not shown: CoPilot records the first ${MAX_FLOW_ROUTES}`
/**
 * SBD-4: a workflow listing's `dest_keys` names CoPilot's argument KEYS only (not the record's route lines), so each
 * reads as the route it starts: "argument <key>".
 */
export function destKeyRoute(key: string): string {
	return `argument ${key}`
}
/**
 * SBD-4: the heading of a workflow listing's keys. The keys are CoPilot's arguments (the source) and the heading names
 * where they go; ROUTES_LABEL stays the approval card's, whose route lines carry their own "→ destination".
 */
export const DEST_KEYS_LABEL = "Sends these arguments to an address, recipient, URL or header"
/** SBD-4: said for a listing's `whole_argument_to_destination`: fetched data is refused anywhere in the argument. */
export const WHOLE_ARGUMENT_TEXT =
	"A step sends the whole argument (or another step's output) to an address, recipient, URL or header, so fetched data is refused anywhere in this workflow's argument, not only in the keys listed"
/** SBD-4: the same when the listing names no key, so it never points at "the keys listed". */
export const WHOLE_ARGUMENT_NO_KEYS_TEXT =
	"A step sends the whole argument (or another step's output) to an address, recipient, URL or header, so fetched data is refused anywhere in this workflow's argument"
/** SBD-4: said under a listing's keys when it carries the most the server lists (it marks no "more"). */
export const DEST_KEYS_CAP_TEXT = `CoPilot lists at most ${MAX_FLOW_ROUTES} keys`

/**
 * SBD-5: said on the approval card when the run couldn't record Shuffle's state as it queued the change (the backend's
 * `{kind, unavailable: true}` snapshot), in place of fields that would all read "not recorded".
 */
export const SNAPSHOT_UNAVAILABLE_TEXT =
	"CoPilot couldn't read Shuffle when this was queued; approving will compare against Shuffle now and show what changed"
/** How the card names Shuffle's edited stamp (the datastore card's wording). */
export const WORKFLOW_EDITED_LABEL = "Last edited in Shuffle"

/**
 * A recorded `dest_keys` as the card lists it: each route line as sent (never trimmed or cut), blanks and non-strings
 * skipped, the trailing DEST_MORE_ROUTES marker taken off into `more`. `routes` is null when the record carries no
 * list (a snapshot queued before SB-2): that reads "not recorded", never "none".
 */
export function workflowRoutes(raw: unknown): { routes: string[] | null; more: boolean } {
	if (!Array.isArray(raw)) return { routes: null, more: false }
	const routes = raw.filter((r): r is string => typeof r === "string" && r.trim() !== "")
	let more = false
	if (routes.length && routes[routes.length - 1] === DEST_MORE_ROUTES) {
		routes.pop()
		more = true
	}
	return { routes, more }
}

export type ShuffleSnapshotView =
	| {
			kind: "action"
			app: string
			version: string | null
			title: string | null
			action: string
			risk: ShuffleRisk
			riskWord: string
			hints: string[]
			/** The credential as text: its label, "None" (recorded as none), or NOT_RECORDED. */
			credential: string
			/** The runner as text, "(automatic)" added when the server chose it, or NOT_RECORDED. */
			runner: string
	  }
	| {
			kind: "workflow"
			name: string
			steps: ShuffleStepView[]
			total: number | null
			/** SBD-2: where its steps send CoPilot's argument (route lines, untrusted); [] none found; null not recorded. */
			routes: string[] | null
			/** Whether the record kept only the first MAX_FLOW_ROUTES routes. */
			routesMore: boolean
			/** When Shuffle last changed the workflow (local and UTC), when its stamp reads as a date. */
			edited: { local: string; utc: string } | null
			/** The recorded stamp as text when it isn't a date ("" when nothing was recorded). */
			editedRaw: string
	  }
	| {
			/** SBD-5: CoPilot couldn't read Shuffle when the change was queued (`{kind, unavailable: true}`). */
			kind: "unavailable"
			target: "action" | "workflow"
	  }

function has(o: Record<string, unknown>, key: string): boolean {
	return Object.hasOwn(o, key)
}

/** The first of `keys` the record carries (own key), and its value; null when it carries none of them. */
function firstOwn(o: Record<string, unknown>, keys: readonly string[]): { value: unknown } | null {
	for (const k of keys) {
		if (has(o, k)) return { value: o[k] }
	}
	return null
}

/**
 * The snapshot's hints: a `hints` object, else built from SH3's flat `hint_read_only` / `hint_destructive` /
 * `hint_idempotent` / `hint_open_world` flags (only a boolean counts); null when it carries neither.
 */
function snapshotHints(snap: Record<string, unknown>): Record<string, boolean> | null {
	if (isPlainObject(snap.hints)) {
		const out: Record<string, boolean> = {}
		for (const [k, v] of Object.entries(snap.hints)) {
			if (typeof v === "boolean") out[k] = v
		}
		return out
	}
	const out: Record<string, boolean> = {}
	for (const k of ["read_only", "destructive", "idempotent", "open_world"]) {
		const v = snap[`hint_${k}`]
		if (typeof v === "boolean") out[k] = v
	}
	return Object.keys(out).length ? out : null
}

/** A queued Shuffle change's snapshot: the node run's own `target_snapshot` (SH3 puts it nowhere else). */
function snapshotOf(result: { target_snapshot?: unknown }): Record<string, unknown> | null {
	const c = result.target_snapshot
	return isPlainObject(c) && (c.kind === "shuffle_action" || c.kind === "shuffle_workflow") ? c : null
}

/**
 * What a queued Shuffle change runs, as the run RECORDED it for the approver (never the canvas): the app, action,
 * risk, hints, credential and runner, or a workflow's name and steps. Reads SH3's flat snapshot (`action_title`,
 * `hint_*`, `credential`, `workflow_name`, `workflow_steps`, `step_count`) and the older contract's names (`title`,
 * `hints`, `credential_label`, `name`, `steps`). SBD-2: a workflow's `dest_keys` (SB-2: where its steps send
 * CoPilot's argument) and `workflow_edited` (Shuffle's own stamp, shown, never compared). A field the record doesn't
 * carry reads NOT_RECORDED, never as a fact. null for any other snapshot (a host's).
 */
export function shuffleSnapshotView(result: { target_snapshot?: unknown } | null | undefined): ShuffleSnapshotView | null {
	if (!result) return null
	const snap = snapshotOf(result)
	if (!snap) return null
	// SBD-5: nothing was read as it was queued, so there is no field to show (each would read "not recorded")
	if (snap.unavailable === true) return { kind: "unavailable", target: snap.kind === "shuffle_workflow" ? "workflow" : "action" }
	if (snap.kind === "shuffle_workflow") {
		const name = firstOwn(snap, ["workflow_name", "name"])
		const steps = firstOwn(snap, ["workflow_steps", "steps"])
		const r = workflowRoutes(snap.dest_keys)
		const edited = editedDate(snap.workflow_edited)
		const v = snap.workflow_edited
		return {
			kind: "workflow",
			name: stepText(name?.value) ?? NOT_RECORDED,
			steps: workflowSteps(steps?.value),
			total: stepTotal(snap.step_count),
			routes: r.routes,
			routesMore: r.more,
			edited,
			// a number that isn't a stamp (0 is Shuffle's "never set", or below it) reads "not recorded", never "0"
			editedRaw: edited || v === null || v === undefined || (typeof v === "number" && v <= 0) ? "" : String(v)
		}
	}
	const hints = snapshotHints(snap)
	const risk = shuffleRisk(snap.risk, hints ?? undefined)
	const title = firstOwn(snap, ["action_title", "title"])
	const cred = firstOwn(snap, ["credential", "credential_label"])
	let credential = NOT_RECORDED
	if (cred) credential = stepText(cred.value) ?? (has(snap, "credential_id") && stepText(snap.credential_id) ? "Saved credential (no label)" : "None")
	let runner = NOT_RECORDED
	if (has(snap, "environment")) {
		const env = stepText(snap.environment)
		runner = env ? (snap.environment_chosen === false ? `${env} (automatic: the server chose it)` : env) : AUTOMATIC_RUNNER
	}
	return {
		kind: "action",
		app: stepText(snap.app_name) ?? NOT_RECORDED,
		version: stepText(snap.app_version),
		title: stepText(title?.value),
		action: stepText(snap.action) ?? NOT_RECORDED,
		risk,
		riskWord: shuffleRiskWord(risk),
		hints: hintWords(hints),
		credential,
		runner
	}
}

// --- SB-5: a queued datastore delete's record -------------------------------------------------------

// interim: mirrors domain/shuffle.py DATASTORE_PREVIEW_MAX (how much of a value a delete's approval card shows)
export const DATASTORE_PREVIEW_MAX = 500
/** What a datastore delete acts on, as a drift refusal names it (backend domain/shuffle.py's subject). */
export const SHUFFLE_DATASTORE_SUBJECT = "the Shuffle datastore entry"

/** A queued Shuffle datastore delete, as the run RECORDED it for the approver (never the canvas). */
export interface ShuffleDatastoreView {
	key: string
	category: string
	/** The scrubbed preview of the stored value as recorded (line breaks kept, never shortened here); null when absent. */
	preview: string | null
	previewTruncated: boolean
	/** The stored value's size in bytes; null when the record doesn't carry a whole number. */
	bytes: number | null
	/** "1,234 bytes", or NOT_RECORDED. */
	sizeText: string
	/** "Preview: first 500 characters of 70,000 bytes" when the record says the preview was cut; null otherwise. */
	previewCaption: string | null
	/** When Shuffle last changed the entry (local and UTC), when it reads as a date. */
	edited: { local: string; utc: string } | null
	/** The recorded `edited` as text when it isn't a date ("" when nothing was recorded). */
	editedRaw: string
	/** The short reference to the customer's Shuffle organization (never its id), or NOT_RECORDED. */
	orgRef: string
	capturedAt: { local: string; utc: string } | null
	/** Whether key, category or preview holds a character shown as a ⟨U+…⟩ marker. */
	hiddenChars: boolean
	/**
	 * SB-10: the server hid the value (`value_redacted`): its key or category is named like a secret. `preview` and
	 * `previewCaption` are then null, so its marker is never shown as if it were the value.
	 */
	valueHidden: boolean
	/** The server's reason for hiding it (`value_redacted_reason`), as sent; null when it isn't hidden or sent none. */
	hiddenReason: string | null
	/** SBD-5: CoPilot couldn't read Shuffle when the delete was queued (`{kind, unavailable: true}`): no field was recorded. */
	unavailable?: boolean
}

function datastoreSnapshotOf(result: { target_snapshot?: unknown }): Record<string, unknown> | null {
	const c = result.target_snapshot
	return isPlainObject(c) && c.kind === "shuffle_datastore" ? c : null
}

/**
 * Shuffle's `edited` as a date: a whole number above 0, read as seconds below 1e11 and as milliseconds above (Shuffle
 * records it as it likes); null when it isn't one, or doesn't make a valid date.
 */
function editedDate(v: unknown): { local: string; utc: string } | null {
	if (typeof v !== "number" || !Number.isInteger(v) || v <= 0) return null
	const ms = v < 1e11 ? v * 1000 : v
	const d = new Date(ms)
	if (!Number.isFinite(d.getTime())) return null
	return clockText(d.toISOString())
}

/**
 * SB-5: what a queued Shuffle datastore delete would remove, as the run RECORDED it (backend domain/shuffle.py
 * datastore_snapshot): the key, the category, the scrubbed preview of the value, its size, when Shuffle last changed it
 * and the organization's reference. SB-10: a value the server hid (its key or category named like a secret) has no
 * preview here, only `valueHidden` with the server's reason. A field the record doesn't carry reads NOT_RECORDED, never as a fact. null for any
 * other snapshot (an action's, a workflow's, a host's) or none.
 */
export function shuffleDatastoreView(result: { target_snapshot?: unknown } | null | undefined): ShuffleDatastoreView | null {
	if (!result) return null
	const snap = datastoreSnapshotOf(result)
	if (!snap) return null
	const key = stepText(snap.key) ?? NOT_RECORDED
	const category = stepText(snap.category) ?? NOT_RECORDED
	// SB-10: read here, not through shuffleDatastore.ts (which imports this module)
	const valueHidden = snap.value_redacted === true
	const reason = snap.value_redacted_reason
	const hiddenReason = valueHidden && typeof reason === "string" && reason.trim() ? reason : null
	const preview = !valueHidden && typeof snap.value_preview === "string" ? snap.value_preview : null
	const raw = snap.value_bytes
	const bytes = typeof raw === "number" && Number.isInteger(raw) && raw >= 0 ? raw : null
	const truncated = !valueHidden && snap.value_preview_truncated === true
	let previewCaption: string | null = null
	if (truncated) {
		previewCaption =
			bytes !== null
				? `Preview: first ${DATASTORE_PREVIEW_MAX} characters of ${bytes.toLocaleString()} bytes`
				: `Preview: first ${DATASTORE_PREVIEW_MAX} characters`
	}
	const edited = editedDate(snap.edited)
	const editedRaw = edited || snap.edited === null || snap.edited === undefined ? "" : String(snap.edited)
	return {
		key,
		category,
		preview,
		previewTruncated: truncated,
		bytes,
		sizeText: bytes !== null ? `${bytes.toLocaleString()} bytes` : NOT_RECORDED,
		previewCaption,
		edited,
		editedRaw,
		orgRef: stepText(snap.org_ref) ?? NOT_RECORDED,
		capturedAt: typeof snap.captured_at === "string" ? clockText(snap.captured_at) : null,
		hiddenChars: hasHiddenChars(key) || hasHiddenChars(category) || hasHiddenChars(preview),
		valueHidden,
		hiddenReason,
		unavailable: snap.unavailable === true
	}
}
