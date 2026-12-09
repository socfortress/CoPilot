// Approving a pending change action in the Response Builder: the error handling the backend drives, kept
// pure so it can be pinned without mounting the builder (useBuilder.ts wires it, BlockConfig.vue renders the
// card). The backend returns {success, message} (an approval never reads `detail`), and two of its refusals are not
// errors but prompts the approver must answer: a 403 because they launched the run (separation of duties,
// §1.2) and a 409 because the target is a critical asset (re-type the hostname, §1.2). R15's coded refusals
// (drift, a closed target, a lock, the approver cap) and the Shuffle refusals (SH3's check, SB-1's shared organization,
// SB-4's blocked runs: the block keeps waiting) become notices the card shows, never an error or an automatic retry.

import type { ApprovalAttempt, ApprovalNotice } from "@/components/responseBuilder/approvalCard"
import type { ApprovalRefusalCode } from "@/types/playbooks.d"
import { driftRows, FINGERPRINT_RE, isWaitRefusalCode, waitDefaultSeconds, waitNoticeMessage, waitUntilMs } from "@/components/responseBuilder/approvalCard"
import { marker } from "@/components/responseBuilder/untrustedText"

/** What a failed approve means: re-ask for a self-approval, re-ask for the critical-asset hostname, or fail. */
export type ApproveErrorAction = "self-approve" | "critical" | "error"

/**
 * How to handle an approve failure, from the HTTP status and the backend's reason. A 403 "launched this run"
 * (only when not already self-approving) asks the launcher to confirm; a 409 "critical asset" (only when the
 * hostname wasn't confirmed yet) asks them to re-type it; anything else is a plain error.
 */
export function approveErrorAction(o: { status?: number; selfApprove: boolean; confirmHostname?: string; detail: string }): ApproveErrorAction {
	if (o.status === 403 && !o.selfApprove && /launched this run/i.test(o.detail)) return "self-approve"
	if (o.status === 409 && !o.confirmHostname && /critical asset/i.test(o.detail)) return "critical"
	return "error"
}

// RB-40: the characters Python's str.strip() removes (exactly str.isspace()): U+0009-000D, U+001C-001F, U+0020,
// U+0085, U+00A0, U+1680, U+2000-200A, U+2028, U+2029, U+202F, U+205F, U+3000. Unlike JS trim(), it also strips
// U+001C-001F and U+0085, and leaves U+FEFF (the BOM) in place.
const PY_SPACE = "\\t\\n\\v\\f\\r\\x1C-\\x1F \\x85\\xA0\\u1680\\u2000-\\u200A\\u2028\\u2029\\u202F\\u205F\\u3000"
const PY_STRIP = new RegExp(`^[${PY_SPACE}]+|[${PY_SPACE}]+$`, "g")
const PY_LEAD = new RegExp(`^[${PY_SPACE}]+`)
const PY_TRAIL = new RegExp(`[${PY_SPACE}]+$`)

/**
 * The text as executor.py's `.strip()` leaves it: the server strips both the queued hostname and the typed name before
 * comparing them. U+FEFF is not stripped (JS trim() would).
 */
export function serverStrip(s: string): string {
	return s.replace(PY_STRIP, "")
}

/**
 * Whether the re-typed hostname confirms the critical-asset change, compared as the server does: both Python-stripped
 * (serverStrip), then toLowerCase (= str.lower). An empty stripped host never matches.
 */
export function hostnameConfirmed(typed: string, host: string): boolean {
	const h = serverStrip(host).toLowerCase()
	return !!h && serverStrip(typed).toLowerCase() === h
}

/** The critical host as the modal shows it: the name to type, and the stripped characters around it as markers. */
export interface CriticalHostView {
	name: string
	lead: string
	trail: string
}

