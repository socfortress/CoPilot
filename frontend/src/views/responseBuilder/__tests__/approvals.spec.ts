/**
 * Approving a pending change action (D07, acceptance 4): the backend's two non-error refusals are prompts the
 * approver must answer — a 403 because they launched the run (separation of duties) and a 409 because the
 * target is a critical asset (re-type the hostname). These are the security-critical branches the three-pane
 * refactor moved into useBuilder.ts; pinned here as pure decisions plus the wiring that drives them.
 */
import type { ApprovalAttempt } from "@/components/responseBuilder/approvalCard"
import { describe, expect, it, vi } from "vitest"
import { RUNS_BLOCKED_NOT_APPROVED_TEXT, SHUFFLE_CHECK_FAILED_TEXT } from "@/components/responseBuilder/approvalCard"
import { SHARED_ORG_TEXT } from "@/components/responseBuilder/shuffle"
import { approveErrorAction, classifyApproveRefusal, confirmSelfApprove, hostnameConfirmed, readApproveRefusal } from "../approvals"
import builderSrc from "../useBuilder.ts?raw"

describe("approveErrorAction", () => {
	it("asks for a self-approval only on a 403 'launched this run', and not when already self-approving", () => {
		expect(approveErrorAction({ status: 403, selfApprove: false, detail: "You launched this run" })).toBe("self-approve")
		expect(approveErrorAction({ status: 403, selfApprove: true, detail: "You launched this run" })).toBe("error")
		expect(approveErrorAction({ status: 403, selfApprove: false, detail: "forbidden" })).toBe("error")
	})

	it("asks for the critical-asset hostname only on a 409 'critical asset', and not once it is confirmed", () => {
		expect(approveErrorAction({ status: 409, selfApprove: false, detail: "dc01 is a critical asset" })).toBe("critical")
		expect(approveErrorAction({ status: 409, selfApprove: false, confirmHostname: "dc01", detail: "dc01 is a critical asset" })).toBe("error")
		expect(approveErrorAction({ status: 409, selfApprove: false, detail: "already decided" })).toBe("error")
	})

	it("is a plain error for anything else", () => {
		expect(approveErrorAction({ status: 500, selfApprove: false, detail: "boom" })).toBe("error")
		expect(approveErrorAction({ selfApprove: false, detail: "" })).toBe("error")
	})
})

describe("hostnameConfirmed", () => {
	it("matches trimmed and case-insensitively; an empty host never matches", () => {
		expect(hostnameConfirmed("DC01", "dc01")).toBe(true)
		expect(hostnameConfirmed("  dc01  ", "DC01")).toBe(true)
		expect(hostnameConfirmed("dc02", "dc01")).toBe(false)
		expect(hostnameConfirmed("", "dc01")).toBe(false)
		expect(hostnameConfirmed("dc01", "")).toBe(false)
	})
})

describe("confirmSelfApprove", () => {
	it("warns, naming the audit trail, and runs the callback only on the positive click", () => {
		const warning = vi.fn()
		const onConfirm = vi.fn()
		confirmSelfApprove({ warning }, onConfirm)
		expect(warning).toHaveBeenCalledTimes(1)
		const opts = warning.mock.calls[0][0]
		expect(opts.title).toContain("Approve your own change")
		expect(opts.content).toContain("self-approval")
		expect(opts.content).toContain("audit trail")
		expect(opts.positiveText).toBe("Self-approve & run")
		expect(opts.negativeText).toBe("Cancel")
		expect(onConfirm).not.toHaveBeenCalled() // Cancel (or closing) runs nothing
		opts.onPositiveClick()
		expect(onConfirm).toHaveBeenCalledTimes(1)
	})
})

describe("useBuilder approval wiring", () => {
	it("re-approves the SAME attempt as a self-approval on confirm, and opens the critical-asset modal for it", () => {
		// the dialog's positive click re-runs the approval with selfApprove=true, keeping the attempt's re-typed host
		expect(builderSrc).toMatch(/confirmSelfApprove\(dialog, \(\) => approveNode\(nodeId, \{ \.\.\.attempt, selfApprove: true \}\)\)/)
		// the critical path pins the whole attempt and its host, then the re-typed hostname is what confirms it
		expect(builderSrc).toMatch(/criticalConfirm\.value = \{ attempt, host: nodeHost\(nodeId\) \}/)
		expect(builderSrc).toMatch(/hostnameConfirmed\(criticalTyped\.value, criticalConfirm\.value\.host\)/)
		// confirmCritical runs the same attempt (its self-approval kept) with the typed hostname
		expect(builderSrc).toMatch(/\{ \.\.\.c\.attempt, confirmHostname: typed \}/)
		// the drift acknowledgement re-sends the attempt with BOTH the flag and the refusal's fingerprint
		expect(builderSrc).toMatch(/acknowledgeDrift: true, driftFingerprint/)
		// an approval never reads `detail` and never retries by itself
		expect(builderSrc).not.toMatch(/approveNode[\s\S]{0,400}data\?\.detail/)
	})
})

