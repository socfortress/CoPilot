// SH10: "any tool" Shuffle actions (SH7b) as pure functions: no Vue, no I/O, no runtime imports (blockView.ts,
// shuffleLabels.ts and catalog.ts all read it). A block names "this customer's <Category> tool" with
// `app_id = "category:<Category>"` and the action it runs with `action = "label:<Label>"`; the backend resolves both
// at Validate and launch to the app the customer's Shuffle chose for that category and its one action carrying the
// label (services/shuffle_catalogue.py resolve_category_ref). The parsers below read a reference exactly as
// backend/app/playbooks/domain/shuffle.py reads it (category_key, label_ref, norm_label).
//
// Everything Shuffle sends (app names, labels, action names) is untrusted text: callers show it through
// `visibleText` or mustache, never as markup.
import type { ShuffleCategory, ShuffleCategoryLabel, ShuffleRisk } from "@/types/playbooks.d"

/**
 * SB-25: an app CoPilot lists but whose actions it didn't read (`actions_unread`): the organization has more apps, or
 * larger ones, than one catalogue read reads actions for. Not a failure, and reading again gives the same answer.
 */
export const ACTIONS_NOT_LOADED = "Actions not loaded: this organization has more apps than CoPilot reads actions for"

/** domain/shuffle.py CATEGORY_REF_PREFIX. */
export const CATEGORY_REF_PREFIX = "category:"
/** domain/shuffle.py LABEL_REF_PREFIX. */
export const LABEL_REF_PREFIX = "label:"
/** The one argument a category block binds without knowing the vendor's input name (domain/shuffle.py VALUE_ARG). */
export const VALUE_ARG_INPUT = "arg._value"
/** domain/shuffle.py CATEGORY_LABEL: letters, digits, spaces, `_` and `-`, starting with a letter or digit, at most 64. */
export const CATEGORY_LABEL = /^[A-Z0-9][\w -]{0,63}$/i
/** A category key as the catalogue sends it (`edr`, `communication`). */
export const CATEGORY_KEY = /^[a-z][a-z0-9_]{0,31}$/
/** domain/shuffle.py CATEGORY_ALIASES: Shuffle's `/apps/categories` calls the EDR category "Eradication". */
export const CATEGORY_ALIASES: Readonly<Record<string, string>> = { eradication: "edr" }

export interface AnyToolCategory {
	key: string
	display: string
	icon: string
}

/**
 * The categories CoPilot accepts, in the order the Apps page lists them. Must equal domain/shuffle.py CATEGORIES
 * (keys and display names; Shuffle's `ai` category is deliberately absent): shuffleCategories.spec and verify_SH10
 * check it. The labels always come from the server.
 */
export const ANY_TOOL_CATEGORIES: readonly AnyToolCategory[] = [
	{ key: "edr", display: "EDR", icon: "carbon:security" },
	{ key: "network", display: "Network", icon: "carbon:network-3" },
	{ key: "iam", display: "IAM", icon: "carbon:user" },
	{ key: "communication", display: "Communication", icon: "carbon:chat" },
	{ key: "intel", display: "Intel", icon: "carbon:scan-alt" },
	{ key: "siem", display: "SIEM", icon: "carbon:search" },
	{ key: "cases", display: "Cases", icon: "carbon:folder-details" },
	{ key: "assets", display: "Assets", icon: "carbon:bare-metal-server" },
	{ key: "email", display: "Email", icon: "carbon:email" },
	{ key: "other", display: "Other", icon: "carbon:function" }
]

const BY_KEY = new Map(ANY_TOOL_CATEGORIES.map(c => [c.key, c]))

/** The mirror's row for a key; undefined for a key this UI doesn't know. */
export function anyToolCategory(key: string): AnyToolCategory | undefined {
	return BY_KEY.get(key)
}

/** The Apps & Actions app each category is listed as (`shuffle_any:edr`). */
export const CATEGORY_APP_PREFIX = "shuffle_any:"

