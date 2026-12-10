/**
 * SB-16D: inside a for-each Shuffle workflow read's runs rows, each row's step results (as the server bounded them),
 * under the row's own datapath (runs.<n>.step_results...) with the row's banner; a row without them shows none, and a
 * datastore loop never shows the section.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import JsonTree from "../JsonTree.vue"
import { shuffleForeachView } from "../shuffleForeach"
import ShuffleForeachRuns from "../ShuffleForeachRuns.vue"
import { ROW_STEPS_NOTE } from "../shuffleStepResults"
import ShuffleStepResults from "../ShuffleStepResults.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

function row(index: number, over: Record<string, unknown> = {}): Record<string, unknown> {
	return { index, item: `host-${index}`, status: "ok", execution_id: `EXEC-${index}`, result: { verdict: `v${index}` }, error: null, ...over }
}

const STEPS = {
	Get_case: { index: 1, label: "Get case", app: "TheHive 5", action: "get_case", status: "SUCCESS", result: { id: 42 } },
	Look_up: { index: 0, label: "Look up", app: "OpenCTI", action: "search", status: "SUCCESS", result: { found: true } }
}

function data(): Record<string, unknown> {
	return {
		count: 2,
		ok: 2,
		failed: 0,
		not_sent: 0,
		runs: [row(0), row(1, { step_results: STEPS, step_results_truncated: true })]
	}
}

describe("a for-each workflow read's step results per row (SB-16D)", () => {
	it("reads a row's step results into the view, null for a row without them", () => {
		const v = shuffleForeachView(data(), "shuffle_workflow_read")
		expect(v?.rows[0].stepData).toBeNull()
		expect(v?.rows[1].stepData).toEqual({ step_results: STEPS, step_results_truncated: true })
		// no `items` in the data: the cut row has no item's whole step results to offer
		expect(v?.rows[1].itemStepData).toBeNull()
	})

	it("offers the item's whole step results only for a row whose copy was cut", () => {
		const whole = { ...STEPS, Close: { index: 2, label: "Close", app: "TheHive 5", action: "close", status: "SUCCESS", result: { closed: true } } }
		const v = shuffleForeachView({ ...data(), runs: [row(0, { step_results: STEPS }), row(1, { step_results: STEPS, step_results_truncated: true })], items: [{ step_results: STEPS }, { step_results: whole }] }, "shuffle_workflow_read")
		expect(v?.rows[0].itemStepData).toBeNull()
		expect(v?.rows[1].itemStepData).toEqual({ step_results: whole, step_results_truncated: false })
	})

	it("shows them inside that row, under runs.<n>, with the row's banner", () => {
		const w = mount(ShuffleForeachRuns, { props: { data: data(), label: "wf_1", nodeType: "shuffle_workflow_read" } })
		const rows = w.findAll(".rb-sfe-row")
		expect(rows[0].find("[data-test=shuffle-step-results]").exists()).toBe(false)
		const section = rows[1].find("[data-test=shuffle-step-results]")
		expect(section.exists()).toBe(true)
		expect(section.findAll("[data-test=step-result]").map(s => s.attributes("data-key"))).toEqual(["Look_up", "Get_case"])
		const banner = section.find("[data-test=step-results-truncated]").text()
		expect(banner).toContain(ROW_STEPS_NOTE)
		expect(banner).toContain("items.1")
		// the visible datapath names the row, so it binds as written
		expect(section.findAll("[data-test=step-path]").map(p => p.text())).toEqual(["runs.1.step_results.Look_up.result", "runs.1.step_results.Get_case.result"])
		const comp = rows[1].findComponent(ShuffleStepResults)
		expect(comp.props("basePath")).toEqual(["runs", 1])
		expect(comp.props("rowIndex")).toBe(1)
		const trees = section.findAllComponents(JsonTree)
		expect(trees).toHaveLength(2)
		expect([0, 1].map(i => trees[i].props("basePath"))).toEqual([
			["runs", 1, "step_results", "Look_up", "result"],
			["runs", 1, "step_results", "Get_case", "result"]
		])
	})

	it("never shows step results in a datastore loop", () => {
		const w = mount(ShuffleForeachRuns, { props: { data: data(), label: "ds_1", nodeType: "shuffle_datastore_read" } })
		expect(w.find("[data-test=shuffle-step-results]").exists()).toBe(false)
	})
})
