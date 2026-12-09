// RB-10D: the optional reason a person gives when denying or withdrawing a change action. Pure: a mirror of the backend's
// `app/playbooks/domain/decision_reason.py` (`clean_decision_reason`), so the confirm refuses locally exactly what the
// server would refuse with a 422, in the server's own words. `decisionReason-rb10d.spec.ts` pins the drift against the .py.
// The reason is untrusted text wherever it is shown again (a decided block's `error`): always bound as text, never HTML.

/** The longest reason, in code points, after trimming; a fallback only, the server's `decision_reason_max` wins. */
export const DECISION_REASON_MAX = 500

/** The server's refusal for a reason over `max` code points (`REASON_TOO_LONG`). */
export function REASON_TOO_LONG(max: number): string {
	return `A reason is at most ${max} characters`
}

/** The server's refusal for a hidden character (`REASON_HIDDEN_CHARS`), verbatim. */
export const REASON_HIDDEN_CHARS =
	"A reason can't contain control or invisible characters, or line or paragraph separators (tabs and new lines are fine)"

/** The label a reason is shown under, wherever a decided block's outcome is shown. */
export const REASON_LABEL = "Reason"

/** The characters the server refuses (`_REFUSED_CATEGORIES`: Cc, Cf, Cs, Zl, Zp), but tab and newline (`_ALLOWED_CONTROLS`). */
const REFUSED_CHAR = /[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u
const ALLOWED_CONTROLS = new Set(["\t", "\n"])

export type DecisionReasonCheck =
	| { ok: true; reason: string | null; count: number }
	| { ok: false; message: string; count: number }

function codePoints(text: string): number {
	let n = 0
	for (const _ of text) n++
	return n
}

/**
 * The reason as the server would store it (trimmed, CRLF folded; `null` for none), or why it would refuse it, in the
 * same order as `clean_decision_reason`: a raw value over `4 * max` code points is refused unscanned; CRLF and a lone CR
 * fold to a newline; any refused character (checked before the trim, so an edge U+2028 never slips through); the trim;
 * then the code-point length. `count` is the code points of the trimmed, folded text, for the "n / max" counter.
 */
export function checkDecisionReason(raw: string, max: number = DECISION_REASON_MAX): DecisionReasonCheck {
	const limit = Number.isInteger(max) && max > 0 ? max : DECISION_REASON_MAX
	const value = typeof raw === "string" ? raw : ""
	const text = value.replace(/\r\n/g, "\n").replace(/\r/g, "\n")
	const trimmed = text.trim()
	const count = codePoints(trimmed)
	if (codePoints(value) > 4 * limit) return { ok: false, message: REASON_TOO_LONG(limit), count }
	for (const ch of text) {
		if (!ALLOWED_CONTROLS.has(ch) && REFUSED_CHAR.test(ch)) return { ok: false, message: REASON_HIDDEN_CHARS, count }
	}
	if (!trimmed) return { ok: true, reason: null, count: 0 }
	if (count > limit) return { ok: false, message: REASON_TOO_LONG(limit), count }
	return { ok: true, reason: trimmed, count }
}

/**
 * A denied or withdrawn block's reason (the decider's words, stored as the block's `error`), trimmed; `null` for any
 * other outcome or no reason. Untrusted text: show it only through `visibleText`, as text.
 */
export function decisionReasonOf(row: { status?: string | null; error?: string | null } | null | undefined): string | null {
	if (!row || (row.status !== "denied" && row.status !== "withdrawn")) return null
	const error = typeof row.error === "string" ? row.error.trim() : ""
	return error || null
}
