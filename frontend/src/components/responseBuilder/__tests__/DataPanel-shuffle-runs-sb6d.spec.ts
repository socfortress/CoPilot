/**
 * SB-6D: "Recent runs of a Shuffle workflow" in the Data pane and the run timeline. Its ok result shows the runs view
 * above the full result (never the Shuffle run summary of a workflow run); a Shuffle workflow read shows no runs view;
 * a failed block shows the server's fixed text once (ResultViewer's), never a second copy; the timeline row carries
 * the server's summary or error as its note.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DataPanel from "../DataPanel.vue"
import RunTimeline from "../RunTimeline.vue"
import { LISTING_CUT_TAG, MORE_TAG, RUNS_RATE_LIMITED } from "../shuffleRuns"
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

const SUMMARY = "2 recent run(s) of Shuffle workflow Enrich IP"

function node(type: string, result: Record<string, unknown>) {
	const def = type === "shuffle_workflow_runs" ? runsDef() : { ...runsDef(), type, label: "Run a Shuffle workflow (read-only)" }
	return { id: "r1", data: { def, bindings: {}, result, name: "recent_runs_1", foreach: null } }
}

function render(n: ReturnType<typeof node>) {
	const ctx = {
		nodes: ref([n]),
		selectedId: ref<string | null>("r1"),
		runOrderIds: ref(["r1"]),
		nodeLabels: ref({ r1: "recent_runs_1" }),
		ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false) },
		dataTab: ref<"results" | "logs" | "debugger">("results"),
		dataPinnedId: ref<string | null>(null)
	}
	return mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

describe("dataPanel: Recent runs of a Shuffle workflow (SB-6D)", () => {
	it("shows the runs view above the full result, never the Shuffle run summary", async () => {
		const w = render(node("shuffle_workflow_runs", { status: "ok", summary: SUMMARY, data: runsData() }))
		await flushPromises()
		const view = w.find(".rb-srr")
		expect(view.exists()).toBe(true)
		expect(view.find(".rb-srr-title").text()).toBe("2 recent run(s) of Enrich IP")
		expect(w.find(".rb-sfe").exists()).toBe(false)
		expect(w.findComponent({ name: "ShuffleRunSummary" }).exists()).toBe(false)
		w.unmount()
	})

	it("a Shuffle workflow read block shows no runs view", async () => {
		const w = render(node("shuffle_workflow_read", { status: "ok", summary: "", data: runsData() }))
		await flushPromises()
		expect(w.find(".rb-srr").exists()).toBe(false)
		w.unmount()
	})

	it("a failed block shows the server's fixed text exactly once", async () => {
		const w = render(node("shuffle_workflow_runs", { status: "error", summary: "", error: RUNS_RATE_LIMITED, data: null }))
		await flushPromises()
		expect(w.find(".rb-srr").exists()).toBe(false)
		expect(w.text().split(RUNS_RATE_LIMITED).length - 1).toBe(1)
		w.unmount()
	})
})

describe("runTimeline: Recent runs of a Shuffle workflow (SB-6D)", () => {
	it("the row carries the server's summary, or its error", () => {
		const nodes: PlaybookNodeRun[] = [
			{ node_id: "r1", node_type: "shuffle_workflow_runs", status: "ok", summary: SUMMARY, data: runsData() },
			{ node_id: "r2", node_type: "shuffle_workflow_runs", status: "error", summary: "", error: RUNS_RATE_LIMITED }
		]
		const w = mount(RunTimeline, { props: { nodes } })
		const text = w.text()
		expect(text).toContain(SUMMARY)
		expect(text).toContain(RUNS_RATE_LIMITED)
		w.unmount()
	})

	it("an ok row shows each run's status (icon and word) and the server's flags", () => {
		const nodes: PlaybookNodeRun[] = [
			{
				node_id: "r1",
				node_type: "shuffle_workflow_runs",
				status: "ok",
				summary: SUMMARY,
				data: runsData({ more: true, listing_truncated: true, dropped: 2 })
			}
		]
		const w = mount(RunTimeline, { props: { nodes } })
		const strip = w.find("[data-test='timeline-shuffle-runs']")
		const tags = strip.findAll(".rb-tl-runs-tag").map(t => t.text())
		expect(tags).toEqual([MORE_TAG, LISTING_CUT_TAG, "2 entries left out", "Run 1: Finished", "Run 2: Aborted"])
		const pills = strip.findAll(".rb-tl-runs-tag").slice(3)
		expect(pills.map(p => p.find(".icon-stub").attributes("data-icon"))).toEqual(["carbon:checkmark-filled", "carbon:warning-filled"])
		expect(pills[0].classes()).toContain("ink-success")
		expect(pills[1].classes()).toContain("ink-error")
		w.unmount()
	})

	it("an empty listing keeps the server's summary alone; a failed or other block gets no strip", () => {
		const empty = "Shuffle has no recent runs of workflow Enrich IP"
		const nodes: PlaybookNodeRun[] = [
			{ node_id: "r1", node_type: "shuffle_workflow_runs", status: "empty", summary: empty, data: runsData({ runs: [], count: 0 }) },
			{ node_id: "r2", node_type: "shuffle_workflow_runs", status: "error", summary: "", error: RUNS_RATE_LIMITED, data: runsData() },
			{ node_id: "r3", node_type: "shuffle_workflow_read", status: "ok", summary: "ran", data: runsData() }
		]
		const w = mount(RunTimeline, { props: { nodes } })
		expect(w.text()).toContain(empty)
		expect(w.find("[data-test='timeline-shuffle-runs']").exists()).toBe(false)
		w.unmount()
	})
})
