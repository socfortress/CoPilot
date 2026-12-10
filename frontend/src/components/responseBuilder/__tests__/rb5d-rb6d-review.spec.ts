/**
 * RB-5D / RB-6D, the review's cases: the End card mounted on a failed run says why; a run waiting only on prompts whose
 * endpoint mode changed never says "someone may decide" (the server refuses every answer), in its banner or its toast;
 * the recovery card on a finished run never words what Re-run, Re-queue or Resume would do, and a Shuffle block on a
 * failed run is worded as the internal error it was.
 */
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { MODE_CHANGED_TITLE } from "../approvalCard"
import { ENGINE_FAILED_SUMMARY, MODE_CHANGED_SKIP_SUMMARY } from "../blockView"
import { runOutcomeText } from "../graphView"
import { recoveryCardView } from "../runRecovery"
import { MODE_CHANGED_WAIT_DETAIL, promptsBlockedByMode, runDoneView, waitingBanner } from "../runState"
import TerminalNode from "../TerminalNode.vue"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String }, setup: () => () => h("span", { class: "handle-stub" }) }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => vi.stubGlobal("ResizeObserver", NoResize))
afterAll(() => vi.unstubAllGlobals())

const MODE = "This run was launched with live endpoint actions, and endpoint actions are simulated now. Re-launch the playbook to act."

function nr(node_id: string, node_type: string, status: PlaybookNodeRun["status"], over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id, node_type, status, summary: "", ...over }
}
function run(status: PlaybookRunStatusResponse["status"], nodes: PlaybookNodeRun[], over: Partial<PlaybookRunStatusResponse> = {}): PlaybookRunStatusResponse {
	return { success: true, run_id: "r1", status, dry_run: false, mode: "live", simulated: false, node_count: nodes.length, ok_count: 0, nodes, ...over }
}
function endCard(status: string, nodes: PlaybookNodeRun[]) {
	const outcome = runOutcomeText(status, false, nodes.filter(n => n.status === "ok").length, nodes.length, nodes)
	return mount(TerminalNode, { props: { id: "__end__", data: { kind: "end" }, view: { kind: "end", phase: "outcome", chips: [], progress: null, outcome } } })
}

describe("the End card mounted (RB-5D / RB-6D)", () => {
	it("a failed run says the engine's fixed reason, in the error tone", () => {
		const w = endCard("failed", [nr("a", "format", "ok"), nr("b", "format", "cancelled", { summary: ENGINE_FAILED_SUMMARY })])
		const o = w.find(".tn-outcome")
		expect(o.text()).toContain(ENGINE_FAILED_SUMMARY)
		expect(o.classes()).toContain("tone-error")
		expect(o.find(".icon-stub").exists()).toBe(true)
	})

	it("a live run whose waiting blocks were skipped for a changed mode reads stopped, in the warning tone, never Completed", () => {
		const w = endCard("completed", [nr("a", "format", "ok"), nr("q", "velociraptor_quarantine", "skipped", { summary: MODE_CHANGED_SKIP_SUMMARY })])
		const o = w.find(".tn-outcome")
		expect(o.text()).toContain("stopped: endpoint mode changed")
		expect(o.classes()).toContain("tone-warning")
		expect(o.text()).not.toMatch(/^Run completed/)
	})
})

