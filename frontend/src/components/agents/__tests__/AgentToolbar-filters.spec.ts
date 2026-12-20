/**
 * The Agents panel's filters (#1316 redesign): one row each, grey when off and white when on, a ✕ that clears
 * one, "Reset filters" for all of them, and the critical and online previews.
 */
import type { Agent } from "@/types/agents"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { AgentStatus } from "@/types/agents"
import AgentToolbar from "../AgentToolbar.vue"

vi.mock("@/api", () => ({
	default: {
		customers: {
			getCustomers: () =>
				Promise.resolve({
					data: {
						success: true,
						customers: [
							{ customer_code: "acme", customer_name: "Acme Industries" },
							{ customer_code: "globex", customer_name: "Globex Retail" }
						]
					}
				})
		}
	}
}))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => ({ error: vi.fn(), warning: vi.fn() })
}))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ applyGlobalCustomerPrefill: vi.fn(), onGlobalCustomerFilterChange: vi.fn() })
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

enableAutoUnmount(afterEach)

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString()

function agent(hostname: string, online: boolean, lastSeen: string): Agent {
	return {
		agent_id: hostname.slice(-3),
		hostname,
		customer_code: "acme",
		wazuh_agent_status: online ? AgentStatus.Active : AgentStatus.Disconnected,
		wazuh_last_seen: lastSeen
	} as Agent
}

function render(props: Record<string, unknown> = {}) {
	return mount(AgentToolbar, {
		attachTo: document.body,
		props: { modelValue: "", agentsLength: 30, agentsFilteredLength: 30, ...props }
	})
}

describe("agentToolbar's filters", () => {
	it("counts what is listed, and offers Reset filters only while something filters", async () => {
		const w = render()
		expect(w.get("[data-testid='agents-count']").text()).toBe("30 agents")
		expect(w.find("[data-testid='agents-reset-filters']").exists()).toBe(false)

		await w.setProps({ agentsFilteredLength: 4, modelValue: "web" })
		expect(w.get("[data-testid='agents-count']").text()).toContain("4 of 30 agents")
		await w.setProps({ customerCodes: ["acme"], criticality: ["Critical"], role: "Web server", tags: ["pci"] })
		await w.get("[data-testid='agents-reset-filters']").trigger("click")
		expect(w.emitted("update:modelValue")?.at(-1)).toEqual([""])
		expect(w.emitted("update:customerCodes")?.at(-1)).toEqual([[]])
		expect(w.emitted("update:criticality")?.at(-1)).toEqual([[]])
		expect(w.emitted("update:role")?.at(-1)).toEqual([null])
		expect(w.emitted("update:tags")?.at(-1)).toEqual([[]])
	})

	it("clears the search with its own button, shown only while there is text", async () => {
		const w = render()
		expect(w.find("[data-testid='agents-search-clear']").exists()).toBe(false)
		await w.setProps({ modelValue: "web" })
		expect(w.get(".toolbar-search").classes()).toContain("filled")
		await w.get("[data-testid='agents-search-clear']").trigger("click")
		expect(w.emitted("update:modelValue")?.at(-1)).toEqual([""])
	})

	it("reads several customers as the first two and +N, and clears one filter with its ✕", async () => {
		const w = render({ customerCodes: ["acme", "globex", "initech"] })
		const row = w.get("[data-testid='agents-filter-customer']").element.closest(".filter-row")
		expect(row?.classList.contains("active")).toBe(true)
		expect(row?.textContent).toContain("acme, globex")
		expect(row?.textContent).toContain("+1")

		await w.get("[aria-label='Clear Customer']").trigger("click")
		expect(w.emitted("update:customerCodes")?.at(-1)).toEqual([[]])
	})

	it("picks one customer alone with “only”", async () => {
		const w = render({ customerCodes: ["acme", "globex"] })
		await flushPromises()
		await w.get("[data-testid='agents-filter-customer']").trigger("click")
		await flushPromises()
		document.querySelector<HTMLButtonElement>("[aria-label='Only globex']")?.click()
		expect(w.emitted("update:customerCodes")?.at(-1)).toEqual([["globex"]])
	})

	it("toggles criticality segments in the bar's order and sums them up", async () => {
		const w = render({ criticality: ["Low"] })
		expect(w.get("[data-testid='criticality-summary']").text()).toBe("L")
		await w.get("[data-testid='criticality-segment-Critical']").trigger("click")
		expect(w.emitted("update:criticality")?.at(-1)).toEqual([["Critical", "Low"]])
		await w.setProps({ criticality: ["Critical", "Low", "not_set"] })
		expect(w.get("[data-testid='criticality-summary']").text()).toBe("C·L·NS")
	})

	it("sums up role and tags on one row, and chooses a role", async () => {
		const w = render({
			role: null,
			tags: ["pci", "public-ip"],
			assetOptions: {
				roles: ["Web server"],
				services: [],
				owners: [],
				business_units: [],
				tags: [],
				automatic_tags: []
			}
		})
		expect(w.get("[data-testid='agents-filter-role-tags']").text()).toContain("any · 2 tags")
		await w.get("[data-testid='agents-filter-role-tags']").trigger("click")
		await flushPromises()
		const choice = [...document.querySelectorAll<HTMLButtonElement>("[data-testid='agents-filter-role'] button")].find(
			b => b.textContent?.trim() === "Web server"
		)
		choice?.click()
		expect(w.emitted("update:role")?.at(-1)).toEqual(["Web server"])
	})

	it("lists critical assets offline first, online agents newest first, and opens one", async () => {
		const critical = [agent("web-001", true, minutesAgo(2)), agent("db-002", false, minutesAgo(3 * 24 * 60))]
		const online = [agent("pos-003", true, minutesAgo(9)), agent("lap-004", true, minutesAgo(1))]
		const w = render({ agentsCritical: critical, agentsOnline: online })
		const rows = (id: string) => w.get(`[data-testid='${id}']`).findAll("[data-testid='agent-peek-row']")

		expect(rows("agents-critical").map(r => r.text())).toEqual(["db-002#0023d↗", "web-001#0012m↗"])
		expect(w.get("[data-testid='agents-critical']").text()).toContain("1 on · 1 off")
		expect(rows("agents-online").map(r => r.text().split("#")[0])).toEqual(["lap-004", "pos-003"])

		await rows("agents-critical")[0]?.trigger("click")
		expect(w.emitted("click")?.[0]).toEqual([critical[1]])
	})
})
