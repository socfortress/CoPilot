/** The Agents page's filters and automatic tags (#1434): one tag filter for both kinds, and who wasn't checked. */
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import AgentToolbar from "../AgentToolbar.vue"

vi.mock("@/api", () => ({ default: { customers: { getCustomers: () => new Promise(() => {}) } } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => ({ error: vi.fn(), warning: vi.fn() })
}))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ applyGlobalCustomerPrefill: vi.fn(), onGlobalCustomerFilterChange: vi.fn() })
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

enableAutoUnmount(afterEach)

const NOTE = '[data-testid="agents-incomplete"]'
const SHOW = '[data-testid="agents-incomplete-show"]'

describe("agentToolbar and automatic tags", () => {
	it("filters by the tags people added and the automatic ones together, marking the automatic ones", async () => {
		const w = mount(AgentToolbar, {
			attachTo: document.body,
			props: {
				modelValue: "",
				assetOptions: {
					roles: [],
					services: [],
					owners: [],
					business_units: [],
					tags: [{ key: "env", values: ["prod"] }],
					automatic_tags: [{ key: "database", values: ["PostgreSQL"] }]
				}
			}
		})
		await w.get("[data-testid='agents-filter-role-tags']").trigger("click")
		await flushPromises()
		const rows = [...document.querySelectorAll("[data-testid='agents-filter-tags'] .toolbar-option")]
		expect(rows.map(row => row.querySelector(".font-mono")?.textContent?.trim())).toEqual([
			"database",
			"database=PostgreSQL",
			"env",
			"env=prod"
		])
		expect(rows.map(row => row.textContent?.includes("auto"))).toEqual([true, true, false, false])
	})

	it("counts the agents that weren't fully checked, says why, and lists them or everyone", async () => {
		const w = mount(AgentToolbar, {
			attachTo: document.body,
			props: { modelValue: "", incomplete: { no_services: 1200, ambiguous: 1 } }
		})
		expect(w.get(NOTE).text()).toContain("1,201 agents not fully checked for automatic tags")

		await w.get(`${NOTE} button`).trigger("click")
		await vi.waitFor(() => {
			const why = document.querySelector('[data-testid="agents-incomplete-why"]')?.textContent
			expect(why).toContain("1,200 · No services reported")
			expect(why).toContain("1 · Ambiguous inventory")
		})

		expect(w.get(SHOW).text()).toBe("Show them")
		await w.get(SHOW).trigger("click")
		expect(w.emitted("update:incompleteOnly")).toEqual([[true]])
		await w.setProps({ incompleteOnly: true })
		expect(w.get(SHOW).text()).toBe("Show all agents")
	})

	it("says nothing when every agent was fully checked", () => {
		expect(
			mount(AgentToolbar, { props: { modelValue: "", incomplete: {} } })
				.find(NOTE)
				.exists()
		).toBe(false)
	})
})
