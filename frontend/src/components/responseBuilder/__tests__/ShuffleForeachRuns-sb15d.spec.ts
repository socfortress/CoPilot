/**
 * SB-15D: a for-each Shuffle read whose item reached a User Input step (`stopped_at_input`, the loop stops after it):
 * the row reads "Stopped at a User Input step" (and that CoPilot asked Shuffle to stop it), in the warning tone, with
 * its text and execution id and no result; the rows after it are Not sent with the server's text; the counts say how
 * many stopped there on their own (the server's numbers, never added to failed or not sent). A `waiting` row (a
 * defensive alias) reads "Waiting for User Input" in the warning tone; an unknown status still reads Error.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { foreachCountsText, shuffleForeachView } from "../shuffleForeach"
import ShuffleForeachRuns from "../ShuffleForeachRuns.vue"
import { RUN_WAITING_INPUT_READ } from "../shuffleWaiting"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const NOT_SENT = `Not sent: ${RUN_WAITING_INPUT_READ}`

function data() {
	return {
		count: 2,
		ok: 1,
		failed: 0,
		stopped_at_input: 1,
		not_sent: 2,
		items: [],
		results: [],
		runs: [
			{ index: 0, item: "1.1.1.1", status: "ok", execution_id: "E-0", result: { verdict: "clean" }, error: null },
			{ index: 1, item: "2.2.2.2", status: "stopped_at_input", execution_id: "E-1", result: null, error: RUN_WAITING_INPUT_READ, abort_requested: true },
			{ index: 2, item: "3.3.3.3", status: "not_sent", execution_id: null, result: null, error: NOT_SENT },
			{ index: 3, item: "4.4.4.4", status: "not_sent", execution_id: null, result: null, error: NOT_SENT }
		]
	}
}

describe("a for-each item stopped at a User Input step (SB-15D)", () => {
	it("reads the stop, with CoPilot's request to stop it, in the warning tone", () => {
		const v = shuffleForeachView(data(), "shuffle_workflow_read")
		const row = v?.rows[1]
		expect(row).toMatchObject({
			status: "stopped_at_input",
			statusWord: "Stopped at a User Input step (CoPilot asked Shuffle to stop it)",
			tone: "warning",
			error: RUN_WAITING_INPUT_READ,
			result: null,
			executionId: "E-1",
			abortRequested: true
		})
		const plain = shuffleForeachView({ runs: [{ ...data().runs[1], abort_requested: undefined }] }, "shuffle_workflow_read")
		expect(plain?.rows[0].statusWord).toBe("Stopped at a User Input step")
	})

	it("counts it on its own, the server's failed and not-sent numbers unchanged", () => {
		const v = shuffleForeachView(data(), "shuffle_workflow_read")
		expect(v?.stoppedAtInput).toBe(1)
		expect(v?.failed).toBe(0)
		expect(v?.notSent).toBe(2)
		expect(foreachCountsText(v ?? { count: null, ok: null, failed: null, notSent: null })).toBe(
			"Ran for 2 · 1 ok · 0 failed · 1 stopped at a User Input step · 2 not sent"
		)
		expect(foreachCountsText({ count: 1, ok: 1, failed: 0, notSent: null, stoppedAtInput: 0 })).toBe("Ran for 1 · 1 ok · 0 failed")
	})

	it("renders the row with its text and execution id, no result, and the rows after it Not sent", () => {
		const w = mount(ShuffleForeachRuns, { props: { data: data(), label: "wf_read_1", nodeType: "shuffle_workflow_read" } })
		const rows = w.findAll(".rb-sfe-row")
		const stopped = rows[1]
		expect(stopped.find(".rb-sfe-status").text()).toBe("Stopped at a User Input step (CoPilot asked Shuffle to stop it)")
		expect(stopped.find(".rb-sfe-status").classes()).toContain("tone-warning")
		expect(stopped.find(".rb-sfe-error").text()).toBe(RUN_WAITING_INPUT_READ)
		expect(stopped.find(".rb-sfe-error").classes()).toContain("tone-warning")
		expect(stopped.find(".rb-sfe-result").exists()).toBe(false)
		expect(stopped.find(".rb-sfe-exec").text()).toContain("E-1")
		expect(stopped.find("button.rb-sfe-copy").exists()).toBe(true)
		for (const r of [rows[2], rows[3]]) {
			expect(r.find(".rb-sfe-status").text()).toBe("Not sent")
			expect(r.find(".rb-sfe-error").text()).toBe(NOT_SENT)
		}
		expect(w.find(".rb-sfe-counts").text()).toContain("1 stopped at a User Input step")
		expect(w.find(".rb-sfe-counts").text()).toContain("0 failed")
	})

	it("a waiting row reads Waiting for User Input in the warning tone; an unknown status still reads Error", () => {
		const v = shuffleForeachView(
			{
				runs: [
					{ index: 0, item: "a", status: "waiting", execution_id: "E-9", result: null, error: "x" },
					{ index: 1, item: "b", status: "nonsense", execution_id: null, result: null, error: "y" }
				]
			},
			"shuffle_workflow_read"
		)
		expect(v?.rows[0]).toMatchObject({ status: "waiting", statusWord: "Waiting for User Input", tone: "warning" })
		expect(v?.rows[1]).toMatchObject({ status: "error", statusWord: "Error", tone: "error" })
	})
})
