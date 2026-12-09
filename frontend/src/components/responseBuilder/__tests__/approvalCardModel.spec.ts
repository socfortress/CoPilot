/**
 * approvalCard (D28, D29): the approval card's pure decisions. Approve / Deny follow the server's per-caller
 * `can_decide` and Withdraw its `can_withdraw` (never a role guessed in the browser); the expiry follows the
 * server's own deadline; a drift refusal is a diff the approver acknowledges before approving. Nothing mounted.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	activeNotice,
	APPROVAL_TTL_MINUTES,
	approvalCardView,
	approvalDeadlineMs,
	approvalHint,
	DRIFT_FIELD_LABELS,
	driftRows,
	driftValueText,
	expiryView,
	isClosedRefusalCode,
	isShuffleWaitCode,
	isWaitRefusalCode,
	nextCardTickMs,
	nextExpiryTickMs,
	runModeChanged,
	RUNNING_APPROVED_TEXT,
	RUNS_BLOCKED_NOT_APPROVED_TEXT,
	SHARED_ORG_WAIT_SECONDS,
	SHUFFLE_CHECK_FAILED_TEXT,
	SHUFFLE_CHECK_FAILED_TITLE,
	SHUFFLE_ORG_SHARED_KEPT_TEXT,
	SHUFFLE_ORG_SHARED_TITLE,
	SHUFFLE_RUNS_BLOCKED_TITLE,
	SHUFFLE_WAIT_KEPT_TEXT,
	shuffleKeptText,
	WAIT_NOTICE_SECONDS,
	waitDefaultSeconds,
	waitNoticeMessage,
	waitNoticeTitle,
	waitShowsTime,
	waitUntilMs
} from "../approvalCard"
import { SHARED_ORG_TEXT } from "../shuffle"

const NOW = Date.parse("2026-11-23T12:00:00Z")
const MIN = 60_000

function awaiting(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "q1", node_type: "velociraptor_quarantine", status: "awaiting_approval", summary: "", ...over }
}

const DRIFT: ApprovalNotice = {
	kind: "drift",
	message: "'dc01' changed since this action was queued (OS).",
	rows: [{ field: "os", label: "OS", queued: "Windows 10", now: "Windows 11" }],
	fingerprint: "0123456789abcdef",
	attempt: { runId: "r1", nodeId: "q1", selfApprove: false }
}

describe("approvalDeadlineMs", () => {
	it("prefers the server's seconds left, anchored at when the answer arrived", () => {
		const r = awaiting({ approval_expires_in_seconds: 600, approval_expires_at: "2026-11-23T11:00:00Z" })
		expect(approvalDeadlineMs(r, NOW)).toBe(NOW + 600_000)
	})

	it("falls back to approval_expires_at, then awaiting_since + the TTL, then the run's launch + the TTL", () => {
		expect(approvalDeadlineMs(awaiting({ approval_expires_at: "2026-11-23T12:30:00Z" }), NOW)).toBe(Date.parse("2026-11-23T12:30:00Z"))
		expect(approvalDeadlineMs(awaiting({ awaiting_since: "2026-11-23T11:50:00Z" }), NOW)).toBe(Date.parse("2026-11-23T11:50:00Z") + APPROVAL_TTL_MINUTES * MIN)
		expect(approvalDeadlineMs(awaiting(), NOW, "2026-11-23T11:40:00Z")).toBe(Date.parse("2026-11-23T11:40:00Z") + 60 * MIN)
		expect(approvalDeadlineMs(awaiting(), NOW)).toBeNull()
	})

	it("is null for a block that isn't awaiting approval; 0 seconds left is already expired", () => {
		expect(approvalDeadlineMs(awaiting({ status: "running", approval_expires_in_seconds: 600 }), NOW)).toBeNull()
		const d = approvalDeadlineMs(awaiting({ approval_expires_in_seconds: 0 }), NOW)
		expect(d).toBe(NOW)
		expect(expiryView(d ?? 0, NOW).expired).toBe(true)
	})
})

describe("expiryView", () => {
	it("counts whole minutes up, never 0", () => {
		expect(expiryView(NOW + 600_000, NOW).text).toBe("expires in 10 min")
		expect(expiryView(NOW + 30_000, NOW).text).toBe("expires in 1 min")
		expect(expiryView(NOW + 12.2 * MIN, NOW).text).toBe("expires in 13 min")
	})

	it("reads 'expired' for a block that has awaited 61 minutes (no server fields)", () => {
		const r = awaiting({ awaiting_since: new Date(NOW - 61 * MIN).toISOString() })
		const v = expiryView(approvalDeadlineMs(r, NOW) ?? 0, NOW)
		expect(v).toMatchObject({ expired: true, text: "expired" })
		expect(v.at).toBeTruthy()
	})

	it("ticks on the next minute boundary, and not at all once expired", () => {
		expect(nextExpiryTickMs(NOW + 2.5 * MIN, NOW)).toBe(30_000 + 50)
		expect(nextExpiryTickMs(NOW + 2 * MIN, NOW)).toBe(MIN + 50)
		expect(nextExpiryTickMs(NOW - 1, NOW)).toBeNull()
	})
})

describe("driftRows / driftValueText", () => {
	it("keeps the server's order, labels each field and writes each value as text", () => {
		const rows = driftRows({
			quarantined: { queued: false, now: true },
			os: { queued: "Windows 10", now: "Windows 11" },
			agent_id: { queued: null, now: "001" },
			baseline: { queued: "not recorded", now: { os: "Linux" } }
		})
		expect(rows.map(r => r.field)).toEqual(["quarantined", "os", "agent_id", "baseline"])
		expect(rows[0]).toEqual({ field: "quarantined", label: "Quarantine state", queued: "no", now: "yes" })
		expect(rows[2]).toMatchObject({ label: "Wazuh agent ID", queued: "none", now: "001" })
		expect(rows[3]).toMatchObject({ label: "Record of the host when it was queued", now: "{\"os\":\"Linux\"}" })
		expect(DRIFT_FIELD_LABELS.critical_asset).toBe("Critical-asset flag")
	})

	it("lists an unknown or prototype-named field by its own name, and skips malformed entries", () => {
		const diff = JSON.parse("{\"__proto__\":{\"queued\":1,\"now\":2},\"constructor\":{\"queued\":\"a\",\"now\":\"b\"},\"bad\":5,\"list\":[1]}")
		const rows = driftRows(diff)
		expect(rows).toEqual([
			{ field: "__proto__", label: "__proto__", queued: "1", now: "2" },
			{ field: "constructor", label: "constructor", queued: "a", now: "b" }
		])
		expect(driftRows(null)).toEqual([])
		expect(driftRows([{ queued: 1 }])).toEqual([])
		expect(driftValueText("")).toBe("none")
		expect(driftValueText(undefined)).toBe("none")
		expect(driftValueText(3)).toBe("3")
	})
})

describe("approvalCardView", () => {
	const base = { risk: "change", deadlineMs: NOW + 10 * MIN, nowMs: NOW, notice: null }

	it("approve and Deny only with can_decide; without it, neither, and the card says who decides", () => {
		const yes = approvalCardView({ ...base, result: awaiting({ can_decide: true }) })
		expect(yes).toMatchObject({ mode: "awaiting", approve: true, deny: true, withdraw: false, lockText: "" })
		for (const result of [awaiting({ can_decide: false }), awaiting()]) {
			const no = approvalCardView({ ...base, result })
			expect(no).toMatchObject({ approve: false, deny: false, withdraw: false })
			expect(no.lockText).toBe("An admin or responder with access to this run's customer and host decides this action.")
		}
	})

	it("withdraw only with can_withdraw; a launcher who can't decide is told they can withdraw", () => {
		const v = approvalCardView({ ...base, result: awaiting({ can_decide: false, can_withdraw: true }) })
		expect(v).toMatchObject({ approve: false, deny: false, withdraw: true })
		expect(v.lockText).toContain("You launched it, so you can withdraw it.")
		expect(approvalCardView({ ...base, result: awaiting({ can_decide: true, can_withdraw: true }) })).toMatchObject({ approve: true, deny: true, withdraw: true })
	})

	it("an expired approval offers nothing and says so", () => {
		const v = approvalCardView({ ...base, deadlineMs: NOW - 1, result: awaiting({ can_decide: true, can_withdraw: true }) })
		expect(v).toMatchObject({ approve: false, deny: false, withdraw: false, acknowledge: false })
		expect(v.expiry?.text).toBe("expired")
		expect(v.lockText).toContain("This approval expired")
	})

	it("a drift notice swaps Approve for the acknowledgement, only with its rows and a well-formed fingerprint", () => {
		const v = approvalCardView({ ...base, notice: DRIFT, result: awaiting({ can_decide: true }) })
		expect(v).toMatchObject({ acknowledge: true, approve: false, deny: true })
		// a drift with nothing to acknowledge (no diff, or no valid fingerprint) never strands the approver: plain Approve
		const bad: ApprovalNotice[] = [{ ...DRIFT, fingerprint: null }, { ...DRIFT, fingerprint: "ABCDEF" }, { ...DRIFT, rows: [] }]
		for (const notice of bad) {
			expect(approvalCardView({ ...base, notice, result: awaiting({ can_decide: true }) })).toMatchObject({ acknowledge: false, approve: true })
		}
		// no acknowledgement for someone who can't decide
		expect(approvalCardView({ ...base, notice: DRIFT, result: awaiting({ can_decide: false }) }).acknowledge).toBe(false)
	})

	it("a closed target takes Approve away and keeps Deny and Withdraw; a wait notice holds Approve until its time", () => {
		const closed: ApprovalNotice = { kind: "closed", code: "target_changed", message: "Host moved", rows: [] }
		expect(approvalCardView({ ...base, notice: closed, result: awaiting({ can_decide: true, can_withdraw: true }) })).toMatchObject({
			approve: false,
			deny: true,
			withdraw: true
		})
		const wait: ApprovalNotice = { kind: "wait", code: "rate_limited", message: "Try again in 10 minutes", retryAfterSeconds: 600, untilMs: NOW + 600_000 }
		expect(approvalCardView({ ...base, notice: wait, result: awaiting({ can_decide: true, can_withdraw: true }) })).toMatchObject({
			approve: false,
			deny: true,
			withdraw: true
		})
		// once Retry-After has passed the notice lapses and Approve is back (a fresh attempt is judged afresh)
		expect(
			approvalCardView({ ...base, nowMs: NOW + 600_000, deadlineMs: NOW + 3_600_000, notice: wait, result: awaiting({ can_decide: true }) }).approve
		).toBe(true)
		const locked: ApprovalNotice = { kind: "wait", code: "host_locked", message: "Another change is running on h", retryAfterSeconds: null, untilMs: waitUntilMs(null, NOW) }
		expect(locked.untilMs).toBe(NOW + WAIT_NOTICE_SECONDS * 1000)
		expect(approvalCardView({ ...base, notice: locked, result: awaiting({ can_decide: true }) }).approve).toBe(false)
		expect(activeNotice(locked, NOW + WAIT_NOTICE_SECONDS * 1000)).toBeNull()
		expect(waitUntilMs(90, NOW)).toBe(NOW + 90_000)
	})

	it("the card looks again at the countdown's next minute or when a wait notice lapses, whichever is first", () => {
		const wait: ApprovalNotice = { kind: "wait", code: "rate_limited", message: "m", retryAfterSeconds: 10, untilMs: NOW + 10_000 }
		expect(nextCardTickMs(NOW + 10 * 60_000, wait, NOW)).toBe(10_050)
		expect(nextCardTickMs(null, wait, NOW)).toBe(10_050)
		expect(nextCardTickMs(null, null, NOW)).toBeNull()
		expect(nextCardTickMs(NOW + 90_000, null, NOW)).toBe(30_050)
	})

	it("an interrupted or cancelled run explains why nothing can be decided, not a role", () => {
		const r = awaiting({ can_decide: false, can_withdraw: false })
		expect(approvalCardView({ ...base, runStatus: "interrupted", result: r }).lockText).toBe(
			"This run was interrupted; resume it before this action can be decided."
		)
		expect(approvalCardView({ ...base, runStatus: "cancelled", result: r }).lockText).toContain("cancelled")
		expect(approvalCardView({ ...base, runStatus: "awaiting_approval", result: r }).lockText).toContain("An admin or responder")
	})

	it("the hint says what approving does: faked on a simulated run, 'runs it as you' only to a caller who can approve", () => {
		expect(approvalHint({ approve: true, acknowledge: false }, false)).toBe("This changes the endpoint. Approving runs it as you.")
		expect(approvalHint({ approve: false, acknowledge: false }, false)).toBe("This changes the endpoint once approved.")
		expect(approvalHint({ approve: false, acknowledge: true }, false)).toContain("runs it as you")
		const sim = approvalHint({ approve: true, acknowledge: false }, true)
		expect(sim).toContain("Simulated run")
		expect(sim).not.toContain("This changes the endpoint")
		expect(approvalHint({ approve: false, acknowledge: false }, true)).not.toContain("as you")
	})

	it("an approved change running shows the running state only with its decider", () => {
		const running: PlaybookNodeRun = { node_id: "q1", node_type: "velociraptor_quarantine", status: "running", summary: "" }
		expect(approvalCardView({ ...base, result: { ...running, decided_by: "ana" } })).toMatchObject({ mode: "running-approved", decidedBy: "ana" })
		expect(approvalCardView({ ...base, result: running }).mode).toBe("hidden")
		expect(approvalCardView({ ...base, risk: "read", result: { ...running, decided_by: "ana" } }).mode).toBe("hidden")
		expect(RUNNING_APPROVED_TEXT.startsWith("Running approved action…")).toBe(true)
	})
})

describe("mode_changed (R47)", () => {
	const base = { risk: "change", deadlineMs: NOW + 10 * MIN, nowMs: NOW, notice: null }
	const TEXT = "This run was launched simulated; endpoint actions run live now. Nothing ran."

	it("reads the run's mode_changed text defensively", () => {
		expect(runModeChanged({ mode_changed: `  ${TEXT} ` })).toBe(TEXT)
		for (const run of [null, undefined, "x", [], {}, { mode_changed: null }, { mode_changed: 3 }, { mode_changed: "  " }]) {
			expect(runModeChanged(run)).toBe("")
		}
	})

	it("while set, Approve (and Acknowledge) are never offered; Deny and Withdraw stay", () => {
		const v = approvalCardView({ ...base, result: awaiting({ can_decide: true, can_withdraw: true }), modeChanged: TEXT })
		expect(v).toMatchObject({ mode: "awaiting", approve: false, acknowledge: false, deny: true, withdraw: true })
		expect(approvalCardView({ ...base, result: awaiting({ can_decide: true }), modeChanged: "" }).approve).toBe(true)
	})

	it("is a refusal that closes Approve for good", () => {
		expect(isClosedRefusalCode("mode_changed")).toBe(true)
		expect(isClosedRefusalCode("target_changed")).toBe(true)
		expect(isClosedRefusalCode("drift")).toBe(false)
		const notice: ApprovalNotice = { kind: "closed", code: "mode_changed", message: TEXT, rows: [] }
		const v = approvalCardView({ ...base, result: awaiting({ can_decide: true, can_withdraw: true }), notice })
		expect(v).toMatchObject({ approve: false, deny: true, withdraw: true })
	})
})

// SBD-1: the Shuffle wait refusals' heading, message and what the card offers under them.
describe("shuffle wait refusals (SBD-1)", () => {
	const SHUFFLE_CODES = ["shuffle_check_failed", "shuffle_org_shared", "shuffle_runs_blocked"] as const

	it("each Shuffle code is a wait code with its own heading; a lock or the cap keeps none", () => {
		expect(waitNoticeTitle("shuffle_check_failed")).toBe(SHUFFLE_CHECK_FAILED_TITLE)
		expect(SHUFFLE_CHECK_FAILED_TITLE).toBe("CoPilot couldn't check this with Shuffle right now; try again")
		expect(waitNoticeTitle("shuffle_org_shared")).toBe(SHUFFLE_ORG_SHARED_TITLE)
		expect(waitNoticeTitle("shuffle_runs_blocked")).toBe(SHUFFLE_RUNS_BLOCKED_TITLE)
		for (const c of ["host_locked", "lock_unavailable", "rate_limited"] as const) {
			expect(waitNoticeTitle(c)).toBe("")
			expect(isWaitRefusalCode(c)).toBe(true)
			expect(isShuffleWaitCode(c)).toBe(false)
		}
		for (const c of SHUFFLE_CODES) {
			expect(isWaitRefusalCode(c)).toBe(true)
			expect(isShuffleWaitCode(c)).toBe(true)
		}
		expect(isWaitRefusalCode("drift")).toBe(false)
		expect(isWaitRefusalCode("target_changed")).toBe(false)
		expect(isShuffleWaitCode(null)).toBe(false)
	})

	it("the server's message wins; a blank one gets the code's fixed text; a lock's message is kept as sent", () => {
		for (const c of SHUFFLE_CODES) expect(waitNoticeMessage(c, "  from the server  ")).toBe("from the server")
		expect(waitNoticeMessage("shuffle_org_shared", " ")).toBe(SHARED_ORG_TEXT)
		expect(waitNoticeMessage("shuffle_runs_blocked", "")).toBe(RUNS_BLOCKED_NOT_APPROVED_TEXT)
		expect(waitNoticeMessage("shuffle_check_failed", "")).toBe(SHUFFLE_CHECK_FAILED_TEXT)
		expect(waitNoticeMessage("host_locked", " Locked by r2 ")).toBe(" Locked by r2 ")
		expect(waitNoticeMessage("rate_limited", "")).toBe("")
	})

	it("under each Shuffle wait notice Approve is held until untilMs, while Deny and Withdraw stay", () => {
		for (const code of SHUFFLE_CODES) {
			const notice: ApprovalNotice = { kind: "wait", code, message: "m", retryAfterSeconds: null, untilMs: NOW + 30_000 }
			const result: PlaybookNodeRun = {
				node_id: "q1",
				node_type: "shuffle_action_change",
				status: "awaiting_approval",
				summary: "",
				can_decide: true,
				can_withdraw: true
			}
			const held = approvalCardView({ result, deadlineMs: NOW + 30 * MIN, nowMs: NOW, notice, target: "shuffle" })
			expect(held).toMatchObject({ mode: "awaiting", approve: false, deny: true, withdraw: true, acknowledge: false })
			const back = approvalCardView({ result, deadlineMs: NOW + 30 * MIN, nowMs: NOW + 30_001, notice, target: "shuffle" })
			expect(back).toMatchObject({ approve: true, deny: true, withdraw: true })
		}
	})
})

// SBD-1 (review): what each Shuffle wait notice says next, and how long Approve is held without a Retry-After.
describe("shuffle wait refusals: next step and hold (SBD-1)", () => {
	it("a shared organization asks for its own org or a deny, names no retry time and holds Approve 5 min", () => {
		expect(shuffleKeptText("shuffle_org_shared")).toBe(SHUFFLE_ORG_SHARED_KEPT_TEXT)
		expect(SHUFFLE_ORG_SHARED_KEPT_TEXT).not.toContain("again later")
		expect(waitShowsTime("shuffle_org_shared")).toBe(false)
		expect(waitDefaultSeconds("shuffle_org_shared")).toBe(SHARED_ORG_WAIT_SECONDS)
		expect(SHARED_ORG_WAIT_SECONDS).toBe(300)
		expect(waitUntilMs(null, NOW, waitDefaultSeconds("shuffle_org_shared"))).toBe(NOW + 300_000)
		expect(waitUntilMs(20, NOW, waitDefaultSeconds("shuffle_org_shared"))).toBe(NOW + 20_000)
	})

	it("a check failure or blocked runs keeps the short line, names the retry time and holds 30 s; a lock or the cap has no kept line", () => {
		for (const c of ["shuffle_check_failed", "shuffle_runs_blocked"] as const) {
			expect(shuffleKeptText(c)).toBe(SHUFFLE_WAIT_KEPT_TEXT)
			expect(waitShowsTime(c)).toBe(true)
			expect(waitDefaultSeconds(c)).toBe(WAIT_NOTICE_SECONDS)
		}
		expect(SHUFFLE_WAIT_KEPT_TEXT).toBe("Nothing ran and nothing was spent; the action is still waiting.")
		for (const c of ["host_locked", "lock_unavailable", "rate_limited"] as const) {
			expect(shuffleKeptText(c)).toBe("")
			expect(waitShowsTime(c)).toBe(true)
			expect(waitDefaultSeconds(c)).toBe(WAIT_NOTICE_SECONDS)
		}
	})
})
