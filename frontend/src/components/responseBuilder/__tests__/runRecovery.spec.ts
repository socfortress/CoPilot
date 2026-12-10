/**
 * D33/D34 models (R17, R18): what the cancel confirmation says stops, the interrupted-run banner, the recovery card an
 * interrupted block carries and the confirmation Re-run / Skip asks for. Buttons come only from the server's flags.
 */
import type { PlaybookGraph, PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	cancelConfirm,
	cancelledToast,
	cancelPreview,
	DRY_RERUN_TEXT,
	INTERRUPTED_DETAIL,
	INTERRUPTED_DRY_DETAIL,
	interruptedBanner,
	interruptedHeadline,
	nextLockExpiry,
	recoveryCardView,
	recoveryKind,
	RESUME_NOT_OFFERED_TEXT,
	settleConfirm
} from "../runRecovery"

type Status = PlaybookNodeRun["status"]
function nr(node_id: string, node_type: string, status: Status, over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id, node_type, status, summary: "", ...over }
}
const RISK: Record<string, string> = {
	prompt: "prompt",
	format: "read",
	alert_comment: "write",
	copilot_action: "change",
	velociraptor_quarantine: "change",
	virustotal_ioc: "read",
	join: "read"
}
const riskOf = (t: string) => RISK[t] ?? null

function run(nodes: PlaybookNodeRun[], over: Partial<PlaybookRunStatusResponse> = {}): PlaybookRunStatusResponse {
	return { success: true, run_id: "r1", status: "awaiting_approval", dry_run: false, mode: "live", simulated: false, node_count: nodes.length, ok_count: 0, nodes, ...over }
}

function noEllipsisEnd(s: string) {
	expect(/(?:…|\.\.\.)\s*$/.test(s)).toBe(false)
}

describe("cancelPreview / cancelConfirm (D33)", () => {
	it("counts what won't run, what is stopped and what finishes; the synthetic exit join is never counted", () => {
		const st = run([
			nr("p", "prompt", "awaiting_prompt"),
			nr("after", "format", "pending"),
			nr("c", "format", "pending"),
			nr("sp/__exit", "join", "pending"),
			nr("vt", "virustotal_ioc", "running"),
			nr("act", "copilot_action", "running")
		])
		const p = cancelPreview(st, riskOf)
		expect(p).toMatchObject({ wontRun: 3, prompts: 1, pending: 2, approvals: 0, runningReads: 1, runningActions: 1 })
		const c = cancelConfirm(p)
		expect(c.title).toBe("Cancel this run?")
		expect(c.positiveText).toBe("Cancel run")
		expect(c.content).toContain("3 blocks won't run")
		expect(c.content).toContain("1 prompt")
		expect(c.content).toContain("is cancelled")
		expect(c.content).toContain("1 read still running is stopped")
		expect(c.content).toContain("1 action already running finishes and records its result")
		expect(c.content).toContain("A cancelled run can't be resumed.")
		for (const s of [c.title, c.content, c.positiveText, c.negativeText]) noEllipsisEnd(s)
	})

	it("plural actions finish and record their result; approvals and prompts are named together", () => {
		const st = run([
			nr("a1", "copilot_action", "awaiting_approval"),
			nr("p", "prompt", "awaiting_prompt"),
			nr("x", "alert_comment", "running"),
			nr("y", "copilot_action", "running")
		])
		const c = cancelConfirm(cancelPreview(st, riskOf))
		expect(c.content).toContain("2 blocks won't run; 1 pending approval and 1 prompt are cancelled.")
		expect(c.content).toContain("2 actions already running finish and record their result")
	})

	it("a skip only deferred behind the open prompt counts toward won't run", () => {
		const graph: PlaybookGraph = {
			nodes: [
				{ id: "p", type: "prompt", inputs: {} },
				{ id: "d", type: "format", inputs: { template: { node: "p", path: "answer" } } }
			],
			edges: [{ source: "p", target: "d" }]
		}
		const p = cancelPreview(run([nr("p", "prompt", "awaiting_prompt"), nr("d", "format", "skipped")], { graph }), riskOf)
		expect(p.deferred).toBe(1)
		expect(p.wontRun).toBe(2)
	})

	it("nothing pending reads 'No more blocks will start.'; interrupted blocks are said to stay", () => {
		const c = cancelConfirm(cancelPreview(run([nr("a", "format", "ok"), nr("w", "alert_comment", "interrupted")]), riskOf))
		expect(c.content).toContain("No more blocks will start.")
		expect(c.content).toContain("1 interrupted block stays as it is and can't be re-run or skipped after a cancel.")
		noEllipsisEnd(c.content)
	})
})

