/**
 * The criticality rules (#1434): what the editor asks for, and a rule and its review in words. Pure.
 *
 * The backend checks every value again and does the counting
 * (`app/agents/asset_context/services/criticality_rules.py`).
 */
import type { AssetContextOptions, AssetCriticality, AssetTag } from "@/types/agents"
import type { CriticalityRule, CustomerScope, RuleBody, RuleReview, RuleReviewGroup } from "@/types/criticality-rules"
import _uniqBy from "lodash/uniqBy"
import {
	allTagFilterOptions,
	hasUnsafeCharacters,
	oneLine,
	parseTag,
	tagProblem,
	tagText,
	UNSAFE_TEXT
} from "../assetContext/assetContext"
import { agentsText } from "../bulkEdit/bulkEdit"

/** The API's limits. */
export const RULE_NAME_MAX = 64
export const MAX_TAGS = 20
/** The most customers a rule names in its own words. */
const CUSTOMERS_SHOWN = 5

export const CUSTOMER_SCOPES: { label: string; value: CustomerScope }[] = [
	{ label: "All customers", value: "all" },
	{ label: "Only these", value: "only" },
	{ label: "All but these", value: "except" }
]

/** What an admin does with a rule; adding one is an edit too. */
export type RuleAction = "edit" | "switch" | "delete"

/** A rule in the editor: its tags as typed (`key` or `key=value`), and no level until one is chosen. */
export interface RuleDraft extends Omit<RuleBody, "level" | "tags"> {
	level: AssetCriticality | null
	tags: string[]
}

/** The rule to edit, or a new one, which is on: nothing happens before its review. */
export function draftFrom(rule: CriticalityRule | null): RuleDraft {
	return {
		name: rule?.name ?? "",
		level: rule?.level ?? null,
		tags: rule?.tags.map(tagText) ?? [],
		servers_only: rule?.servers_only ?? false,
		listening_only: rule?.listening_only ?? false,
		customer_scope: rule?.customer_scope ?? "all",
		customer_codes: [...(rule?.customer_codes ?? [])],
		enabled: rule?.enabled ?? true
	}
}

/** The rule as the API takes it; null while something is missing. */
export function bodyFrom(draft: RuleDraft): RuleBody | null {
	const name = oneLine(draft.name)
	const tags = draft.tags.map(parseTag).filter(tag => tag !== null)
	const everyone = draft.customer_scope === "all"
	if (!name || !draft.level || !tags.length || !(everyone || draft.customer_codes.length)) return null
	return { ...draft, name, level: draft.level, tags, customer_codes: everyone ? [] : draft.customer_codes }
}

/** Why the draft can't be sent, field by field; empty when it can. */
export function draftProblems({ name, tags }: RuleDraft): { name?: string; tags?: string } {
	const badTag = tags.map(text => tagProblem(parseTag(text), [])).find(problem => problem !== null)
	const tagsProblem = badTag ?? (tags.length > MAX_TAGS ? `At most ${MAX_TAGS} tags` : undefined)
	return { ...(hasUnsafeCharacters(name) && { name: UNSAFE_TEXT }), ...(tagsProblem && { tags: tagsProblem }) }
}

/** What the tag picker offers: every automatic tag there is, its key alone too, and the tags in use. */
export function tagChoices(
	automatic: AssetTag[],
	inUse: AssetContextOptions | null
): { label: string; value: string }[] {
	const choices = [
		...automatic.flatMap(tag => [tag.key, tagText(tag)]),
		...allTagFilterOptions(inUse).map(option => option.value)
	]
	return _uniqBy(choices, text => text.toLowerCase())
		.sort((a, b) => a.localeCompare(b))
		.map(text => ({ label: text, value: text }))
}

// ── in words ──────────────────────────────────────────────────────────────────────────────────────

/** What narrows a rule down, its tags and "servers" aside. */
export function ruleLimits(rule: RuleBody): string[] {
	const limits = rule.listening_only ? ["Only software that listens on the network"] : []
	if (rule.customer_scope !== "all") {
		const named = rule.customer_codes.slice(0, CUSTOMERS_SHOWN).join(", ")
		const more = rule.customer_codes.length - CUSTOMERS_SHOWN
		const customers = more > 0 ? `${named} and ${more} more` : named
		limits.push(`Customers: ${rule.customer_scope === "only" ? "only" : "all but"} ${customers}`)
	}
	return limits
}

function matchText(matching: number): string {
	return matching ? `${agentsText(matching)} ${matching === 1 ? "matches" : "match"}` : "No agent matches"
}

/** How many agents a rule matches, and while it is on, how many have their level from it. */
export function countText({ enabled, matching, setting }: CriticalityRule): string {
	if (!enabled || !matching) return matchText(matching)
	return `${matchText(matching)}, ${setting.toLocaleString()} ${setting === 1 ? "gets its" : "get their"} level from it`
}

/** What a change does to the agents. `rule` as it would be; null when it is deleted. */
export function changeText({ matching, changing }: RuleReview, rule: RuleBody | null): string {
	const matched = rule ? `${matchText(matching)}. ` : ""
	if (changing) return `${matched}${agentsText(changing)} ${changing === 1 ? "changes" : "change"} level.`
	return `${matched}No agent changes level${rule && !rule.enabled ? " while the rule is switched off" : ""}.`
}

/** What that does to the agents' open alerts. */
export function alertsText({ alerts_up: up, alerts_down: down }: RuleReview): string {
	const moved = (count: number, priority: string) =>
		count
			? [`${count.toLocaleString()} open ${count === 1 ? "alert gets" : "alerts get"} a ${priority} priority`]
			: []
	const lines = [...moved(up, "higher"), ...moved(down, "lower")]
	return `${lines.join(", ") || "No open alert changes priority"}.`
}

/** `dc01, sql-02 and 3 more`: with their customers when there are several, and the levels set by hand. */
export function namesText({ by_hand, agents, shown }: RuleReviewGroup): string {
	const severalCustomers = new Set(shown.map(agent => agent.customer_code)).size > 1
	const names = shown.map(({ hostname, customer_code, criticality }) => {
		const details = [severalCustomers && customer_code, by_hand && criticality].filter(Boolean)
		return details.length ? `${hostname} (${details.join(", ")})` : hostname
	})
	const more = agents - shown.length
	return `${names.join(", ")}${more ? ` and ${more.toLocaleString()} more` : ""}`
}
