// SB-15: a Shuffle workflow that pauses at a User Input step, as pure functions (no Vue, no I/O, no imports, so every
// surface reads the same rule without an import cycle: shuffle.ts imports blockView.ts, which imports this).
//
// A write or change block whose Shuffle run is parked at a User Input step nobody answered is `interrupted` with
// `data.shuffle_waiting === true` (backend domain/shuffle.py `waiting_for_input`): the steps before it ran, the rest runs
// once someone answers it in Shuffle. Only Skip is offered (never Re-run: a second run would start while the first
// waits), and Check in Shuffle settles it once it is answered. A read block that reached a User Input step is an `error`
// with `data.shuffle_stopped_at_input === true`: a read never waits for a person, so CoPilot asked Shuffle to stop it.
//
// The server's texts below are copied word for word from backend domain/shuffle.py. They are fallbacks and test
// fixtures only: the server's own `message`, `error` and `summary` are always the ones shown.

// --- the server's texts (word for word) -----------------------------------------------------------------------------
/** backend RUN_WAITING_INPUT: the error of a write or change parked at a User Input step. */
export const RUN_WAITING_INPUT =
	"The Shuffle workflow is waiting for someone to answer a User Input step in Shuffle; CoPilot didn't answer it and stopped waiting"
/** backend RUN_WAITING_INPUT_READ: the error of a read that reached a User Input step. */
export const RUN_WAITING_INPUT_READ =
	"This Shuffle read workflow stopped at a User Input step, which a read never should; CoPilot didn't answer it and asked Shuffle to stop the run"
/** backend WAITING_INPUT_SUMMARY: the summary of a write or change parked at a User Input step. */
export const WAITING_INPUT_SUMMARY = "The Shuffle run is waiting for someone to answer a User Input step in Shuffle"
/** backend WAITING_INPUT_SKIP: the summary of a block skipped (for now) behind a waiting block. */
export const WAITING_INPUT_SKIP = "Skipped for now: an upstream Shuffle workflow is waiting for someone to answer a User Input step in Shuffle"
/** backend OUTCOME_STILL_WAITING: a check in Shuffle whose record still reads WAITING. */
export const OUTCOME_STILL_WAITING =
	"Shuffle's record shows the run is still waiting for someone to answer a User Input step in Shuffle; check it again once it is answered"
/** backend RERUN_WHILE_WAITING: the 409 of a Re-run asked for a block whose run still waits. */
export const RERUN_WHILE_WAITING =
	"This block's Shuffle run is still waiting for someone to answer a User Input step in Shuffle, so it can't be run again; answer it in Shuffle and check the block in Shuffle, or skip it"
/** backend RISK_REASON_USER_INPUT: one of a workflow's `risk_reasons`. */
export const RISK_REASON_USER_INPUT = "A User Input trigger pauses the workflow until someone answers it in Shuffle, which CoPilot can't see or answer"

// --- the builder's own words ------------------------------------------------------------------------------------------
/** A waiting block's status (icon plus word, warning tone). */
export const WAITING_INPUT_VIEW = { word: "Waiting for User Input in Shuffle", icon: "carbon:help-filled", tone: "warning" } as const
/** A read stopped at a User Input step (icon plus word, warning tone): never "Waiting". */
export const STOPPED_AT_INPUT_VIEW = { word: "Stopped at User Input", icon: "carbon:warning-alt", tone: "warning" } as const
/** What to do about a waiting block when Check in Shuffle is offered. */
export const WAITING_INPUT_HINT = "Answer it in Shuffle, then use Check in Shuffle"
/** What to do about a waiting block when Check in Shuffle isn't offered to this caller. */
export const WAITING_INPUT_HINT_NO_CHECK = "Answer it in Shuffle"
/** Beside the step that reads WAITING. */
export const WAITING_STEP_NOTE = "waiting for an answer"
/** The run timeline's duration column for a waiting block. */
export const WAITING_IN_FLIGHT = "waiting for User Input in Shuffle"
/** The interrupted-run banner's headline when the run only waits for a User Input answer. */
export const WAITING_RUN_HEADLINE = "Waiting for a User Input answer in Shuffle"
/** The banner's detail when the run only waits. */
export const WAITING_RUN_DETAIL =
	"Nothing after it runs until someone answers the User Input step in Shuffle. Then use Check in Shuffle on the block, or Skip it."
