// SB-6: "Recent runs of a Shuffle workflow" (`shuffle_workflow_runs`), as pure functions (no Vue, no I/O). The block
// reads Shuffle's own record of one workflow's last runs: it runs nothing, uses no app run and needs no approval, so
// any of the customer's workflows qualifies whatever its risk. Here: its texts, a run's status as a pill, a duration,
// and its result (`{workflow_id, workflow_name, runs, count, limit, more, dropped?, listing_truncated?}`, backend
// services/shuffle_runs.py run_recent) as a view, every field read defensively.
//
// The server's texts below are word for word (backend domain/shuffle.py and domain/validate.py). They are fallbacks
// and fixtures only: a server issue or a block's error is always shown as the server sent it. Every string a run
// carries is Shuffle's (scrubbed by CoPilot): untrusted, so callers show it through `visibleText` or mustache.
import type { ShuffleRecentRun, ShuffleRecentRunStep } from "@/types/playbooks.d"
import { clockText, durationText } from "./blockView"
import { RUNS_IN_FOREACH_TEXT, SHUFFLE_RUNS_TYPE } from "./shuffleForeach"

export { SHUFFLE_RUNS_TYPE } from "./shuffleForeach"

/** Whether a block type is "Recent runs of a Shuffle workflow" (backend domain/shuffle.py SHUFFLE_RUNS_TYPES). */
export function isShuffleRunsType(type: unknown): boolean {
	return type === SHUFFLE_RUNS_TYPE
}

/** The most "Recent runs" blocks one run may hold (backend domain/shuffle.py MAX_RUNS_BLOCKS_PER_RUN). */
export const MAX_RUNS_BLOCKS_PER_RUN = 2
/** How many runs an empty limit lists (backend domain/shuffle.py RUNS_LIMIT_DEFAULT). */
export const RUNS_LIMIT_DEFAULT = 5

// --- the server's texts (word for word) ---------------------------------------------------------------------------
/** backend domain/shuffle.py RUNS_RATE_LIMITED. */
export const RUNS_RATE_LIMITED =
	"Shuffle is rate-limiting this organization; the request for this workflow's recent runs was not sent (nothing was run)"
/** backend domain/shuffle.py RUNS_READS_BUSY. */
export const RUNS_READS_BUSY = "Another listing of Shuffle workflow runs is in progress; nothing was asked, try again shortly"
/** backend domain/shuffle.py RUNS_TOO_LARGE. */
export const RUNS_TOO_LARGE = "This workflow's recent runs are too large for CoPilot to list; nothing was run"
/** backend domain/shuffle.py RUNS_LIMIT_INVALID. */
export const RUNS_LIMIT_INVALID = "Choose how many runs to list: 1 to 10"
/** backend domain/shuffle.py RUNS_NOT_IN_FOREACH (a block's error when it is somehow run per item). */
export const RUNS_NOT_IN_FOREACH = "Recent runs of a Shuffle workflow lists one workflow's runs, so it can't run once per item; nothing was sent"
/** backend domain/shuffle.py RUNS_WORKFLOW_NEEDED. */
export const RUNS_WORKFLOW_NEEDED = "Choose which of this customer's Shuffle workflows to list the recent runs of"
/** backend domain/validate.py FIXED_MESSAGES for SB-6's three issue codes. */
export const RUNS_ISSUE_TEXTS: Readonly<Record<string, string>> = {
	shuffle_runs_in_foreach: RUNS_IN_FOREACH_TEXT,
	shuffle_runs_limit_invalid: `${RUNS_LIMIT_INVALID}.`,
	shuffle_runs_too_many_blocks: "A run may hold at most 2 Recent runs of a Shuffle workflow blocks."
}

