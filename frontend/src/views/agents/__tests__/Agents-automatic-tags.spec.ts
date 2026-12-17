/**
 * Automatic tags on the Agents page (#1434): the agents that couldn't be fully checked are counted, with
 * the reasons, and can be listed. A tag filter can't find those, so listing them lifts it.
 */
import type { Agent } from "@/types/agents"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import AgentCard from "@/components/agents/AgentCard.vue"
import AgentToolbar from "@/components/agents/AgentToolbar.vue"
import Agents from "../Agents.vue"

const getAgents = vi.hoisted(() => vi.fn())
const getAssetContextSummaries = vi.hoisted(() => vi.fn())

vi.mock("@/api", () => ({
	default: {
		agents: { getAgents, getAssetContextSummaries, getAssetContextOptions: async () => ({ data: {} }) }
	}
}))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => ({ success: vi.fn(), error: vi.fn() })
}))
vi.mock("@/composables/useNavigation", () => ({ useNavigation: () => ({ routeAgent: () => ({ navigate: vi.fn() }) }) }))

enableAutoUnmount(afterEach)

/** 30 agents over two pages: the last three couldn't be fully checked. */
const AGENTS = Array.from({ length: 30 }, (_, i) => ({
	agent_id: String(i + 1),
	customer_code: "acme",
	hostname: `srv-${i + 1}`
})) as Agent[]
const INCOMPLETE = [
	{ ...AGENTS[27], inventory: "no_services" },
	{ ...AGENTS[28], inventory: "none" },
	{ ...AGENTS[29], inventory: "no_services" }
]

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
	const say = async (event: string, value: unknown) => {
		toolbar.vm.$emit(event, value)
		await flushPromises()
	}
	const listed = () => w.findAllComponents(AgentCard).map(card => card.props("agent").hostname)
	return { w, toolbar, say, listed }
}

beforeEach(() => {
	getAgents.mockReset().mockResolvedValue({ data: { success: true, message: "", agents: AGENTS } })
	getAssetContextSummaries.mockReset().mockResolvedValue({
		data: { summaries: [{ ...AGENTS[0], inventory: null }, ...INCOMPLETE] }
	})
})

describe("the agents that weren't fully checked", () => {
	it("are counted by the reason, and listed on request", async () => {
		const { w, toolbar, say, listed } = await open()
		expect(toolbar.props("incomplete")).toEqual({ no_services: 2, none: 1 })
		expect(listed()).toHaveLength(20)
		expect(w.findComponent(AgentCard).props("showInventory")).toBe(false)

		await say("update:tags", ["database"])
		await say("update:incompleteOnly", true)
		expect(listed()).toEqual(["srv-28", "srv-29", "srv-30"])
		expect(w.findComponent(AgentCard).props("showInventory")).toBe(true)
		expect(getAgents.mock.lastCall?.[0].tags).toEqual([])

		await say("update:incompleteOnly", false)
		expect(listed()).toHaveLength(20)
	})

	it("are no longer singled out once there are none", async () => {
		const { toolbar, say, listed } = await open()
		await say("update:incompleteOnly", true)
		getAssetContextSummaries.mockResolvedValue({ data: { summaries: [] } })
		await say("update:customerCodes", ["acme"])

		expect(toolbar.props("incomplete")).toEqual({})
		expect(listed()).toHaveLength(20)
	})
})
