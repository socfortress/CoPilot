/**
 * Setting an agent's criticality from the agent page or a list card (#1410). A card names the agent's
 * customer, since two customers' agents can share an id in one list.
 */
import type { AssetCriticality } from "@/types/agents"
import { flushPromises, mount } from "@vue/test-utils"
import { NPopselect } from "naive-ui"
import { beforeEach, describe, expect, it, vi } from "vitest"
import CriticalitySelect from "../CriticalitySelect.vue"
import CriticalityTag from "../CriticalityTag.vue"

const setCriticality = vi.hoisted(() => vi.fn())
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() }))

vi.mock("@/api", () => ({ default: { agents: { setCriticality } } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

function render(criticality: AssetCriticality | null = null, rule: string | null = null) {
	return mount(CriticalitySelect, { props: { agentId: "001", customerCode: "GLOBEX", criticality, rule } })
}

/** The API's answer: the level the agent has now, and the rule that gave it. */
function answers(criticality: AssetCriticality | null, rule: string | null = null) {
	const result = { agent_id: "001", criticality, critical_asset: criticality === "Critical", criticality_rule: rule }
	setCriticality.mockResolvedValue({ data: { success: true, message: "ok", ...result } })
	return result
}

async function choose(wrapper: ReturnType<typeof render>, value: string) {
	wrapper.getComponent(NPopselect).vm.$emit("update:value", value)
	await flushPromises()
}

beforeEach(() => {
	setCriticality.mockReset()
	for (const fn of Object.values(message)) fn.mockReset()
})

describe("criticalitySelect", () => {
	it("shows Not set as itself, never as Low", () => {
		const wrapper = render(null)
		expect(wrapper.getComponent(CriticalityTag).text()).toBe("Not set")
		expect(wrapper.get("[data-criticality]").attributes("data-criticality")).toBe("not_set")
		expect(wrapper.get("button").attributes("aria-label")).toBe("Criticality: Not set. Change it")
	})

	it("sets a level for the agent of the card's customer and reports what the backend stored", async () => {
		const result = answers("Critical")
		const wrapper = render("Low")
		await choose(wrapper, "Critical")

		expect(setCriticality).toHaveBeenCalledWith("001", "Critical", "GLOBEX")
		expect(wrapper.emitted("updated")).toEqual([[result]])
		expect(message.success).toHaveBeenCalledWith("Criticality set to Critical")
	})

	it("sends null for Not set", async () => {
		answers(null)
		const wrapper = render("High")
		await choose(wrapper, "not_set")

		expect(setCriticality).toHaveBeenCalledWith("001", null, "GLOBEX")
		expect(message.success).toHaveBeenCalledWith("Criticality is Not set")
	})

	it("asks nothing when the level doesn't change", async () => {
		await choose(render("High"), "High")
		await choose(render(null), "not_set")
		expect(setCriticality).not.toHaveBeenCalled()
	})

	it("names the rule that sets the agent once it is Not set (#1434)", async () => {
		const result = answers("Critical", "Database servers")
		const wrapper = render("Low")
		await choose(wrapper, "not_set")

		expect(wrapper.emitted("updated")).toEqual([[result]])
		expect(message.info).toHaveBeenCalledWith(
			"The rule “Database servers” sets this agent to Critical",
			expect.anything()
		)
		expect(message.success).not.toHaveBeenCalled()
	})

	it("sets a rule's level by hand when the same level is picked (#1434)", async () => {
		answers("Critical")
		await choose(render("Critical", "Database servers"), "Critical")

		expect(setCriticality).toHaveBeenCalledWith("001", "Critical", "GLOBEX")
		expect(message.success).toHaveBeenCalledWith("Critical is now set by hand")
	})

	it("says why a change was refused and changes nothing", async () => {
		setCriticality.mockRejectedValue({ response: { status: 403, data: { detail: "Read-only access" } } })
		const wrapper = render("Low")
		await choose(wrapper, "High")

		expect(message.error).toHaveBeenCalledWith(expect.stringContaining("Read-only access"))
		expect(wrapper.emitted("updated")).toBeUndefined()
		expect(wrapper.get("button").attributes("disabled")).toBeUndefined()
	})
})
