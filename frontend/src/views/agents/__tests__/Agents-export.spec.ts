/**
 * Exporting the Agents page's list (#1440): what the search and filters match, on every page, in the page's
 * order, with the roles and tags read again for it. What the file holds is agentsExport.spec.ts's.
 */
import type { Agent, AssetContextSummary } from "@/types/agents"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import Papa from "papaparse"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { EXPORT_COLUMNS } from "@/components/agents/agentsExport/agentsExport"
import AgentToolbar from "@/components/agents/AgentToolbar.vue"
import Agents from "../Agents.vue"

const getAgents = vi.hoisted(() => vi.fn())
const getAssetContextSummaries = vi.hoisted(() => vi.fn())
const saveAs = vi.hoisted(() => vi.fn())
const message = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock("@/api", () => ({
	default: {
		agents: { getAgents, getAssetContextSummaries, getAssetContextOptions: async () => ({ data: {} }) }
	}
}))
vi.mock("file-saver", () => ({ saveAs }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))
vi.mock("lodash/debounce", () => ({ default: (fn: unknown) => fn }))
vi.mock("@/composables/useNavigation", () => ({ useNavigation: () => ({ routeAgent: () => ({ navigate: vi.fn() }) }) }))

enableAutoUnmount(afterEach)

function agent(agentId: string, customerCode: string, hostname: string, criticality: string | null = null) {
	return {
		agent_id: agentId,
		customer_code: customerCode,
		hostname,
		os: "Ubuntu 24.04",
		ip_address: "10.0.0.1",
		label: customerCode,
		wazuh_agent_status: "active",
		wazuh_last_seen: "2026-12-10T09:30:00",
		criticality
	} as unknown as Agent
}

/** 30 workstations over two pages, and two web servers, one of them critical. */
const WORKSTATIONS = Array.from({ length: 30 }, (_, i) => agent(String(i + 1), "acme", `ws-${i + 1}`))
const WEB = agent("31", "acme", "web-01")
const CRITICAL_WEB = agent("7", "globex", "web-02", "Critical")

function summary(source: Agent, fields: Partial<AssetContextSummary>): AssetContextSummary {
	const { agent_id, hostname, customer_code } = source
	return {
		agent_id,
		hostname,
		customer_code,
		criticality: null,
		role: null,
		services: [],
		owner: null,
		business_unit: null,
		tags: [],
		automatic_tags: [],
		inventory: null,
		...fields
	} as AssetContextSummary
}

async function open() {
	const w = mount(Agents, {
		global: {
			stubs: {
				AgentToolbar: true,
				AgentCard: true,
				BulkEditModal: true,
				BulkDeleteModal: true,
				AssetImportModal: true
			}
		}
	})
	await flushPromises()
	const toolbar = w.findComponent(AgentToolbar)
	const say = async (event: string, ...args: unknown[]) => {
		toolbar.vm.$emit(event, ...args)
		await flushPromises()
	}
	return { w, toolbar, say }
}

/** The rows of the file saved last, header aside, and its name. */
async function saved() {
	const [blob, name] = saveAs.mock.calls.at(-1) as [Blob, string]
	const text = await blob.text()
	const [header, ...rows] = Papa.parse<string[]>(text.replace(/^\uFEFF/, ""), { skipEmptyLines: true }).data
	expect(header).toEqual([...EXPORT_COLUMNS])
	const cell = (row: string[], column: (typeof EXPORT_COLUMNS)[number]) => row[EXPORT_COLUMNS.indexOf(column)]
	return { name, rows, cell, type: blob.type }
}

beforeEach(() => {
	vi.useFakeTimers({ toFake: ["Date"] })
	vi.setSystemTime(new Date(2026, 11, 11, 10, 0))
	getAgents.mockReset()
	getAssetContextSummaries.mockReset()
	saveAs.mockReset()
	message.success.mockReset()
	message.error.mockReset()
	getAgents.mockResolvedValue({ data: { success: true, message: "", agents: [...WORKSTATIONS, WEB, CRITICAL_WEB] } })
	getAssetContextSummaries.mockResolvedValue({ data: { summaries: [] } })
})

