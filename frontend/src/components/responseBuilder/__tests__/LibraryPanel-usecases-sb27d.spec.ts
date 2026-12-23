/**
 * SB-27D: the library's Templates tab carries the "Shuffle use-cases" section, offered only when one customer is picked
 * (SH11's wording otherwise), collapsed and read only once opened; the starter rows above it are unchanged.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"
import { ENTRY, navEntries, openEntry } from "./libraryPage"

const api = vi.hoisted(() => ({ shuffleUsecases: vi.fn() }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("../clipboard", () => ({ writeClipboard: async () => true }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", { class: "brk" }, String(p.text)) })
}))
vi.mock("naive-ui", () => {
	const passthrough = (name: string, cls: string) => defineComponent({ name, setup: (_p, { slots }) => () => h("div", { class: cls }, slots.default?.()) })
	return {
		NDrawer: passthrough("NDrawer", "n-drawer"),
		NDrawerContent: passthrough("NDrawerContent", "n-drawer-content"),
		NTabs: passthrough("NTabs", "n-tabs"),
		NTabPane: defineComponent({ name: "NTabPane", props: { name: String, tab: String }, setup: (p, { slots }) => () => h("div", { class: "n-tabpane", "data-pane": p.name }, slots.default?.()) }),
		NTag: passthrough("NTag", "n-tag"),
		NInput: defineComponent({ name: "NInput", props: { value: String, size: String, placeholder: String, clearable: Boolean }, setup: () => () => h("input", { class: "n-input-stub" }) }),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

const STARTER = { id: "template:a", name: "Starter A", description: "", tags: [], customer_code: null, enabled: true, is_template: true, node_count: 2, suggested: false, created_by: null, updated_at: null }

function ctx(customer: string | null) {
	return {
		alertSummary: ref(null),
		libraryOpen: ref(true),
		librarySearch: ref(""),
		templates: ref([STARTER]),
		savedPlaybooks: ref([]),
		filteredTemplates: ref([STARTER]),
		filteredSavedPlaybooks: ref([]),
		libraryLoading: ref(false),
		history: ref([]),
		loadPlaybook: vi.fn(),
		loadUsecaseTemplate: vi.fn(),
		deletePlaybook: vi.fn(),
		canDeletePlaybook: () => true,
		openRun: vi.fn(),
		runAge: () => "",
		cat: { shuffleCustomer: computed(() => customer), libraryCurrent: computed(() => true) }
	}
}

beforeEach(() => {
	api.shuffleUsecases.mockReset()
	api.shuffleUsecases.mockResolvedValue({ data: { success: true, message: "", templates: [], not_offered: [], listed: 0, note: "" } })
})

describe("libraryPanel: Shuffle use-cases (SB-27D)", () => {
	it("without a customer: SH11's line in the Shuffle use-cases entry, no section, nothing asked", async () => {
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: ctx(null) } } })
		// the entry closes the Templates part of the navigation, with no count (nothing is read until it is opened)
		expect(navEntries(w).at(-1)).toMatchObject({ key: "usecases", label: "Shuffle use-cases", count: "" })
		await openEntry(w, ENTRY.usecases)
		expect(w.find('[data-test="lib-title"]').text()).toBe("Shuffle use-cases")
		const pane = w.find(".rb-lib-usecases")
		expect(pane.isVisible()).toBe(true)
		expect(pane.find("[data-test='uc-no-customer']").text()).toBe(
			"Pick a customer to see Shuffle's use-cases: it comes from the customer code in Start · run inputs, or from a single customer chosen in the sidebar's customer filter"
		)
		expect(w.find("[data-test='uc-toggle']").exists()).toBe(false)
		expect(api.shuffleUsecases).not.toHaveBeenCalled()
	})

	it("with one customer: a collapsed section in its own entry, read only once opened", async () => {
		const w = mount(LibraryPanel, { attachTo: document.body, global: { provide: { [BuilderKey]: ctx("acme") } } })
		// the page opens on the starter's scenario: its row as before, the use-cases not shown there
		const items = w.findAll(".rb-lib-item")
		expect(items).toHaveLength(1)
		expect(items[0].find(".rb-lib-title").text()).toBe("Starter A")
		expect(w.find(".rb-lib-usecases").isVisible()).toBe(false)
		await openEntry(w, ENTRY.usecases)
		const pane = w.find(".rb-lib-usecases")
		expect(pane.isVisible()).toBe(true)
		expect(w.findAll(".rb-lib-item")).toHaveLength(0)
		const toggle = pane.find("[data-test='uc-toggle']")
		expect(toggle.text()).toContain("Shuffle use-cases")
		expect(toggle.find("[data-test='uc-customer']").text()).toBe("acme")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect(api.shuffleUsecases).not.toHaveBeenCalled()
		await toggle.trigger("click")
		await flushPromises()
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
		expect(api.shuffleUsecases.mock.calls[0][0]).toBe("acme")
		// another entry and back: what was opened and read stays (the section is kept mounted), nothing is asked again
		await openEntry(w, ENTRY.saved)
		expect(w.find(".rb-lib-usecases").isVisible()).toBe(false)
		await openEntry(w, ENTRY.usecases)
		expect(w.find("[data-test='uc-toggle']").attributes("aria-expanded")).toBe("true")
		expect(api.shuffleUsecases).toHaveBeenCalledTimes(1)
		w.unmount()
	})
})

describe("libraryPanel: the search reaches the use-cases (SB-27D)", () => {
	it("the page's search narrows the section's templates and says what it hides, under every match", async () => {
		const c = ctx("acme")
		const tpl = (id: string, name: string) => ({
			id,
			name,
			description: "",
			tags: [],
			customer_code: null,
			enabled: true,
			is_template: true,
			node_count: 1,
			requires_shuffle_apps: [],
			requires_shuffle_categories: [],
			graph: { nodes: [{ id: "a", type: "case_from_alert", inputs: {} }], edges: [] },
			source: "shuffle_usecase",
			based_on: null,
			usecases: []
		})
		api.shuffleUsecases.mockResolvedValue({
			data: { success: true, message: "", templates: [tpl("shuffle-usecase:case", "Open a case"), tpl("shuffle-usecase:x", "Other")], not_offered: [], listed: 2, note: "" }
		})
		const w = mount(LibraryPanel, { attachTo: document.body, global: { provide: { [BuilderKey]: c } } })
		await openEntry(w, ENTRY.usecases)
		await w.find("[data-test='uc-toggle']").trigger("click")
		await flushPromises()
		expect(w.findAll("[data-test='uc-template']")).toHaveLength(2)
		c.librarySearch.value = "case"
		await flushPromises()
		// a typed search lists every match: the use-cases' own follow the playbooks'
		expect(w.find('[data-test="lib-title"]').text()).toBe("Search results")
		expect(w.find(".rb-lib-usecases").isVisible()).toBe(true)
		expect(w.findAll("[data-test='uc-template-name']").map(n => n.text())).toEqual(["Open a case"])
		expect(w.find("[data-test='uc-search-note']").text()).toBe("The search hides 1 of 2 templates")
		w.unmount()
	})
})
