/**
 * SB-16D: the Data pane's Step results. A Shuffle workflow block's ok data shows the "Step results" section (and the
 * run summary then says where the steps are instead of listing them a second time); a Shuffle action block with the
 * same data shows none; a for-each workflow block's wrapper shows it only inside its runs rows, and a row whose copy was
 * cut offers the item's whole step results (items.<n>).
 */
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DataPanel from "../DataPanel.vue"
import { runsDef } from "./fixtures/shuffleRuns"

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

const STEPS = {
	Get_case: { index: 1, label: "Get case", app: "TheHive 5", action: "get_case", status: "SUCCESS", result: { id: 7 } },
	Look_up: { index: 0, label: "Look up", app: "HTTP", action: "GET", status: "SUCCESS", result: { ok: true } }
}

function okData() {
	return {
		status: "FINISHED",
		execution_id: "e1",
		steps: [
			{ label: "Look up", status: "SUCCESS" },
			{ label: "Get case", status: "SUCCESS" }
		],
		result: { done: true },
		step_results: STEPS
	}
}

function node(type: string, data: unknown, foreach: { node: string; path: string } | null = null) {
	const def = { ...runsDef(), type, label: type }
	return { id: "b1", data: { def, bindings: {}, result: { status: "ok", summary: "", data }, name: "wf_1", foreach } }
}

function render(n: ReturnType<typeof node>) {
	const ctx = {
		nodes: ref([n]),
		selectedId: ref<string | null>("b1"),
		runOrderIds: ref(["b1"]),
		nodeLabels: ref({ b1: "wf_1" }),
		ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false) },
		dataTab: ref<"results" | "logs" | "debugger">("results"),
		dataPinnedId: ref<string | null>(null)
	}
	return mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

describe("dataPanel: a workflow block's Step results (SB-16D)", () => {
	it("shows the section for a workflow block's ok data, in run order, and lists the steps only once", async () => {
		const w = render(node("shuffle_workflow_read", okData()))
		await flushPromises()
		const section = w.find("[data-test=shuffle-step-results]")
		expect(section.exists()).toBe(true)
		expect(section.findAll("[data-test=step-result]").map(s => s.attributes("data-key"))).toEqual(["Look_up", "Get_case"])
		expect(section.findAll("[data-test=step-path]").map(p => p.text())).toEqual(["step_results.Look_up.result", "step_results.Get_case.result"])
		// the run summary says where the steps are instead of listing them again
		expect(w.find("[data-test=shuffle-steps-below]").text()).toContain("2 steps")
		expect(w.find(".rb-shuffle-run-steps").exists()).toBe(false)
		w.unmount()
	})

	it("keeps the summary's step list when the block carries no step results", async () => {
		const data = { ...okData(), step_results: undefined }
		const w = render(node("shuffle_workflow_read", data))
		await flushPromises()
		expect(w.find("[data-test=shuffle-step-results]").exists()).toBe(false)
		expect(w.find(".rb-shuffle-run-steps").exists()).toBe(true)
		expect(w.find("[data-test=shuffle-steps-below]").exists()).toBe(false)
		w.unmount()
	})

	it("shows no section for a Shuffle block that isn't a workflow, whatever its data", async () => {
		const w = render(node("shuffle_action_read", okData()))
		await flushPromises()
		expect(w.find("[data-test=shuffle-step-results]").exists()).toBe(false)
		expect(w.find(".rb-shuffle-run-steps").exists()).toBe(true)
		w.unmount()
	})

	it("shows a for-each wrapper's step results only inside its runs rows, with the item's whole ones on request", async () => {
		const wrapper = {
			count: 2,
			ok: 2,
			failed: 0,
			not_sent: 0,
			items: [okData(), { ...okData(), step_results: { ...STEPS, More: { index: 2, label: "More", app: "HTTP", action: "GET", status: "SUCCESS", result: { big: "x" } } } }],
			runs: [
				{ index: 0, item: "a", status: "ok", execution_id: null, result: { done: true }, error: null, step_results: STEPS },
				{ index: 1, item: "b", status: "ok", execution_id: null, result: { done: true }, error: null, step_results: STEPS, step_results_truncated: true }
			]
		}
		const w = render(node("shuffle_workflow_read", wrapper, { node: "es", path: "events" }))
		await flushPromises()
		const sections = w.findAll("[data-test=shuffle-step-results]")
		expect(sections.length).toBe(2)
		expect(sections.every(s => s.element.closest(".rb-sfe-row") !== null)).toBe(true)
		// the visible path names the row: it binds as written
		const rows = w.findAll(".rb-sfe-row")
		expect(rows[1].find("[data-test=step-path]").text()).toBe("runs.1.step_results.Look_up.result")
		// only the cut row offers the item's whole step results, read from items.1
		expect(rows[0].find("[data-test=sfe-item-steps-toggle]").exists()).toBe(false)
		const toggle = rows[1].find("[data-test=sfe-item-steps-toggle]")
		expect(toggle.text()).toContain("items.1")
		await toggle.trigger("click")
		const full = rows[1].findAll("[data-test=shuffle-step-results]")
		expect(full.length).toBe(2)
		expect(full[1].findAll("[data-test=step-result]").map(s => s.attributes("data-key"))).toEqual(["Look_up", "Get_case", "More"])
		expect(full[1].find("[data-test=step-path]").text()).toBe("items.1.step_results.Look_up.result")
		w.unmount()
	})
})
