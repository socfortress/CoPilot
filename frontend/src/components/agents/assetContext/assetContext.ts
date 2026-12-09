/**
 * An agent's asset context (#1410), as the forms and lists read and write it. Pure.
 *
 * The backend checks every value again (`app/agents/asset_context/utils/text.py`): these helpers only
 * shape what the user typed into what the API takes, and what it answers into what the page shows.
 */
import type {
	AssetContext,
	AssetContextOptions,
	AssetContextPayload,
	AssetContextSummary,
	AssetKnowledgeRole,
	AssetMatch,
	AssetTag,
	InventoryState
} from "@/types/agents"
import _uniqBy from "lodash/uniqBy"
import { ROLE_OPTIONS } from "@/components/customers/knowledge/knowledge"

/** The API's limits, so a field says so before a save is refused. */
export const ROLE_MAX = 64
export const SERVICE_MAX = 64
export const SERVICES_MAX = 32
export const NAME_MAX = 128
export const NOTES_MAX = 4000
export const TAG_KEY_MAX = 64
export const TAG_VALUE_MAX = 128
export const TAGS_MAX = 50
/** The most tags one filter takes (the API's `MAX_TAG_FILTERS`). */
export const TAG_FILTERS_MAX = 10

/** Suggestions for the role: Customer Knowledge's asset roles, as words. Any other role can be typed. */
export const ROLE_SUGGESTIONS: string[] = ROLE_OPTIONS.filter(option => option.value !== "other").map(o => o.label)

/** A Customer Knowledge role as a word (`domain_controller` → Domain controller). */
export function knowledgeRoleLabel(role: AssetKnowledgeRole | string): string {
	const value = typeof role === "string" ? role : role.role
	return ROLE_OPTIONS.find(option => option.value === value)?.label ?? value
}

/** A Customer Knowledge role as one phrase: `Domain controller (crown jewel) · Finance IT`. */
export function knowledgeRoleText(role: AssetKnowledgeRole): string {
	const label = knowledgeRoleLabel(role) + (role.crown_jewel ? " (crown jewel)" : "")
	return role.owner ? `${label} · ${role.owner}` : label
}

/** `env=prod`, or `PCI` for a plain label. */
export function tagText(tag: AssetTag): string {
	return tag.value ? `${tag.key}=${tag.value}` : tag.key
}

/** What was typed into the tag box: `key=value` (split at the first `=`) or a label; null for nothing. */
export function parseTag(text: string): AssetTag | null {
	const [rawKey = "", ...rest] = text.split("=")
	const key = oneLine(rawKey)
	if (!key) return null
	return { key, value: oneLine(rest.join("=")) }
}

/** Control and invisible characters and angle brackets: refused by the backend (`utils/text.py`). */
const UNSAFE = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Zl}\p{Zp}<>]/u
export const UNSAFE_TEXT = "Can't hold angle brackets, control or invisible characters"

/** Tabs and line breaks are ordinary whitespace there: a one-line field collapses them, notes keep them. */
export function hasUnsafeCharacters(text: string): boolean {
	return UNSAFE.test(text.replace(/[\t\n\r]/g, ""))
}

/** A one-line field as the backend stores it: trimmed, every run of whitespace one space. */
export function oneLine(text: string): string {
	return text.split(/\s+/).filter(Boolean).join(" ")
}

/** Why a typed tag can't be added, before it is sent; null when it can. */
export function tagProblem(tag: AssetTag | null, existing: AssetTag[]): string | null {
	if (!tag) return "Type a label, or key=value"
	if (hasUnsafeCharacters(tag.key) || hasUnsafeCharacters(tag.value)) return `A tag ${UNSAFE_TEXT.toLowerCase()}`
	if (oneLine(tag.key).length > TAG_KEY_MAX) return `A tag's key can be at most ${TAG_KEY_MAX} characters`
	if (oneLine(tag.value).length > TAG_VALUE_MAX) return `A tag's value can be at most ${TAG_VALUE_MAX} characters`
	const key = oneLine(tag.key).toLowerCase()
	const value = oneLine(tag.value).toLowerCase()
	if (existing.some(other => other.key.toLowerCase() === key && (other.value || "").toLowerCase() === value)) {
		return "This tag is already on the agent"
	}
	if (existing.length >= TAGS_MAX) return `An agent can hold at most ${TAGS_MAX} tags`
	return null
}

export interface AssetContextDraft {
	role: string
	services: string[]
	owner: string
	businessUnit: string
	notes: string
}

export function draftFrom(context: AssetContext | null): AssetContextDraft {
	return {
		role: context?.role ?? "",
		services: [...(context?.services ?? [])],
		owner: context?.owner ?? "",
		businessUnit: context?.business_unit ?? "",
		notes: context?.notes ?? ""
	}
}

function blankToNull(value: string): string | null {
	const text = value.trim()
	return text || null
}

/** The PUT's body: blanks are cleared, services kept once each (ignoring case) in the order given. */
export function payloadFrom(draft: AssetContextDraft, expectedVersion: number): AssetContextPayload {
	const seen = new Set<string>()
	const services: string[] = []
	for (const service of draft.services) {
		const text = oneLine(service)
		if (text && !seen.has(text.toLowerCase())) {
			seen.add(text.toLowerCase())
			services.push(text)
		}
	}
	return {
		role: blankToNull(oneLine(draft.role)),
		services,
		owner: blankToNull(oneLine(draft.owner)),
		business_unit: blankToNull(oneLine(draft.businessUnit)),
		notes: blankToNull(draft.notes),
		expected_version: expectedVersion
	}
}

