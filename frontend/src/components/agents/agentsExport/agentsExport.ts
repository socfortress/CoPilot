/**
 * Exporting the Agents page's list (#1440): every agent the search and filters match, on all pages, in the
 * page's order, as a CSV a spreadsheet opens. Pure.
 *
 * The columns an import of an asset list reads (#1430) carry the names it reads and are written as its
 * template writes them, so a list exported for one customer can be filled in and imported back:
 * - an agent without a level has an empty Criticality cell (an import never clears a level);
 * - services, and tags, are separated by semicolons, or one per line when one of them holds a semicolon;
 * - the tags people added and the automatic ones are in columns of their own: an import would add an
 *   automatic tag in its Tags column as a person's, which then stays when the software goes.
 * The other columns are ones an import leaves alone.
 */
import type { Agent, AssetContextSummary, AssetTag } from "@/types/agents"
import Papa from "papaparse"
import dayjs from "@/utils/dayjs"
import { summaryKey, tagText } from "../assetContext/assetContext"
import { normalizeCriticality } from "../assetContext/criticality"

export const EXPORT_COLUMNS = [
	"Customer Code",
	"Hostname",
	"Agent ID",
	"IP Address",
	"Operating System",
	"Wazuh Status",
	"Wazuh Last Seen",
	"Criticality",
	"Role",
	"Services",
	"Owner",
	"Business Unit",
	"Tags",
	"Automatic Tags"
] as const

/** Between two services, or two tags, in one cell: the import's separator. */
const ITEM_SEPARATOR = ";"

/**
 * A cell a spreadsheet never runs as a formula: a host name or an OS is what its endpoint reported. The
 * backend's guard (`app/csv_utils.py:csv_cell`), which an import reads back without the apostrophe.
 */
export function exportCell(value: string | null | undefined): string {
	const text = value ?? ""
	return /^[=+\-@\t\r]/.test(text) ? `'${text}` : text
}

/** Services, or tags, in one cell: separated by semicolons, or one per line when one holds a semicolon. */
export function itemsCell(items: readonly string[]): string {
	return items.join(items.some(item => item.includes(ITEM_SEPARATOR)) ? "\n" : `${ITEM_SEPARATOR} `)
}

/** Each tag once, whatever its case (the first spelling kept), sorted. */
export function tagsCell(tags: readonly AssetTag[]): string {
	const kept = new Map<string, string>()
	for (const tag of tags) {
		const text = tagText(tag)
		if (!kept.has(text.toLowerCase())) kept.set(text.toLowerCase(), text)
	}
	return itemsCell([...kept.entries()].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([, text]) => text))
}

/**
 * When Wazuh last heard from the agent, as ISO 8601 UTC. The API's times are naive UTC; an agent that never
 * connected has 1970-01-01, which is no time at all: an empty cell.
 */
export function lastSeenCell(value: string | null | undefined): string {
	if (!value) return ""
	const parsed = /(?:z|[+-]\d{2}:?\d{2})$/i.test(value) ? dayjs(value) : dayjs.utc(value)
	return parsed.isValid() && parsed.valueOf() > 0 ? parsed.utc().format("YYYY-MM-DDTHH:mm:ss[Z]") : ""
}

/** One agent's row, in `EXPORT_COLUMNS`' order; `summary` holds its asset context and tags, if it has any. */
export function exportRow(agent: Agent, summary: AssetContextSummary | undefined): string[] {
	return [
		agent.customer_code,
		agent.hostname,
		agent.agent_id,
		agent.ip_address,
		agent.os,
		agent.wazuh_agent_status,
		lastSeenCell(agent.wazuh_last_seen),
		normalizeCriticality(agent.criticality),
		summary?.role,
		itemsCell(summary?.services ?? []),
		summary?.owner,
		summary?.business_unit,
		tagsCell(summary?.tags ?? []),
		tagsCell(summary?.automatic_tags ?? [])
	].map(exportCell)
}

/**
 * The agents, in the order given, with the summaries (`summariesByAgent`) of the same customers. UTF-8 with
 * its byte order mark, by which Excel knows the encoding, and Windows line breaks, as the import's template.
 */
export function agentsCsv(agents: readonly Agent[], summaries: ReadonlyMap<string, AssetContextSummary>): string {
	const data = agents.map(agent => exportRow(agent, summaries.get(summaryKey(agent))))
	return `\uFEFF${Papa.unparse({ fields: [...EXPORT_COLUMNS], data }, { newline: "\r\n" })}\r\n`
}

/** `agents_ACME_2026-12-11.csv` for one customer's agents, `agents_2026-12-11.csv` for any other choice. */
export function exportFileName(customerCodes: readonly string[], now: Date = new Date()): string {
	const [only] = customerCodes.length === 1 ? customerCodes : []
	const customer = only ? `_${only.replace(/[^\w.-]/g, "_")}` : ""
	return `agents${customer}_${dayjs(now).format("YYYY-MM-DD")}.csv`
}