describe("a run waiting only on prompts whose endpoint mode changed (RB-6D)", () => {
	const promptOnly = (over: Partial<PlaybookRunStatusResponse> = {}) =>
		run("awaiting_approval", [nr("p1", "prompt", "awaiting_prompt"), nr("after", "format", "pending")], over)

	it("the banner says nobody can answer and how to close it, never 'someone may decide'", () => {
		const m = waitingBanner(promptOnly({ mode_changed: MODE }), "r1")
		expect(m).toEqual({ title: MODE_CHANGED_TITLE, detail: MODE_CHANGED_WAIT_DETAIL })
		expect(m?.detail).not.toContain("Someone may decide")
		expect(promptsBlockedByMode(promptOnly({ mode_changed: MODE }))).toBe(true)
	})

	it("without a changed mode, or with an approval still open (Deny and Withdraw still work), the usual banner stays", () => {
		expect(waitingBanner(promptOnly({ mode_changed: null }), "r1")?.title).toBe("Waiting for an answer")
		expect(waitingBanner(promptOnly({ mode_changed: "  " }), "r1")?.title).toBe("Waiting for an answer")
		const mixed = run("awaiting_approval", [nr("p1", "prompt", "awaiting_prompt"), nr("q", "velociraptor_quarantine", "awaiting_approval")], { mode_changed: MODE })
		expect(waitingBanner(mixed, "r1")?.title).toBe("Waiting for approval")
		expect(promptsBlockedByMode(mixed)).toBe(false)
	})

	it("the end-of-live toast says the prompt can't be answered, in the warning tone, never 'select the question block'", () => {
		const v = runDoneView(promptOnly({ mode_changed: MODE }))
		expect(v.type).toBe("warning")
		expect(v.text).toContain("can't be answered (endpoint mode changed) — cancel the run to close it")
		expect(v.text).not.toContain("select the question block")
		expect(runDoneView(promptOnly()).text).toContain("select the question block to answer it")
	})
})

describe("the recovery card on a finished run (RB-5D)", () => {
	const crashed = (risk: string, over: Partial<PlaybookNodeRun> = {}) =>
		recoveryCardView(nr("x", risk === "change" ? "velociraptor_quarantine" : "alert_comment", "interrupted", {
			data: { may_have_run: true, engine_error: true },
			can_settle: false,
			settle_outcomes: [],
			...over
		}), { risk, runStatus: "failed" })

	it("a change the engine crashed on: no Re-queue or Resume wording, only a check-it-yourself line", () => {
		const v = crashed("change")
		expect(v.rerun || v.skip).toBe(false)
		expect(v.cause).toBe("CoPilot hit an internal error while it ran.")
		expect(v.detail).not.toMatch(/Re-queue|Resum|Re-run/)
		expect(v.detail).toContain("Check whether it changed the endpoint")
		expect(v.note).toContain("CoPilot hit an internal error")
		expect(v.note).not.toContain("This run is failed")
	})

	it("a write the engine crashed on: no Re-run wording", () => {
		const v = crashed("write")
		expect(v.detail).not.toMatch(/Re-run|Resum/)
		expect(v.detail).toContain("Check whether it took effect")
	})

	it("a cancelled or completed run's card no longer offers Re-run wording either; an interrupted run's still does", () => {
		for (const runStatus of ["cancelled", "completed"]) {
			const v = recoveryCardView(nr("c1", "alert_comment", "interrupted", { data: { may_have_run: true, restarted: true } }), { risk: "write", runStatus })
			expect(v.detail, runStatus).not.toContain("Re-run")
			expect(v.note, runStatus).toBe(`This run is ${runStatus}, so this block can't be re-run or skipped here. Check its target yourself.`)
		}
		const open = recoveryCardView(nr("c1", "alert_comment", "interrupted", { data: { may_have_run: true, restarted: true } }), { risk: "write", runStatus: "interrupted" })
		expect(open.detail).toContain("Re-run may repeat it")
	})

	it("a Shuffle block with Check in Shuffle on a failed run is worded as the internal error, never 'This run is failed'", () => {
		const v = recoveryCardView(nr("s1", "shuffle_app_action", "interrupted", { data: { may_have_run: true, engine_error: true }, can_check_shuffle: true }), {
			risk: "write",
			runStatus: "failed"
		})
		expect(v.checkShuffle).toBe(true)
		expect(v.note).toBe(
			"This run stopped because CoPilot hit an internal error, so this block can't be re-run or skipped here. Check in Shuffle can still settle it from Shuffle's record."
		)
		expect(v.note).not.toContain("This run is failed")
		const cancelled = recoveryCardView(nr("s1", "shuffle_app_action", "interrupted", { data: { may_have_run: true }, can_check_shuffle: true }), {
			risk: "write",
			runStatus: "cancelled"
		})
		expect(cancelled.note).toBe("This run is cancelled, so this block can't be re-run or skipped here. Check in Shuffle can still settle it from Shuffle's record.")
	})
})
