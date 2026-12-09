// RB-5 / RB-6: what a Prompt block's card offers, as a pure model (no Vue, no I/O). Its options are answerable only on a
// run still open: the server refuses an answer on a finished, failed, cancelled or interrupted run (409, the texts
// mirrored below), and on a run whose endpoint mode changed since launch (409 `mode_changed`). There is no per-caller
// flag for a prompt, so the card reads the run's own status and `mode_changed`; a run it can't read stays answerable
// (the server decides, and a refusal is shown message-first). RB-29D: an answer the server couldn't save (503) is kept on
// the card as an error notice, the options left enabled to answer again. A prompt has no Deny: once its mode changed, the run's
// cancel (offered only with `can_cancel`) is its only way out, and the card says so, or who may.
import type { ApprovalNotice } from "./approvalCard"
import { MODE_CHANGED_TITLE } from "./approvalCard"
import { own } from "./blockView"

/** Mirrors executor.py `_FAILED_PROMPT` (RB-5). */
export const FAILED_PROMPT_TEXT =
	"This run stopped because CoPilot hit an internal error, so its prompts can't be answered. Re-launch the playbook to act"
/** Mirrors executor.py `_FINISHED_PROMPT` (RB-5). */
export const FINISHED_PROMPT_TEXT = "This run has finished, so its prompts can't be answered"
/** Mirrors executor.py `_CANCELLED_PROMPT` (R17). */
export const CANCELLED_PROMPT_TEXT = "This run was cancelled, so its prompts can't be answered"
/** Mirrors executor.py `_INTERRUPTED_DECISION` (R18): the server sends it to a prompt answer on an interrupted run too. */
export const INTERRUPTED_PROMPT_TEXT =
	"This run was interrupted (a backend restart, or a block that timed out); resume it before deciding its blocks"
/** Mirrors executor.py `PROMPT_CLOSE_HINT` (RB-6): a prompt has no Deny, so a refused one is closed by cancelling the run. */
export const PROMPT_CLOSE_HINT = "Cancel the run to close this prompt."
/**
 * Mirrors executor.py `PROMPT_NOT_SAVED` (RB-29): a 503 on an answer the server couldn't save; the prompt stays open. The
 * card shows the server's own message, never this text in its place (a 503 without one confirms nothing): it is kept so
 * the specs answer with the server's exact words, pinned by a drift test.
 */
export const PROMPT_NOT_SAVED_TEXT = "The answer wasn't saved. The prompt is still waiting: answer it again"
/** RB-6: a `mode_changed` refusal that came back without a message (never expected: the server always sends one). */
export const MODE_CHANGED_PROMPT_FALLBACK = `Endpoint actions changed mode (live or simulated) since this run was launched, so this prompt can't be answered. ${PROMPT_CLOSE_HINT}`

/** The run statuses on which no prompt is answered, each with the server's own refusal text. */
const FROZEN_PROMPT_TEXT: Readonly<Record<string, string>> = {
	completed: FINISHED_PROMPT_TEXT,
	failed: FAILED_PROMPT_TEXT,
	cancelled: CANCELLED_PROMPT_TEXT,
	interrupted: INTERRUPTED_PROMPT_TEXT
}

/**
 * RB-6: who may close a prompt nobody can answer, for a caller the server doesn't let cancel the run (`can_cancel`
 * false): the same rule as run_access.cancel_basis (the launcher, an admin, or someone who may decide one of its blocks).
 */
export const PROMPT_CLOSE_WHO =
	"Only the run's launcher, an admin or someone who can decide one of its blocks can cancel the run to close this prompt."

export interface PromptModeNotice {
	title: string
	/** The server's fixed text (shown through visibleText), without the close hint a 409's message ends with. */
	message: string
	/** How the prompt is closed: PROMPT_CLOSE_HINT for a caller who may cancel the run, else PROMPT_CLOSE_WHO. */
	hint: string
	/** True when the server says this caller may cancel the run (`can_cancel`): the card then offers Cancel run. */
	cancel: boolean
	/** True when it comes from a refused answer (role=alert), false when the run read says so up front (role=status). */
	refused: boolean
}

export interface PromptCardView {
	answerable: boolean
	/** Why nothing can be answered on this run ('' while it can be, or when the mode notice says why). */
	lockText: string
	modeNotice: PromptModeNotice | null
	/**
	 * RB-29D: the last answer wasn't saved (503): the server's message, shown as an error notice; it never disables the
	 * options. Absent when there is none, or the notice carries no message (nothing confirmed the prompt still waits).
	 */
	errorText?: string
}

/** A 409 `mode_changed` message ends with the server's close hint; the card words that line itself (who may cancel). */
function withoutCloseHint(text: string): string {
	const t = text.trim()
	return t.endsWith(PROMPT_CLOSE_HINT) ? t.slice(0, t.length - PROMPT_CLOSE_HINT.length).trim() : t // rb-allow-slice: drops the server's trailing hint, worded again below
}

/**
 * What the prompt card shows: a completed, failed or cancelled run answers nothing and says why in the server's words;
 * otherwise a `mode_changed` refusal kept for this block, else the run's own `mode_changed`, shows the mode notice and
 * disables the options (an interrupted run included: the server never lets one resume while its mode changed, so its
 * "resume it first" line would be a dead end); an interrupted run says to resume it; anything else (an open run, or a
 * run not read yet) is answerable. `canCancel` is the server's `can_cancel` for this caller: the notice offers Cancel
 * run only with it, and otherwise says who may close the prompt (unknown, as from a partial context, reads as allowed:
 * the server decides, and the cancel route refuses anyone else).
 */
export function promptCardView(o: {
	runStatus?: string | null
	modeChanged?: string | null
	notice?: ApprovalNotice | null
	canCancel?: boolean | null
}): PromptCardView {
	const status = String(o.runStatus ?? "")
	const lock = own(FROZEN_PROMPT_TEXT, status)
	if (lock && status !== "interrupted") return { answerable: false, lockText: `${lock}.`, modeNotice: null }
	const modeChanged = typeof o.modeChanged === "string" ? o.modeChanged.trim() : ""
	const cancel = o.canCancel !== false
	const hint = cancel ? PROMPT_CLOSE_HINT : PROMPT_CLOSE_WHO
	const n = o.notice
	const unsaved = n && n.kind === "unsaved" ? n.message.trim() : ""
	const error = unsaved ? { errorText: unsaved } : {}
	if (n && n.kind === "closed" && n.code === "mode_changed") {
		const given = typeof n.message === "string" ? withoutCloseHint(n.message) : ""
		const fallback = withoutCloseHint(MODE_CHANGED_PROMPT_FALLBACK)
		return {
			answerable: false,
			lockText: "",
			modeNotice: { title: MODE_CHANGED_TITLE, message: given || modeChanged || fallback, hint, cancel, refused: true }
		}
	}
	if (modeChanged) {
		return { answerable: false, lockText: "", modeNotice: { title: MODE_CHANGED_TITLE, message: modeChanged, hint, cancel, refused: false } }
	}
	if (lock) return { answerable: false, lockText: `${lock}.`, modeNotice: null, ...error }
	return { answerable: true, lockText: "", modeNotice: null, ...error }
}