// --- the builder's own texts ----------------------------------------------------------------------------------------
/** Under the block's settings: what it does, and what it never does. */
export const RUNS_NOTE = "Reads Shuffle's record only: runs nothing, uses no app run."
/** The Shuffle app's group the block is listed in (Apps & Actions). */
export const RUNS_GROUP = "Run history"
/** The workflow picker's label on this block. */
export const RUNS_PICK_LABEL = "Which of this customer's workflows to list the runs of"
export const RUNS_EMPTY_TEXT = "Shuffle has no runs of this workflow in its recent executions"
export const MORE_TAG = "Shuffle has more runs"
export const MORE_HINT = "Shuffle holds more runs of this workflow than were listed: raise How many runs (at most 10), or look in Shuffle."
export const LISTING_CUT_TAG = "Listing cut"
export const LISTING_CUT_HINT = "Shuffle's executions listing was longer than CoPilot reads, so older runs may be missing."
export const DROPPED_HINT = "Entries of Shuffle's listing that belong to another workflow or organization, or repeat a run, are never shown."
export const APP_REFUSED_TEXT = "An app refused inside a success"
export const APP_REFUSED_HINT = "Shuffle reported this run as a success, but one of its steps' apps answered with a refusal."
export const STEPS_UNLISTED_TEXT = "Shuffle didn't list this run's steps"
export const RESULT_CUT_TAG = "Result cut at 16 KB"
export const RESULT_CUT_HINT = "CoPilot keeps the first 16 KB of a run's result; the whole result is in Shuffle."
export const RISK_UNCHECKED_TAG = "Risk not checked"
export const RISK_UNCHECKED_HINT =
	"An app one of its steps uses couldn't be read, so its risk is a guess. Listing its recent runs runs nothing."
/** The same tag on a block that runs the workflow (SH6's read / write / change blocks): its risk is only a guess. */
export const RISK_UNCHECKED_RUN_HINT =
	"An app one of its steps uses couldn't be read, so its risk is a guess: check what the workflow does in Shuffle before running it."
/** Above the picker of a "Recent runs" block: the workflow it lists now ("Lists the runs of: <name>"). */
export const RUNS_CHOSEN_LABEL = "Lists the runs of:"
/** The word beside the chosen workflow's row (with a checkmark: never colour alone). */
export const RUNS_CHOSEN_WORD = "Selected"

/** "1 entry left out" / "N entries left out". */
export function droppedTag(n: number): string {
	return `${n.toLocaleString()} ${n === 1 ? "entry" : "entries"} left out`
}

/** "+ more steps not shown (of N)". */
export function stepsMoreText(total: number): string {
	return `+ more steps not shown (of ${total.toLocaleString()})`
}

/**
 * "N recent run(s) of <name>"; with no run listed, "Recent runs of <name>" (the empty state below says there are
 * none, so the header never repeats it as "0 recent run(s)"). The name is untrusted: shown through visibleText.
 */
export function runsHeader(count: number, name: string): string {
	return count > 0 ? `${count.toLocaleString()} recent run(s) of ${name}` : `Recent runs of ${name}`
}

// --- a run's (or a step's) status as a pill --------------------------------------------------------------------------
export type RunTone = "success" | "error" | "warning" | "neutral"

export interface RunStatusPill {
	/** The word shown; Shuffle's own text (untrusted) for a status this builder doesn't know. */
	word: string
	icon: string
	tone: RunTone
	/** Shuffle's status as sent, for the pill's title (untrusted). */
	raw: string
}

const KNOWN_STATUS: Readonly<Record<string, Omit<RunStatusPill, "raw">>> = {
	FINISHED: { word: "Finished", icon: "carbon:checkmark-filled", tone: "success" },
	SUCCESS: { word: "Succeeded", icon: "carbon:checkmark-filled", tone: "success" },
	ABORTED: { word: "Aborted", icon: "carbon:warning-filled", tone: "error" },
	FAILURE: { word: "Failed", icon: "carbon:warning-filled", tone: "error" },
	FAILED: { word: "Failed", icon: "carbon:warning-filled", tone: "error" },
	EXECUTING: { word: "Running", icon: "carbon:circle-dash", tone: "neutral" },
	// SB-15: parked at a User Input step until someone answers it in Shuffle: neither running nor failed, but a wait
	WAITING: { word: "Waiting", icon: "carbon:time", tone: "warning" },
	SKIPPED: { word: "Skipped", icon: "carbon:skip-forward", tone: "neutral" }
}

/** A status as an icon and a word (never colour alone): FINISHED success, ABORTED/FAILURE error, WAITING warning (SB-15), the rest neutral. */
export function runStatusPill(raw: unknown): RunStatusPill {
	const text = typeof raw === "string" ? raw.trim() : ""
	const known = Object.hasOwn(KNOWN_STATUS, text.toUpperCase()) ? KNOWN_STATUS[text.toUpperCase()] : null
	if (known) return { ...known, raw: text }
	return { word: text || "No status", icon: "carbon:circle-dash", tone: "neutral", raw: text }
}

