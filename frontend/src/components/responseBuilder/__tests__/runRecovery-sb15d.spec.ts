/**
 * SB-15D: the recovery card and the interrupted-run banner for a Shuffle write or change parked at a User Input step.
 * The card reads "Waiting for User Input in Shuffle", says to answer it in Shuffle then use Check in Shuffle (when
 * offered), offers Skip and the check but never Re-run (whatever a stale answer lists), and none of the lock or for-each
 * notes. The banner lists the waiting blocks apart and never says a block timed out because of them.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { INTERRUPTED_TEXT, interruptedBanner, recoveryCardView } from "../runRecovery"
import {
	RUN_WAITING_INPUT,
	WAITING_BANNER_REASON,
	WAITING_CARD_DETAIL,
	WAITING_INPUT_SUMMARY,
	WAITING_RUN_DETAIL,
	WAITING_RUN_HEADLINE
} from "../shuffleWaiting"

const WAITING = { may_have_run: true, execution_id: "e-1", steps: [], shuffle_waiting: true }

function waitingRow(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "w",
		node_type: "shuffle_workflow_write",
		status: "interrupted",
		summary: WAITING_INPUT_SUMMARY,
		error: RUN_WAITING_INPUT,
		data: WAITING,
		can_settle: true,
		settle_outcomes: ["skip"],
		can_check_shuffle: true,
		...over
	}
}

const label = (id: string) => `Block ${id}`

describe("recoveryCardView: a block waiting at a User Input step (SB-15D)", () => {
	it("reads as waiting, says to answer then check, offers Skip and the check, never Re-run", () => {
		const v = recoveryCardView(waitingRow({ settle_outcomes: ["rerun", "skip"] }), { risk: "write", runStatus: "interrupted" })
		expect(v.show).toBe(true)
		expect(v.waiting).toBe(true)
		expect(v.headline).toBe("Waiting for User Input in Shuffle")
		expect(v.cause).toBe("Answer it in Shuffle, then use Check in Shuffle.")
		expect(v.detail).toBe(WAITING_CARD_DETAIL)
		expect(v.rerun).toBe(false)
		expect(v.skip).toBe(true)
		expect(v.checkShuffle).toBe(true)
		expect(v.note).toBe("")
		const all = [v.headline, v.cause, v.detail, v.note].join(" ")
		expect(all).not.toContain("timed out")
		expect(all).not.toContain("Outcome unknown")
	})

	it("without Check in Shuffle offered it says to answer it in Shuffle only", () => {
		const v = recoveryCardView(waitingRow({ can_check_shuffle: false }), { risk: "write", runStatus: "interrupted" })
		expect(v.cause).toBe("Answer it in Shuffle.")
		expect(v.checkShuffle).toBe(false)
	})

	it("a waiting change gets no change-lock note, a waiting write no for-each note", () => {
		const change = recoveryCardView(waitingRow({ node_type: "shuffle_workflow_change" }), { risk: "change", runStatus: "interrupted" })
		expect(change.note).not.toContain("change lock")
		expect(change.headline).toBe("Waiting for User Input in Shuffle")
		const write = recoveryCardView(waitingRow(), { risk: "write", runStatus: "interrupted" })
		expect(write.note).not.toContain("for-each")
	})

	it("a caller who can't settle is told who can skip it", () => {
		const v = recoveryCardView(waitingRow({ can_settle: false }), { risk: "write", runStatus: "interrupted" })
		expect(v.skip).toBe(false)
		expect(v.note).toContain("can skip it")
	})

	it("a dry run or a settled block is not waiting", () => {
		expect(recoveryCardView(waitingRow(), { risk: "write", dryRun: true }).waiting).toBe(false)
		const settled = recoveryCardView(waitingRow({ data: { ...WAITING, shuffle_outcome: { shuffle_status: "FINISHED" } } }), { risk: "write" })
		expect(settled.waiting).toBe(false)
	})
})

describe("interruptedBanner with waiting blocks (SB-15D)", () => {
	const base = {
		status: "interrupted" as const,
		can_resume: false,
		interrupted_by: "timeout",
		waiting_for_lock: {},
		still_finishing: [] as string[],
		dry_run: false
	}

	it("a run that only waits reads Waiting for a User Input answer in Shuffle, never timed out", () => {
		const b = interruptedBanner({ ...base, needs_settle: ["w"], nodes: [waitingRow()] }, label)
		expect(b?.headline).toBe(WAITING_RUN_HEADLINE)
		expect(b?.detail).toBe(WAITING_RUN_DETAIL)
		expect(b?.reasons).toEqual([{ text: WAITING_BANNER_REASON, blocks: [{ id: "w", label: "Block w" }] }])
		const all = JSON.stringify(b)
		expect(all).not.toContain("timed out")
		expect(all).not.toContain("May have run")
	})

	it("beside a restarted block the headline is the restart's, the waiting block still listed apart", () => {
		const restarted: PlaybookNodeRun = { node_id: "r", node_type: "virustotal_ioc", status: "interrupted", summary: "", data: { restarted: true } }
		const b = interruptedBanner({ ...base, interrupted_by: "both", needs_settle: ["w"], nodes: [waitingRow(), restarted] }, label)
		expect(b?.headline).toBe(INTERRUPTED_TEXT.restart)
		expect(b?.reasons[0]).toEqual({ text: WAITING_BANNER_REASON, blocks: [{ id: "w", label: "Block w" }] })
	})

	it("beside a write that may have run, that write keeps its own reason", () => {
		const other: PlaybookNodeRun = { node_id: "c", node_type: "alert_comment", status: "interrupted", summary: "", data: { may_have_run: true } }
		const b = interruptedBanner({ ...base, needs_settle: ["c", "w"], nodes: [waitingRow(), other] }, label)
		expect(b?.headline).toBe(INTERRUPTED_TEXT.timeout)
		expect(b?.reasons.map(r => r.blocks.map(x => x.id))).toEqual([["w"], ["c"]])
		expect(b?.reasons[1].text).toContain("May have run")
	})

	it("without nodes it is as before", () => {
		const b = interruptedBanner({ ...base, needs_settle: ["w"] }, label)
		expect(b?.headline).toBe(INTERRUPTED_TEXT.timeout)
		expect(b?.reasons[0].text).toContain("May have run")
	})
})
