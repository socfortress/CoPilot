/**
 * SH10: the library's "any tool" templates (SH7b). A template whose blocks name a tool category shows the Shuffle tag,
 * "Uses Shuffle: any EDR tool", and a chip per category this customer's Shuffle has no usable tool for: from the
 * server's `shuffle_missing_categories`, else from the same customer's catalogue already read (never another
 * customer's, never a read of its own); unknown makes no claim.
 */
import type { ShuffleSourceState } from "../catalog"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"
import { catalogueWithCategories, CUSTOMER, shuffleData } from "./fixtures/shuffle"
import { openPreview, PreviewStub } from "./libraryPage"

vi.mock("../clipboard", () => ({ writeClipboard: async () => true }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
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
		NTabPane: passthrough("NTabPane", "n-tabpane"),
		NTag: passthrough("NTag", "n-tag"),
		NInput: defineComponent({ name: "NInput", props: { value: String, size: String, placeholder: String, clearable: Boolean }, setup: () => () => h("input", { class: "n-input-stub" }) }),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

function summary(id: string, name: string, over: Record<string, unknown> = {}) {
	return { id, name, description: "", tags: [], customer_code: null, enabled: true, is_template: id.startsWith("template:"), node_count: 1, suggested: false, created_by: "soc", updated_at: null, ...over }
}

function shuffleState(customer: string): ShuffleSourceState {
	return { data: shuffleData(customer, { catalogue: catalogueWithCategories() }), loading: false, error: null, customer, requested: true }
}

function ctx(templates: Record<string, unknown>[], cat?: { sources: { value: { shuffle?: ShuffleSourceState } }; shuffleCustomer: { value: string | null }; load: () => void }) {
	return {
		libraryOpen: ref(true),
		librarySearch: ref(""),
		templates: ref(templates),
		savedPlaybooks: ref([]),
		filteredTemplates: ref(templates),
		filteredSavedPlaybooks: ref([]),
		libraryLoading: ref(false),
		history: ref([]),
		loadPlaybook: vi.fn(),
		deletePlaybook: vi.fn(),
		canDeletePlaybook: () => true,
		openRun: vi.fn(),
		runAge: () => "",
		cat
	}
}

function render(c: ReturnType<typeof ctx>) {
	return mount(LibraryPanel, { global: { provide: { [BuilderKey]: c }, stubs: { LibraryPreview: PreviewStub } } })
}

const EDR = { requires_shuffle_categories: ["EDR"] }

describe("libraryPanel: any-tool templates (SH10)", () => {
	it("shows the Shuffle tag, the category used, and the server's missing one as a chip", async () => {
		const w = render(ctx([summary("template:shuffle-any-edr-isolate-host", "Isolate the alert's host", { ...EDR, shuffle_missing_categories: ["EDR"] })]))
		await openPreview(w)
		expect(w.find("[data-test='lib-shuffle-tag']").text()).toBe("Shuffle")
		expect(w.find("[data-test='lib-shuffle-uses']").text()).toBe("Uses Shuffle: any EDR tool")
		expect(w.findAll("[data-test='lib-shuffle-missing-tool']").map(c => c.text())).toEqual(["Needs an EDR tool chosen in Shuffle"])
		expect(w.find("[data-test='lib-shuffle-missing']").exists()).toBe(false)
	})

	it("unknown (null) and nothing read: no chip", async () => {
		const w = render(ctx([summary("template:a", "A", { ...EDR, shuffle_missing_categories: null })]))
		await openPreview(w)
		expect(w.find("[data-test='lib-shuffle-uses']").exists()).toBe(true)
		expect(w.find("[data-test='lib-shuffle-missing-tool']").exists()).toBe(false)
	})

	it("falls back to the same customer's catalogue already read, and never asks for it", async () => {
		const load = vi.fn()
		const cat = { sources: { value: { shuffle: shuffleState(CUSTOMER) } }, shuffleCustomer: { value: CUSTOMER }, load }
		const w = render(ctx([summary("template:n", "Block on the firewall", { requires_shuffle_categories: ["Network", "EDR"], shuffle_missing_categories: null })], cat))
		await openPreview(w)
		expect(w.findAll("[data-test='lib-shuffle-missing-tool']").map(c => c.text())).toEqual(["Needs a Network tool chosen in Shuffle"])
		expect(load).not.toHaveBeenCalled()
	})

	it("never uses a catalogue read for another customer", async () => {
		const cat = { sources: { value: { shuffle: shuffleState("globex") } }, shuffleCustomer: { value: CUSTOMER }, load: vi.fn() }
		const w = render(ctx([summary("template:n", "N", { requires_shuffle_categories: ["Network"], shuffle_missing_categories: null })], cat))
		await openPreview(w)
		expect(w.find("[data-test='lib-shuffle-missing-tool']").exists()).toBe(false)
	})

	it("a template with both apps and categories lists both", async () => {
		const w = render(ctx([summary("template:x", "X", { requires_shuffle_apps: ["TheHive 5"], shuffle_missing_apps: [], ...EDR, shuffle_missing_categories: [] })]))
		await openPreview(w)
		expect(w.find("[data-test='lib-shuffle-uses']").text()).toBe("Uses Shuffle: TheHive 5, any EDR tool")
		expect(w.find("[data-test='lib-shuffle-missing-tool']").exists()).toBe(false)
	})
})
