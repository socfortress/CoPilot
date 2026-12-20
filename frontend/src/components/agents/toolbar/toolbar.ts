/**
 * The Agents page's side panel (#1316 redesign, "A4"): how its filters read when closed and how its two
 * preview lists (critical assets, online agents) order and describe agents. Pure.
 */
import type { AgentsSort, CriticalityFilterValue } from "../assetContext/criticality"
import type { Agent } from "@/types/agents"
import { AgentStatus } from "@/types/agents"
import { NOT_SET } from "../assetContext/criticality"

/** The bar's five segments, most critical first, and the letter each one sums up to. */
export const CRITICALITY_SEGMENTS: { value: CriticalityFilterValue; label: string; letter: string }[] = [
	{ value: "Critical", label: "Critical", letter: "C" },
	{ value: "High", label: "High", letter: "H" },
	{ value: "Medium", label: "Medium", letter: "M" },
	{ value: "Low", label: "Low", letter: "L" },
	{ value: NOT_SET, label: "Not set", letter: "NS" }
]

/** "C·H·NS" for Critical, High and Not set, in the bar's order; "any" when none is picked. */
export function criticalitySummary(values: readonly CriticalityFilterValue[]): string {
	const picked = new Set(values)
	const letters = CRITICALITY_SEGMENTS.filter(segment => picked.has(segment.value)).map(segment => segment.letter)
	return letters.length ? letters.join("·") : "any"
}

/** The segment toggled in or out of the picked values, kept in the bar's order. */
export function toggleCriticality(
	values: readonly CriticalityFilterValue[],
	value: CriticalityFilterValue
): CriticalityFilterValue[] {
	const picked = new Set(values)
	if (picked.has(value)) picked.delete(value)
	else picked.add(value)
	return CRITICALITY_SEGMENTS.map(segment => segment.value).filter(item => picked.has(item))
}

/** A row's summary of several values: the first that fit and how many more ("acme, globex" and "+1"). */
export function listSummary(values: readonly string[], shown = 2): { text: string; more: number } {
	return { text: values.slice(0, shown).join(", "), more: Math.max(0, values.length - shown) }
}

/** The Role · Tags row closed: "web server · 2 tags", "any · any", "any · env=prod". */
export function roleTagsSummary(role: string | null | undefined, tags: readonly string[]): string {
	const tagText = !tags.length ? "any" : tags.length === 1 ? (tags[0] as string) : `${tags.length} tags`
	return `${role || "any"} · ${tagText}`
}

export const SORT_LABELS: Record<AgentsSort, string> = {
	agent_id: "Agent ID",
	criticality: "Criticality"
}

export interface FilterState {
	search: string
	customerCodes: readonly string[]
	criticality: readonly CriticalityFilterValue[]
	role: string | null | undefined
	tags: readonly string[]
	incompleteOnly: boolean
}

/** How many filters "Reset filters" would turn off (the search counts as one). */
export function activeFilters(state: FilterState): number {
	return [
		state.search.trim() !== "",
		state.customerCodes.length > 0,
		state.criticality.length > 0,
		!!state.role,
		state.tags.length > 0,
		state.incompleteOnly
	].filter(Boolean).length
}

export function isOnline(agent: Pick<Agent, "wazuh_agent_status">): boolean {
	return agent.wazuh_agent_status === AgentStatus.Active
}

function lastSeenMs(agent: Pick<Agent, "wazuh_last_seen">): number {
	const ms = Date.parse(agent.wazuh_last_seen)
	return Number.isNaN(ms) ? Number.NEGATIVE_INFINITY : ms
}

/** How long ago Wazuh last heard from the agent: "2m", "5h", "3d"; "—" when it never did. */
export function lastContact(agent: Pick<Agent, "wazuh_last_seen">, now: number = Date.now()): string {
	const ms = lastSeenMs(agent)
	if (!Number.isFinite(ms)) return "—"
	const minutes = Math.max(0, Math.floor((now - ms) / 60_000))
	if (minutes < 60) return `${minutes}m`
	const hours = Math.floor(minutes / 60)
	if (hours < 24) return `${hours}h`
	return `${Math.floor(hours / 24)}d`
}

/** Offline for more than an hour: its last contact reads in amber. */
export function isStale(agent: Pick<Agent, "wazuh_agent_status" | "wazuh_last_seen">, now: number = Date.now()) {
	return !isOnline(agent) && now - lastSeenMs(agent) > 3_600_000
}

/** Critical assets: the offline ones first (they need looking at), then the most recent contact first. */
export function criticalOrder<T extends Pick<Agent, "wazuh_agent_status" | "wazuh_last_seen">>(agents: T[]): T[] {
	return [...agents].sort(
		(a, b) => Number(isOnline(a)) - Number(isOnline(b)) || lastSeenMs(b) - lastSeenMs(a)
	)
}

/** Online agents: the most recent contact first. */
export function onlineOrder<T extends Pick<Agent, "wazuh_last_seen">>(agents: T[]): T[] {
	return [...agents].sort((a, b) => lastSeenMs(b) - lastSeenMs(a))
}