/** The recorded host split into its stripped name and the whitespace the server ignores, each shown as ⟨U+0020⟩ etc. */
export function criticalHostView(host: string): CriticalHostView {
	const name = serverStrip(host)
	if (!name) return { name: "", lead: "", trail: "" }
	const toMarkers = (s: string) => Array.from(s, marker).join("")
	return { name, lead: toMarkers(PY_LEAD.exec(host)?.[0] ?? ""), trail: toMarkers(PY_TRAIL.exec(host)?.[0] ?? "") }
}

/** The part of naive-ui's dialog API the self-approval prompt needs (so a test can pass a stub). */
export interface SelfApproveDialog {
	warning: (options: {
		title: string
		content: string
		positiveText: string
		negativeText: string
		onPositiveClick: () => void
	}) => unknown
}

/** Ask the launcher to confirm a self-approval; `onConfirm` runs only on the positive click. */
export function confirmSelfApprove(dialog: SelfApproveDialog, onConfirm: () => void): void {
	dialog.warning({
		title: "Approve your own change?",
		content:
			"You launched this run. Normally a different admin approves a change action. Approving it yourself is recorded as a self-approval in the audit trail.",
		positiveText: "Self-approve & run",
		negativeText: "Cancel",
		onPositiveClick: () => {
			onConfirm()
		}
	})
}

// --- R15 refusals (D29): every approve refusal is read from CoPilot's {success: false, message, ...} body ---

const REFUSAL_CODES: readonly ApprovalRefusalCode[] = [
	"target_changed",
	"already_in_state",
	"mode_changed",
	"drift",
	"host_locked",
	"lock_unavailable",
	"rate_limited",
	"shuffle_check_failed",
	"shuffle_org_shared",
	"shuffle_runs_blocked"
]

/**
 * RB-14: a run id as a host_locked refusal names the run holding the host's lock (the backend's are uuid4 hex). Only an
 * id of this shape is kept, since it goes into a path (`/playbooks/runs/{id}`).
 */
export const HOLDER_RUN_RE = /^[\w-]{1,64}$/

/** An approve failure as read from the response: status, message (never `detail`), the R15 code and its fields. */
export interface ApproveRefusal {
	status: number | null
	message: string
	code: ApprovalRefusalCode | null
	diff: unknown
	fingerprint: string | null
	retryAfterSeconds: number | null
	/** RB-14: `host_locked`'s holder_run_id (the run holding the host's lock), when it is a path-safe id; else null. */
	holderRunId?: string | null
}

function isObj(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object"
}

function refusalCode(v: unknown): ApprovalRefusalCode | null {
	return REFUSAL_CODES.find(c => c === v) ?? null
}

/** Read an approve failure (an axios error or anything else) without trusting its shape. */
export function readApproveRefusal(err: unknown): ApproveRefusal {
	const response = isObj(err) && isObj(err.response) ? err.response : null
	const data = response && isObj(response.data) ? response.data : null
	const headers = response && isObj(response.headers) ? response.headers : null
	const status = response && typeof response.status === "number" ? response.status : null
	const message = data && typeof data.message === "string" ? data.message : ""
	const fp = data?.drift_fingerprint
	const fingerprint = typeof fp === "string" && FINGERPRINT_RE.test(fp) ? fp : null
	const ra = data?.retry_after_seconds
	const h = headers?.["retry-after"]
	const fromHeader = typeof h === "string" || typeof h === "number" ? Number.parseInt(String(h), 10) : Number.NaN
	let retryAfterSeconds: number | null = null
	if (typeof ra === "number" && Number.isFinite(ra) && ra >= 0) retryAfterSeconds = ra
	else if (Number.isFinite(fromHeader) && fromHeader >= 0) retryAfterSeconds = fromHeader
	const holder = data?.holder_run_id
	const holderRunId = typeof holder === "string" && HOLDER_RUN_RE.test(holder) ? holder : null
	return { status, message, code: refusalCode(data?.code), diff: data?.diff ?? null, fingerprint, retryAfterSeconds, holderRunId }
}

