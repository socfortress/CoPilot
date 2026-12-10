// RB-27D: the bounds a saved playbook and a launch are held to, so the builder's fields stop the analyst while typing
// instead of a Save or a Launch refusing afterwards. The server serves them on /node-types (`playbook_limits`,
// backend `domain/graph_limits.py:PLAYBOOK_LIMITS`); these defaults are its values, used only when an older backend
// doesn't send them. Pure: no Vue, no I/O.
import type { PlaybookLimits } from "@/types/playbooks.d"

/** The limits a builder field enforces, each a positive whole number. */
export interface FieldLimits {
	/** A saved playbook's description, in characters. */
	description_max: number
	/** How many tags a saved playbook may carry. */
	tags_max: number
	/** The longest tag, in characters. */
	tag_max: number
	/** The longest entity value a launch may carry, in characters. */
	entity_value_max: number
}

export const DEFAULT_FIELD_LIMITS: Readonly<FieldLimits> = Object.freeze({
	description_max: 4000,
	tags_max: 20,
	tag_max: 50,
	entity_value_max: 8192
})

function positiveInt(value: unknown, fallback: number): number {
	return typeof value === "number" && Number.isInteger(value) && value > 0 ? value : fallback
}

/** The served limits, each falling back to its default when it is missing or not a positive whole number. */
export function fieldLimitsFrom(served: PlaybookLimits | null | undefined): FieldLimits {
	const s = served ?? {}
	return {
		description_max: positiveInt(s.description_max, DEFAULT_FIELD_LIMITS.description_max),
		tags_max: positiveInt(s.tags_max, DEFAULT_FIELD_LIMITS.tags_max),
		tag_max: positiveInt(s.tag_max, DEFAULT_FIELD_LIMITS.tag_max),
		entity_value_max: positiveInt(s.entity_value_max, DEFAULT_FIELD_LIMITS.entity_value_max)
	}
}

/**
 * What a Save would refuse in the tags the playbook already carries (a playbook saved before the limits, or loaded
 * from a file): too many, or the first tag over the limit by its position (never its text), worded as the server's
 * refusal. Empty when nothing is over.
 */
export function tagsWarning(tags: readonly string[], limits: FieldLimits): string {
	if (tags.length > limits.tags_max) return `A playbook may have at most ${limits.tags_max} tags. Remove some before saving.`
	const over = tags.findIndex(t => t.length > limits.tag_max)
	if (over >= 0) return `Tag ${over + 1} is longer than ${limits.tag_max} characters. Shorten it before saving.`
	return ""
}

/** What a Save would refuse in the description: longer than the limit. Empty otherwise. */
export function descriptionWarning(description: string, limits: FieldLimits): string {
	return description.length > limits.description_max
		? `The description is longer than ${limits.description_max.toLocaleString("en-US")} characters. Shorten it before saving.`
		: ""
}
