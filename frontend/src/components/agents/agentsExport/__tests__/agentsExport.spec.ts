/**
 * The Agents page's export (#1440): the CSV it writes, cell by cell. That an import of an asset list (#1430)
 * reads it back without changing anything is backend/tests/test_agents_export.py's, on the same fixture.
 */
import type { Agent, AssetContextSummary } from "@/types/agents"
import Papa from "papaparse"
import { describe, expect, it } from "vitest"
import { summariesByAgent } from "../../assetContext/assetContext"
import {
	agentsCsv,
	EXPORT_COLUMNS,
	exportCell,
	exportFileName,
	exportRow,
	itemsCell,
	lastSeenCell,
	tagsCell
} from "../agentsExport"
import cases from "./fixtures/agents-export-cases.json"

const AGENTS = cases.agents as unknown as Agent[]
const SUMMARIES = cases.summaries as unknown as AssetContextSummary[]

function agent(fields: Partial<Agent>): Agent {
	return {
		customer_code: "ACME",
		hostname: "web-01",
		agent_id: "001",
		ip_address: "10.0.0.5",
		os: "Ubuntu 24.04",
		wazuh_agent_status: "active",
		wazuh_last_seen: "2026-12-10T09:30:00",
		criticality: null,
		...fields
	} as Agent
}

/** The cells a spreadsheet reads, the byte order mark aside. */
function cells(csv: string): string[][] {
	return Papa.parse<string[]>(csv.replace(/^\uFEFF/, ""), { skipEmptyLines: true }).data
}

describe("the export's file", () => {
	it("is the fixture's list, byte for byte", () => {
		expect(agentsCsv(AGENTS, summariesByAgent(SUMMARIES))).toBe(cases.csv)
	})

	it("starts with UTF-8's byte order mark, breaks lines as Windows does, and names its columns first", () => {
		const csv = agentsCsv([agent({})], new Map())
		expect(csv.startsWith("\uFEFFCustomer Code,Hostname,Agent ID,")).toBe(true)
		expect(csv.endsWith("\r\n")).toBe(true)
		expect(csv.replace(/\r\n/g, "").includes("\n")).toBe(false)
		expect(cells(csv)[0]).toEqual([...EXPORT_COLUMNS])
	})

	it("lists the agents in the order given, each with its own customer's context", () => {
		const globex = agent({ customer_code: "GLOBEX", hostname: "WEB-01", agent_id: "001", criticality: "Medium" })
		const summaries = summariesByAgent([
			{ ...SUMMARIES[0], customer_code: "GLOBEX", hostname: "web-01", role: "Globex's web server" }
		] as AssetContextSummary[])
		const rows = cells(agentsCsv([globex, agent({ hostname: "db-01", agent_id: "007" })], summaries)).slice(1)
		expect(rows.map(row => row.slice(0, 3))).toEqual([
			["GLOBEX", "WEB-01", "001"],
			["ACME", "db-01", "007"]
		])
		expect(rows.map(row => row[EXPORT_COLUMNS.indexOf("Role")])).toEqual(["Globex's web server", ""])
	})

	it("holds only the header when no agent is given", () => {
		expect(cells(agentsCsv([], new Map()))).toEqual([[...EXPORT_COLUMNS]])
	})
})

describe("an agent's row", () => {
	const column = (row: string[], name: (typeof EXPORT_COLUMNS)[number]) => row[EXPORT_COLUMNS.indexOf(name)]

	it("leaves the asset context empty for an agent that has none", () => {
		const row = exportRow(agent({ criticality: "High" }), undefined)
		expect(row).toHaveLength(EXPORT_COLUMNS.length)
		expect(column(row, "Criticality")).toBe("High")
		for (const name of ["Role", "Services", "Owner", "Business Unit", "Tags", "Automatic Tags"] as const) {
			expect(column(row, name), name).toBe("")
		}
	})

	it("writes Not set as an empty cell, which an import reads as no change", () => {
		expect(column(exportRow(agent({ criticality: null }), undefined), "Criticality")).toBe("")
		expect(column(exportRow(agent({ criticality: undefined }), undefined), "Criticality")).toBe("")
	})

	it("keeps the tags people added apart from the automatic ones", () => {
		const row = exportRow(agent({}), SUMMARIES[0])
		expect(column(row, "Tags")).toBe("env=prod; PCI")
		expect(column(row, "Automatic Tags")).toBe("web-server=IIS")
	})
})

describe("a cell", () => {
	it("can't run as a formula in a spreadsheet", () => {
		for (const value of ["=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"])
			expect(exportCell(value), value).toBe(`'${value}`)
		for (const value of ["web-01", "a=b", "'=1", " =1", ""]) expect(exportCell(value), value).toBe(value)
		expect(exportCell(null)).toBe("")
		expect(exportCell(undefined)).toBe("")
	})

	it("holds several services or tags separated by semicolons, or one per line when one holds a semicolon", () => {
		expect(itemsCell([])).toBe("")
		expect(itemsCell(["IIS"])).toBe("IIS")
		expect(itemsCell(["AD DS", "DNS"])).toBe("AD DS; DNS")
		expect(itemsCell(["IIS", "a;b"])).toBe("IIS\na;b")
	})

	it("holds each tag once, whatever its case, sorted", () => {
		const tags = [
			{ key: "site", value: "Zürich" },
			{ key: "PCI", value: "" },
			{ key: "env", value: "prod" },
			{ key: "pci", value: "" },
			{ key: "ENV", value: "PROD" }
		]
		expect(tagsCell(tags)).toBe("env=prod; PCI; site=Zürich")
		expect(tagsCell([])).toBe("")
	})

	it("gives Wazuh's last contact in UTC, and nothing for an agent that never connected", () => {
		expect(lastSeenCell("2026-12-10T09:30:00")).toBe("2026-12-10T09:30:00Z")
		expect(lastSeenCell("2026-12-10T09:30:00.123456")).toBe("2026-12-10T09:30:00Z")
		expect(lastSeenCell("2026-12-10T10:30:00+01:00")).toBe("2026-12-10T09:30:00Z")
		expect(lastSeenCell("2026-12-10T09:30:00Z")).toBe("2026-12-10T09:30:00Z")
		for (const value of ["1970-01-01T00:00:00", "Unknown", "", null, undefined])
			expect(lastSeenCell(value), String(value)).toBe("")
	})
})

describe("the file's name", () => {
	const now = new Date(2026, 11, 11, 23, 30)

	it("names the customer when the list is one customer's", () => {
		expect(exportFileName(["ACME"], now)).toBe("agents_ACME_2026-12-11.csv")
		expect(exportFileName(["a/b c"], now)).toBe("agents_a_b_c_2026-12-11.csv")
	})

	it("names none for every customer, or several", () => {
		expect(exportFileName([], now)).toBe("agents_2026-12-11.csv")
		expect(exportFileName(["ACME", "GLOBEX"], now)).toBe("agents_2026-12-11.csv")
	})
})
