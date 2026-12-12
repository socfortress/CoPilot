/**
 * Editing many agents at once (#1430): what the dialog asks for, and the backend's review in words. Pure.
 *
 * The backend counts and checks every value again (`app/agents/asset_context/services/bulk.py`).
 */
import type { CriticalityFilterValue } from "../assetContext/criticality"
import type {
	Agent,
	AssetChanges,
	AssetContextSummary,
	AssetCriticality,
	AssetTag,
	BulkEditReview,
	BulkFieldReview,
	BulkItemReview
} from "@/types/agents"
import {
	hasUnsafeCharacters,
	NAME_MAX,
	oneLine,
	parseTag,
	ROLE_MAX,
	SERVICE_MAX,
	summaryKey,
	tagProblem,
	tagText,
	UNSAFE_TEXT
} from "../assetContext/assetContext"
import { CRITICALITY_FILTER_OPTIONS, NOT_SET, NOT_SET_LABEL } from "../assetContext/criticality"

/** The API's limits: agents per edit, and services or tags added or removed at a time. */
export const MAX_AGENTS = 2000
export const MAX_ITEMS = 10

export const NO_CHANGE = "no_change"
export type CriticalityChoice = CriticalityFilterValue | typeof NO_CHANGE

export const CRITICALITY_CHOICES: { label: string; value: CriticalityChoice }[] = [
	{ label: "No change", value: NO_CHANGE },
	...CRITICALITY_FILTER_OPTIONS
]

/** The fields an edit sets or clears as text, with the API's names. */
export const TEXT_FIELDS = [
	{ key: "role", label: "Role", max: ROLE_MAX },
	{ key: "owner", label: "Owner", max: NAME_MAX },
	{ key: "business_unit", label: "Business unit", max: NAME_MAX }
] as const

export type TextField = (typeof TEXT_FIELDS)[number]["key"]

export interface BulkDraft {
	criticality: CriticalityChoice
	/** An empty text leaves the field alone: clearing it on every agent has to be ticked. */
	texts: Record<TextField, { text: string; clear: boolean }>
	addServices: string[]
	removeServices: string[]
	/** Labels, or `key=value`. */
	addTags: string[]
	removeTags: string[]
}

export function emptyDraft(): BulkDraft {
	const untouched = () => ({ text: "", clear: false })
	return {
		criticality: NO_CHANGE,
		texts: { role: untouched(), owner: untouched(), business_unit: untouched() },
		addServices: [],
		removeServices: [],
		addTags: [],
		removeTags: []
	}
}

/** The customers the agents belong to. */
export function customersOf(agents: Pick<Agent, "customer_code">[]): string[] {
	return [...new Set(agents.map(agent => agent.customer_code).filter(code => code !== null))].sort()
}

function cleanLines(values: string[]): string[] {
	return values.map(oneLine).filter(Boolean)
}

function parsedTags(texts: string[]): AssetTag[] {
	return texts.map(parseTag).filter(tag => tag !== null)
}

/**
 * The API's `changes`; null when nothing is asked for. Role, owner, business unit and services are what
 * a customer's portal users read, so they only go to `oneCustomer`'s agents.
 */
export function changesFrom(draft: BulkDraft, oneCustomer: boolean): AssetChanges | null {
	const changes: AssetChanges = {}
	if (draft.criticality !== NO_CHANGE) changes.criticality = draft.criticality === NOT_SET ? null : draft.criticality
	if (oneCustomer) {
		for (const { key } of TEXT_FIELDS) {
			const text = oneLine(draft.texts[key].text)
			if (draft.texts[key].clear) changes[key] = null
			else if (text) changes[key] = text
		}
		const services = { add: cleanLines(draft.addServices), remove: cleanLines(draft.removeServices) }
		if (services.add.length || services.remove.length) changes.services = services
	}
	const tags = { add: parsedTags(draft.addTags), remove: parsedTags(draft.removeTags) }
	if (tags.add.length || tags.remove.length) changes.tags = tags
	return Object.keys(changes).length ? changes : null
}

export type DraftField = TextField | "addServices" | "removeServices" | "addTags" | "removeTags"

/** Why the draft can't be sent, field by field; empty when it can. */
export function draftProblems(draft: BulkDraft): Partial<Record<DraftField, string>> {
	const problems: Partial<Record<DraftField, string>> = {}
	for (const { key } of TEXT_FIELDS) {
		if (!draft.texts[key].clear && hasUnsafeCharacters(draft.texts[key].text)) problems[key] = UNSAFE_TEXT
	}
	if (draft.addServices.some(hasUnsafeCharacters)) problems.addServices = UNSAFE_TEXT
	else if (cleanLines(draft.addServices).some(name => name.length > SERVICE_MAX))
		problems.addServices = `A service can be at most ${SERVICE_MAX} characters`
	const badTag = draft.addTags.map(text => tagProblem(parseTag(text), [])).find(problem => problem !== null)
	if (badTag) problems.addTags = badTag

	const lists: [DraftField, string[], string[]][] = [
		["addServices", draft.addServices, draft.removeServices],
		["removeServices", draft.removeServices, []],
		["addTags", draft.addTags, draft.removeTags],
		["removeTags", draft.removeTags, []]
	]
	for (const [field, values, others] of lists) {
		const folded = new Set(others.map(value => oneLine(value).toLowerCase()))
		if (values.length > MAX_ITEMS) problems[field] ??= `At most ${MAX_ITEMS} at a time`
		else if (values.some(value => folded.has(oneLine(value).toLowerCase())))
			problems[field] ??= "The same value is chosen to be removed"
	}
	return problems
}