// D29: every approval refusal is read from CoPilot's {success: false, message, ...} body (never `detail`), its
// R15 code first; nothing here retries a decision.
function refusalErr(status: number, data: Record<string, unknown>, headers: Record<string, string> = {}) {
	return Object.assign(new Error("refused"), { response: { status, data, headers } })
}

const ATTEMPT: ApprovalAttempt = { runId: "r1", nodeId: "q1", selfApprove: false }

describe("readApproveRefusal", () => {
	it("reads data.message, never detail", () => {
		expect(readApproveRefusal(refusalErr(409, { success: false, message: "Host changed" })).message).toBe("Host changed")
		expect(readApproveRefusal(refusalErr(409, { detail: "only a detail" })).message).toBe("")
		expect(readApproveRefusal(new Error("network")).status).toBeNull()
		expect(readApproveRefusal(null).message).toBe("")
	})

	it("accepts only a known code and a 16-hex fingerprint", () => {
		const r = readApproveRefusal(refusalErr(409, { message: "m", code: "drift", drift_fingerprint: "0123456789abcdef" }))
		expect(r.code).toBe("drift")
		expect(r.fingerprint).toBe("0123456789abcdef")
		expect(readApproveRefusal(refusalErr(409, { message: "m", code: "made_up" })).code).toBeNull()
		expect(readApproveRefusal(refusalErr(409, { message: "m", code: "drift", drift_fingerprint: "XYZ" })).fingerprint).toBeNull()
		expect(readApproveRefusal(refusalErr(409, { message: "m", code: "drift", drift_fingerprint: "0123456789abcdef0" })).fingerprint).toBeNull()
	})

	it("takes the retry delay from retry_after_seconds, else the Retry-After header", () => {
		expect(readApproveRefusal(refusalErr(429, { message: "m", code: "rate_limited", retry_after_seconds: 600 })).retryAfterSeconds).toBe(600)
		expect(readApproveRefusal(refusalErr(429, { message: "m", code: "rate_limited" }, { "retry-after": "120" })).retryAfterSeconds).toBe(120)
		expect(readApproveRefusal(refusalErr(429, { message: "m" })).retryAfterSeconds).toBeNull()
	})
})

describe("classifyApproveRefusal", () => {
	it("a coded drift is a drift notice even when its text mentions a critical asset, carrying the attempt's confirmations", () => {
		const r = readApproveRefusal(
			refusalErr(409, {
				message: "'dc01' is a critical asset and changed since it was queued",
				code: "drift",
				diff: { os: { queued: "Windows 10", now: "Windows 11" } },
				drift_fingerprint: "0123456789abcdef"
			})
		)
		const next = classifyApproveRefusal(r, { ...ATTEMPT, selfApprove: true, confirmHostname: "dc01" })
		expect(next.kind).toBe("notice")
		if (next.kind !== "notice" || next.notice.kind !== "drift") throw new Error("expected a drift notice")
		expect(next.notice.rows).toEqual([{ field: "os", label: "OS", queued: "Windows 10", now: "Windows 11" }])
		expect(next.notice.fingerprint).toBe("0123456789abcdef")
		expect(next.notice.attempt).toEqual({ runId: "r1", nodeId: "q1", selfApprove: true, confirmHostname: "dc01" })
	})

	it("target_changed and already_in_state close Approve; a lock and the cap ask to wait", () => {
		for (const code of ["target_changed", "already_in_state"]) {
			const next = classifyApproveRefusal(readApproveRefusal(refusalErr(409, { message: "m", code })), ATTEMPT)
			expect(next.kind === "notice" && next.notice.kind).toBe("closed")
		}
		for (const [status, code] of [
			[409, "host_locked"],
			[503, "lock_unavailable"],
			[429, "rate_limited"]
		] as const) {
			const next = classifyApproveRefusal(readApproveRefusal(refusalErr(status, { message: "wait", code, retry_after_seconds: 60 })), ATTEMPT)
			expect(next.kind === "notice" && next.notice.kind).toBe("wait")
		}
	})

	it("an uncoded 403 'launched this run' asks for a self-approval; an uncoded critical 409 asks for the host once", () => {
		const self = readApproveRefusal(refusalErr(403, { success: false, message: "You launched this run, so a different admin should approve" }))
		expect(classifyApproveRefusal(self, ATTEMPT)).toEqual({ kind: "self-approve" })
		const critical = readApproveRefusal(refusalErr(409, { success: false, message: "'dc01' is a critical asset — re-type the hostname" }))
		expect(classifyApproveRefusal(critical, ATTEMPT)).toEqual({ kind: "critical" })
		expect(classifyApproveRefusal(critical, { ...ATTEMPT, confirmHostname: "dc01" }).kind).toBe("error")
		expect(classifyApproveRefusal(readApproveRefusal(refusalErr(500, { message: "boom" })), ATTEMPT)).toEqual({ kind: "error", message: "boom" })
	})
})

