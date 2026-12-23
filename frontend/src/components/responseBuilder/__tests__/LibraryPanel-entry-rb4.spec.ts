/**
 * RB-4 at the library's entry points: a starter row and a saved row (click, and Enter / Space on the row itself) open
 * through loadPlaybook, and a Recent runs row through openRun, the builder's two guarded paths that ask before
 * discarding unsaved changes. Neither the library panel nor the Shuffle use-cases section reaches a path that replaces
 * the canvas without that question (ShuffleUsecasesSection-sb27d.spec.ts clicks "Open starter" and "Use template").
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"
import LIBRARY_SOURCE from "../LibraryPanel.vue?raw"
import USECASES_SOURCE from "../ShuffleUsecases.vue?raw"
import { ENTRY, openEntry } from "./libraryPage"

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

function ctx() {
	const templates = [{ id: "template:x", name: "Isolate host", description: "", tags: [], customer_code: null, enabled: true, is_template: true, node_count: 4, suggested: false, created_by: "soc", updated_at: null }]
	const saved = [{ id: "7", name: "My playbook", description: "", tags: [], customer_code: null, enabled: true, is_template: false, node_count: 3, suggested: false, created_by: "alice", updated_at: null }]
	return {
		libraryOpen: ref(true),
		librarySearch: ref(""),
		templates: ref(templates),
		savedPlaybooks: ref(saved),
		filteredTemplates: ref(templates),
		filteredSavedPlaybooks: ref(saved),
		libraryLoading: ref(false),
		history: ref([
			{ run_id: "run_abc123def456", status: "completed", dry_run: false, playbook_name: "My playbook", alert_id: 7, customer_code: "acme", node_count: 3, ok_count: 3, created_by: "alice", created_at: "2026-01-01T00:00:00Z", completed_at: null }
		]),
		loadPlaybook: vi.fn(),
		deletePlaybook: vi.fn(),
		canDeletePlaybook: () => true,
		openRun: vi.fn(),
		runAge: (iso?: string | null) => (iso ? "2m ago" : ""),
		// a path that would replace the canvas without asking: never reached from the library
		applyPlaybook: vi.fn()
	}
}

function render(c: ReturnType<typeof ctx>) {
	return mount(LibraryPanel, { global: { provide: { [BuilderKey]: c } } })
}

function row(w: ReturnType<typeof render>, name: string) {
	const found = w.findAll(".rb-lib-main").find(r => r.attributes("aria-label") === `Load ${name}`)
	if (!found) throw new Error(`no row for ${name}`)
	return found
}

describe("libraryPanel entry points go through the guarded paths (RB-4)", () => {
	it("a starter row and a saved row open through loadPlaybook on click", async () => {
		const c = ctx()
		const w = render(c)
		await openEntry(w, ENTRY.other)
		await row(w, "Isolate host").trigger("click")
		await openEntry(w, ENTRY.saved)
		await row(w, "My playbook").trigger("click")
		expect(c.loadPlaybook).toHaveBeenNthCalledWith(1, "template:x")
		expect(c.loadPlaybook).toHaveBeenNthCalledWith(2, "7")
		expect(c.applyPlaybook).not.toHaveBeenCalled()
		w.unmount()
	})

	it("enter and Space on a row open it through loadPlaybook", async () => {
		const c = ctx()
		const w = render(c)
		await openEntry(w, ENTRY.other)
		await row(w, "Isolate host").trigger("keydown", { key: "Enter" })
		await openEntry(w, ENTRY.saved)
		await row(w, "My playbook").trigger("keydown", { key: " " })
		expect(c.loadPlaybook).toHaveBeenNthCalledWith(1, "template:x")
		expect(c.loadPlaybook).toHaveBeenNthCalledWith(2, "7")
		expect(c.applyPlaybook).not.toHaveBeenCalled()
		w.unmount()
	})

	it("a Recent runs row reopens the run through openRun", async () => {
		const c = ctx()
		const w = render(c)
		await openEntry(w, ENTRY.runs)
		const runRow = w.findAll("button.rb-lib-main").find(b => b.text().includes("My playbook"))
		if (!runRow) throw new Error("no run row")
		await runRow.trigger("click")
		expect(c.openRun).toHaveBeenCalledWith("run_abc123def456")
		w.unmount()
	})

	it("neither the library nor the Shuffle use-cases section reaches a path that skips the question", () => {
		for (const src of [LIBRARY_SOURCE, USECASES_SOURCE]) {
			for (const unguarded of ["applyPlaybook", "applyUsecase", "fetchAndApply", "doOpenRun", "libraryItem", "doClearAll"]) {
				expect(src).not.toContain(unguarded)
			}
		}
	})
})
