/**
 * RB-5D / RB-6D: how a run that ended badly reads, in the one run-status vocabulary. A failed run (the engine hit an
 * internal error) shows the server's fixed reason; a live run that completed with blocks a resume skipped for a
 * changed endpoint mode reads "Stopped: endpoint mode changed" (warning, icon + word), never a plain Completed; a
 * block the engine crashed on while it ran reads "may have run". Pure; nothing mounted.
 */
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	ENGINE_FAILED_REASON,
	ENGINE_FAILED_SUMMARY,
	MODE_CHANGED_SKIP_SUMMARY,
	MODE_CHANGED_STOP_REASON,
	MODE_CHANGED_STOP_VIEW,
	runEndNotice,
	runStatusView,
	statusView,
	stoppedForModeChange
} from "../blockView"
import { runOutcomeText } from "../graphView"
import { recoveryCardView } from "../runRecovery"
import { runDoneView } from "../runState"

function node(node_id: string, status: PlaybookNodeRun["status"], over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id, node_type: "format", status, summary: "", ...over }
}
function run(status: PlaybookRunStatusResponse["status"], nodes: PlaybookNodeRun[], over: Partial<PlaybookRunStatusResponse> = {}): PlaybookRunStatusResponse {
	return { success: true, run_id: "r1", status, dry_run: false, mode: "live", simulated: false, node_count: nodes.length, ok_count: 0, nodes, ...over }
}
function modeSkipped(): PlaybookNodeRun[] {
	return [
		node("a", "ok"),
		node("b", "ok"),
		node("q", "skipped", { node_type: "velociraptor_quarantine", summary: MODE_CHANGED_SKIP_SUMMARY }),
		node("c", "skipped", { summary: MODE_CHANGED_SKIP_SUMMARY })
	]
}

describe("rb-5D a failed run's fixed reason", () => {
	it("runEndNotice: a failed run (live or dry) reads Failed in the error tone with the engine's reason", () => {
		for (const dry of [false, true]) {
			const n = runEndNotice(run("failed", [node("a", "cancelled", { summary: ENGINE_FAILED_SUMMARY })], { dry_run: dry }))
			expect(n).not.toBeNull()
			expect(n?.view.word).toBe("Failed")
			expect(n?.view.tone).toBe("error")
			expect(n?.view.icon).toBeTruthy()
			expect(n?.reason.startsWith(ENGINE_FAILED_SUMMARY)).toBe(true)
			expect(n?.reason).toBe(ENGINE_FAILED_REASON)
		}
	})

	it("the End card's outcome says why a run failed", () => {
		expect(runOutcomeText("failed", false, 0, 3).text).toBe("Run failed. The run stopped: CoPilot hit an internal error")
		expect(runOutcomeText("failed", false, 0, 3).tone).toBe("error")
	})

	it("a block the engine crashed on while it ran reads 'may have run'", () => {
		expect(statusView("interrupted", { engine_error: true }).word).toBe("Interrupted — may have run")
		expect(statusView("interrupted", { engine_error: true, may_have_run: true }).word).toBe("Interrupted — may have run")
		expect(statusView("interrupted", { engine_error: false }).word).toBe("Interrupted")
		expect(statusView("cancelled", { engine_error: true }).word).toBe("Cancelled")
	})

	it("the recovery card names the internal error, keeps 'may have run', and offers nothing on a failed run", () => {
		const r = node("w", "interrupted", {
			node_type: "alert_comment",
			summary: ENGINE_FAILED_SUMMARY,
			data: { may_have_run: true, engine_error: true },
			can_settle: false,
			settle_outcomes: []
		})
		const v = recoveryCardView(r, { risk: "write", runStatus: "failed" })
		expect(v.cause).toBe("CoPilot hit an internal error while it ran.")
		expect(v.headline).toBe("Outcome unknown — it may have run")
		expect(v.rerun).toBe(false)
		expect(v.skip).toBe(false)
		expect(v.note).toBe(
			"This run stopped because CoPilot hit an internal error, so this block can't be re-run or skipped here. Check its target yourself."
		)
		expect(v.note).not.toContain("This run is failed")
	})
})

describe("rb-6D a run stopped by a changed endpoint mode", () => {
	it("stoppedForModeChange finds only a skipped row with the mode-change summary", () => {
		expect(stoppedForModeChange(modeSkipped())).toBe(true)
		expect(stoppedForModeChange([node("a", "skipped", { summary: "Not taken" })])).toBe(false)
		expect(stoppedForModeChange([node("a", "ok", { summary: MODE_CHANGED_SKIP_SUMMARY })])).toBe(false)
		expect(stoppedForModeChange(null)).toBe(false)
	})

	it("runEndNotice: a live completed run with such a skip reads the warning stop view and its reason", () => {
		const n = runEndNotice(run("completed", modeSkipped()))
		expect(n?.view).toEqual(MODE_CHANGED_STOP_VIEW)
		expect(n?.view.word).toBe("Stopped: endpoint mode changed")
		expect(n?.view.tone).toBe("warning")
		expect(n?.view.icon).toBeTruthy()
		expect(n?.reason).toBe(MODE_CHANGED_STOP_REASON)
	})

	it("runEndNotice is null for a dry run, an ordinary skip, a clean run and an open run", () => {
		expect(runEndNotice(run("completed", modeSkipped(), { dry_run: true }))).toBeNull()
		expect(runEndNotice(run("completed", [node("a", "ok"), node("b", "skipped", { summary: "Not taken" })]))).toBeNull()
		expect(runEndNotice(run("completed", [node("a", "ok")]))).toBeNull()
		for (const s of ["running", "awaiting_approval", "interrupted", "cancelled"] as const) expect(runEndNotice(run(s, modeSkipped()))).toBeNull()
		expect(runEndNotice(null)).toBeNull()
	})

	it("runStatusView reads the stop view instead of Completed, and leaves a run without the marker alone", () => {
		expect(runStatusView("completed", { nodes: modeSkipped() })).toEqual(MODE_CHANGED_STOP_VIEW)
		expect(runStatusView("completed", { nodes: [node("a", "ok")] }).word).toBe("Completed")
		expect(runStatusView("completed", { nodes: [node("a", "ok")] }).tone).toBe("success")
		expect(runStatusView("completed", { dryRun: true, nodes: modeSkipped() }).word).toBe("Dry run finished")
	})

	it("the End card and the run-end toast say it stopped, in the warning tone", () => {
		const o = runOutcomeText("completed", false, 2, 4, modeSkipped())
		expect(o.text).toBe("Run stopped: endpoint mode changed — 2 of 4 succeeded")
		expect(o.tone).toBe("warning")
		expect(o.icon).toBe(MODE_CHANGED_STOP_VIEW.icon)
		const t = runDoneView(run("completed", modeSkipped()))
		expect(t.type).toBe("warning")
		expect(t.text.startsWith("Run stopped: endpoint mode changed")).toBe(true)
		expect(runDoneView(run("completed", [node("a", "ok")])).text.startsWith("Run completed")).toBe(true)
	})
})
