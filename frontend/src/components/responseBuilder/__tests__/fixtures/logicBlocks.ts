// DE-7: the logic block types as the backend registers them (nodes.py: decision, filter, extract, format, merge, join),
// for the sentence specs. The option labels are left out on purpose: the fallback map is what the specs read unless a
// test hands one in.
import type { PlaybookNodeType } from "@/types/playbooks.d"

export const DECISION_OPS = ["is_present", "is_empty", "equals", "not_equals", "contains", "not_contains", "greater_than", "less_than"]
export const EXTRACT_KINDS = ["ipv4", "url", "domain", "sha256", "sha1", "md5", "email", "cve"]

function logic(type: string, label: string, inputs: PlaybookNodeType["inputs"]): PlaybookNodeType {
	return { type, label, category: "logic", description: label, icon: "carbon:branch", inputs, required_scopes: [], output_kind: "result", risk: "read" }
}

export const DECISION = logic("decision", "Decision", [
	{ name: "value", label: "Value", kind: "entity", required: true },
	{ name: "operator", label: "Condition", kind: "select", required: true, options: DECISION_OPS },
	{ name: "compare", label: "Compare to", kind: "literal", required: false }
])
export const FILTER = logic("filter", "Filter list", [
	{ name: "source", label: "List source", kind: "entity", required: true },
	{ name: "field", label: "Item field", kind: "literal", required: false },
	{ name: "operator", label: "Keep where", kind: "select", required: true, options: DECISION_OPS },
	{ name: "compare", label: "Compare to", kind: "literal", required: false }
])
export const EXTRACT = logic("extract", "Extract indicator", [
	{ name: "value", label: "Source", kind: "entity", required: true },
	{ name: "kind", label: "Extract", kind: "select", required: true, options: EXTRACT_KINDS }
])
export const FORMAT = logic("format", "Format text", [
	{ name: "template", label: "Template", kind: "literal", required: true },
	{ name: "mode", label: "Mode", kind: "select", required: false, options: ["text", "json"] },
	...[1, 2, 3, 4, 5, 6].map(i => ({ name: `value${i}`, label: `{{${i}}}`, kind: "entity" as const, required: false }))
])
export const MERGE = logic("merge", "Merge lists", [
	{ name: "source1", label: "List 1", kind: "entity", required: true },
	{ name: "source2", label: "List 2", kind: "entity", required: false },
	{ name: "source3", label: "List 3", kind: "entity", required: false },
	{ name: "source4", label: "List 4", kind: "entity", required: false },
	{ name: "dedup", label: "De-duplicate", kind: "select", required: false, options: ["off", "on"] }
])
export const JOIN = logic("join", "Join (merge branches)", [])
export const COMMENT: PlaybookNodeType = {
	type: "alert_comment",
	label: "Comment on alert",
	category: "action",
	description: "Comment",
	icon: "carbon:chat",
	inputs: [{ name: "body", label: "Comment", kind: "entity", required: true }],
	required_scopes: [],
	output_kind: "result",
	risk: "write"
}

/** Block names by id, as the builder's nodeLabels hands them to the card. */
export const LABELS: Record<string, string> = { vt_1: "vt_1", es: "event_search_1", tag: "tag_alert_1" }
