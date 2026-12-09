import type { SelectOption } from "naive-ui"
import type { FunctionalComponent, VNodeChild } from "vue"
import type { AgentCriticality, AgentCriticalityFilter } from "@/types/agents"
import { h } from "vue"
import { i18nGlobal } from "@/lang"

/**
 * An asset's criticality (#1410), as the selects and the filter show it: Low to Critical, or not
 * set. Not set is the absence of a level, never Low: the API sends `null` for it, and `not_set`
 * names it in a filter.
 */

/** The levels, lowest first. The API's values: never translated. */
export const CRITICALITY_LEVELS: readonly AgentCriticality[] = ["Low", "Medium", "High", "Critical"]

/** The selects' and the filter's value for "no level". */
export const NOT_SET = "not_set"

/** What a select or the filter holds: a level, or Not set. */
export type CriticalityChoice = AgentCriticalityFilter

/** The order every select and the filter list them in: Not set, then Low to Critical. */
export const CRITICALITY_CHOICES: readonly CriticalityChoice[] = [NOT_SET, ...CRITICALITY_LEVELS]

/** A level, whatever its case (`"high"` is High); anything else, `null` included, is no level. */
export function normalizeCriticality(value: unknown): AgentCriticality | null {
	if (typeof value !== "string") return null
	const needle = value.trim().toLowerCase()
	return CRITICALITY_LEVELS.find(level => level.toLowerCase() === needle) ?? null
}

/** The select's value for an agent's criticality: its level, else Not set. */
export function criticalityChoice(criticality: unknown): CriticalityChoice {
	return normalizeCriticality(criticality) ?? NOT_SET
}

/** The API's value for a choice: the level, or `null` for Not set. */
export function criticalityValue(choice: unknown): AgentCriticality | null {
	return normalizeCriticality(choice)
}

/** 0 for Not set, then 1 (Low) to 4 (Critical): to compare or sort levels. */
export function criticalityRank(value: unknown): number {
	const level = normalizeCriticality(value)
	return level ? CRITICALITY_LEVELS.indexOf(level) + 1 : 0
}

/** The theme colour of a level's dot; `none` is Not set's ring. */
export type CriticalityTone = "error" | "warning" | "success" | "none"

// The analyst app's severity tags use the same tones for the same level names.
const TONES: Record<AgentCriticality, CriticalityTone> = {
	Critical: "error",
	High: "error",
	Medium: "warning",
	Low: "success"
}

export function criticalityTone(value: unknown): CriticalityTone {
	const level = normalizeCriticality(value)
	return level ? TONES[level] : "none"
}

/** A level's dot is filled with its colour; Not set is a hollow ring in the secondary text colour. */
export function criticalityDotStyle(value: unknown): Record<string, string> {
	const tone = criticalityTone(value)
	const color = tone === "none" ? "var(--fg-secondary-color)" : `var(--${tone}-color)`
	return { borderColor: color, backgroundColor: tone === "none" ? "transparent" : color }
}

/** A level's name, or Not set's, in the user's language. */
export function criticalityLabel(value: unknown): string {
	const level = normalizeCriticality(value)
	return i18nGlobal.t(level ? `agents.criticality.levels.${level}` : "agents.criticality.levels.notSet")
}

/** The options of a criticality select, in `CRITICALITY_CHOICES`' order. Call it where the language can change. */
export function criticalityOptions(): { label: string; value: CriticalityChoice }[] {
	return CRITICALITY_CHOICES.map(choice => ({ label: criticalityLabel(choice), value: choice }))
}

/** A filter's values as the API takes them: known ones only, each once, in `CRITICALITY_CHOICES`' order. */
export function criticalityFilter(values: readonly unknown[] | null | undefined): CriticalityChoice[] {
	const wanted = new Set(
		(values ?? []).map(value =>
			typeof value === "string" && value.trim().toLowerCase() === NOT_SET ? NOT_SET : normalizeCriticality(value)
		)
	)
	return CRITICALITY_CHOICES.filter(choice => wanted.has(choice))
}

/** For `n-select`'s `render-label`: the level's dot, then its name. The colour is never alone. */
export function renderCriticalityLabel(option: SelectOption): VNodeChild {
	return h("span", { class: "inline-flex items-center gap-2", "data-criticality": String(option.value ?? "") }, [
		h("span", {
			class: "inline-block size-2 shrink-0 rounded-full border-[1.5px] border-solid",
			style: criticalityDotStyle(option.value),
			"aria-hidden": "true",
			"data-testid": "criticality-dot"
		}),
		h("span", String(option.label ?? ""))
	])
}

/** A criticality as text: its dot, then its name. */
export const CriticalityLabel: FunctionalComponent<{ criticality: unknown }> = ({ criticality }) =>
	renderCriticalityLabel({ value: criticalityChoice(criticality), label: criticalityLabel(criticality) })
CriticalityLabel.props = ["criticality"]
