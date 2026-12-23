/**
 * SH6: the library's Shuffle templates. A template (or saved playbook) whose `requires_shuffle_apps` lists apps shows
 * a "Shuffle" tag and, in its preview, "Uses Shuffle: …"; when `shuffle_missing_apps` lists some, a "Shuffle needs setup" tag, with the warning in the preview that this customer's
 * Shuffle lacks them (null = unknown: no claim). Names are untrusted text, shown whole. Loading is still allowed.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"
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
	return { id, name, description: "", tags: [], customer_code: null, enabled: true, is_template: id.startsWith("template:"), node_count: 3, suggested: false, created_by: "soc", updated_at: null, ...over }
}

function ctx(templates: Record<string, unknown>[], saved: Record<string, unknown>[] = []) {
	return {
		libraryOpen: ref(true),
		librarySearch: ref(""),
		templates: ref(templates),
		savedPlaybooks: ref(saved),
		filteredTemplates: ref(templates),
		filteredSavedPlaybooks: ref(saved),
		libraryLoading: ref(false),
		history: ref([]),
		loadPlaybook: vi.fn(),
		deletePlaybook: vi.fn(),
		canDeletePlaybook: () => true,
		openRun: vi.fn(),
		runAge: () => ""
	}
}

function render(c: ReturnType<typeof ctx>) {
	return mount(LibraryPanel, { global: { provide: { [BuilderKey]: c }, stubs: { LibraryPreview: PreviewStub } } })
}

describe("libraryPanel: Shuffle templates (SH6)", () => {
	it("shows the Shuffle tag, the apps used and the ones this customer's Shuffle lacks", async () => {
		const t = summary("template:iris", "Open an IRIS case", { requires_shuffle_apps: ["IRIS_v2", "TheHive 5"], shuffle_missing_apps: ["IRIS_v2"] })
		const w = render(ctx([t]))
		await openPreview(w)
		expect(w.find("[data-test='lib-shuffle-tag']").text()).toBe("Shuffle")
		expect(w.find("[data-test='lib-shuffle-uses']").text()).toBe("Uses Shuffle: IRIS_v2, TheHive 5")
		expect(w.find("[data-test='lib-shuffle-missing']").text()).toBe("This customer's Shuffle has no: IRIS_v2")
		// the row says it in a word; the lines are in the preview
		const row = w.find(".rb-lib-item")
		expect(row.find("[data-test='lib-shuffle-setup-tag']").text()).toBe("Shuffle needs setup")
		expect(row.find("[data-test='lib-shuffle-missing']").exists()).toBe(false)
	})

	it("makes no claim when the missing apps are unknown (null) or none", async () => {
		const unknown = summary("template:a", "A", { requires_shuffle_apps: ["IRIS_v2"], shuffle_missing_apps: null })
		const none = summary("template:b", "B", { requires_shuffle_apps: ["IRIS_v2"], shuffle_missing_apps: [] })
		const w = render(ctx([unknown, none]))
		await openPreview(w)
		for (const id of ["template:a", "template:b"]) {
			await openPreview(w, id)
			expect(w.findAll("[data-test='lib-shuffle-uses']"), id).toHaveLength(1)
			expect(w.find("[data-test='lib-shuffle-missing']").exists(), id).toBe(false)
		}
		expect(w.find("[data-test='lib-shuffle-setup-tag']").exists()).toBe(false)
	})

	it("a playbook without Shuffle apps shows neither the tag nor the lines", async () => {
		const w = render(ctx([summary("template:x", "Isolate host"), summary("template:y", "Y", { requires_shuffle_apps: [] })]))
		await openPreview(w)
		expect(w.find("[data-test='lib-shuffle-tag']").exists()).toBe(false)
		expect(w.find("[data-test='lib-shuffle-uses']").exists()).toBe(false)
	})

	it("a saved playbook carries the same lines", async () => {
		const p = summary("7", "Mine", { requires_shuffle_apps: ["Wazuh"], shuffle_missing_apps: ["Wazuh"] })
		const w = render(ctx([], [p]))
		await openPreview(w)
		expect(w.find("[data-test='lib-shuffle-tag']").exists()).toBe(true)
		expect(w.find("[data-test='lib-shuffle-uses']").text()).toBe("Uses Shuffle: Wazuh")
		expect(w.find("[data-test='lib-shuffle-missing']").text()).toBe("This customer's Shuffle has no: Wazuh")
	})

	it("loading a Shuffle template still works, even with apps missing", async () => {
		const t = summary("template:iris", "Open an IRIS case", { requires_shuffle_apps: ["IRIS_v2"], shuffle_missing_apps: ["IRIS_v2"] })
		const c = ctx([t])
		const w = render(c)
		await w.find(".rb-lib-main").trigger("click")
		expect(c.loadPlaybook).toHaveBeenCalledWith("template:iris")
	})

	it("app names are text, whole, with hidden characters marked", async () => {
		const long = "Very long Shuffle app name ".repeat(12).trim()
		const t = summary("template:x", "X", { requires_shuffle_apps: ["<img src=x onerror=alert(1)>", long, "a‮b"], shuffle_missing_apps: [long] })
		const w = render(ctx([t]))
		await openPreview(w)
		expect(w.find("img").exists()).toBe(false)
		const uses = w.find("[data-test='lib-shuffle-uses']").text()
		expect(uses).toContain("<img src=x onerror=alert(1)>")
		expect(uses).toContain(long)
		expect(uses).toContain("⟨U+202E⟩")
		expect(w.html()).not.toContain("‮")
		expect(w.find("[data-test='lib-shuffle-missing']").text()).toContain(long)
	})
})