/** Why the draft can't be saved, field by field, in the backend's words; empty when it can. */
export function draftProblems(draft: AssetContextDraft): Partial<Record<keyof AssetContextDraft, string>> {
	const problems: Partial<Record<keyof AssetContextDraft, string>> = {}
	const lines: ["role" | "owner" | "businessUnit", number][] = [
		["role", ROLE_MAX],
		["owner", NAME_MAX],
		["businessUnit", NAME_MAX]
	]
	for (const [field, limit] of lines) {
		if (hasUnsafeCharacters(draft[field])) {
			problems[field] = UNSAFE_TEXT
		} else if (oneLine(draft[field]).length > limit) {
			problems[field] = `Can be at most ${limit} characters`
		}
	}

	if (hasUnsafeCharacters(draft.notes)) {
		problems.notes = UNSAFE_TEXT
	} else if (draft.notes.replace(/\r\n?/g, "\n").trim().length > NOTES_MAX) {
		problems.notes = `Can be at most ${NOTES_MAX} characters`
	}

	if (draft.services.some(hasUnsafeCharacters)) {
		problems.services = UNSAFE_TEXT
	} else if (draft.services.some(service => oneLine(service).length > SERVICE_MAX)) {
		problems.services = `A service can be at most ${SERVICE_MAX} characters`
	} else if (payloadFrom(draft, 0).services.length > SERVICES_MAX) {
		problems.services = `At most ${SERVICES_MAX} services`
	}
	return problems
}

/** Up to ten of `candidates` that contain what was typed (ignoring case), each once, the typed value aside. */
export function suggestionsFor(typed: string, candidates: string[], limit = 10): string[] {
	const needle = typed.trim().toLowerCase()
	const seen = new Set<string>()
	const found: string[] = []
	for (const candidate of candidates) {
		const folded = candidate.toLowerCase()
		if (seen.has(folded) || folded === needle || !folded.includes(needle)) continue
		seen.add(folded)
		found.push(candidate)
		if (found.length >= limit) break
	}
	return found
}

/** Whether anyone recorded anything but the criticality. */
export function hasContext(
	context: Pick<AssetContext, "role" | "services" | "owner" | "business_unit" | "notes" | "tags"> | null
): boolean {
	if (!context) return false
	return Boolean(
		context.role ||
		context.services.length ||
		context.owner ||
		context.business_unit ||
		context.notes ||
		context.tags.length
	)
}

/** Where an alert's asset found no agent to read the context from; null when it did. */
export function matchNote(match: AssetMatch): string | null {
	if (match === "none") return "No agent of this customer matches this asset"
	if (match === "ambiguous") return "Several of this customer's agents answer to this name"
	return null
}

/** Pairs an agent with its summary: an agent id is unique per Wazuh manager only. */
export function summaryKey(agent: { customer_code: string | null; agent_id: string; hostname: string }): string {
	return [agent.customer_code ?? "", agent.agent_id, agent.hostname.toLowerCase()].join("|")
}

export function summariesByAgent(summaries: AssetContextSummary[]): Map<string, AssetContextSummary> {
	return new Map(summaries.map(summary => [summaryKey(summary), summary]))
}

/** The tag filter's options: every key alone, then each key=value in use. */
export function tagFilterOptions(tags: { key: string; values: string[] }[]): { label: string; value: string }[] {
	return tags.flatMap(option => [
		{ label: option.key, value: option.key },
		...option.values.map(value => ({ label: `${option.key}=${value}`, value: `${option.key}=${value}` }))
	])
}

/** What the agent list's tag filter offers: it finds the tags people added and the automatic ones (#1434). */
export function allTagFilterOptions(options: AssetContextOptions | null | undefined) {
	const both = tagFilterOptions([...(options?.tags ?? []), ...(options?.automatic_tags ?? [])])
	return _uniqBy(both, option => option.value.toLowerCase()).sort((a, b) => a.label.localeCompare(b.label))
}

/** The options with the unpicked ones disabled once `TAG_FILTERS_MAX` are picked, since the API takes no more. */
export function limitTagFilter<T extends { value: string }>(
	options: T[],
	picked: string[] | null | undefined
): (T & { disabled?: boolean })[] {
	if ((picked?.length ?? 0) < TAG_FILTERS_MAX) return options
	const kept = new Set(picked)
	return options.map(option => (kept.has(option.value) ? option : { ...option, disabled: true }))
}

/** Why an agent couldn't be fully checked for automatic tags (#1434). */
export const INVENTORY_PROBLEMS: Record<Exclude<InventoryState, "full">, { label: string; hint: string }> = {
	no_services: {
		label: "No services reported",
		hint: "CoPilot only went by the listening ports. Services need Wazuh 4.14 on the agent and the manager."
	},
	none: {
		label: "No inventory",
		hint: "Wazuh's indexer has none for this agent. It needs Wazuh 4.13 or newer."
	},
	ambiguous: {
		label: "Ambiguous inventory",
		hint: "Two agents or two Wazuh managers report this ID and host name, so CoPilot can't tell whose it is."
	},
	unchecked: {
		label: "Not checked",
		hint: "CoPilot hasn't read the inventory in the last 3 hours. It tries every 30 minutes."
	}
}