afterEach(() => {
	vi.useRealTimers()
})

describe("exporting the agents list (#1440)", () => {
	it("writes what the search matches on every page, in the page's order", async () => {
		const { toolbar, say } = await open()
		await say("update:modelValue", "web")
		await say("update:sortBy", "criticality")
		expect(toolbar.props("canExport")).toBe(true)

		await say("export")
		const { name, rows, cell, type } = await saved()
		expect(rows.map(row => cell(row, "Hostname"))).toEqual(["web-02", "web-01"])
		expect(rows.map(row => cell(row, "Customer Code"))).toEqual(["globex", "acme"])
		expect(cell(rows[0], "Criticality")).toBe("Critical")
		expect(name).toBe("agents_2026-12-11.csv")
		expect(type).toBe("text/csv;charset=utf-8")
		expect(message.success).toHaveBeenCalledWith("Exported 2 agents")

		await say("update:modelValue", "")
		await say("export")
		expect((await saved()).rows).toHaveLength(32)
	})

	it("reads the roles and tags again, for the page's customers, rather than trusting the cards' copy", async () => {
		getAssetContextSummaries.mockRejectedValueOnce(new Error("offline")) // the page's own read
		const { say } = await open()
		await say("update:customerCodes", ["acme"])
		getAssetContextSummaries.mockResolvedValue({
			data: {
				summaries: [
					summary(WEB, {
						role: "Web server",
						tags: [{ key: "env", value: "prod" }],
						automatic_tags: [
							{ key: "web-server", value: "IIS", evidence: "", found_at: null, missing_days: 0 }
						]
					})
				]
			}
		})
		getAssetContextSummaries.mockClear()

		await say("export")
		expect(getAssetContextSummaries).toHaveBeenCalledExactlyOnceWith(["acme"])
		const { name, rows, cell } = await saved()
		const web = rows.find(row => cell(row, "Hostname") === "web-01") ?? []
		expect([cell(web, "Role"), cell(web, "Tags"), cell(web, "Automatic Tags")]).toEqual([
			"Web server",
			"env=prod",
			"web-server=IIS"
		])
		expect(name).toBe("agents_acme_2026-12-11.csv")
	})

	it("writes nothing when the roles and tags can't be read", async () => {
		const { toolbar, say } = await open()
		getAssetContextSummaries.mockRejectedValueOnce(new Error("offline"))
		await say("export")
		expect(saveAs).not.toHaveBeenCalled()
		expect(message.error).toHaveBeenCalledWith(expect.stringContaining("nothing was exported"))
		expect(toolbar.props("exporting")).toBe(false)
	})

	it("says it is exporting until the file is written, and exports once at a time", async () => {
		const { toolbar, say } = await open()
		let answer: (value: unknown) => void = () => {}
		getAssetContextSummaries.mockReturnValueOnce(new Promise(resolve => (answer = resolve)))
		await say("export")
		expect(toolbar.props("exporting")).toBe(true)
		await say("export")
		expect(getAssetContextSummaries).toHaveBeenCalledTimes(2) // the page's read, then the export's one

		answer({ data: { summaries: [] } })
		await flushPromises()
		expect(toolbar.props("exporting")).toBe(false)
		expect(saveAs).toHaveBeenCalledOnce()
	})

	it("has nothing to export while the list is read again, or when nothing matches", async () => {
		const { toolbar, say } = await open()
		await say("update:modelValue", "nowhere")
		expect(toolbar.props("canExport")).toBe(false)
		await say("export")
		expect(saveAs).not.toHaveBeenCalled()

		await say("update:modelValue", "")
		expect(toolbar.props("canExport")).toBe(true)
		getAgents.mockReturnValue(new Promise(() => {}))
		await say("update:customerCodes", ["globex"])
		expect(toolbar.props("canExport")).toBe(false)
	})
})
