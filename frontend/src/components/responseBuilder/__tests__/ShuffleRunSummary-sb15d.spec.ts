/**
 * SB-15D: a Shuffle block's run summary when the run is parked at a User Input step (a write or change, `interrupted`)
 * or a read stopped at one (`error`): a warning pill with its icon and word, what to do, the execution id with a copy
 * button and the WAITING step marked "waiting for an answer"; every string Shuffle sent stays text. ResultViewer shows
 * the server's own text in its error box, as text, in the warning tone.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import ResultViewer from "../ResultViewer.vue"
import ShuffleRunSummary from "../ShuffleRunSummary.vue"
import { RUN_WAITING_INPUT, RUN_WAITING_INPUT_READ, WAITING_INPUT_SUMMARY } from "../shuffleWaiting"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

afterEach(() => vi.unstubAllGlobals())

const HOSTILE = `<img src=x onerror="alert(1)">`

function waitingData(over: Record<string, unknown> = {}) {
	return {
		may_have_run: true,
		execution_id: "EXEC-42",
		steps: [
			{ label: "Look up", status: "SUCCESS" },
			{ label: "Ask the owner", status: "WAITING" }
		],
		shuffle_waiting: true,
		...over
	}
}

describe("a run waiting at a User Input step (SB-15D)", () => {
	it("shows the warning pill, the hint, the execution id and marks the WAITING step", () => {
		const w = mount(ShuffleRunSummary, { props: { data: waitingData(), status: "interrupted", canCheck: true } })
		const state = w.find("[data-test='shuffle-waiting']")
		expect(state.classes()).toContain("tone-warning")
		expect(state.find("[data-icon]").attributes("data-icon")).toBe("carbon:help-filled")
		expect(state.text()).toContain("Waiting for User Input in Shuffle")
		expect(state.text()).toContain("Answer it in Shuffle, then use Check in Shuffle")
		expect(w.find(".rb-shuffle-run-exec").text()).toContain("EXEC-42")
		const steps = w.findAll(".rb-shuffle-run-steps li")
		expect(steps[0].find("[data-test='shuffle-step-waiting']").exists()).toBe(false)
		expect(steps[1].find("[data-test='shuffle-step-waiting']").text()).toBe("waiting for an answer")
		expect(w.text()).not.toContain("timed out")
	})

	it("without the check offered, says to answer it in Shuffle only", () => {
		const w = mount(ShuffleRunSummary, { props: { data: waitingData(), status: "interrupted" } })
		const state = w.find("[data-test='shuffle-waiting']")
		expect(state.text()).toContain("Answer it in Shuffle")
		expect(state.text()).not.toContain("Check in Shuffle")
	})

	it("copies the whole execution id and says so", async () => {
		const writeText = vi.fn(async () => {})
		vi.stubGlobal("navigator", { clipboard: { writeText } })
		const w = mount(ShuffleRunSummary, { props: { data: waitingData(), status: "interrupted", canCheck: true } })
		const copy = w.find("[data-test='shuffle-copy-execution']")
		expect(copy.attributes("aria-label")).toBe("Copy the execution id")
		expect(copy.find("[data-icon]").attributes("data-icon")).toBe("carbon:copy")
		await copy.trigger("click")
		await flushPromises()
		expect(writeText).toHaveBeenCalledWith("EXEC-42")
		expect(w.find(".rb-shuffle-run-copied").text()).toBe("copied")
	})

	it("a settled or another block's run is not waiting", () => {
		const settled = mount(ShuffleRunSummary, { props: { data: waitingData({ shuffle_outcome: { shuffle_status: "FINISHED" } }), status: "interrupted" } })
		expect(settled.find("[data-test='shuffle-waiting']").exists()).toBe(false)
		expect(settled.find("[data-test='shuffle-step-waiting']").exists()).toBe(false)
		const ok = mount(ShuffleRunSummary, { props: { data: waitingData(), status: "ok" } })
		expect(ok.find("[data-test='shuffle-waiting']").exists()).toBe(false)
	})

	it("a read stopped at a User Input step reads Stopped at User Input and that CoPilot asked Shuffle to stop it", () => {
		const data = { execution_id: "EXEC-7", steps: [{ label: "Ask", status: "WAITING" }], shuffle_stopped_at_input: true, abort_requested: true }
		const w = mount(ShuffleRunSummary, { props: { data, status: "error" } })
		const state = w.find("[data-test='shuffle-stopped-at-input']")
		expect(state.text()).toContain("Stopped at User Input")
		expect(state.text()).not.toContain("Waiting")
		expect(w.text()).toContain("CoPilot asked Shuffle to stop this run")
		expect(w.find("[data-test='shuffle-step-waiting']").exists()).toBe(false)
		expect(w.text()).not.toContain("Check in Shuffle")
	})

	it("binds a hostile label and status as text", () => {
		const data = waitingData({ steps: [{ label: HOSTILE, status: HOSTILE }, { label: "Ask", status: "WAITING" }] })
		const w = mount(ShuffleRunSummary, { props: { data, status: "interrupted", canCheck: true } })
		expect(w.find("img").exists()).toBe(false)
		expect(w.text()).toContain("<img src=x")
	})
})

describe("resultViewer's error box for the two SB-15 states", () => {
	it("shows the server's waiting text as text, in the warning tone", async () => {
		const w = mount(ResultViewer, {
			props: {
				result: { status: "interrupted", summary: WAITING_INPUT_SUMMARY, error: RUN_WAITING_INPUT, data: waitingData() } as never,
				nodeId: "w",
				label: "wf_1"
			}
		})
		await flushPromises()
		const err = w.find(".rv-err")
		expect(err.text()).toBe(RUN_WAITING_INPUT)
		expect(err.classes()).toContain("rv-err--waiting")
		expect(w.text()).toContain("Waiting for User Input in Shuffle")
		w.unmount()
	})

	it("a read stopped at a User Input step too; any other error keeps the error tone", async () => {
		const stopped = mount(ResultViewer, {
			props: { result: { status: "error", summary: "", error: RUN_WAITING_INPUT_READ, data: { shuffle_stopped_at_input: true } } as never, nodeId: "r", label: "r" }
		})
		await flushPromises()
		expect(stopped.find(".rv-err").classes()).toContain("rv-err--waiting")
		const other = mount(ResultViewer, { props: { result: { status: "error", summary: "", error: "boom", data: {} } as never, nodeId: "e", label: "e" } })
		await flushPromises()
		expect(other.find(".rv-err").classes()).not.toContain("rv-err--waiting")
		stopped.unmount()
		other.unmount()
	})
})