/** What an approve refusal asks of the card: a prompt (self-approve / critical), a notice kept by the node, or an error. */
export type ApproveRefusalAction =
	| { kind: "self-approve" }
	| { kind: "critical" }
	| { kind: "notice"; notice: ApprovalNotice }
	| { kind: "error"; message: string }

/**
 * Classify a refusal, the R15 code first (a coded drift whose text mentions a critical asset is still a drift):
 * drift → a notice the approver must acknowledge; target_changed / already_in_state → a notice that closes
 * Approve; host_locked / lock_unavailable / rate_limited and the Shuffle refusals (shuffle_check_failed,
 * shuffle_org_shared, shuffle_runs_blocked: the block stays awaiting approval, nothing ran) → a notice to wait until
 * its retry_after_seconds / Retry-After (else waitDefaultSeconds: 30 s, a shared org 5 min) from `nowMs`, when Approve is offered again (never
 * retried by itself); its text is the server's `message`, else the code's fixed text (waitNoticeMessage). An
 * uncoded refusal falls back to the self-approval and critical-asset prompts, else a plain error.
 */
export function classifyApproveRefusal(r: ApproveRefusal, attempt: ApprovalAttempt, nowMs: number = Date.now()): ApproveRefusalAction {
	if (r.code === "drift") {
		const rows = driftRows(r.diff)
		// A drift with nothing to acknowledge (the host went back to how it was queued: no diff, no fingerprint) is
		// not a notice that blocks Approve: its message is said once and the next Approve is judged afresh.
		if (!rows.length || !r.fingerprint) return { kind: "error", message: r.message }
		return {
			kind: "notice",
			notice: {
				kind: "drift",
				message: r.message,
				rows,
				fingerprint: r.fingerprint,
				attempt: { runId: attempt.runId, nodeId: attempt.nodeId, selfApprove: attempt.selfApprove, confirmHostname: attempt.confirmHostname }
			}
		}
	}
	if (r.code === "target_changed" || r.code === "already_in_state" || r.code === "mode_changed") {
		return { kind: "notice", notice: { kind: "closed", code: r.code, message: r.message, rows: driftRows(r.diff) } }
	}
	if (isWaitRefusalCode(r.code)) {
		const untilMs = waitUntilMs(r.retryAfterSeconds, nowMs, waitDefaultSeconds(r.code))
		const message = waitNoticeMessage(r.code, r.message)
		// RB-14: a host lock names the run holding it, so the card can offer to open that run (when the caller may view it)
		const holder = r.code === "host_locked" && r.holderRunId ? { holderRunId: r.holderRunId } : {}
		return { kind: "notice", notice: { kind: "wait", code: r.code, message, retryAfterSeconds: r.retryAfterSeconds, untilMs, ...holder } }
	}
	const action = approveErrorAction({
		status: r.status ?? undefined,
		selfApprove: attempt.selfApprove,
		confirmHostname: attempt.confirmHostname,
		detail: r.message
	})
	if (action === "self-approve") return { kind: "self-approve" }
	if (action === "critical") return { kind: "critical" }
	return { kind: "error", message: r.message }
}

/**
 * RB-6 / RB-29D: what a refused prompt answer leaves on the prompt's card (the run page's and the approvals queue's
 * alike): a 409 `mode_changed` closes the options (no toast: the card says why); a 503 with the server's message (the
 * answer wasn't saved, or may not have been) keeps it as an error notice, the options still enabled to answer again; anything else
 * is no notice (a toast with the server's message). The message is the `{success, message}` body's, never `detail`.
 */
export function promptRefusalNotice(err: unknown): ApprovalNotice | null {
	const r = readApproveRefusal(err)
	if (r.status === 409 && r.code === "mode_changed") return { kind: "closed", code: "mode_changed", message: r.message, rows: [] }
	// only CoPilot's own 503 (a `{success, message}` body) says what happened to the answer: a gateway's bare 503 is a
	// plain toast, never a claim that the prompt is still waiting
	if (r.status === 503 && r.message.trim()) return { kind: "unsaved", message: r.message, rows: [] }
	return null
}
