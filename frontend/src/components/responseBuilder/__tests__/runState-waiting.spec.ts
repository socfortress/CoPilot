/**
 * CF-D1 (pure): when the open run waits on a person (an approval or an answer) and how its banner reads. The builder
 * reads such a run again every WAITING_POLL_MS while the tab is visible; nothing is decided by it.
 */
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { pollVerdict, WAITING_POLL_MS, waitingBanner, waitingOnPerson } from "../runState"

function node(status: PlaybookNodeRun["status"], id = "q1"): PlaybookNodeRun {
	return { node_id: id, node_type: "velociraptor_quarantine", status, summary: "" }
}
function st(status: PlaybookRunStatusResponse["status"], nodes: PlaybookNodeRun[], runId = "r1") {
	return { run_id: runId, status, nodes }
}

describe("waitingOnPerson", () => {
	it("is true only for an awaiting run with a block awaiting an approval or an answer", () => {
		expect(waitingOnPerson(st("awaiting_approval", [node("awaiting_approval")]))).toBe(true)
		expect(waitingOnPerson(st("awaiting_approval", [node("awaiting_prompt")]))).toBe(true)
		// a deny resuming in the background: nothing open
		expect(waitingOnPerson(st("awaiting_approval", [node("denied"), node("ok", "c1")]))).toBe(false)
		for (const s of ["running", "completed", "failed", "cancelled", "interrupted"] as const) {
			expect(waitingOnPerson(st(s, [node("awaiting_approval")]))).toBe(false)
		}
		expect(waitingOnPerson(null)).toBe(false)
		expect(waitingOnPerson(undefined)).toBe(false)
	})

	it("such a run still stops the fast poll (the slow one is separate)", () => {
		expect(pollVerdict({ ...st("awaiting_approval", [node("awaiting_approval")]), in_flight: 0 }, 0)).toBe("stop")
		expect(WAITING_POLL_MS).toBe(30_000)
	})
})

describe("waitingBanner", () => {
	it("says approval while an approval is open, an answer when only prompts are", () => {
		expect(waitingBanner(st("awaiting_approval", [node("awaiting_approval")]), "r1")?.title).toBe("Waiting for approval")
		expect(waitingBanner(st("awaiting_approval", [node("awaiting_approval"), node("awaiting_prompt", "p1")]), "r1")?.title).toBe(
			"Waiting for approval"
		)
		expect(waitingBanner(st("awaiting_approval", [node("awaiting_prompt", "p1")]), "r1")?.title).toBe("Waiting for an answer")
		expect(waitingBanner(st("awaiting_approval", [node("awaiting_approval")]), "r1")?.detail).toBe(
			"Someone may decide from their own session. This view reads the run again every 30 seconds while this tab is in view, and at once when you come back to it."
		)
	})

	it("is null for another run, no run, or a run that no longer waits", () => {
		expect(waitingBanner(st("awaiting_approval", [node("awaiting_approval")], "r2"), "r1")).toBeNull()
		expect(waitingBanner(st("awaiting_approval", [node("awaiting_approval")]), null)).toBeNull()
		expect(waitingBanner(null, "r1")).toBeNull()
		expect(waitingBanner(st("completed", [node("ok")]), "r1")).toBeNull()
		expect(waitingBanner(st("awaiting_approval", [node("denied")]), "r1")).toBeNull()
	})
})
