/**
 * SB-26D: "Read a Shuffle file" in the Data pane. An ok text result shows the file view (and its content) above the
 * full result; a not-found result says "No such file"; a dry run (Shuffle never asked) shows no file view; another
 * Shuffle block shows none.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DataPanel from "../DataPanel.vue"
import { NO_SUCH_FILE } from "../shuffleFiles"
import { FILE_A, fileReadDef, notFoundResult, textResult } from "./fixtures/shuffleFiles"
import { runsData, runsDef } from "./fixtures/shuffleRuns"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({ name: "DebuggerPanel", setup: () => () => h("div", { class: "dbg-stub" }) })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

function fileNode(result: Record<string, unknown>) {
	return { id: "f1", data: { def: fileReadDef(), bindings: { file_id: FILE_A }, result, name: "read_file_1", foreach: null } }
}

function render(n: { id: string; data: Record<string, unknown> }) {
	const ctx = {
		nodes: ref([n]),
		selectedId: ref<string | null>(n.id),
		runOrderIds: ref([n.id]),
		nodeLabels: ref({ [n.id]: "read_file_1" }),
		ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false) },
		dataTab: ref<"results" | "logs" | "debugger">("results"),
		dataPinnedId: ref<string | null>(null)
	}
	return mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

describe("dataPanel: Read a Shuffle file (SB-26D)", () => {
	it("an ok text result shows the file view and its content", async () => {
		const w = render(fileNode({ status: "ok", summary: "Read Shuffle file weekly-report.csv (21 bytes)", data: textResult() }))
		await flushPromises()
		expect(w.find("[data-test='sf-result']").exists()).toBe(true)
		expect(w.find("[data-test='sf-content']").exists()).toBe(true)
		w.unmount()
	})

	it("a not-found result says 'No such file'", async () => {
		const w = render(fileNode({ status: "empty", summary: "No such file", data: notFoundResult() }))
		await flushPromises()
		expect(w.find("[data-test='sf-not-found']").text()).toBe(NO_SUCH_FILE)
		w.unmount()
	})

	it("a dry run never says the file doesn't exist", async () => {
		const w = render(fileNode({ status: "ok", summary: "Dry run", data: { resolved_inputs: { file_id: FILE_A }, dry_run: true } }))
		await flushPromises()
		expect(w.find("[data-test='sf-result']").exists()).toBe(false)
		expect(w.find("[data-test='sf-not-found']").exists()).toBe(false)
		expect(w.text()).not.toContain(NO_SUCH_FILE)
		w.unmount()
	})

	it("another Shuffle block shows no file view", async () => {
		const n = { id: "r1", data: { def: runsDef(), bindings: {}, result: { status: "ok", summary: "", data: runsData() }, name: "recent_runs_1", foreach: null } }
		const w = render(n)
		await flushPromises()
		expect(w.find("[data-test='sf-result']").exists()).toBe(false)
		w.unmount()
	})
})
