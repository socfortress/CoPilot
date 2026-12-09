/**
 * SB-15D: the recovery card of a Shuffle write or change parked at a User Input step, over a stub builder context: the
 * help icon and "Waiting for User Input in Shuffle" (icon plus word), the hint, Skip and Check in Shuffle but never
 * Re-run, and the still-waiting answer of a check kept as an info note under the buttons.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import type { ShuffleCheckNote } from "@/views/responseBuilder/useBuilder"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import RecoveryCard from "../RecoveryCard.vue"
import { SHUFFLE_CHECK_LABEL } from "../shuffle"
import { OUTCOME_STILL_WAITING, RUN_WAITING_INPUT, WAITING_INPUT_SUMMARY } from "../shuffleWaiting"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

function waitingRow(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "w",
		node_type: "shuffle_workflow_write",
		status: "interrupted",
		summary: WAITING_INPUT_SUMMARY,
		error: RUN_WAITING_INPUT,
		data: { may_have_run: true, execution_id: "e-1", steps: [], shuffle_waiting: true },
		can_settle: true,
		settle_outcomes: ["skip"],
		can_check_shuffle: true,
		...over
	}
}

function render(result: PlaybookNodeRun, c: Record<string, unknown> = {}, risk = "write") {
	return mount(RecoveryCard, { props: { nodeId: "w", result, risk }, global: { provide: { [BuilderKey]: c } } })
}
function buttons(w: ReturnType<typeof render>): string[] {
	return w.findAll(".rb-recovery-actions button").map(b => b.text().trim())
}

describe("the recovery card of a block waiting at a User Input step (SB-15D)", () => {
	it("shows the wait as an icon and a word, the hint, Skip and Check in Shuffle, never Re-run", () => {
		const w = render(waitingRow({ settle_outcomes: ["rerun", "skip"] }), { runStatus: ref({ status: "interrupted", dry_run: false }) })
		const head = w.find(".rb-recovery-head")
		expect(head.find("[data-icon]").attributes("data-icon")).toBe("carbon:help-filled")
		expect(head.text()).toContain("Waiting for User Input in Shuffle")
		expect(w.text()).toContain("Answer it in Shuffle, then use Check in Shuffle.")
		expect(buttons(w)).toEqual(["Skip", SHUFFLE_CHECK_LABEL])
		expect(w.text()).not.toContain("timed out")
		expect(w.text()).not.toContain("may have run")
		expect(w.find(".rb-recovery").attributes("data-waiting")).toBe("true")
	})

	it("without the check offered, says to answer it in Shuffle and offers Skip alone", () => {
		const w = render(waitingRow({ can_check_shuffle: false }))
		expect(w.text()).toContain("Answer it in Shuffle.")
		expect(w.text()).not.toContain("then use Check in Shuffle")
		expect(buttons(w)).toEqual(["Skip"])
	})

	it("a waiting change reads the same, with no change-lock note", () => {
		const w = render(waitingRow({ node_type: "shuffle_workflow_change" }), {}, "change")
		expect(w.find(".rb-recovery-head").text()).toContain("Waiting for User Input in Shuffle")
		expect(w.text()).not.toContain("change lock")
		expect(buttons(w)).toEqual(["Skip", SHUFFLE_CHECK_LABEL])
	})

	it("keeps the still-waiting answer of a check as an info note, and the button", () => {
		const note: ShuffleCheckNote = { runId: "r1", status: "interrupted", attempt: 0, error: RUN_WAITING_INPUT, settled: false, text: OUTCOME_STILL_WAITING, tone: "info" }
		const w = render(waitingRow(), { shuffleCheckNote: () => note, deciding: ref(null) })
		const shown = w.find(".rb-recovery-check")
		expect(shown.text()).toBe(OUTCOME_STILL_WAITING)
		expect(shown.classes()).toContain("tone-info")
		expect(buttons(w)).toContain(SHUFFLE_CHECK_LABEL)
	})

	it("a block whose check settled it is no longer waiting", () => {
		const w = render(waitingRow({ data: { may_have_run: true, shuffle_waiting: true, shuffle_outcome: { shuffle_status: "FINISHED" } } }))
		expect(w.find(".rb-recovery-head").text()).not.toContain("Waiting for User Input")
	})
})