/**
 * Shuffle's whole seconds through the builder's one duration formatter (RB-19, blockView.durationText at whole-second
 * precision): "under 1 s", "45 s", "3.3 min"; "" for no duration (null, negative or not a whole number).
 */
export function secondsText(s: unknown): string {
	if (typeof s !== "number" || !Number.isSafeInteger(s) || s < 0) return ""
	return durationText(s * 1000, "s")
}

// --- the block's result as a view -------------------------------------------------------------------------------
type RawRun = Partial<Record<keyof ShuffleRecentRun, unknown>>
type RawStep = Partial<Record<keyof ShuffleRecentRunStep, unknown>>

function isRecord(v: unknown): v is Record<string, unknown> {
	return typeof v === "object" && v !== null && !Array.isArray(v)
}

function str(v: unknown): string {
	return typeof v === "string" ? v : ""
}

function count(v: unknown): number | null {
	return typeof v === "number" && Number.isSafeInteger(v) && v >= 0 ? v : null
}

export interface RecentRunStepView {
	label: string
	app: string
	action: string
	pill: RunStatusPill
}

export interface RecentRunView {
	/** The run's index in `runs` (its datapath: `runs.<index>`). */
	index: number
	/** 1-based, newest first as the server sorts them. */
	position: number
	executionId: string | null
	pill: RunStatusPill
	started: { local: string; utc: string } | null
	completed: { local: string; utc: string } | null
	/** "3m 20s", or "" when Shuffle gave no complete pair of times. */
	duration: string
	appRefused: boolean
	steps: RecentRunStepView[]
	/** How many steps the run had (at most 25 are listed). */
	stepCount: number
	stepsTruncated: boolean
	stepsListed: boolean
	result: Record<string, unknown> | null
	resultTruncated: boolean
}

export interface RecentRunsView {
	workflowName: string
	count: number
	more: boolean
	listingCut: boolean
	dropped: number
	rows: RecentRunView[]
	header: string
}

function stepView(raw: unknown): RecentRunStepView | null {
	if (!isRecord(raw)) return null
	const s: RawStep = raw
	return { label: str(s.label), app: str(s.app), action: str(s.action), pill: runStatusPill(s.status) }
}

function runView(raw: RawRun, index: number): RecentRunView {
	const steps = (Array.isArray(raw.steps) ? raw.steps : []).map(stepView).filter((s): s is RecentRunStepView => s !== null)
	const id = typeof raw.execution_id === "string" && raw.execution_id ? raw.execution_id : null
	return {
		index,
		position: index + 1,
		executionId: id,
		pill: runStatusPill(raw.status),
		started: typeof raw.started_at === "string" ? clockText(raw.started_at) : null,
		completed: typeof raw.completed_at === "string" ? clockText(raw.completed_at) : null,
		duration: secondsText(raw.duration_seconds),
		appRefused: raw.app_refused === true,
		steps,
		stepCount: count(raw.step_count) ?? steps.length,
		stepsTruncated: raw.steps_truncated === true,
		stepsListed: raw.steps_listed !== false,
		result: isRecord(raw.result) ? raw.result : null,
		resultTruncated: raw.result_truncated === true
	}
}

/**
 * The block's result as the Data pane shows it, or null when `data` isn't one (a running or failed block, whose
 * error ResultViewer shows). Rows keep the server's order (newest first); a row or step that isn't an object is
 * skipped, never shown as garbage.
 */
export function shuffleRecentRunsView(data: unknown): RecentRunsView | null {
	if (!isRecord(data) || !Array.isArray(data.runs)) return null
	const rows: RecentRunView[] = []
	data.runs.forEach((raw: unknown, index: number) => {
		if (isRecord(raw)) rows.push(runView(raw, index))
	})
	const workflowName = str(data.workflow_name) || str(data.workflow_id)
	const total = count(data.count) ?? rows.length
	const dropped = count(data.dropped) ?? 0
	return {
		workflowName,
		count: total,
		more: data.more === true,
		listingCut: data.listing_truncated === true,
		dropped,
		rows,
		header: runsHeader(rows.length ? total : 0, workflowName)
	}
}
