/**
 * The Agents panel's actions (#1316 redesign): Select opens one menu with every action on many agents
 * (select all, edit, delete, clear, delete by filter); Import / Export opens import (#1430) and export (#1440).
 */
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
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

enableAutoUnmount(afterEach)

interface Props { selectedCount: number; canSelectAll: boolean; canExport?: boolean; exporting?: boolean }

async function render(props: Props) {
	const w = mount(AgentToolbar, {
		attachTo: document.body,
		props: { modelValue: "", agentsLength: 30, agentsFilteredLength: 12, ...props }
	})
	const inBody = (selector: string) => document.querySelector<HTMLButtonElement>(selector)
	const menuButton = (testid: string) =>
		document.querySelector<HTMLButtonElement>(`[data-testid='agents-select-menu'] [data-testid='${testid}']`)
	async function openSelect() {
		await w.get("[data-testid='agents-select']").trigger("click")
		await flushPromises()
	}
	async function openFiles() {
		await w.get("[data-testid='agents-import-export']").trigger("click")
		await flushPromises()
	}
	return { w, inBody, menuButton, openSelect, openFiles }
}

describe("agentToolbar's actions", () => {
	it("names its three actions", async () => {
		const { w } = await render({ selectedCount: 0, canSelectAll: true })
		const labels = w.findAll(".toolbar-actions .n-button").map(b => b.text())
		expect(labels).toEqual(["Select", "Sync", "Import / Export"])
	})

	it("selects every match; with none selected there is nothing to edit, only delete by filter", async () => {
		const { w, menuButton, openSelect } = await render({ selectedCount: 0, canSelectAll: true })
		await openSelect()
		expect(menuButton("agents-bulk-edit")).toBeNull()
		expect(menuButton("agents-bulk-delete")).toBeNull()
		expect(menuButton("agents-clear-selection")?.disabled).toBe(true)
		expect(menuButton("agents-delete-by-filter")?.disabled).toBe(false)
		expect(menuButton("agents-select-all")?.textContent).toContain("Select all 12")
		menuButton("agents-select-all")?.click()
		await flushPromises()
		expect(w.emitted("select-all")).toHaveLength(1)
	})

	it("says how many are selected, and edits, deletes or clears them", async () => {
		const { w, menuButton, openSelect } = await render({ selectedCount: 12, canSelectAll: false })
		expect(w.get("[data-testid='agents-select']").text()).toBe("12 selected")
		for (const [testid, text, event] of [
			["agents-bulk-edit", "Edit 12 agents…", "bulk-edit"],
			["agents-bulk-delete", "Delete 12 agents…", "bulk-delete"],
			["agents-clear-selection", "Clear selection", "clear-selection"]
		] as const) {
			await openSelect()
			expect(menuButton("agents-select-all")?.disabled).toBe(true)
			expect(menuButton(testid)?.textContent?.trim()).toBe(text)
			menuButton(testid)?.click()
			await flushPromises()
			expect(w.emitted(event), text).toHaveLength(1)
		}
		expect(document.querySelector("[data-testid='agents-too-many']")).toBeNull()
	})

	it("says how many agents an edit can take when more are selected", async () => {
		const { inBody, openSelect } = await render({ selectedCount: MAX_AGENTS + 1, canSelectAll: false })
		await openSelect()
		expect(inBody("[data-testid='agents-bulk-edit']")?.disabled).toBe(true)
		expect(inBody("[data-testid='agents-too-many']")?.textContent).toContain(MAX_AGENTS.toLocaleString())
	})

	it("imports an asset list, whatever is selected (#1430)", async () => {
		const { w, inBody, openFiles } = await render({ selectedCount: 0, canSelectAll: false })
		await openFiles()
		inBody("[data-testid='agents-import']")?.click()
		await flushPromises()
		expect(w.emitted("import")).toHaveLength(1)
	})

	it("exports what the search and filters match, once there is something (#1440)", async () => {
		const { w, inBody, openFiles } = await render({ selectedCount: 3, canSelectAll: true })
		await openFiles()
		expect(inBody("[data-testid='agents-export']")?.disabled).toBe(true)

		await w.setProps({ canExport: true })
		inBody("[data-testid='agents-export']")?.click()
		await flushPromises()
		expect(w.emitted("export")).toHaveLength(1)

		await w.setProps({ exporting: true })
		expect(w.get("[data-testid='agents-import-export']").classes()).toContain("n-button--loading")
	})
})
