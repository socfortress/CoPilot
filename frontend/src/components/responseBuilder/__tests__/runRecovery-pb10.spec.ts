/**
 * PB-10: the interrupted-run banner and the recovery card name the two new causes truthfully: an approved action whose
 * result couldn't be saved (`unrecorded`), and a resume after a decision that was lost (its skips read
 * LOST_RESUME_SKIP_SUMMARY): never "a backend restart" or "a block timed out" for either.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { INTERRUPTED_TEXT, interruptedBanner, interruptedHeadline, LOST_RESUME_SKIP_SUMMARY, recoveryCardView } from "../runRecovery"

const WAITING = { may_have_run: true, execution_id: "e-1", steps: [], shuffle_waiting: true }
const waiting: PlaybookNodeRun = { node_id: "w", node_type: "shuffle_workflow_write", status: "interrupted", summary: "", data: WAITING }
const unrecorded: PlaybookNodeRun = {
	node_id: "c",
	node_type: "velociraptor_quarantine",
	status: "interrupted",
	summary: "",
	data: { may_have_run: true, unrecorded: true, pending_inputs: { hostname: "h1" } },
	can_settle: true,
	settle_outcomes: ["rerun", "skip"]
}
const lostSkip: PlaybookNodeRun = { node_id: "t", node_type: "alert_comment", status: "skipped", summary: LOST_RESUME_SKIP_SUMMARY }
const label = (id: string) => `Block ${id}`
const base = { status: "interrupted" as const, can_resume: true, dry_run: false, needs_settle: [], waiting_for_lock: {}, still_finishing: [] }

describe("interrupted run causes (PB-10)", () => {
	it("words the server's 'unrecorded' and 'other' without naming a restart or a timeout", () => {
		expect(interruptedHeadline("unrecorded")).toBe(INTERRUPTED_TEXT.unrecorded)
		expect(INTERRUPTED_TEXT.unrecorded).toBe("This run was interrupted: an approved action ran but its result couldn't be saved")
		expect(interruptedHeadline("other")).toBe("This run was interrupted")
		for (const text of [interruptedHeadline("unrecorded"), interruptedHeadline("other")]) {
			expect(text).not.toContain("restart")
			expect(text).not.toContain("timed out")
		}
	})

	it("beside a block waiting in Shuffle, reads the cause from the other rows as the server does", () => {
		const a = interruptedBanner({ ...base, interrupted_by: "timeout", nodes: [waiting, unrecorded] }, label)
		expect(a?.headline).toBe(INTERRUPTED_TEXT.unrecorded)
		const timedOut: PlaybookNodeRun = { node_id: "x", node_type: "alert_comment", status: "interrupted", summary: "", data: { timed_out: true } }
		const b = interruptedBanner({ ...base, interrupted_by: "timeout", nodes: [waiting, lostSkip, timedOut] }, label)
		expect(b?.headline).toBe(INTERRUPTED_TEXT.other)
		const c = interruptedBanner({ ...base, interrupted_by: "timeout", nodes: [waiting, unrecorded, lostSkip] }, label)
		expect(c?.headline).toBe(INTERRUPTED_TEXT.unrecorded)
	})

	it("the block's card says it ran as approved and its result wasn't saved", () => {
		const v = recoveryCardView(unrecorded, { risk: "change", runStatus: "interrupted" })
		expect(v.headline).toBe("Outcome unknown — it may have changed the endpoint")
		expect(v.cause).toBe("It ran as approved, but CoPilot couldn't save its result.")
		expect(v.skip).toBe(true)
	})
})
