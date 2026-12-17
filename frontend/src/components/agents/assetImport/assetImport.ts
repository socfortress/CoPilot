/**
 * Importing an asset list (#1430): one customer's agents described in a CSV. The backend reads the file,
 * matches its rows and counts what they do (`app/agents/asset_context/services/asset_import.py`); this
 * puts its review in words. Pure.
 */
import type { ReviewRow } from "../bulkEdit/bulkEdit"
import type { AssetImportFieldReview, AssetImportReview } from "@/types/agents"
import { agentsText, itemRow, ruleRow } from "../bulkEdit/bulkEdit"

/** The API's limit on a file, in bytes. */
export const MAX_FILE_BYTES = 5 * 1024 * 1024

/** The columns a file can have, as the template names them. */
export const COLUMNS = ["hostname", "agent_id", "criticality", "role", "services", "owner", "business_unit", "tags"]

/** The template's file name when the answer doesn't give one: the backend's. */
export function templateName(customerCode: string): string {
	return `asset-list-${customerCode.replace(/[^\w.-]/g, "_")}.csv`
}

/** The file name a `Content-Disposition: attachment; filename="…"` header gives, or `fallback`. */
export function attachmentName(header: unknown, fallback: string): string {
	const match = typeof header === "string" ? /filename="([^"/\\]+)"/.exec(header) : null
	return match?.[1] ?? fallback
}

/** Why a file can't be sent, or null when it can. */
export function fileProblem(file: Pick<File, "size" | "name"> | null): string | null {
	if (!file) return null
	if (!file.size) return "The file is empty"
	if (file.size > MAX_FILE_BYTES) return "The file is larger than 5 MB: split it"
	return null
}

export function rowsText(count: number): string {
	return `${count.toLocaleString()} ${count === 1 ? "row" : "rows"}`
}

const FIELD_LABELS: Record<AssetImportFieldReview["field"], string> = {
	criticality: "Criticality",
	role: "Role",
	owner: "Owner",
	business_unit: "Business unit"
}

/** `Set on 12`, or no line at all for 0. */
function line(what: string, count: number, detail = ""): string[] {
	return count ? [`${what} ${count.toLocaleString()}${detail}`] : []
}

/** `10 High, 2 Critical`, and how many agents the values not listed cover. */
function counted(values: { value: string; agents: number }[], total: number): string {
	const listed = values.map(({ value, agents }) => `${agents.toLocaleString()} ${value}`)
	const others = total - values.reduce((sum, { agents }) => sum + agents, 0)
	if (others > 0) listed.push(`${others.toLocaleString()} other`)
	return listed.join(", ")
}

/** One column of the list; null when no row fills it. */
export function fieldRow(review: AssetImportFieldReview): ReviewRow | null {
	const {
		field,
		filled,
		replaced,
		unchanged,
		kept,
		from_rule: fromRule,
		values,
		replaced_values: replacedValues
	} = review
	if (!(filled + replaced + unchanged + kept + fromRule)) return null
	const changing = filled + replaced + fromRule
	return {
		key: field,
		label: FIELD_LABELS[field],
		value: changing ? counted(values, changing) : "No change",
		lines: [
			...line("Set on", filled),
			...line("Replaced on", replaced, `: ${counted(replacedValues, replaced)}`),
			...line("Set by hand on", fromRule, ", where a rule gave another level"),
			...line("Already on", unchanged),
			...line("Kept on", kept)
		]
	}
}

/** The review in rows: the columns, the services and tags added, and what the criticality rules do next. */
export function importReviewRows(
	review: Pick<AssetImportReview, "fields" | "items" | "items_total" | "rules">
): ReviewRow[] {
	const rows = review.fields.map(fieldRow).filter(row => row !== null)
	rows.push(...review.items.map(itemRow))
	const more = review.items_total - review.items.length
	if (more > 0) {
		rows.push({
			key: "items:more",
			label: "And",
			value: `${more.toLocaleString()} more services and tags`,
			lines: []
		})
	}
	if (review.rules.length) rows.push(ruleRow(review.rules))
	return rows
}

/** `3 of 1,240 agents will change`, and what the rest of the rows are. */
export function summaryText(
	review: Pick<AssetImportReview, "rows" | "empty_rows" | "agents" | "changing" | "problems_total">
): string {
	const parts = [
		review.changing
			? `${review.changing.toLocaleString()} of ${agentsText(review.agents)} will change.`
			: review.agents
				? `The list names ${agentsText(review.agents)}, and none would change.`
				: "The list names no agent this can change."
	]
	if (review.empty_rows) {
		parts.push(`${rowsText(review.empty_rows)} ${review.empty_rows === 1 ? "sets" : "set"} nothing.`)
	}
	if (review.problems_total) {
		parts.push(`${rowsText(review.problems_total)} ${review.problems_total === 1 ? "is" : "are"} left out.`)
	}
	return parts.join(" ")
}

/** How many of the rows left out the review doesn't list. */
export function unlistedProblems(review: Pick<AssetImportReview, "problems" | "problems_total">): number {
	return review.problems_total - review.problems.length
}