describe("interruptedBanner (D34)", () => {
	const LABELS: Record<string, string> = { "c1": "Comment on alert", "sub/w": "Note‮in sub" }
	const label = (id: string) => LABELS[id] ?? id

	it("is null for a run that isn't interrupted", () => {
		expect(interruptedBanner(run([], { status: "running" }), label)).toBeNull()
		expect(interruptedBanner(null, label)).toBeNull()
	})

	it("is worded by interrupted_by, an unknown value generically", () => {
		expect(interruptedHeadline("restart")).toBe("This run was interrupted by a backend restart")
		expect(interruptedHeadline("timeout")).toBe("This run was interrupted because a block timed out")
		expect(interruptedHeadline("both")).toBe("This run was interrupted by a backend restart and by a block that timed out")
		expect(interruptedHeadline("cosmic-ray")).toBe("This run was interrupted")
		expect(interruptedBanner(run([], { status: "interrupted", interrupted_by: "timeout", can_resume: true }), label)?.headline).toBe(
			"This run was interrupted because a block timed out"
		)
	})

	it("offers Resume only on can_resume, with no reasons needed", () => {
		const b = interruptedBanner(run([], { status: "interrupted", interrupted_by: "restart", can_resume: true }), label)
		expect(b?.canResume).toBe(true)
		expect(b?.blockedText).toBe("")
		expect(b?.reasons).toEqual([])
	})

	it("names the blocks that keep Resume away, by label, inner ids included, hidden characters marked", () => {
		const b = interruptedBanner(
			run([], {
				status: "interrupted",
				can_resume: false,
				needs_settle: ["c1", "sub/w"],
				waiting_for_lock: { q1: "2026-11-23T10:00:00Z", q2: null },
				still_finishing: ["vt"]
			}),
			label
		)
		expect(b?.canResume).toBe(false)
		expect(b?.blockedText).toBe("Resume isn't possible yet")
		const [settle, lock1, lock2, finishing] = b?.reasons ?? []
		expect(settle.text).toBe("May have run: Re-run or Skip these first")
		expect(settle.blocks).toEqual([
			{ id: "c1", label: "Comment on alert" },
			{ id: "sub/w", label: "Note⟨U+202E⟩in sub" }
		])
		expect(lock1.text).toMatch(/^Waits for its host's change lock until \d{4}-\d{2}-\d{2} /)
		expect(lock1.blocks).toEqual([{ id: "q1", label: "q1" }])
		expect(lock2.text).toContain("didn't answer")
		expect(finishing.text).toBe("Still finishing in the background")
	})

	it("with nothing to name and no Resume, says who may resume", () => {
		const b = interruptedBanner(run([], { status: "interrupted", can_resume: false }), label)
		expect(b?.reasons).toEqual([{ text: RESUME_NOT_OFFERED_TEXT, blocks: [] }])
	})
})

describe("recoveryCardView (D34)", () => {
	const write = (over: Partial<PlaybookNodeRun> = {}) =>
		nr("c1", "alert_comment", "interrupted", { data: { may_have_run: true, restarted: true }, can_settle: true, settle_outcomes: ["rerun", "skip"], ...over })

	it("offers exactly the outcomes the server lists for this caller", () => {
		const v = recoveryCardView(write(), { risk: "write", runStatus: "interrupted" })
		expect(v).toMatchObject({ show: true, kind: "write", rerun: true, skip: true, rerunLabel: "Re-run", note: "" })
		expect(v.headline).toBe("Outcome unknown — it may have run")
		expect(v.cause).toBe("The backend restarted while it ran.")
		expect(v.detail).toContain("Re-run may repeat it")
		const none = recoveryCardView(write({ can_settle: false }), { risk: "write", runStatus: "interrupted" })
		expect(none.rerun || none.skip).toBe(false)
		expect(none.note).toBe("Only the run's launcher, an admin or someone who can decide one of its blocks can re-run or skip it.")
		const odd = recoveryCardView(write({ settle_outcomes: ["explode", "skip"] }), { risk: "write", runStatus: "interrupted" })
		expect(odd.rerun).toBe(false)
		expect(odd.skip).toBe(true)
	})

	it("a for-each write that can only be skipped says why", () => {
		const v = recoveryCardView(write({ settle_outcomes: ["skip"] }), { risk: "write", runStatus: "interrupted" })
		expect(v.rerun).toBe(false)
		expect(v.note).toContain("A for-each write can only be skipped")
	})

	it("a held lock, a background finish and a finished run each say so", () => {
		expect(recoveryCardView(write({ lock_held_until: "2026-11-23T10:00:00Z" }), { risk: "change", runStatus: "interrupted" }).note).toMatch(
			/change lock from the interrupted attempt is held until \d{4}-/
		)
		expect(recoveryCardView(write({ still_finishing: true }), { risk: "write", runStatus: "interrupted" }).note).toBe(
			"Still finishing in the background; nothing can be done with it yet."
		)
		expect(recoveryCardView(write({ can_settle: false, settle_outcomes: [] }), { risk: "write", runStatus: "cancelled" }).note).toBe(
			"This run is cancelled, so this block can't be re-run or skipped here. Check its target yourself."
		)
	})

	it("a change re-queues for a fresh approval; an unknown risk is treated as a write", () => {
		const v = recoveryCardView(write({ node_type: "velociraptor_quarantine" }), { risk: "change", runStatus: "interrupted" })
		expect(v.rerunLabel).toBe("Re-queue for approval")
		expect(v.detail).toContain("fresh approval")
		expect(v.headline).toBe("Outcome unknown — it may have changed the endpoint")
		expect(recoveryKind(undefined)).toBe("write")
		expect(recoveryKind("mystery")).toBe("write")
		expect(recoveryKind("read")).toBe("read")
		expect(recoveryCardView(write(), { risk: null }).kind).toBe("write")
	})

	it("'may have run' only when the data says so; a dry run says nothing ran; a timeout names its limit", () => {
		expect(recoveryCardView(write({ data: { restarted: true } }), { risk: "read" }).headline).toBe("Interrupted before it finished")
		expect(recoveryCardView(write({ data: null }), { risk: "write" }).headline).toBe("Interrupted before it finished")
		expect(recoveryCardView(write(), { risk: "write", dryRun: true }).headline).toBe("Interrupted (dry run: nothing ran for real)")
		expect(recoveryCardView(write({ data: { may_have_run: true, timed_out: true, timeout_seconds: 120 } }), { risk: "write" }).cause).toBe(
			"It timed out after 120s."
		)
	})

	it("shows nothing for a block that isn't interrupted, and the attempt once re-run", () => {
		expect(recoveryCardView(nr("a", "format", "ok"), { risk: "read" }).show).toBe(false)
		expect(recoveryCardView(write({ attempt: 2 }), { risk: "write" }).attempt).toBe("Re-run attempt 2")
		expect(recoveryCardView(write({ attempt: 0 }), { risk: "write" }).attempt).toBe("")
	})
})

describe("settleConfirm (D34)", () => {
	it("a write's re-run warns it may repeat the side effect, and that nothing is retried by itself", () => {
		const c = settleConfirm({ outcome: "rerun", kind: "write", label: "Comment on alert" })
		expect(c.title).toBe("Run “Comment on alert” again?")
		expect(c.content).toContain("may repeat its side effect")
		expect(c.content).toContain("Nothing is retried automatically")
		expect(c.positiveText).toBe("Re-run")
		expect(settleConfirm({ outcome: "rerun", kind: "write", label: "x", dryRun: true }).content).toBe("It re-runs as a dry run; nothing changes on the endpoint.")
	})

	it("a change's re-run needs a fresh approval; a read only reads", () => {
		const c = settleConfirm({ outcome: "rerun", kind: "change", label: "Quarantine" })
		expect(c.content).toContain("fresh approval")
		expect(c.positiveText).toBe("Re-queue for approval")
		expect(settleConfirm({ outcome: "rerun", kind: "read", label: "VT" }).content).toBe("It only reads data.")
	})

	it("skip says it won't run again and its readers are skipped; settling on an interrupted run resumes the rest", () => {
		const c = settleConfirm({ outcome: "skip", kind: "write", label: "Note‮", runInterrupted: true })
		expect(c.title).toBe("Skip “Note⟨U+202E⟩”?")
		expect(c.content).toContain("won't run again")
		expect(c.content).toContain("blocks that read its result are skipped")
		expect(c.content.endsWith(" Settling it resumes the rest of the run.")).toBe(true)
		noEllipsisEnd(c.content)
	})
})

// Review fixes: the cancel dialog fails closed on an unknown risk, dry runs are worded as dry runs, a change whose lock
// couldn't be read says why Re-queue is missing, the banner's settle reason agrees with Resume, lock expiries are read.
describe("review fixes (D33/D34)", () => {
	it("a running block whose risk is unknown (catalogue not loaded) counts as an action that finishes, never a stopped read", () => {
		const st = run([nr("act", "copilot_action", "running"), nr("vt", "virustotal_ioc", "running")])
		const p = cancelPreview(st, () => null)
		expect(p).toMatchObject({ runningReads: 0, runningActions: 2 })
		const c = cancelConfirm(p)
		expect(c.content).toContain("2 actions already running finish and record their result")
		expect(c.content).not.toContain("read still running")
		const known = cancelPreview(run([nr("p", "prompt", "running"), nr("f", "format", "running"), nr("x", "mystery_type", "running")]), riskOf)
		expect(known).toMatchObject({ runningReads: 2, runningActions: 1 })
	})

	it("the cancel dialog's negative button reads \"Don't cancel\", and the toast names the blocks still running", () => {
		expect(cancelConfirm(cancelPreview(run([nr("p", "prompt", "awaiting_prompt")]), riskOf)).negativeText).toBe("Don't cancel")
		expect(cancelledToast(0)).toBe("Run cancelled")
		expect(cancelledToast(1)).toBe("Run cancelled — 1 block still running will finish and record its result")
		expect(cancelledToast(3)).toBe("Run cancelled — 3 blocks still running will finish and record their result")
		expect(cancelledToast(1)).not.toContain("approver")
	})

	it("a dry run's banner says Resume re-runs everything as a dry run", () => {
		const b = interruptedBanner(
			run([nr("c1", "alert_comment", "interrupted")], { status: "interrupted", dry_run: true, interrupted_by: "restart", can_resume: true }),
			id => id
		)
		expect(b?.detail).toBe(INTERRUPTED_DRY_DETAIL)
		expect(b?.detail).not.toContain("Re-run or Skip")
		const live = interruptedBanner(run([], { status: "interrupted", interrupted_by: "restart", can_resume: true }), id => id)
		expect(live?.detail).toBe(INTERRUPTED_DETAIL)
	})

	it("with Resume offered, the settle reason says Resume leaves those blocks; without it, they come first", () => {
		const offered = interruptedBanner(run([], { status: "interrupted", can_resume: true, needs_settle: ["c1"] }), () => "Comment on alert")
		expect(offered?.canResume).toBe(true)
		expect(offered?.reasons[0].text).toBe("May have run: Resume leaves these for you to Re-run or Skip")
		expect(offered?.reasons[0].text).not.toContain("first")
		const blocked = interruptedBanner(run([], { status: "interrupted", can_resume: false, needs_settle: ["c1"] }), () => "Comment on alert")
		expect(blocked?.reasons[0].text).toBe("May have run: Re-run or Skip these first")
	})

	it("a lock reason says the view reads the run again at its expiry; an unreadable lock says to Check again", () => {
		const b = interruptedBanner(
			run([], { status: "interrupted", can_resume: false, waiting_for_lock: { q1: "2026-11-23T10:00:00Z", q2: null } }),
			id => id
		)
		expect(b?.reasons[0].text).toMatch(/until \d{4}-.* \(this view reads the run again then\)$/)
		expect(b?.reasons[1].text).toBe("Waits for its host's change lock (the lock store didn't answer; use Check again)")
	})

	it("a dry run's interrupted change or write re-runs as a dry run, labelled and confirmed so", () => {
		const change = nr("q1", "velociraptor_quarantine", "interrupted", { can_settle: true, settle_outcomes: ["rerun", "skip"] })
		const v = recoveryCardView(change, { risk: "change", runStatus: "interrupted", dryRun: true })
		expect(v.rerunLabel).toBe("Re-run (dry run)")
		expect(v.detail).toBe(DRY_RERUN_TEXT)
		expect(v.detail).not.toContain("approval")
		const w = recoveryCardView(nr("c1", "alert_comment", "interrupted", { can_settle: true, settle_outcomes: ["rerun", "skip"] }), { risk: "write", runStatus: "interrupted", dryRun: true })
		expect(w.rerunLabel).toBe("Re-run (dry run)")
		expect(w.detail).toBe(DRY_RERUN_TEXT)
		const c = settleConfirm({ outcome: "rerun", kind: "change", label: "Quarantine", dryRun: true })
		expect(c.content).toBe(DRY_RERUN_TEXT)
		expect(c.positiveText).toBe("Re-run (dry run)")
		expect(c.content).not.toContain("approv")
		expect(settleConfirm({ outcome: "rerun", kind: "change", label: "Quarantine" }).positiveText).toBe("Re-queue for approval")
		expect(settleConfirm({ outcome: "rerun", kind: "read", label: "VT", dryRun: true }).content).toBe("It only reads data.")
	})

	it("a change offered only Skip with no lock time says the lock couldn't be read", () => {
		const v = recoveryCardView(nr("q1", "velociraptor_quarantine", "interrupted", { can_settle: true, settle_outcomes: ["skip"], lock_held_until: null }), {
			risk: "change",
			runStatus: "interrupted"
		})
		expect(v.rerun).toBe(false)
		expect(v.skip).toBe(true)
		expect(v.note).toBe("Couldn't read its host's change lock; Re-queue is offered once the lock can be read (Check again).")
		const held = recoveryCardView(nr("q1", "velociraptor_quarantine", "interrupted", { can_settle: true, settle_outcomes: ["skip"], lock_held_until: "2026-11-23T10:00:00Z" }), {
			risk: "change",
			runStatus: "interrupted"
		})
		expect(held.note).toMatch(/held until \d{4}-.*; Re-queue is offered after that \(this view reads the run again then\)\.$/)
	})

	it("nextLockExpiry is the earliest lock expiry of an interrupted run, else null", () => {
		const st = run([nr("q1", "copilot_action", "interrupted", { lock_held_until: "2026-11-23T10:05:00Z" }), nr("a", "format", "ok", { lock_held_until: "2026-11-23T09:00:00Z" })], {
			status: "interrupted",
			waiting_for_lock: { q2: "2026-11-23T10:10:00Z", q3: null }
		})
		expect(nextLockExpiry(st)).toBe(Date.parse("2026-11-23T10:05:00Z"))
		expect(nextLockExpiry({ ...st, status: "running" })).toBe(null)
		expect(nextLockExpiry(run([], { status: "interrupted" }))).toBe(null)
		expect(nextLockExpiry(run([], { status: "interrupted", waiting_for_lock: { q: "not a time" } }))).toBe(null)
	})
})

describe("cancelPreview: a skip behind a looped logic block is final (RB-2D)", () => {
	// ev -> d (a Decision given a for-each: refused) -> after; an unrelated change action `q` awaits approval
	function graph(looped: boolean): PlaybookGraph {
		return {
			nodes: [
				{ id: "ev", type: "format", inputs: {} },
				{ id: "d", type: "decision", inputs: {}, foreach: looped ? { node: "ev", path: "items" } : null },
				{ id: "after", type: "format", inputs: { value1: { node: "d", path: "value" } } },
				{ id: "q", type: "velociraptor_quarantine", inputs: {} }
			],
			edges: [
				{ source: "ev", target: "d" },
				{ source: "d", target: "after" }
			]
		}
	}
	const rows = [nr("ev", "format", "ok"), nr("d", "decision", "error"), nr("after", "format", "skipped"), nr("q", "velociraptor_quarantine", "awaiting_approval")]

	it("never counts it among the blocks a cancel stops, while the same skip behind an ordinary error is", () => {
		expect(cancelPreview(run(rows, { graph: graph(true) }), riskOf)).toMatchObject({ deferred: 0, approvals: 1, wontRun: 1 })
		expect(cancelPreview(run(rows, { graph: graph(false) }), riskOf)).toMatchObject({ deferred: 1, approvals: 1, wontRun: 2 })
	})
})
