import type { Agent, PortalAssetContext } from "@/types/agents"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AgentCriticalSelect from "@/components/agents/AgentCriticalSelect.vue"
import AgentAssetContext from "@/components/agents/AgentDetails/AgentAssetContext.vue"
import AgentOverview from "@/components/agents/AgentDetails/AgentOverview.vue"
import CardKV from "@/components/common/cards/CardKV.vue"
import i18n from "@/lang"

const api = vi.hoisted(() => ({ getAssetContext: vi.fn(), setAgentCriticality: vi.fn() }))
vi.mock("@/api", () => ({ default: { agents: api } }))

function context(overrides: Partial<PortalAssetContext> = {}): PortalAssetContext {
	return {
		agent_id: "001",
		criticality: "High",
		role: "Domain controller",
		services: ["LDAP", "Kerberos", "DNS"],
		owner: "IT Operations",
		business_unit: "Finance",
		...overrides
	}
}

const AGENT: Agent = {
	id: 1,
	agent_id: "001",
	hostname: "dc-01",
	ip_address: "10.0.0.10",
	os: "Windows Server 2022",
	label: "",
	critical_asset: false,
	criticality: "High",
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

function render(component: object, props: Record<string, unknown>) {
	return mount(defineComponent({ setup: () => () => h(NMessageProvider, null, () => h(component, props)) }))
}

beforeEach(() => {
	setActivePinia(createPinia())
	api.getAssetContext.mockReset()
	api.setAgentCriticality.mockReset()
})

/** What the SOC recorded about an asset (#1410), read-only in the portal. */
describe("an agent's asset context", () => {
	it("reads it for the agent, cancellable, and shows the role, the services as tags, the owner and the business unit", async () => {
		api.getAssetContext.mockResolvedValue({ data: { asset_context: context() } })
		const wrapper = render(AgentAssetContext, { agentId: "001" })
		await flushPromises()

		expect(api.getAssetContext).toHaveBeenCalledWith("001", expect.any(AbortSignal))
		expect(wrapper.get("[data-testid=asset-role]").text()).toContain("Domain controller")
		expect(
			wrapper
				.get("[data-testid=asset-services]")
				.findAll(".n-tag")
				.map(tag => tag.text())
		).toEqual(["LDAP", "Kerberos", "DNS"])
		expect(wrapper.get("[data-testid=asset-owner]").text()).toContain("IT Operations")
		expect(wrapper.get("[data-testid=asset-business_unit]").text()).toContain("Finance")
		expect(wrapper.find("[data-testid=agent-asset-context-empty]").exists()).toBe(false)
	})

	it("says nothing is recorded when every field is empty", async () => {
		api.getAssetContext.mockResolvedValue({
			data: { asset_context: context({ role: null, services: [], owner: "  ", business_unit: null }) }
		})
		const wrapper = render(AgentAssetContext, { agentId: "001" })
		await flushPromises()

		expect(wrapper.get("[data-testid=agent-asset-context-empty]").text()).toBe("Nothing recorded for this asset")
		expect(wrapper.find("dl").exists()).toBe(false)
	})

	it("marks a missing field with a dash and lists a service once", async () => {
		api.getAssetContext.mockResolvedValue({
			data: { asset_context: context({ owner: null, business_unit: "", services: ["DNS", " DNS "] }) }
		})
		const wrapper = render(AgentAssetContext, { agentId: "001" })
		await flushPromises()

		expect(wrapper.get("[data-testid=asset-owner] dd").text()).toBe("—")
		expect(wrapper.get("[data-testid=asset-business_unit] dd").text()).toBe("—")
		expect(wrapper.get("[data-testid=asset-services]").findAll(".n-tag")).toHaveLength(1)
	})

	it("never shows the SOC's tags or notes, even if they were sent", async () => {
		api.getAssetContext.mockResolvedValue({
			data: { asset_context: { ...context(), tags: ["pci-scope"], notes: "Patch window Sunday" } }
		})
		const wrapper = render(AgentAssetContext, { agentId: "001" })
		await flushPromises()

		expect(wrapper.text()).not.toContain("pci-scope")
		expect(wrapper.text()).not.toContain("Patch window")
	})

	it("says why when it can't be read", async () => {
		api.getAssetContext.mockRejectedValue({ message: "Request failed with status code 502" })
		const wrapper = render(AgentAssetContext, { agentId: "001" })
		await flushPromises()

		expect(wrapper.get("[data-testid=agent-asset-context-error]").text()).toBe(
			"Request failed with status code 502."
		)
	})

	it("is translated", async () => {
		i18n.global.locale.value = "it"
		api.getAssetContext.mockResolvedValue({ data: { asset_context: context({ owner: null }) } })
		const wrapper = render(AgentAssetContext, { agentId: "001" })
		await flushPromises()

		expect(wrapper.text()).toContain("Contesto dell'asset")
		expect(wrapper.get("[data-testid=asset-owner] dt").text()).toBe("Responsabile")
	})
})

describe("an agent's overview", () => {
	it("sets the criticality with its own select and leaves it out of the raw fields", async () => {
		api.getAssetContext.mockResolvedValue({ data: { asset_context: context() } })
		const wrapper = render(AgentOverview, { agent: AGENT })
		await flushPromises()

		const labels = wrapper.findAllComponents(CardKV).map(card => card.props("label"))
		expect(labels).toContain("criticality")
		expect(labels.filter(label => label === "criticality")).toHaveLength(1)
		expect(labels).not.toContain("critical_asset")
		const select = wrapper.getComponent(AgentCriticalSelect)
		expect(select.props()).toMatchObject({ agentId: "001", criticality: "High", customerCode: "ACME" })
		expect(wrapper.find("[data-testid=agent-asset-context]").exists()).toBe(true)
	})

	it("passes a saved level on, for the list and the cards", async () => {
		api.getAssetContext.mockResolvedValue({ data: { asset_context: context() } })
		const updates: unknown[] = []
		const onCriticalAssetUpdated = (payload: unknown) => updates.push(payload)
		const wrapper = render(AgentOverview, { agent: AGENT, onCriticalAssetUpdated })
		await flushPromises()

		const payload = { agentId: "001", criticality: "Critical", critical: true }
		wrapper.getComponent(AgentCriticalSelect).vm.$emit("success", payload)
		expect(updates).toEqual([payload])
	})
})
