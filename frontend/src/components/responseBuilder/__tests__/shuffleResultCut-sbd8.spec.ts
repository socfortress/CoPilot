/**
 * SBD-8: a Shuffle action or workflow block whose kept result CoPilot cut (`data.result_truncated`, set by the backend's
 * shuffle_blocks at its 64 KB cap) says so in the run summary and in the result viewer (also its "Open full view"),
 * never reading as complete; only a real `true` counts, and only on a Shuffle action or workflow block. The Data pane,
 * which shows the run summary above the viewer, says it once; the full view, which has no summary, says it too.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DataPanel from "../DataPanel.vue"
import ResultViewer from "../ResultViewer.vue"
import { RESULT_CUT_BY_COPILOT, RESULT_CUT_BY_COPILOT_HINT, SHUFFLE_RESULT_CAP_KB, shuffleResultCut, shuffleRunView } from "../shuffle"
import ShuffleRunSummary from "../ShuffleRunSummary.vue"
import { runsDef } from "./fixtures/shuffleRuns"

vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({ name: "DebuggerPanel", setup: () => () => h("div", { class: "dbg-stub" }) })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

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

describe("the model (SBD-8)", () => {
	it("reads result_truncated only when it is a real true", () => {
		expect(shuffleRunView({ status: "SUCCESS", result_truncated: true }).resultTruncated).toBe(true)
		expect(shuffleRunView({ status: "SUCCESS", result_truncated: "true" }).resultTruncated).toBe(false)
		expect(shuffleRunView({ status: "SUCCESS", result_truncated: 1 }).resultTruncated).toBe(false)
		expect(shuffleRunView({ status: "SUCCESS" }).resultTruncated).toBe(false)
		expect(shuffleRunView(null).resultTruncated).toBe(false)
		expect(shuffleResultCut({ result_truncated: true })).toBe(true)
		expect(shuffleResultCut({ result_truncated: "yes" })).toBe(false)
		expect(shuffleResultCut(null)).toBe(false)
		expect(shuffleResultCut([{ result_truncated: true }])).toBe(false)
	})

	it("names the backend's real cap, 64 KB", () => {
		expect(SHUFFLE_RESULT_CAP_KB).toBe(64)
		expect(RESULT_CUT_BY_COPILOT).toBe("Result cut at 64 KB by CoPilot")
		expect(RESULT_CUT_BY_COPILOT_HINT).toContain("64 KB")
	})
})

describe("shuffleRunSummary (SBD-8)", () => {
	it("says the result was cut, in full", () => {
		const w = mount(ShuffleRunSummary, { props: { data: { status: "SUCCESS", execution_id: "e1", result: { text: "x" }, result_truncated: true } } })
		const line = w.find("[data-test=shuffle-result-cut]")
		expect(line.exists()).toBe(true)
		expect(line.text()).toContain(RESULT_CUT_BY_COPILOT)
		expect(line.text()).toContain(RESULT_CUT_BY_COPILOT_HINT)
		expect(line.find(".icon-stub").attributes("data-icon")).toBe("carbon:warning-alt")
	})

	it("says nothing without the flag", () => {
		const w = mount(ShuffleRunSummary, { props: { data: { status: "SUCCESS", execution_id: "e1", result: { text: "x" } } } })
		expect(w.find("[data-test=shuffle-result-cut]").exists()).toBe(false)
		expect(w.text()).not.toContain("Result cut")
	})

	it("the flag alone still shows the section", () => {
		const w = mount(ShuffleRunSummary, { props: { data: { result_truncated: true } } })
		expect(w.find(".rb-shuffle-run").exists()).toBe(true)
		expect(w.find("[data-test=shuffle-result-cut]").exists()).toBe(true)
	})
})

async function viewer(nodeType: string, result: Record<string, unknown>, extra: Record<string, unknown> = {}) {
	const w = mount(ResultViewer, { props: { result: result as never, nodeId: "s1", label: "shuffle_1", nodeType, ...extra }, attachTo: document.body })
	await flushPromises()
	return w
}

describe("resultViewer (SBD-8)", () => {
	it("a Shuffle action's cut result says so", async () => {
		const w = await viewer("shuffle_action_read", { status: "ok", summary: "", data: { status: "SUCCESS", execution_id: "e1", result: { a: 1 }, result_truncated: true } })
		const note = w.find("[data-test=rv-shuffle-result-cut]")
		expect(note.exists()).toBe(true)
		expect(note.attributes("role")).toBe("note")
		expect(note.text()).toContain(RESULT_CUT_BY_COPILOT)
		w.unmount()
	})

	it("a Shuffle workflow's refused result (an error) with the flag says so too", async () => {
		const w = await viewer("shuffle_workflow_read", {
			status: "error",
			summary: "",
			error: "Shuffle refused the run",
			data: { vendor_refused: true, result: { message: "no" }, result_truncated: true }
		})
		expect(w.find("[data-test=rv-shuffle-result-cut]").exists()).toBe(true)
		w.unmount()
	})

	it("another block's output never says it, nor a Shuffle block without the flag", async () => {
		const other = await viewer("virustotal", { status: "ok", summary: "", data: { result_truncated: true } })
		expect(other.find("[data-test=rv-shuffle-result-cut]").exists()).toBe(false)
		other.unmount()
		const plain = await viewer("shuffle_action_read", { status: "ok", summary: "", data: { status: "SUCCESS", result: { a: 1 } } })
		expect(plain.find("[data-test=rv-shuffle-result-cut]").exists()).toBe(false)
		plain.unmount()
	})
})

const CUT = { status: "ok", summary: "", data: { status: "SUCCESS", execution_id: "e1", result: { a: 1 }, result_truncated: true } }

describe("the full view and the Data pane (SBD-8)", () => {
	it("the full view says it", async () => {
		const w = await viewer("shuffle_action_read", CUT, { full: true })
		expect(w.find("[data-test=rv-shuffle-result-cut]").exists()).toBe(true)
		w.unmount()
	})

	it("open full view says it, even when the Data pane's summary already said it inline", async () => {
		const w = await viewer("shuffle_workflow_read", CUT, { shuffleSummaryShown: true })
		expect(w.find("[data-test=rv-shuffle-result-cut]").exists()).toBe(false)
		await w.findAll("button").find(b => b.text().includes("Open full view"))?.trigger("click")
		await flushPromises()
		const modal = document.body.querySelector<HTMLElement>(".rv-modal")
		expect(modal).toBeTruthy()
		expect(modal?.querySelector("[data-test=rv-shuffle-result-cut]")?.textContent).toContain(RESULT_CUT_BY_COPILOT)
		w.unmount()
		document.body.innerHTML = ""
	})

	it("the Data pane says it once, in the run summary above the viewer", async () => {
		const def = { ...runsDef(), type: "shuffle_action_read", label: "shuffle_action_read" }
		const ctx = {
			nodes: ref([{ id: "b1", data: { def, bindings: {}, result: CUT, name: "act_1", foreach: null } }]),
			selectedId: ref<string | null>("b1"),
			runOrderIds: ref(["b1"]),
			nodeLabels: ref({ b1: "act_1" }),
			ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false) },
			dataTab: ref<"results" | "logs" | "debugger">("results"),
			dataPinnedId: ref<string | null>(null)
		}
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
		await flushPromises()
		expect(w.findAll("[data-test=shuffle-result-cut]")).toHaveLength(1)
		expect(w.findAll("[data-test=rv-shuffle-result-cut]")).toHaveLength(0)
		expect(w.text().split(RESULT_CUT_BY_COPILOT)).toHaveLength(2)
		w.unmount()
		document.body.innerHTML = ""
	})
})
