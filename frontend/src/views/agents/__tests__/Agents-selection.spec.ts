/**
 * Selecting agents on the Agents page (#1430): "Select all" takes every agent the search and filters
 * match, on all pages, and adds to what is already selected.
 */
import type { Agent } from "@/types/agents"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import AgentCard from "@/components/agents/AgentCard.vue"
import AgentToolbar from "@/components/agents/AgentToolbar.vue"
import AssetImportModal from "@/components/agents/assetImport/AssetImportModal.vue"
import BulkDeleteModal from "@/components/agents/BulkDeleteModal.vue"
import BulkEditModal from "@/components/agents/bulkEdit/BulkEditModal.vue"
import { matchesSearch } from "@/components/agents/utils"
import Agents from "../Agents.vue"

const getAgents = vi.hoisted(() => vi.fn())

vi.mock("@/api", () => ({
	default: {
		agents: {
			getAgents,
			getAssetContextSummaries: async () => ({ data: { summaries: [] } }),
			getAssetContextOptions: async () => ({ data: {} })
		}
	}
}))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => ({ success: vi.fn(), error: vi.fn() })
}))
vi.mock("lodash/debounce", () => ({ default: (fn: unknown) => fn }))
vi.mock("@/composables/useNavigation", () => ({ useNavigation: () => ({ routeAgent: () => ({ navigate: vi.fn() }) }) }))

enableAutoUnmount(afterEach)

function agent(agentId: string, customerCode: string, hostname: string, os = "Windows 11") {
	return {
		agent_id: agentId,
		customer_code: customerCode,
		hostname,
		os,
		ip_address: null,
		label: customerCode
	} as unknown as Agent
}

/** 30 workstations over two pages, and a server whose id another customer's workstation has too. */
const WORKSTATIONS = Array.from({ length: 30 }, (_, i) => agent(String(i + 1), "acme", `ws-${i + 1}`))
const SERVER = agent("1", "globex", "db-01", "Ubuntu 24.04")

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
	const selected = () => (w.findComponent(BulkEditModal).props("agents") as Agent[]).map(a => a.hostname)
	return { w, toolbar, say, selected }
}

beforeEach(() => {
	getAgents.mockReset()
	getAgents.mockResolvedValue({ data: { success: true, message: "", agents: [...WORKSTATIONS, SERVER] } })
})

describe("selecting agents (#1430)", () => {
	it("selects what the search matches on every page, and adds to the selection", async () => {
		const { w, toolbar, say, selected } = await open()
		expect(w.findAllComponents(AgentCard)).toHaveLength(20)

		await say("update:modelValue", "ubuntu")
		expect(toolbar.props("agentsFilteredLength")).toBe(1)
		await say("select-all")
		expect(selected()).toEqual(["db-01"])
		expect(toolbar.props("canSelectAll")).toBe(false)

		await say("update:modelValue", "windows 11")
		expect(toolbar.props("canSelectAll")).toBe(true)
		await say("select-all")
		expect(selected()).toHaveLength(31)
		expect(toolbar.props("selectedCount")).toBe(31)
		// Both dialogs act on the same selection.
		expect(w.findComponent(BulkDeleteModal).props("selectedAgents")).toHaveLength(31)
	})

	it("takes agents out one by one, or all at once", async () => {
		const { w, say, selected } = await open()
		await say("update:modelValue", "ws-3")
		await say("select-all")
		expect(selected()).toEqual(["ws-3", "ws-30"])

		w.findComponent(AgentCard).vm.$emit("toggle-selection")
		await flushPromises()
		expect(selected()).toEqual(["ws-30"])
		w.findComponent(BulkEditModal).vm.$emit("remove", WORKSTATIONS[29])
		await flushPromises()
		expect(selected()).toEqual([])

		await say("select-all")
		await say("clear-selection")
		expect(selected()).toEqual([])
	})

	it("can't select all while the list is read again", async () => {
		const { toolbar, say } = await open()
		getAgents.mockReturnValue(new Promise(() => {}))
		await say("update:customerCodes", ["globex"])
		expect(toolbar.props("canSelectAll")).toBe(false)
	})

	it("starts over after an edit: the list is read again and nothing stays selected", async () => {
		const { w, say, selected } = await open()
		await say("select-all")
		await say("bulk-edit")
		expect(w.findComponent(BulkEditModal).props("show")).toBe(true)
		w.findComponent(BulkEditModal).vm.$emit("updated")
		await flushPromises()
		expect(selected()).toEqual([])
		expect(getAgents).toHaveBeenCalledTimes(2)
	})
})

describe("importing an asset list (#1430)", () => {
	it("opens on the page's customer, when it shows one, and reads the list again after", async () => {
		const { w, say } = await open()
		const dialog = () => w.findComponent(AssetImportModal)
		await say("import")
		expect(dialog().props()).toMatchObject({ show: true, customer: null })
		await say("update:customerCodes", ["acme"])
		expect(dialog().props("customer")).toBe("acme")
		await say("update:customerCodes", ["acme", "globex"])
		expect(dialog().props("customer")).toBeNull()

		const reads = getAgents.mock.calls.length
		dialog().vm.$emit("updated")
		await flushPromises()
		expect(getAgents).toHaveBeenCalledTimes(reads + 1)
	})
})

describe("the search box", () => {
	it("matches the OS as well as the name, address, id and label, ignoring case", () => {
		const found = (search: string) => matchesSearch({ ...SERVER, ip_address: "10.0.0.5" } as Agent, search)
		for (const search of ["", "DB-01", "10.0.0", "globex", "ubuntu 24"]) expect(found(search), search).toBe(true)
		expect(found("windows")).toBe(false)
		// Two fields side by side aren't one text, and a missing one isn't the word "null".
		expect(found("db-0110.0")).toBe(false)
		expect(matchesSearch(SERVER, "null")).toBe(false)
	})
})
