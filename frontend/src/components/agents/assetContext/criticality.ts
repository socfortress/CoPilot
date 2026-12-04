/**
 * An agent's criticality (#1410): the levels, their order and how they read. Pure.
 *
 * Null is **Not set**: nobody has assessed the asset. It is never Low, and it ranks below Low, apart
 * from it. The levels are alert severity's names and read the same way (`SeverityTag`'s tones:
 * Critical and High red, Medium amber, Low green), always a dot and a word, never the colour alone.
 */
import type { AssetCriticality } from "@/types/agents"

/** Least to most critical. */
export const CRITICALITY_LEVELS: readonly AssetCriticality[] = ["Low", "Medium", "High", "Critical"]
/** The list filter's value for agents nobody has assessed (`GET /agents?criticality=not_set`). */
export const NOT_SET = "not_set"
export const NOT_SET_LABEL = "Not set"

export type CriticalityFilterValue = AssetCriticality | typeof NOT_SET

export const CRITICALITY_TONE: Record<AssetCriticality, string> = {
	Critical: "var(--error-color)",
	High: "var(--error-color)",
	Medium: "var(--warning-color)",
	Low: "var(--success-color)"
}

const BY_LOWER = new Map(CRITICALITY_LEVELS.map(level => [level.toLowerCase(), level]))

/** A level as stored (`high` → `High`), or null for anything else. */
export function normalizeCriticality(value: unknown): AssetCriticality | null {
	return typeof value === "string" ? (BY_LOWER.get(value.trim().toLowerCase()) ?? null) : null
}

/** 0 for Not set, then 1 (Low) to 4 (Critical). */
export function criticalityRank(value: unknown): number {
	const level = normalizeCriticality(value)
	return level ? CRITICALITY_LEVELS.indexOf(level) + 1 : 0
}

export function criticalityLabel(value: unknown): string {
	return normalizeCriticality(value) ?? NOT_SET_LABEL
}

/** The dot's colour; null for Not set, drawn as a ring instead. */
export function criticalityTone(value: unknown): string | null {
	const level = normalizeCriticality(value)
	return level ? CRITICALITY_TONE[level] : null
}

/** For a sort: the most critical first, Not set last. */
export function compareByCriticality(a: { criticality?: unknown }, b: { criticality?: unknown }): number {
	return criticalityRank(b.criticality) - criticalityRank(a.criticality)
}

/** Most critical first, as a picker lists them. */
export const CRITICALITY_OPTIONS: { label: string; value: AssetCriticality | null }[] = [
	...[...CRITICALITY_LEVELS].reverse().map(level => ({ label: level, value: level })),
	{ label: NOT_SET_LABEL, value: null }
]

export const CRITICALITY_FILTER_OPTIONS: { label: string; value: CriticalityFilterValue }[] = [
	...[...CRITICALITY_LEVELS].reverse().map(level => ({ label: level, value: level })),
	{ label: NOT_SET_LABEL, value: NOT_SET }
]

/** How the agent list is ordered. */
export type AgentsSort = "agent_id" | "criticality"

function agentNumber(agentId: string): number {
	return Number.parseInt(agentId) || 0
}

/** By agent id, as numbers; or the most critical first, then by agent id. A new array. */
export function sortAgents<T extends { agent_id: string; criticality?: unknown }>(agents: T[], by: AgentsSort): T[] {
	const byId = (a: T, b: T) => agentNumber(a.agent_id) - agentNumber(b.agent_id)
	return [...agents].sort((a, b) => (by === "criticality" ? compareByCriticality(a, b) || byId(a, b) : byId(a, b)))
}