/** The services and tags the agents hold, the most common first: what can be removed from them. */
export function itemsInUse(agents: Agent[], summaries: Map<string, AssetContextSummary>) {
	const services = new Map<string, { value: string; count: number }>()
	const tags: typeof services = new Map()
	const count = (counts: typeof services, value: string) => {
		const entry = counts.get(value.toLowerCase()) ?? { value, count: 0 }
		entry.count += 1
		counts.set(value.toLowerCase(), entry)
	}
	for (const agent of agents) {
		const summary = summaries.get(summaryKey(agent))
		for (const service of summary?.services ?? []) count(services, service)
		for (const tag of summary?.tags ?? []) count(tags, tagText(tag))
	}
	const options = (counts: typeof services) =>
		[...counts.values()]
			.sort((a, b) => b.count - a.count || a.value.localeCompare(b.value))
			.map(({ value, count }) => ({ label: `${value} (${count.toLocaleString()})`, value }))
	return { services: options(services), tags: options(tags) }
}

// ── the review in words ───────────────────────────────────────────────────────────────────────────

export function agentsText(count: number): string {
	return `${count.toLocaleString()} ${count === 1 ? "agent" : "agents"}`
}

/** One line of the review: the field or item, its new value, and what that does to how many agents. */
export interface ReviewRow {
	key: string
	label: string
	value: string
	/** A level to show as its dot and word (null for Not set); undefined for any other field. */
	criticality?: AssetCriticality | null
	lines: string[]
}

const FIELD_LABELS: Record<BulkFieldReview["field"], string> = {
	criticality: "Criticality",
	role: "Role",
	owner: "Owner",
	business_unit: "Business unit"
}

const ITEM_LABELS: Record<BulkItemReview["field"], Record<BulkItemReview["action"], string>> = {
	services: { add: "Add service", remove: "Remove service" },
	tags: { add: "Add tag", remove: "Remove tag" }
}

/** `Added to 12`, or no line at all for 0. */
function line(what: string, count: number, detail = ""): string[] {
	return count ? [`${what} ${count.toLocaleString()}${detail}`] : []
}

function fieldRow(review: BulkFieldReview): ReviewRow {
	const { field, value, filled, replaced, replaced_values, unchanged, kept, by_rule } = review
	const isLevel = field === "criticality"
	const values = replaced_values.map(old => `${old.agents.toLocaleString()} ${old.value}`)
	const others = replaced - replaced_values.reduce((sum, old) => sum + old.agents, 0)
	if (others) values.push(`${others.toLocaleString()} other`)
	return {
		key: field,
		label: FIELD_LABELS[field],
		value: value ?? (isLevel ? NOT_SET_LABEL : "None"),
		...(isLevel && { criticality: value as AssetCriticality | null }),
		lines: [
			...line("Set on", filled),
			...line(value === null ? "Cleared on" : "Replaced on", replaced, `: ${values.join(", ")}`),
			...line(value === null ? "Nothing to clear on" : "Already on", unchanged),
			...(value === null
				? line("Stays on", by_rule, ", where a rule sets it")
				: line("Already on", by_rule, " by a rule, which no longer changes it")),
			...line("Kept on", kept)
		]
	}
}

export function itemRow({ field, action, value, changed, unchanged }: BulkItemReview): ReviewRow {
	const add = action === "add"
	return {
		key: `${field}:${action}:${value}`,
		label: ITEM_LABELS[field][action],
		value,
		lines: [...line(add ? "Added to" : "Removed from", changed), ...line(add ? "Already on" : "Not on", unchanged)]
	}
}

/** What the criticality rules make of the agents once they are edited (#1434). */
export function ruleRow(rules: BulkEditReview["rules"]): ReviewRow {
	const lines = rules.map(({ criticality, rule, agents }) => {
		const [gets, goes] = agents === 1 ? ["gets", "goes"] : ["get", "go"]
		return `${agentsText(agents)} ${criticality ? `${gets} ${criticality} from “${rule}”` : `${goes} back to Not set`}`
	})
	return { key: "rules", label: "Right after that", value: "Criticality rules", lines }
}

export function reviewRows({ fields, items, rules }: Pick<BulkEditReview, "fields" | "items" | "rules">): ReviewRow[] {
	return [...fields.map(fieldRow), ...items.map(itemRow), ...(rules.length ? [ruleRow(rules)] : [])]
}

/** Names the agents that leave Critical or High for a lower level. */
export function loweredWarning({ lowered, lowered_total }: Pick<BulkEditReview, "lowered" | "lowered_total">): string {
	const [drop, their] = lowered_total === 1 ? ["drops", "its"] : ["drop", "their"]
	const names = lowered.map(agent => `${agent.hostname} (${agent.criticality})`).join(", ")
	const more = lowered_total - lowered.length
	return (
		`${agentsText(lowered_total)} ${drop} from Critical or High, which can lower the priority of ${their} alerts: ` +
		`${names}${more ? ` and ${more.toLocaleString()} more` : ""}`
	)
}
