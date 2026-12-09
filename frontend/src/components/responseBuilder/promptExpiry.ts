// PB-5: a Prompt block nobody answers expires (backend/app/playbooks/domain/prompt_expiry.py): after
// PLAYBOOKS_PROMPT_TTL_HOURS (24 h by default) it settles "expired", nothing after it runs, and an answer is refused
// with a fixed 409. The texts below mirror the backend's, pinned by a drift spec (promptExpiry-pb5.spec.ts). Pure:
// no Vue, no DOM. Every text is whole (never cut or ellipsised).

/** prompt_expiry.py `PROMPT_EXPIRED_REFUSAL`: the 409 an answer to an expired prompt gets. */
export const PROMPT_EXPIRED_TEXT =
	"This prompt expired before anyone answered it, so nothing after it ran. Re-launch the playbook to ask again"

/** prompt_expiry.py `PROMPT_EXPIRED_SUMMARY`: the expired prompt's summary; `{window}` is the answer window. */
export const PROMPT_EXPIRED_SUMMARY_TEMPLATE = "Expired — not answered within {window}"

/** prompt_expiry.py `PROMPT_EXPIRED_SKIP`: why a block after an expired prompt was skipped. */
export const PROMPT_EXPIRED_SKIP_TEXT = "Skipped: the prompt before it expired without an answer"

/** The status word of an expired prompt (an expired change action reads "Approval expired"). */
export const PROMPT_EXPIRED_WORD = "Prompt expired"

/** The result viewer's empty text for an expired prompt. */
export const PROMPT_EXPIRED_EMPTY = "Not answered: the prompt expired"

/** The answer window as words: "1 hour" or "N hours". */
export function promptWindowText(hours: number): string {
	const h = Math.trunc(hours)
	return h === 1 ? "1 hour" : `${h} hours`
}

/** What an expired prompt's summary reads: "Expired — not answered within 24 hours". */
export function expiredPromptSummary(hours: number): string {
	return PROMPT_EXPIRED_SUMMARY_TEMPLATE.replace("{window}", promptWindowText(hours))
}

/** Whether a block's stored data is a Prompt's (an object holding its question as text), whatever its status now. */
export function isPromptData(data: unknown): boolean {
	return data !== null && typeof data === "object" && !Array.isArray(data) && typeof (data as Record<string, unknown>).question === "string"
}

const MINUTE = 60_000
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR

/**
 * How long a prompt has waited, from when it began waiting (epoch ms) to now: "waiting less than a minute",
 * "waiting 5 min", "waiting 3 h" (under 48 hours), "waiting 17 days". A time in the future reads "waiting less than a
 * minute"; an unknown one (NaN) reads "".
 */
export function waitedText(sinceMs: number, nowMs: number): string {
	if (!Number.isFinite(sinceMs) || !Number.isFinite(nowMs)) return ""
	const waited = nowMs - sinceMs
	if (waited < MINUTE) return "waiting less than a minute"
	if (waited < HOUR) return `waiting ${Math.floor(waited / MINUTE)} min`
	if (waited < 48 * HOUR) return `waiting ${Math.floor(waited / HOUR)} h`
	return `waiting ${Math.floor(waited / DAY).toLocaleString()} days`
}

/** prompt_expiry.py `PROMPT_PAST_WINDOW_NOTICE`: an interrupted run's prompt past its window (nothing frozen expires). */
export const PROMPT_PAST_WINDOW_TEXT = "Past its answer window — resuming the run will expire it; cancel the run to close it"

/** What a run that completed because a prompt expired unanswered reads (warning tone). */
export const PROMPT_EXPIRED_STOP_WORD = "Stopped: prompt not answered"

/** The reason shown beside PROMPT_EXPIRED_STOP_WORD on the run page. */
export const PROMPT_EXPIRED_STOP_REASON =
	"A prompt wasn't answered within its window, so the blocks after it were skipped and never ran. Re-launch the playbook to ask again."

/** Whether a block row is an expired Prompt: its data is a prompt's, or (data cut by the run read) its type is `prompt`. */
export function isExpiredPrompt(n: { status: string; data?: unknown; node_type?: string | null }): boolean {
	return n.status === "expired" && (isPromptData(n.data) || n.node_type === "prompt")
}

/**
 * When an open prompt expires (epoch ms), as the server decides it: its seconds left anchored at when the answer was
 * received (`receivedAt`), else its `expiresAt` (ISO); NaN when neither is known (an older server).
 */
export function promptDeadlineMs(expiresInSeconds: number | null | undefined, expiresAt: string | null | undefined, receivedAt: number): number {
	if (typeof expiresInSeconds === "number" && Number.isFinite(expiresInSeconds) && Number.isFinite(receivedAt)) {
		return receivedAt + Math.max(0, expiresInSeconds) * 1000
	}
	const at = typeof expiresAt === "string" ? Date.parse(expiresAt) : Number.NaN
	return Number.isFinite(at) ? at : Number.NaN
}

/**
 * How long an open prompt has left: "expires in N min" (rounded up, never 0) under an hour, "expires in N h" under 48
 * hours, else "expires in N days"; "past its answer window" once the deadline has passed; "" when it is unknown.
 */
export function promptExpiryText(deadlineMs: number, nowMs: number): string {
	if (!Number.isFinite(deadlineMs) || !Number.isFinite(nowMs)) return ""
	const left = deadlineMs - nowMs
	if (left <= 0) return "past its answer window"
	if (left < HOUR) return `expires in ${Math.max(1, Math.ceil(left / MINUTE))} min`
	if (left < 48 * HOUR) return `expires in ${Math.floor(left / HOUR)} h`
	return `expires in ${Math.floor(left / DAY).toLocaleString()} days`
}