export function categoryAppId(key: string): string {
	return `${CATEGORY_APP_PREFIX}${key}`
}

/** The category key an Apps & Actions app id names; null for any other app. */
export function categoryKeyOfApp(id: unknown): string | null {
	if (typeof id !== "string" || !id.startsWith(CATEGORY_APP_PREFIX)) return null
	const key = id.replace(CATEGORY_APP_PREFIX, "")
	return CATEGORY_KEY.test(key) ? key : null
}

export function isCategoryAppId(id: unknown): boolean {
	return categoryKeyOfApp(id) !== null
}

/** domain/shuffle.py norm_label: case folded, runs of spaces, `_` and `-` one space (`create_ticket` = `Create ticket`). */
export function normLabel(text: unknown): string {
	if (typeof text !== "string") return ""
	const head = text.length > 256 ? text.substring(0, 256) : text // rb-allow-slice: the backend compares at most 256 characters; never shown
	return head
		.replace(/[\s_-]+/g, " ")
		.trim()
		.toLowerCase()
}

/** domain/shuffle.py category_key: the key `text` names (its key or display name, any case, or an alias), or null. */
export function categoryKeyOf(text: unknown): string | null {
	if (typeof text !== "string" || text.length > 64) return null
	const folded = text.trim().toLowerCase()
	if (BY_KEY.has(folded)) return folded
	if (Object.hasOwn(CATEGORY_ALIASES, folded)) return CATEGORY_ALIASES[folded]
	return ANY_TOOL_CATEGORIES.find(c => c.display.toLowerCase() === folded)?.key ?? null
}

/**
 * A `category:<Category>` reference: `{key}` for a category CoPilot knows, `{key: null}` for a reference this UI
 * can't place (an unknown name, or the prefix alone), null when `v` isn't a category reference at all.
 */
export function parseCategoryRef(v: unknown): { key: string | null } | null {
	if (typeof v !== "string") return null
	const text = v.trim()
	if (!text.startsWith(CATEGORY_REF_PREFIX)) return null
	return { key: categoryKeyOf(text.replace(CATEGORY_REF_PREFIX, "").trim()) }
}

/** A `label:<Label>` reference: the label as written and normalised; null when it isn't one or the label isn't plain. */
export function parseLabelRef(v: unknown): { label: string; norm: string } | null {
	if (typeof v !== "string") return null
	const text = v.trim()
	if (!text.startsWith(LABEL_REF_PREFIX)) return null
	const label = text.replace(LABEL_REF_PREFIX, "").trim()
	if (!CATEGORY_LABEL.test(label)) return null
	const norm = normLabel(label)
	return norm ? { label, norm } : null
}

const SHUFFLE_ACTION_TYPES: ReadonlySet<string> = new Set(["shuffle_action_read", "shuffle_action_write", "shuffle_action_change"])

/** Whether a block is an "any tool" block: a Shuffle action whose `app_id` is a `category:` reference. */
export function isCategoryBlock(type: unknown, bindings: Readonly<Record<string, unknown>> | null | undefined): boolean {
	return typeof type === "string" && SHUFFLE_ACTION_TYPES.has(type) && parseCategoryRef(bindings?.app_id) !== null
}

/**
 * The two bindings that name a category action, written as the starter templates write them (`category:EDR`,
 * `label:Isolate host`); null when the key or the label can't be written as a reference.
 */
export function categoryRefBindings(key: string, label: string): { app_id: string; action: string } | null {
	if (!CATEGORY_KEY.test(key) || !CATEGORY_LABEL.test(label)) return null
	return { app_id: `${CATEGORY_REF_PREFIX}${BY_KEY.get(key)?.display ?? key}`, action: `${LABEL_REF_PREFIX}${label}` }
}

/** "Any EDR". */
export function categoryName(display: string): string {
	return `Any ${display}`
}