/** The banner's reason naming the waiting blocks. */
export const WAITING_BANNER_REASON = "Waiting for a User Input answer in Shuffle: answer it there, then use Check in Shuffle, or Skip it"
/** The recovery card's detail for a waiting block. */
export const WAITING_CARD_DETAIL =
	"Its steps before the User Input step ran; the rest runs in Shuffle once someone answers it. Re-run isn't offered: a second run would start while this one waits. Skip leaves the Shuffle run as it is and skips the blocks that read its result."
/** The Skip confirmation's text for a waiting block: its Shuffle run stays parked and can still go on in Shuffle. */
export const WAITING_SKIP_CONFIRM =
	"CoPilot stops waiting and skips the blocks that read its result. The Shuffle run stays parked at its User Input step: if someone answers it in Shuffle, the rest of that workflow still runs there. Abort it in Shuffle if it must not run."
/** The card's footer button for a waiting block when Check in Shuffle is offered (opens the Build pane's recovery card). */
export const WAITING_CARD_ACTION = "Check or skip"
/** The same button when Check in Shuffle isn't offered to this caller. */
export const WAITING_CARD_ACTION_NO_CHECK = "What to do"
/** The Data pane's link to the block's recovery card (Check in Shuffle and Skip sit there, in the Build pane). */
export const WAITING_GO_TO_CARD = "Go to its recovery card"
/** The run's status word on the End card and the End block when the run only waits (with the ok count). */
export const WAITING_RUN_OUTCOME = "waiting for a User Input answer in Shuffle"
/** The heading over a workflow's `risk_reasons`. */
export const RISK_REASONS_HEAD = "Why it needs approval"
/** A for-each row that stopped at a User Input step. */
export const STOPPED_ROW_WORD = "Stopped at a User Input step"
/** The same row when CoPilot asked Shuffle to stop its run. */
export const STOPPED_ROW_ABORT_WORD = "Stopped at a User Input step (CoPilot asked Shuffle to stop it)"
/** A for-each row reading `waiting` (a defensive alias: the server sends `stopped_at_input`, since only reads loop). */
export const WAITING_ROW_WORD = "Waiting for User Input"
/** The run log's final word when the run only waits. */
export const WAITING_FINAL_WORD = "WAITING FOR USER INPUT IN SHUFFLE"

function plainObject(v: unknown): v is Record<string, unknown> {
	return v !== null && typeof v === "object" && !Array.isArray(v)
}

/**
 * Whether a block is a Shuffle write or change still parked at a User Input step nobody answered (backend
 * `waiting_for_input`): `interrupted`, flagged `shuffle_waiting === true`, with no `shuffle_outcome` and no final
 * `shuffle_checked`.
 */
export function isShuffleWaiting(status: unknown, data: unknown): boolean {
	if (status !== "interrupted" || !plainObject(data) || data.shuffle_waiting !== true) return false
	if (data.shuffle_outcome !== undefined && data.shuffle_outcome !== null) return false
	const checked = data.shuffle_checked
	return !(plainObject(checked) && checked.final === true)
}

/** Whether a block is a Shuffle read that reached a User Input step and was asked to stop (an `error`). */
export function isShuffleStoppedAtInput(status: unknown, data: unknown): boolean {
	return status === "error" && plainObject(data) && data.shuffle_stopped_at_input === true
}

/** Whether a Shuffle step status reads WAITING (any case, trimmed). */
export function isWaitingStepStatus(s: unknown): boolean {
	return typeof s === "string" && s.trim().toUpperCase() === "WAITING"
}

/** The ids of the blocks that wait for a User Input answer in Shuffle. */
export function waitingInputIds(nodes: readonly { node_id: string; status: string; data?: unknown }[] | null | undefined): string[] {
	return (nodes || []).filter(n => isShuffleWaiting(n.status, n.data)).map(n => n.node_id)
}

/** Whether the run's interrupted blocks all wait for a User Input answer in Shuffle (at least one is interrupted). */
export function onlyWaitsForShuffleInput(nodes: readonly { status: string; data?: unknown }[] | null | undefined): boolean {
	const interrupted = (nodes || []).filter(n => n.status === "interrupted")
	return interrupted.length > 0 && interrupted.every(n => isShuffleWaiting(n.status, n.data))
}
