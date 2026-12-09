import type { SelectOption } from "naive-ui"
import type { PortalCustomer } from "@/types/auth"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import AgentCriticalSelect from "@/components/agents/AgentCriticalSelect.vue"
import { useAuthStore } from "@/stores/auth"

const api = vi.hoisted(() => ({ setAgentCriticality: vi.fn() }))
vi.mock("@/api", () => ({ default: { agents: api } }))

const ACME: PortalCustomer = { customer_code: "ACME", customer_name: "Acme" }
const READER: PortalCustomer = { customer_code: "GLOBEX", customer_name: "Globex", read_only: true }

beforeEach(() => {
	setActivePinia(createPinia())
	useAuthStore().customers = [ACME, READER]
	api.setAgentCriticality.mockReset()
})

/** Naive UI's message API needs its provider above the component; `props` is read on every render. */
function withMessages(component: object, props: () => Record<string, unknown>) {
	return mount(defineComponent({ setup: () => () => h(NMessageProvider, null, () => h(component, props())) }))
}

function render(props: { criticality: string | null; customerCode?: string }) {
	const events: { success: unknown[]; error: unknown[] } = { success: [], error: [] }
	const wrapper = withMessages(AgentCriticalSelect, () => ({
		agentId: "001",
		customerCode: "ACME",
		...props,
		onSuccess: (payload: unknown) => events.success.push(payload),
		onError: (payload: unknown) => events.error.push(payload)
	}))
	const select = () => wrapper.getComponent(NSelect)
	return { wrapper, events, select, pick: (value: string) => select().vm.$emit("update:value", value) }
}

/** An agent's criticality in the portal (#1410): five choices, saved with one PUT. */
describe("the agent criticality select", () => {
	it("offers Not set, then Low to Critical, each a dot and a word", () => {
		const { select, wrapper } = render({ criticality: "High" })
		const options = select().props("options") as SelectOption[]
		expect(options.map(option => option.value)).toEqual(["not_set", "Low", "Medium", "High", "Critical"])
		expect(options.map(option => option.label)).toEqual(["Not set", "Low", "Medium", "High", "Critical"])
		expect(select().props("value")).toBe("High")
		// The selected level shows its dot beside the word.
		expect(wrapper.find("[data-testid=criticality-dot]").exists()).toBe(true)
		expect(wrapper.text()).toContain("High")
	})

	it("shows an agent with no level as Not set, never Low", () => {
		const { select } = render({ criticality: null })
		expect(select().props("value")).toBe("not_set")
	})

	it("saves a level with the PUT and reports the level the server saved", async () => {
		api.setAgentCriticality.mockResolvedValue({
			data: { success: true, message: "ok", agent_id: "001", criticality: "Critical", critical_asset: true }
		})
		const { pick, select, events } = render({ criticality: "Low" })
		pick("Critical")
		await flushPromises()

		expect(api.setAgentCriticality).toHaveBeenCalledWith("001", "Critical", "ACME")
		expect(select().props("value")).toBe("Critical")
		expect(events.success).toEqual([{ agentId: "001", criticality: "Critical", critical: true }])
	})

	it("sends null for Not set", async () => {
		api.setAgentCriticality.mockResolvedValue({
			data: { success: true, message: "ok", agent_id: "001", criticality: null, critical_asset: false }
		})
		const { pick, select, events } = render({ criticality: "Critical" })
		pick("not_set")
		await flushPromises()

		expect(api.setAgentCriticality).toHaveBeenCalledWith("001", null, "ACME")
		expect(select().props("value")).toBe("not_set")
		expect(events.success).toEqual([{ agentId: "001", criticality: null, critical: false }])
	})

	it("says so when the SOC's rules give a cleared agent its level (#1434)", async () => {
		api.setAgentCriticality.mockResolvedValue({
			data: { success: true, message: "ok", agent_id: "001", criticality: "High", critical_asset: false }
		})
		const { pick, select, events } = render({ criticality: "Critical" })
		pick("not_set")
		await flushPromises()

		expect(document.body.textContent).toContain("Your SOC's rules set this agent to High")
		expect(select().props("value")).toBe("High")
		expect(events.success).toEqual([{ agentId: "001", criticality: "High", critical: false }])
	})

	it("goes back to the level it had when the change is refused", async () => {
		api.setAgentCriticality.mockRejectedValue({
			response: { data: { message: "You can view this data but not change it." } }
		})
		const { pick, select, events } = render({ criticality: "Medium" })
		pick("High")
		await flushPromises()

		expect(select().props("value")).toBe("Medium")
		expect(events.success).toEqual([])
		expect(events.error).toEqual([
			{
				agentId: "001",
				criticality: "Medium",
				critical: false,
				message: "You can view this data but not change it."
			}
		])
	})

	it("sends nothing when the same level is picked again", async () => {
		const { pick } = render({ criticality: "High" })
		pick("High")
		await flushPromises()
		expect(api.setAgentCriticality).not.toHaveBeenCalled()
	})

	it("is disabled for a user who may only read the agent's customer", () => {
		const { select } = render({ criticality: "High", customerCode: "GLOBEX" })
		expect(select().props("disabled")).toBe(true)
		expect(render({ criticality: "High" }).select().props("disabled")).toBe(false)
	})

	it("follows a level changed elsewhere", async () => {
		const criticality = ref<string | null>("Low")
		const wrapper = withMessages(AgentCriticalSelect, () => ({
			agentId: "001",
			customerCode: "ACME",
			criticality: criticality.value
		}))
		criticality.value = "critical"
		await nextTick()
		expect(wrapper.getComponent(NSelect).props("value")).toBe("Critical")
		criticality.value = null
		await nextTick()
		expect(wrapper.getComponent(NSelect).props("value")).toBe("not_set")
	})
})