/** "Any EDR · Isolate host". */
export function categoryActionText(display: string, label: string): string {
	return `${categoryName(display)} · ${label}`
}

// --- the catalogue's answer, read defensively ---------------------------------------------------------

export interface CategoryLabelView {
	label: string
	norm: string
	action: string | null
	risk: ShuffleRisk | null
	blockType: string | null
	ambiguous: boolean
	extra: boolean
}

export interface CategoryView {
	key: string
	/** The mirror's display name, else the server's. */
	display: string
	/** "Any EDR". */
	name: string
	appId: string | null
	appName: string | null
	appInstalled: boolean
	actionsUnavailable: boolean
	/**
	 * SB-25: the chosen app's actions weren't read because the organization has more apps than CoPilot reads actions for
	 * (set by the catalogue from its app's `actions_unread`; `actionsUnavailable` is set too). Not a failure: no Retry.
	 */
	actionsUnread: boolean
	labels: CategoryLabelView[]
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

function textOrNull(v: unknown): string | null {
	return typeof v === "string" && v.trim() ? v : null
}

function riskOrNull(v: unknown): ShuffleRisk | null {
	return v === "read" || v === "write" || v === "change" ? v : null
}

function labelView(raw: unknown): CategoryLabelView | null {
	if (!isPlainObject(raw)) return null
	const l = raw as Partial<ShuffleCategoryLabel>
	if (typeof l.label !== "string" || !CATEGORY_LABEL.test(l.label)) return null
	const ambiguous = l.ambiguous === true
	return {
		label: l.label,
		norm: normLabel(l.label),
		action: ambiguous ? null : textOrNull(l.action),
		risk: riskOrNull(l.risk),
		blockType: textOrNull(l.block_type),
		ambiguous,
		extra: l.extra === true
	}
}

/** The catalogue's `categories`, each key and label once: keys and labels that can't be written as references dropped. */
export function categoryViews(raw: unknown): CategoryView[] {
	if (!Array.isArray(raw)) return []
	const out: CategoryView[] = []
	for (const item of raw) {
		if (!isPlainObject(item)) continue
		const c = item as Partial<ShuffleCategory>
		const key = typeof c.key === "string" ? c.key : ""
		if (!CATEGORY_KEY.test(key) || out.some(v => v.key === key)) continue
		const display = BY_KEY.get(key)?.display ?? (textOrNull(c.category) || key)
		const labels: CategoryLabelView[] = []
		for (const l of Array.isArray(c.labels) ? c.labels : []) {
			const v = labelView(l)
			if (v && !labels.some(x => x.norm === v.norm)) labels.push(v)
		}
		out.push({
			key,
			display,
			name: categoryName(display),
			appId: textOrNull(c.app_id),
			appName: textOrNull(c.app_name),
			appInstalled: c.app_installed === true,
			actionsUnavailable: c.actions_unavailable === true,
			actionsUnread: false,
			labels
		})
	}
	return out
}

export type CategoryResolutionState =
	| "unknown"
	| "unset"
	| "not_installed"
	| "actions_unavailable"
	| "actions_unread"
	| "ambiguous"
	| "resolved"
	| "no_action"

export interface CategoryResolution {
	state: CategoryResolutionState
	/** What it resolves to now, in words: the chosen app and action, or why it doesn't. */
	text: string
	/** The chosen app's name (else its id); null when none is chosen. */
	appName: string | null
	/** The action it resolves to now; null unless resolved. */
	action: string | null
	/** "CrowdStrike › contain_host" (what follows "Resolves to"); null unless resolved. */
	target: string | null
}

/**
 * What a label of a category resolves to now for this customer, checked in this order: the category not listed,
 * no app chosen, the chosen app not activated, its actions unreadable, then (with a label) several actions, the
 * one action, or none. Without a label it stops at the category's own state (`unknown` once the app is usable).
 */
export function labelResolution(view: CategoryView | null, label: CategoryLabelView | null): CategoryResolution {
	const done = (state: CategoryResolutionState, text: string, appName: string | null = null, action: string | null = null) => ({
		state,
		text,
		appName,
		action,
		target: action ? `${appName} › ${action}` : null
	})
	if (!view) return done("unknown", "Not listed for this customer")
	const app = view.appName ?? view.appId
	if (!view.appId) return done("unset", `No tool chosen in Shuffle for ${view.display}`)
	if (!view.appInstalled) {
		return done("not_installed", `Chosen app not activated: ${app ?? "the chosen app"} isn't activated in this customer's Shuffle`, app)
	}
	if (view.actionsUnavailable) {
		// SB-25: not read because the organization has too many apps: said as such, never as a read that failed
		if (view.actionsUnread) return done("actions_unread", `${app ?? "The chosen app"}: ${ACTIONS_NOT_LOADED}`, app)
		return done("actions_unavailable", `${app ?? "The chosen app"}'s actions could not be read just now`, app)
	}
	if (!label) return done("unknown", "Not listed for this customer", app)
	if (label.ambiguous) return done("ambiguous", `Ambiguous: several actions of ${app} carry this label`, app)
	if (label.action) return done("resolved", `Resolves now to ${app} › ${label.action}`, app, label.action)
	return done("no_action", `${app} has no action CoPilot can run for this label`, app)
}

/** "an EDR tool", "a Network tool", "a tool for Other". */
function aToolFor(display: string): string {
	if (display.toLowerCase() === "other") return "a tool for Other"
	return `${/^[aeiou]/i.test(display) ? "an" : "a"} ${display} tool`
}

/** How an "any tool" action that doesn't resolve for this customer is described, by why it doesn't. */
export interface UnresolvedWording {
	/** The row's badge. */
	badge: string
	/** SH11: the Apps list row's single line for this state (its risk is the row's one badge; the rest is in the documentation). */
	statusLine: string
	/** The row's second line: its risk is unknown, so it is placed as a block that needs approval. */
	riskLine: string
	/** The documentation's risk sentence, said before the change sentence. */
	riskSentence: string
	/** What to do about it, in the block's Configure pane. */
	nextStep: string
	/** Reading Shuffle again may fix it (a read that failed just now). */
	retry: boolean
}

/**
 * The words for an "any tool" action that doesn't resolve, chosen by its state (labelResolution's), so the row, its
 * badge, the documentation and the Configure pane say the same thing. null for a resolved action.
 */
export function unresolvedWording(state: CategoryResolutionState, appName: string | null, display: string): UnresolvedWording | null {
	const app = appName ?? "the chosen tool"
	const approval = "added as a block that needs approval"
	const specific = `Or delete this block and add a specific ${app} action from Apps & Actions.`
	const noTool = display.toLowerCase() === "other" ? "no tool chosen in Shuffle for Other" : `no ${display} tool chosen in Shuffle`
	switch (state) {
		case "resolved":
			return null
		case "unset":
		case "not_installed":
			return {
				badge: "Not set up for this customer",
				statusLine:
					state === "unset"
						? `Not set up for this customer: ${noTool}`
						: `Not set up for this customer: ${app} isn't activated in this customer's Shuffle`,
				riskLine: `Risk unknown until a tool is chosen and activated: ${approval}`,
				riskSentence: `What it does isn't known until the customer's Shuffle has ${aToolFor(display)} chosen and activated, so it is placed as a block that needs approval.`,
				nextStep:
					state === "unset"
						? `Choose ${aToolFor(display)} in the customer's Shuffle, then Validate again. Or delete this block and add a specific app's action from Apps & Actions.`
						: `Activate ${app} in the customer's Shuffle, then Validate again. ${specific}`,
				retry: false
			}
		case "ambiguous":
			return {
				badge: "Ambiguous for this customer",
				statusLine: `Ambiguous for this customer: several actions of ${app} carry this label`,
				riskLine: `Risk unknown until one action carries this label: Validate refuses it, and it is ${approval}`,
				riskSentence: `Several actions of ${app} carry this label, so which one runs isn't known and Validate refuses it. It is placed as a block that needs approval.`,
				nextStep: `Several actions match: delete this block and add the specific ${app} action from Apps & Actions.`,
				retry: false
			}
		case "no_action":
			return {
				badge: "No matching action",
				statusLine: `No matching action: ${app} has no action CoPilot can run for this label`,
				riskLine: `Risk unknown, and Validate refuses it: ${approval}`,
				riskSentence: `${app} has no action CoPilot can run for this label, so what it does isn't known and Validate refuses it. It is placed as a block that needs approval.`,
				nextStep: `Pick another label with Change action, or delete this block and add a specific ${app} action from Apps & Actions.`,
				retry: false
			}
		case "actions_unavailable":
			return {
				badge: "Actions not read",
				statusLine: `Actions not read: ${app}'s actions couldn't be read just now`,
				riskLine: `Risk unknown until ${app}'s actions can be read: ${approval}`,
				riskSentence: `${app}'s actions couldn't be read just now, so what it does isn't known. It is placed as a block that needs approval.`,
				nextStep: `Read the customer's Shuffle again (Retry in Apps & Actions), then Validate.`,
				retry: true
			}
		case "actions_unread":
			return {
				badge: "Actions not loaded",
				statusLine: `Actions not loaded: ${app}'s actions weren't read (this organization has more apps than CoPilot reads actions for)`,
				riskLine: `Risk unknown: ${approval}`,
				riskSentence: `CoPilot didn't read ${app}'s actions, so what it does isn't known. It is placed as a block that needs approval.`,
				nextStep: "Choose another tool for this category in the customer's Shuffle, or add a specific app's action from Apps & Actions.",
				retry: false
			}
		default:
			return {
				badge: "Not listed for this customer",
				statusLine: "Not listed for this customer: this customer's Shuffle doesn't list it",
				riskLine: `Risk unknown, and Validate checks it for the run's customer: ${approval}`,
				riskSentence: "This customer's Shuffle doesn't list it, so what it does isn't known. It is placed as a block that needs approval.",
				nextStep: "Validate checks it for the run's customer.",
				retry: false
			}
	}
}

/** A library chip: "Needs an EDR tool chosen in Shuffle". */
export function toolNeededText(display: string): string {
	if (display.toLowerCase() === "other") return "Needs a tool chosen in Shuffle for Other"
	return `Needs ${/^[aeiou]/i.test(display) ? "an" : "a"} ${display} tool chosen in Shuffle`
}

/**
 * The categories of `required` (display names, as a library summary lists them) this customer's Shuffle has no
 * usable tool for: none chosen, the chosen app not activated, or the category not listed. null when the views are
 * unknown (no claim).
 */
export function missingCategories(required: readonly string[], views: readonly CategoryView[] | null): string[] | null {
	if (!views) return null
	return required.filter(name => {
		const key = categoryKeyOf(name)
		const view = key ? views.find(v => v.key === key) : undefined
		return !view || !view.appId || !view.appInstalled
	})
}

/**
 * A category block's inputs as Validate and launch send them: a blank `arg._value` left out (the backend reads its
 * presence as "map a value", and refuses an action with no input to take it). Any other block, or a set value, as is.
 */
export function stripBlankValueArg<T>(type: string, inputs: Record<string, T>): Record<string, T> {
	if (!isCategoryBlock(type, inputs) || !Object.hasOwn(inputs, VALUE_ARG_INPUT)) return inputs
	const v: unknown = inputs[VALUE_ARG_INPUT]
	if (v !== null && v !== undefined && !(typeof v === "string" && !v.trim())) return inputs
	const { [VALUE_ARG_INPUT]: _blank, ...rest } = inputs
	return rest
}
