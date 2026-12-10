/**
 * SB-16D: a workflow block's step results in the Data pane: steps in the run's order (never the object's key order),
 * the label in a <bdi> as text, app · action, a status pill (icon and word), every flag's fixed note, the block-level
 * banner (naming items.<n> for a runs row), "No result" for an empty one, the result in JsonTree under the real
 * datapath, and nothing at all without step results.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import JsonTree from "../JsonTree.vue"
import {
	ROW_STEPS_NOTE,
	STEP_DUPLICATE_LABEL,
	STEP_NO_RESULT,
	STEP_REPEATED,
	STEP_RESULT_CUT,
	STEP_RESULT_OMITTED,
	STEP_RESULTS_CUT_BANNER,
	STEP_UNMATCHED
} from "../shuffleStepResults"
import ShuffleStepResults from "../ShuffleStepResults.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

function step(index: number, over: Record<string, unknown> = {}): Record<string, unknown> {
	return { index, label: `Step ${index}`, app: "TheHive", action: "get_case", status: "SUCCESS", result: { id: index }, ...over }
}

function render(data: unknown, props: Record<string, unknown> = {}) {
	return mount(ShuffleStepResults, { props: { data, label: "wf_1", ...props } })
}

describe("shuffleStepResults (SB-16D)", () => {
	it("lists the steps in index order, whatever the object's key order", () => {
		const w = render({ step_results: { Third: step(2), First: step(0), Second: step(1) } })
		expect(w.findAll("[data-test=step-result]").map(s => s.attributes("data-key"))).toEqual(["First", "Second", "Third"])
		expect(w.text()).toContain("Step 1")
		expect(w.text()).toContain("TheHive · get_case")
		expect(w.text()).toContain("step_results.First.result")
	})

	it("shows a status pill with an icon and the word", () => {
		const w = render({ step_results: { a: step(0, { status: "FAILURE" }), b: step(1) } })
		const pills = w.findAll("[data-test=step-status]")
		expect(pills[0].text()).toBe("Failure")
		expect(pills[0].classes()).toContain("tone-error")
		expect(pills[0].find("i").attributes("data-icon")).toBe("carbon:warning-filled")
		expect(pills[1].text()).toBe("Success")
		expect(pills[1].find("i").attributes("data-icon")).toBe("carbon:checkmark-filled")
	})

	it("shows each flag's fixed note", () => {
		const w = render({
			step_results: {
				cut: step(0, { result: { text: "abc" }, result_truncated: true }),
				gone: step(1, { result: null, result_omitted: true }),
				dup: step(2, { duplicate_label: true }),
				odd: step(3, { unmatched: true }),
				again: step(4, { repeated: true })
			}
		})
		const flags = (key: string) => w.find(`[data-key=${key}]`).findAll("[data-test=step-flag]").map(f => f.text())
		expect(flags("cut")).toEqual([STEP_RESULT_CUT])
		expect(flags("gone")).toEqual([STEP_RESULT_OMITTED])
		expect(flags("dup")).toEqual([STEP_DUPLICATE_LABEL])
		expect(flags("odd")).toEqual([STEP_UNMATCHED])
		expect(flags("again")).toEqual([STEP_REPEATED])
		// an omitted result has no tree and no "No result"
		expect(w.find("[data-key=gone]").findComponent(JsonTree).exists()).toBe(false)
		expect(w.find("[data-key=gone]").find("[data-test=step-no-result]").exists()).toBe(false)
	})

	it("shows the banner only when the step results were cut; a runs row names items.<n>", () => {
		expect(render({ step_results: { a: step(0) } }).find("[data-test=step-results-truncated]").exists()).toBe(false)
		const block = render({ step_results: { a: step(0) }, step_results_truncated: true })
		expect(block.find("[data-test=step-results-truncated]").text()).toBe(STEP_RESULTS_CUT_BANNER)
		const row = render({ step_results: { a: step(0) }, step_results_truncated: true }, { rowIndex: 3, basePath: ["runs", 3] })
		const text = row.find("[data-test=step-results-truncated]").text()
		expect(text).toContain(STEP_RESULTS_CUT_BANNER)
		expect(text).toContain(ROW_STEPS_NOTE)
		expect(text).toContain("items.3")
	})

	it("reads an empty result as No result, and passes the real datapath to JsonTree", () => {
		const w = render({ step_results: { empty: step(0, { result: {} }), full: step(1, { result: { verdict: "[REDACTED]" } }) } }, { basePath: ["runs", 1] })
		expect(w.find("[data-key=empty]").find("[data-test=step-no-result]").text()).toBe(STEP_NO_RESULT)
		expect(w.find("[data-key=empty]").findComponent(JsonTree).exists()).toBe(false)
		const tree = w.find("[data-key=full]").findComponent(JsonTree)
		expect(tree.props("basePath")).toEqual(["runs", 1, "step_results", "full", "result"])
		expect(tree.props("label")).toBe("wf_1")
		expect(w.find("[data-key=full]").text()).toContain("[REDACTED]")
	})

	it("binds a hostile label as text inside a <bdi>", () => {
		const w = render({ step_results: { a: step(0, { label: "<img src=x onerror=alert(1)>", app: "<b>x</b>" }) } })
		expect(w.find("img").exists()).toBe(false)
		expect(w.find("b").exists()).toBe(false)
		const bdi = w.find("[data-key=a] bdi")
		expect(bdi.text()).toBe("<img src=x onerror=alert(1)>")
		expect(w.text()).toContain("<b>x</b>")
	})

	it("renders nothing without step results", () => {
		expect(render({ result: { a: 1 } }).find("[data-test=shuffle-step-results]").exists()).toBe(false)
		expect(render(null).find("[data-test=shuffle-step-results]").exists()).toBe(false)
		expect(render({ step_results: {} }).find("[data-test=shuffle-step-results]").exists()).toBe(false)
		// an empty set the server cut still says so
		expect(render({ step_results: {}, step_results_truncated: true }).find("[data-test=step-results-truncated]").exists()).toBe(true)
	})
})
