import type { SelectOption } from "naive-ui"
import type { Agent, AgentsStats } from "@/types/agents"
import { flushPromises, mount } from "@vue/test-utils"
import { NCheckbox, NMessageProvider, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AgentCriticalSelect from "@/components/agents/AgentCriticalSelect.vue"
import AgentsList from "@/components/agents/List.vue"

const api = vi.hoisted(() => ({ getAgentsPage: vi.fn(), exportAgents: vi.fn(), setAgentCriticality: vi.fn() }))
vi.mock("@/api", () => ({ default: { agents: api } }))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

function agent(agent_id: string, criticality: Agent["criticality"]): Agent {
	return {
		id: Number(agent_id),
		agent_id,
		hostname: `web-${agent_id}`,
		ip_address: "10.0.0.1",
		os: "Ubuntu",
		label: "",
		critical_asset: criticality === "Critical",
		criticality,
		quarantined: false,
		wazuh_last_seen: new Date("2026-11-01T10:00:00Z"),
		wazuh_agent_version: "4.9.0",
		wazuh_agent_status: "active",
		velociraptor_id: null,
		velociraptor_agent_version: null,
		velociraptor_last_seen: null,
		velociraptor_org: null,
		customer_code: "ACME"
	}
}

function page(agents: Agent[], critical: number) {
	const stats: AgentsStats = { total: agents.length, active: agents.length, critical, offline: 0 }
	return {
		data: {
			success: true,
			message: "ok",
			agents,
			total: agents.length,
			stats,
			statuses: ["active"],
			os_list: ["Ubuntu"]
		}
	}
}

beforeEach(() => {
	setActivePinia(createPinia())
	for (const mock of Object.values(api)) mock.mockReset()
	api.getAgentsPage.mockResolvedValue(page([agent("001", "Low"), agent("002", null)], 0))
	api.exportAgents.mockResolvedValue({ data: new Blob(["x"]) })
})

function render() {
	const stats: AgentsStats[] = []
	const wrapper = mount(
		defineComponent({
			setup: () => () =>
				h(NMessageProvider, null, () => h(AgentsList, { onStats: (value: AgentsStats) => stats.push(value) }))
		}),
		{ global: { stubs: { AgentDetailsButton: true } } }
	)
	return { wrapper, stats }
}

/** The criticality select of the filters: the one offering Not set. */
function criticalityFilter(wrapper: ReturnType<typeof mount>) {
	const select = wrapper
		.findAllComponents(NSelect)
		.find(s => s.props("multiple") && (s.props("options") as SelectOption[]).some(o => o.value === "not_set"))
	if (!select) throw new Error("no criticality filter")
	return select
}

const lastQuery = () => api.getAgentsPage.mock.calls.at(-1)![0]

/** The agents list's criticality (#1410): a column that sets it, and a filter over its levels and Not set. */
describe("the agents list, by criticality", () => {
	it("shows each agent's level in the column, Not set included", async () => {
		const { wrapper } = render()
		await flushPromises()
		const selects = wrapper.findAllComponents(AgentCriticalSelect)
		expect(selects.map(s => s.props("criticality"))).toEqual(["Low", null])
		expect(selects.map(s => s.getComponent(NSelect).props("value"))).toEqual(["Low", "not_set"])
	})

	it("offers the levels and Not set as a filter, and sends the picked ones in a fixed order", async () => {
		const { wrapper } = render()
		await flushPromises()
		expect(lastQuery().criticality).toEqual([])

		const filter = criticalityFilter(wrapper)
		expect((filter.props("options") as SelectOption[]).map(o => o.value)).toEqual([
			"not_set",
			"Low",
			"Medium",
			"High",
			"Critical"
		])
		filter.vm.$emit("update:value", ["Critical", "not_set"])
		await flushPromises()
		expect(api.getAgentsPage).toHaveBeenCalledTimes(2)
		expect(lastQuery()).toMatchObject({ page: 1, criticality: ["not_set", "Critical"] })

		// The same levels picked in another order are the same filter: no second load.
		filter.vm.$emit("update:value", ["not_set", "Critical"])
		await flushPromises()
		expect(api.getAgentsPage).toHaveBeenCalledTimes(2)
	})

	it("exports with the same criticality filter", async () => {
		const { wrapper } = render()
		await flushPromises()
		criticalityFilter(wrapper).vm.$emit("update:value", ["High"])
		await flushPromises()

		const exportButton = wrapper.findAll("button").find(b => b.text().includes("Export CSV"))!
		await exportButton.trigger("click")
		await flushPromises()
		expect(api.exportAgents).toHaveBeenCalledWith(expect.objectContaining({ criticality: ["High"] }))
	})

	it("keeps the critical-only checkbox, beside the criticality filter", async () => {
		const { wrapper } = render()
		await flushPromises()
		wrapper.getComponent(NCheckbox).vm.$emit("update:checked", true)
		await flushPromises()
		expect(lastQuery()).toMatchObject({ critical: true, criticality: [] })
	})

	it("clears the criticality with the other filters", async () => {
		const { wrapper } = render()
		await flushPromises()
		criticalityFilter(wrapper).vm.$emit("update:value", ["Low"])
		await flushPromises()

		const reset = wrapper.findAll("button").find(b => b.text().includes("Reset filters"))!
		await reset.trigger("click")
		await flushPromises()
		expect(lastQuery().criticality).toEqual([])
		expect(criticalityFilter(wrapper).props("value")).toEqual([])
	})

	it("updates the row and reads the cards again after a level is set", async () => {
		const { wrapper, stats } = render()
		await flushPromises()
		expect(stats.at(-1)?.critical).toBe(0)

		api.getAgentsPage.mockResolvedValue(page([agent("001", "Critical"), agent("002", null)], 1))
		const first = wrapper.findAllComponents(AgentCriticalSelect)[0]!
		first.vm.$emit("success", { agentId: "001", criticality: "Critical", critical: true })
		await flushPromises()

		expect(api.getAgentsPage).toHaveBeenCalledTimes(2)
		expect(stats.at(-1)?.critical).toBe(1)
		expect(wrapper.findAllComponents(AgentCriticalSelect)[0]!.props("criticality")).toBe("Critical")
	})
})