describe("classifyApproveRefusal review fixes", () => {
	const attempt: ApprovalAttempt = { runId: "r1", nodeId: "q1", selfApprove: false }
	function err(status: number, data: Record<string, unknown>, headers: Record<string, string> = {}) {
		return Object.assign(new Error("refused"), { response: { status, data, headers } })
	}

	it("a drift with no diff or no fingerprint is an error (said once), never a notice that strands Approve", () => {
		const empty = classifyApproveRefusal(readApproveRefusal(err(409, { message: "changed again (nothing now)", code: "drift" })), attempt)
		expect(empty).toEqual({ kind: "error", message: "changed again (nothing now)" })
		const noFp = classifyApproveRefusal(readApproveRefusal(err(409, { message: "m", code: "drift", diff: { os: { queued: "a", now: "b" } } })), attempt)
		expect(noFp.kind).toBe("error")
	})

	it("a wait notice carries when Approve is offered again: Retry-After, else 30 s, from when it was received", () => {
		const now = Date.parse("2026-11-23T12:00:00Z")
		const capped = classifyApproveRefusal(readApproveRefusal(err(429, { message: "cap", code: "rate_limited", retry_after_seconds: 120 })), attempt, now)
		expect(capped.kind === "notice" && capped.notice.kind === "wait" && capped.notice.untilMs).toBe(now + 120_000)
		const fromHeader = classifyApproveRefusal(readApproveRefusal(err(429, { message: "cap", code: "rate_limited" }, { "retry-after": "45" })), attempt, now)
		expect(fromHeader.kind === "notice" && fromHeader.notice.kind === "wait" && fromHeader.notice.untilMs).toBe(now + 45_000)
		const locked = classifyApproveRefusal(readApproveRefusal(err(409, { message: "locked", code: "host_locked" })), attempt, now)
		expect(locked.kind === "notice" && locked.notice.kind === "wait" && locked.notice.untilMs).toBe(now + 30_000)
	})
})

// SBD-1: SH3 / SB-1 / SB-4's Shuffle refusals keep the block waiting: a wait notice, never an error toast.
describe("shuffle approval refusals (SBD-1)", () => {
	const NOW = Date.parse("2026-11-27T12:00:00Z")
	const attempt: ApprovalAttempt = { runId: "r1", nodeId: "q1", selfApprove: false }
	function shuffleRefusal(data: Record<string, unknown>, headers: Record<string, string> = {}) {
		return { response: { status: 409, data: { success: false, ...data }, headers } }
	}
	const FALLBACK = {
		shuffle_check_failed: SHUFFLE_CHECK_FAILED_TEXT,
		shuffle_org_shared: SHARED_ORG_TEXT,
		shuffle_runs_blocked: RUNS_BLOCKED_NOT_APPROVED_TEXT
	} as const

	for (const code of ["shuffle_check_failed", "shuffle_org_shared", "shuffle_runs_blocked"] as const) {
		it(`${code} is read, and becomes a wait notice with the server's message`, () => {
			const r = readApproveRefusal(shuffleRefusal({ message: "Server says wait", detail: "not this", code }))
			expect(r.code).toBe(code)
			expect(r.status).toBe(409)
			const next = classifyApproveRefusal(r, attempt, NOW)
			expect(next.kind).toBe("notice")
			if (next.kind !== "notice") return
			// a shared organization is an admin's change: Approve is held 5 min, the others 30 s
			const held = code === "shuffle_org_shared" ? 300_000 : 30_000
			expect(next.notice).toMatchObject({ kind: "wait", code, message: "Server says wait", retryAfterSeconds: null, untilMs: NOW + held })
		})

		it(`${code} without a message gets its fixed text, never the body's detail`, () => {
			const next = classifyApproveRefusal(readApproveRefusal(shuffleRefusal({ detail: "internal detail text", code })), attempt, NOW)
			expect(next.kind).toBe("notice")
			if (next.kind !== "notice") return
			expect(next.notice.message).toBe(FALLBACK[code])
			expect(next.notice.message).not.toContain("internal detail")
		})
	}

	it("shuffle_runs_blocked holds Approve for the body's retry_after_seconds, else the Retry-After header", () => {
		const body = classifyApproveRefusal(readApproveRefusal(shuffleRefusal({ message: "m", code: "shuffle_runs_blocked", retry_after_seconds: 90 })), attempt, NOW)
		expect(body.kind === "notice" && body.notice.kind === "wait" && body.notice.untilMs).toBe(NOW + 90_000)
		const header = classifyApproveRefusal(readApproveRefusal(shuffleRefusal({ message: "m", code: "shuffle_runs_blocked" }, { "retry-after": "45" })), attempt, NOW)
		expect(header.kind === "notice" && header.notice.kind === "wait" && header.notice.untilMs).toBe(NOW + 45_000)
	})
})
