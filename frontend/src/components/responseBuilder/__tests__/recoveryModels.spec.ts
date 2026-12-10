/**
 * D34's touches on the shared run models: an interrupted block's status word follows its `may_have_run`, a re-run
 * block shows its attempt, an interrupted run keeps being read while a block finishes in the background (bounded),
 * an interrupted inner block carries a card, and a re-queued change's approval card says an attempt may have run.
 */
import type { InnerRun } from "../subplaybookRuns"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { requeuedNote } from "../approvalCard"
import { attemptText, statusView } from "../blockView"
import { MAX_FINISHING_POLLS, pollVerdict } from "../runState"
import { innerPath, innerRows, isExitJoin, outerBlockId } from "../subplaybookRuns"

type Status = PlaybookNodeRun["status"]
function nr(node_id: string, status: Status, over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id, node_type: "alert_comment", status, summary: "", ...over }
}

describe("statusView with the block's data", () => {
	it("an interrupted block that may have run says so; otherwise plain Interrupted", () => {
		const v = statusView("interrupted", { may_have_run: true })
		expect(v.word).toBe("Interrupted — may have run")
		expect(v.tone).toBe("warning")
		for (const d of [{}, null, undefined, [], { may_have_run: "true" }]) expect(statusView("interrupted", d).word).toBe("Interrupted")
		expect(statusView("interrupted").word).toBe("Interrupted")
		expect(statusView("ok", { may_have_run: true }).word).toBe("OK")
	})

	it("attemptText counts only a positive whole number", () => {
		expect(attemptText(0)).toBe("")
		expect(attemptText(null)).toBe("")
		expect(attemptText("1")).toBe("")
		expect(attemptText(1.5)).toBe("")
		expect(attemptText(1)).toBe("Re-run attempt 1")
		expect(attemptText(2)).toBe("Re-run attempt 2")
	})
})

describe("pollVerdict on an interrupted run", () => {
	const st = (nodes: PlaybookNodeRun[]) => ({ status: "interrupted" as const, nodes, in_flight: 0 })
	it("keeps reading while a block is still finishing, at most MAX_FINISHING_POLLS times", () => {
		const finishing = st([nr("c1", "interrupted", { still_finishing: true })])
		expect(pollVerdict(finishing, 0)).toBe("settle")
		expect(pollVerdict(finishing, MAX_FINISHING_POLLS - 1)).toBe("settle")
		expect(pollVerdict(finishing, MAX_FINISHING_POLLS)).toBe("stop")
	})
	it("stops once nothing finishes in the background; a cancelled run polls while an action is in flight", () => {
		expect(pollVerdict(st([nr("c1", "interrupted")]), 0)).toBe("stop")
		expect(pollVerdict({ status: "cancelled", nodes: [], in_flight: 0 }, 0)).toBe("stop")
		expect(pollVerdict({ status: "cancelled", nodes: [], in_flight: 1 }, 0)).toBe("poll")
	})
})

describe("innerRows: an interrupted inner block carries a card", () => {
	function ir(run: PlaybookNodeRun): InnerRun {
		return { run, blockId: outerBlockId(run.node_id) ?? run.node_id, path: innerPath(run.node_id), synthetic: isExitJoin(run), deferred: false }
	}
	it("sorts with the card rows, not the attention rows", () => {
		const rows = innerRows([ir(nr("sub/ok", "ok")), ir(nr("sub/err", "error")), ir(nr("sub/w", "interrupted"))], {
			typeLabels: {},
			riskOf: () => "write",
			names: {}
		})
		const w = rows.find(r => r.nodeId === "sub/w")
		expect(w?.hasCard).toBe(true)
		expect(w?.attention).toBe(false)
		expect(rows[0].nodeId).toBe("sub/w")
	})
})

describe("requeuedNote", () => {
	it("names the earlier approver and when", () => {
		const note = requeuedNote({
			status: "awaiting_approval",
			data: { requeued: { previous_decided_by: "alice", previous_decided_at: "2026-11-23T09:00:00", attempt: 1 } }
		})
		expect(note).toMatch(
			/^Fresh approval needed: an earlier attempt was interrupted and may have run \(approved by alice at \d{4}-\d{2}-\d{2} [\d:.]+\)\. Check the host before approving it again\.$/
		)
	})
	it("leaves out who when the server recorded nobody", () => {
		expect(requeuedNote({ status: "awaiting_approval", data: { requeued: { previous_decided_by: null } } })).toBe(
			"Fresh approval needed: an earlier attempt was interrupted and may have run. Check the host before approving it again."
		)
	})
	it("is empty without data.requeued or when not awaiting approval", () => {
		expect(requeuedNote({ status: "awaiting_approval", data: {} })).toBe("")
		expect(requeuedNote({ status: "running", data: { requeued: {} } })).toBe("")
		expect(requeuedNote(null)).toBe("")
	})
})
