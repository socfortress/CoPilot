/** The Agents page's selection buttons (#1430): select all, edit, delete, clear. */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import AgentToolbar from "../AgentToolbar.vue"
import { MAX_AGENTS } from "../bulkEdit/bulkEdit"

vi.mock("@/api", () => ({ default: { customers: { getCustomers: () => new Promise(() => {}) } } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => ({ error: vi.fn(), warning: vi.fn() })
}))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ applyGlobalCustomerPrefill: vi.fn(), onGlobalCustomerFilterChange: vi.fn() })
}))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

function render(props: { selectedCount: number; canSelectAll: boolean }) {
	const w = mount(AgentToolbar, { props: { modelValue: "", agentsLength: 30, agentsFilteredLength: 12, ...props } })
	const button = (text: string) => w.findAll("button").find(b => b.text() === text)
	return { w, button }
}

describe("agentToolbar's selection", () => {
	it("selects every match; with none selected there is nothing to edit", async () => {
		const { w, button } = render({ selectedCount: 0, canSelectAll: true })
		expect(button("Edit")?.attributes("disabled")).toBeDefined()
		expect(button("Clear")).toBeUndefined()
		expect(button("Bulk Delete")?.attributes("disabled")).toBeUndefined()
		await button("Select all 12")?.trigger("click")
		expect(w.emitted("select-all")).toHaveLength(1)
	})

	it("edits, deletes or clears what is selected", async () => {
		const { w, button } = render({ selectedCount: 12, canSelectAll: false })
		expect(button("Select all 12")?.attributes("disabled")).toBeDefined()
		for (const [text, event] of [
			["Edit 12", "bulk-edit"],
			["Delete 12", "bulk-delete"],
			["Clear", "clear-selection"]
		] as const) {
			await button(text)?.trigger("click")
			expect(w.emitted(event), text).toHaveLength(1)
		}
		expect(w.find("[data-testid='agents-too-many']").exists()).toBe(false)
	})

	it("imports an asset list, whatever is selected (#1430)", async () => {
		const { w } = render({ selectedCount: 0, canSelectAll: false })
		await w.find("[data-testid='agents-import']").trigger("click")
		expect(w.emitted("import")).toHaveLength(1)
	})

	it("says how many agents an edit can take when more are selected", () => {
		const { w } = render({ selectedCount: MAX_AGENTS + 1, canSelectAll: false })
		expect(w.find("[data-testid='agents-bulk-edit']").attributes("disabled")).toBeDefined()
		expect(w.find("[data-testid='agents-too-many']").text()).toContain(MAX_AGENTS.toLocaleString())
	})
})
