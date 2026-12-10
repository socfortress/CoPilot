// SB-7: Shuffle read blocks in a bounded for-each, as pure functions (no Vue, no I/O). Which blocks may loop over a
// list (only a Shuffle *read* block among the Shuffle run blocks, never "Recent runs", never a change block), the note
// the Advanced tab shows for the two that may, and a for-each Shuffle block's result (`runs`, `not_sent`, `item_cap`,
// the item start records and those of earlier attempts) as a view, every field read defensively.
//
// The texts below are the server's, word for word (backend domain/shuffle.py and domain/validate.py). They are only
// used before the server answers (the toggle) and to recognise a row; a server issue or a row's error is always shown
// as the server sent it. Every string a row carries is untrusted: callers show it through `visibleText` or mustache.
import { attemptText } from "./blockView"
import { isShuffleType, SHUFFLE_ACTION_TYPE, SHUFFLE_DATASTORE_TYPE, SHUFFLE_WORKFLOW_TYPE } from "./shuffle"
import {
	DATASTORE_FOREACH_READ_NOTE,
	DATASTORE_FOREACH_WRITE_NOTE,
	DATASTORE_LIST_IN_FOREACH_TEXT,
	datastoreListMode,
	MAX_DATASTORE_FOREACH_ITEMS
} from "./shuffleDatastore"
import { FILE_IN_FOREACH_TEXT, isShuffleFileType } from "./shuffleFiles"
import { STOPPED_ROW_ABORT_WORD, STOPPED_ROW_WORD, WAITING_ROW_WORD } from "./shuffleWaiting"

/** The most items a Shuffle block's for-each runs over (backend domain/shuffle.py MAX_SHUFFLE_FOREACH_ITEMS). */
export const MAX_SHUFFLE_FOREACH_ITEMS = 10
/** The most Shuffle app runs one run may make (backend domain/shuffle.py MAX_SHUFFLE_BLOCKS_PER_RUN). */
export const MAX_SHUFFLE_APP_RUNS = 10
/** The Shuffle run blocks that may run once per item: the reads only (backend domain/shuffle.py SHUFFLE_FOREACH_TYPES). */
export const SHUFFLE_FOREACH_TYPES: ReadonlySet<string> = new Set([SHUFFLE_ACTION_TYPE.read, SHUFFLE_WORKFLOW_TYPE.read])
/** SB-6: "Recent runs of a Shuffle workflow" (backend domain/shuffle.py SHUFFLE_RUNS_TYPE): never in a for-each. */
export const SHUFFLE_RUNS_TYPE = "shuffle_workflow_runs"

// --- the server's texts (word for word) ---------------------------------------------------------------------------
/** backend domain/validate.py FIXED_MESSAGES["shuffle_in_foreach"]. */
export const SHUFFLE_IN_FOREACH_TEXT = "Only a Shuffle read block can run inside a for-each (at most 10 items)."
/**
 * RB-2: backend domain/validate.py LOGIC_IN_FOREACH (FIXED_MESSAGES["logic_in_foreach"]), character for character: a
 * Decision, Prompt, Join or Sub-playbook block never runs in a for-each.
 */
export const LOGIC_IN_FOREACH_TEXT = "A Decision, Prompt, Join or Sub-playbook block can't run in a for-each. To act on the items that match, filter the list first, then loop."
/** RB-2: backend domain/validate.py LOGIC_FOREACH_TYPES: the logic blocks that never loop over a list. */
export const LOGIC_FOREACH_TYPES: ReadonlySet<string> = new Set(["decision", "prompt", "join", "subplaybook"])
/** backend domain/validate.py FIXED_MESSAGES[RUNS_ISSUE_FOREACH] ("shuffle_runs_in_foreach"). */
export const RUNS_IN_FOREACH_TEXT = "Recent runs of a Shuffle workflow lists one workflow's runs; it can't run inside a for-each."
/** backend domain/shuffle.py NOT_SENT_PREFIX: every "not sent" row's error starts with it. */
export const NOT_SENT_PREFIX = "Not sent: "
/** backend domain/shuffle.py RUN_CAP_REACHED: an item the run's app-run cap left unsent. */
export const RUN_CAP_REACHED = "Not sent: a run may make at most 10 Shuffle app runs"
/** backend domain/shuffle.py FOREACH_ITEMS_CUT (the `item_cap.note` the server sends; a fallback only). */
export const FOREACH_ITEMS_CUT = "a Shuffle block runs over at most 10 items"
/** backend domain/shuffle.py FOREACH_NOT_CHECKABLE: why a for-each Shuffle block is never checked in Shuffle. */
export const FOREACH_NOT_CHECKABLE = "A for-each Shuffle block only reads, so there is nothing to settle in Shuffle; run it again instead"

// --- the builder's own texts ----------------------------------------------------------------------------------------
/** A change block's for-each refusal (the Advanced tab's wording since D16). */
export const CHANGE_NO_LOOP_TEXT = "A change block can't loop over a list — it runs once."
/** The Advanced tab's note on a Shuffle read block. */
export const SHUFFLE_FOREACH_NOTE = "At most 10 items; each item is one Shuffle app run of the run's 10"
/** The tag on a row whose item text the server had to cut. */
export const SHORTENED_TAG = "shortened"
export const SHORTENED_HINT = "CoPilot shows at most 500 characters of an item; what this item ran with is in the block's stored inputs."
/** Said when every item was left unsent by the run's app-run cap (a for-each read run again after a restart). */
export const RUN_CAP_RELAUNCH = "No item was sent: this run had already made its 10 Shuffle app runs. Launch the playbook again to run them."
/**
 * Beside the Re-run of an interrupted for-each Shuffle read: the interrupted attempt stays counted against the run's
 * Shuffle app runs (backend services/executor.py _WriteBudget: as many as its list could have sent, the whole 10 when
 * the launch can't count the list), so a Re-run may have none left and send nothing.
 */
export const RERUN_BUDGET_NOTE =
	"A Re-run counts against this run's 10 Shuffle app runs, and the interrupted attempt stays counted; when none are left, every item is Not sent. Launch the playbook again instead."
/** Leads the server's FOREACH_NOT_CHECKABLE text where Check in Shuffle would otherwise be. */
export const NOT_CHECKABLE_LEAD = "Check in Shuffle isn't offered for this block: "

/** A Shuffle execution id as the backend records it (`SHUFFLE_ID`): letters, digits and dashes, at most 64. */
const EXECUTION_ID_RE = /^[A-Z0-9-]{1,64}$/i
/** The highest attempt number an earlier item record may carry (backend domain/shuffle.py _MAX_ATTEMPT). */
const MAX_ATTEMPT = 10_000

/**
 * SB-15: `stopped_at_input` is an item whose read run reached a User Input step and was asked to stop in Shuffle (the
 * loop stops after it); `waiting` is accepted as a defensive alias (the server never sends it: only reads loop, and a
 * read never waits for a person).
 */
export type ShuffleForeachStatus = "ok" | "empty" | "error" | "interrupted" | "cancelled" | "not_sent" | "stopped_at_input" | "waiting"
export type ShuffleForeachTone = "success" | "error" | "warning" | "muted"

const STATUSES: readonly ShuffleForeachStatus[] = ["ok", "empty", "error", "interrupted", "cancelled", "not_sent", "stopped_at_input", "waiting"]
const STATUS_WORDS: Readonly<Record<ShuffleForeachStatus, string>> = {
	ok: "OK",
	empty: "No data",
	error: "Error",
	interrupted: "Interrupted",
	cancelled: "Cancelled",
	not_sent: "Not sent",
	stopped_at_input: STOPPED_ROW_WORD,
	waiting: WAITING_ROW_WORD
}
const STATUS_TONES: Readonly<Record<ShuffleForeachStatus, ShuffleForeachTone>> = {
	ok: "success",
	empty: "muted",
	error: "error",
	interrupted: "warning",
	cancelled: "muted",
	not_sent: "muted",
	stopped_at_input: "warning",
	waiting: "warning"
}

function isRecord(v: unknown): v is Record<string, unknown> {
	return typeof v === "object" && v !== null && !Array.isArray(v)
}

/** A whole number in `min..max`, else null (a boolean is never one). */
function intIn(v: unknown, min: number, max: number): number | null {
	return typeof v === "number" && Number.isSafeInteger(v) && v >= min && v <= max ? v : null
}

/** A for-each Shuffle item's index (`0..MAX_SHUFFLE_FOREACH_ITEMS-1`), else null (backend item_index). */
function itemIndex(v: unknown): number | null {
	return intIn(v, 0, MAX_SHUFFLE_FOREACH_ITEMS - 1)
}

function executionIdOf(v: unknown): string | null {
	return typeof v === "string" && EXECUTION_ID_RE.test(v) ? v : null
}

function countOf(v: unknown): number | null {
	return intIn(v, 0, Number.MAX_SAFE_INTEGER)
}

function statusOf(v: unknown): ShuffleForeachStatus {
	const found = STATUSES.find(s => s === v)
	return found ?? "error"
}

/** Whether a block type is one of the Shuffle read blocks that may run once per item. */
export function isShuffleForeachType(type: unknown): boolean {
	return typeof type === "string" && SHUFFLE_FOREACH_TYPES.has(type)
}

/** SB-9: whether a block type is a Shuffle datastore read or write, which may run once per item (never a delete). */
export function isDatastoreForeachType(type: unknown): boolean {
	return type === SHUFFLE_DATASTORE_TYPE.read || type === SHUFFLE_DATASTORE_TYPE.write
}

/**
 * The most items a for-each of this block type runs over when it has a cap of its own (backend foreach_item_limit):
 * 10 for a Shuffle read block, 25 for a datastore read or write, else null (the engine's general cap).
 */
export function foreachItemLimit(type: unknown): number | null {
	if (isShuffleForeachType(type)) return MAX_SHUFFLE_FOREACH_ITEMS
	if (isDatastoreForeachType(type)) return MAX_DATASTORE_FOREACH_ITEMS
	return null
}

/** RB-2: whether a block type is a logic block that never loops (validate.py LOGIC_FOREACH_TYPES). */
export function isLogicForeachType(type: unknown): boolean {
	return typeof type === "string" && LOGIC_FOREACH_TYPES.has(type)
}

/**
 * RB-2 (executor.py `_looped_logic`, validate.py `foreach_logic_refusal`): a logic block given a for-each. The server
 * refuses it at run time and skips every reader and edge target for good; a Join never counts it as a branch taken.
 */
export function isLoopedLogic(node: { type?: unknown; foreach?: unknown } | null | undefined): boolean {
	return !!node && !!node.foreach && isLogicForeachType(node.type)
}

/**
 * Why a block may not loop over a list, as the server would say it, or null when it may: "Recent runs" never does, a
 * Shuffle run block other than a read never does (write, change and the generic workflow type), and a change block
 * never does. A datastore block follows its risk, as on the server, and (SB-9, `bindings` given) a datastore read
 * listing its category never loops (shuffle_datastore_list_in_foreach). SB-26: "Read a Shuffle file" never loops.
 * RB-2: a Decision, Prompt, Join or Sub-playbook block never loops (validate.py logic_in_foreach).
 */
export function foreachRefusal(type: unknown, risk: unknown, bindings?: Readonly<Record<string, unknown>> | null): string | null {
	if (type === SHUFFLE_DATASTORE_TYPE.read && datastoreListMode(bindings)) return DATASTORE_LIST_IN_FOREACH_TEXT
	if (type === SHUFFLE_RUNS_TYPE) return RUNS_IN_FOREACH_TEXT
	// SB-26: "Read a Shuffle file" reads one file the analyst chose (shuffle_file_read_in_foreach)
	if (isShuffleFileType(type)) return FILE_IN_FOREACH_TEXT
	if (isShuffleType(type) && !isShuffleForeachType(type)) return SHUFFLE_IN_FOREACH_TEXT
	// RB-2: the logic blocks never loop (logic_in_foreach); filter the list first, then loop the blocks that act
	if (isLogicForeachType(type)) return LOGIC_IN_FOREACH_TEXT
	if (risk === "change") return CHANGE_NO_LOOP_TEXT
	return null
}

/** The Advanced tab's note on a block that may loop: the Shuffle read blocks and (SB-9) the datastore read and write. */
export function foreachNote(type: unknown): string | null {
	if (isShuffleForeachType(type)) return SHUFFLE_FOREACH_NOTE
	if (type === SHUFFLE_DATASTORE_TYPE.read) return DATASTORE_FOREACH_READ_NOTE
	if (type === SHUFFLE_DATASTORE_TYPE.write) return DATASTORE_FOREACH_WRITE_NOTE
	return null
}

/**
 * Whether a block's result is a for-each Shuffle block's, which the server never offers to check in Shuffle (backend
 * services/runs.py shuffle_outcome_checkable): a Shuffle run block whose data holds item start records, or the
 * generic for-each keys `results` and `count`. Deliberately Shuffle run blocks only (SB-9): a datastore loop has no
 * Shuffle app run, so runRecovery's app-run notes (FOREACH_NOT_CHECKABLE, RERUN_BUDGET_NOTE) never apply to it;
 * ShuffleForeachRuns shows its rows through its `nodeType`.
 */
export function isShuffleForeachResult(nodeType: unknown, data: unknown): boolean {
	if (!isShuffleType(nodeType) || !isRecord(data)) return false
	return "shuffle_item_runs" in data || ("results" in data && "count" in data)
}

export interface ShuffleForeachRowView {
	/** The item's index in the list (0-based, as the server sends it). */
	index: number
	/** The item's place in the list (1-based, as shown). */
	position: number
	/** The item text exactly as the server sent it (never cut here). Untrusted. */
	item: string
	itemTruncated: boolean
	status: ShuffleForeachStatus
	statusWord: string
	tone: ShuffleForeachTone
	/** The server's fixed text, verbatim (a "Not sent" row's included); null when none. */
	error: string | null
	/** Shuffle's answer for an `ok` item (bounded by the server). Untrusted. */
	result: Record<string, unknown> | null
	resultTruncated: boolean
	executionId: string | null
	/** SB-15: a `stopped_at_input` item whose run CoPilot asked Shuffle to stop. */
	abortRequested: boolean
	/**
	 * SB-16: a workflow item's step results as the row carries them (the server keeps at most 16 KB in all), with its
	 * `step_results_truncated`; null when the row has none. Untrusted.
	 */
	stepData: { step_results: Record<string, unknown>; step_results_truncated: boolean } | null
	/**
	 * SB-16: when the row's copy of the step results was cut, the item's own step results from the block's `items`
	 * (`items[index]`, the item's whole ok output: up to 64 KB of step results), with its `step_results_truncated`;
	 * null when the row's copy is whole or the item carries none. Untrusted.
	 */
	itemStepData: { step_results: Record<string, unknown>; step_results_truncated: boolean } | null
}

export interface ShuffleItemRunView {
	item: number
	executionId: string
	startedAt: string | null
}

export interface ShufflePreviousRunView extends ShuffleItemRunView {
	attempt: number
}

export interface ShuffleForeachView {
	rows: ShuffleForeachRowView[]
	count: number | null
	ok: number | null
	failed: number | null
	notSent: number | null
	/** SB-15: how many items stopped at a User Input step (the server's count; never counted as failed). */
	stoppedAtInput: number | null
	itemCap: { limit: number; total: number; note: string } | null
	/** This attempt's item start records (each item's Shuffle run as it started), in item order. */
	started: ShuffleItemRunView[]
	/** Earlier attempts' item start records, oldest first. Never their org reference or workflow id. */
	previous: ShufflePreviousRunView[]
	/** Every item was left unsent by the run's app-run cap. */
	allRunCapped: boolean
}

/**
 * Whether a row's error is the run's app-run cap (RUN_CAP_REACHED). Matched by its prefix and its "Shuffle app runs"
 * wording rather than the whole text, so a change of the limit in the server's sentence still reads as the cap.
 */
export function isRunCapError(error: string | null): boolean {
	return typeof error === "string" && error.startsWith(NOT_SENT_PREFIX) && error.includes("Shuffle app runs")
}

/** An earlier attempt's label, as the rest of the builder words attempts: 0 is the first run, N is "Re-run attempt N". */
export function attemptLabel(attempt: number): string {
	return attemptText(attempt) || "First run"
}

function startedAtOf(v: unknown): string | null {
	return typeof v === "string" && v.trim() ? v : null
}

function itemRunsOf(raw: unknown): ShuffleItemRunView[] {
	if (!Array.isArray(raw)) return []
	const byItem = new Map<number, ShuffleItemRunView>()
	for (const entry of raw) {
		if (!isRecord(entry)) continue
		const item = itemIndex(entry.item)
		const executionId = executionIdOf(entry.execution_id)
		if (item === null || executionId === null) continue
		byItem.set(item, { item, executionId, startedAt: startedAtOf(entry.started_at) })
	}
	return [...byItem.keys()].sort((a, b) => a - b).map(i => byItem.get(i) as ShuffleItemRunView)
}

function previousRunsOf(raw: unknown): ShufflePreviousRunView[] {
	if (!Array.isArray(raw)) return []
	const out: ShufflePreviousRunView[] = []
	for (const entry of raw) {
		if (!isRecord(entry)) continue
		const item = itemIndex(entry.item)
		const attempt = intIn(entry.attempt, 0, MAX_ATTEMPT)
		const executionId = executionIdOf(entry.execution_id)
		if (item === null || attempt === null || executionId === null) continue
		out.push({ attempt, item, executionId, startedAt: startedAtOf(entry.started_at) })
	}
	return out
}

function itemCapOf(raw: unknown): ShuffleForeachView["itemCap"] {
	if (!isRecord(raw)) return null
	const limit = countOf(raw.limit)
	const total = countOf(raw.total)
	if (limit === null || total === null || typeof raw.note !== "string" || !raw.note) return null
	return { limit, total, note: raw.note }
}

function stepDataOf(entry: unknown): ShuffleForeachRowView["stepData"] {
	return isRecord(entry) && isRecord(entry.step_results)
		? { step_results: entry.step_results, step_results_truncated: entry.step_results_truncated === true }
		: null
}

function rowsOf(raw: unknown, started: readonly ShuffleItemRunView[], limit: number, items: unknown = null): ShuffleForeachRowView[] {
	if (!Array.isArray(raw)) return []
	const itemList = Array.isArray(items) ? items : []
	const startedId = new Map(started.map(s => [s.item, s.executionId]))
	const rows: ShuffleForeachRowView[] = []
	for (const entry of raw) {
		if (!isRecord(entry)) continue
		const index = intIn(entry.index, 0, limit - 1)
		if (index === null) continue
		const status = statusOf(entry.status)
		const abortRequested = status === "stopped_at_input" && entry.abort_requested === true
		const stepData = stepDataOf(entry)
		rows.push({
			index,
			position: index + 1,
			item: typeof entry.item === "string" ? entry.item : "",
			itemTruncated: entry.item_truncated === true,
			status,
			statusWord: abortRequested ? STOPPED_ROW_ABORT_WORD : STATUS_WORDS[status],
			tone: STATUS_TONES[status],
			error: typeof entry.error === "string" && entry.error ? entry.error : null,
			result: isRecord(entry.result) ? entry.result : null,
			resultTruncated: entry.result_truncated === true,
			executionId: executionIdOf(entry.execution_id) ?? startedId.get(index) ?? null,
			abortRequested,
			stepData,
			// items[i] is the i-th item's whole output (the server builds runs and items from the same results, in order)
			itemStepData: stepData?.step_results_truncated ? stepDataOf(itemList[index]) : null
		})
	}
	return rows.sort((a, b) => a.index - b.index)
}

/**
 * A for-each Shuffle block's result as a view, or null when its data carries none of `runs`, `shuffle_item_runs` or
 * `previous_shuffle_item_runs`. Rows come in item order; an item's text is kept whole; counts are the server's numbers
 * (never recomputed). `nodeType` sets how many rows a loop may have (foreachItemLimit: SB-9's datastore loop runs over
 * 25 items, a Shuffle read's over 10); the item start records keep the Shuffle read's 0..9. Pure.
 */
export function shuffleForeachView(data: unknown, nodeType?: unknown): ShuffleForeachView | null {
	if (!isRecord(data)) return null
	const hasRuns = Array.isArray(data.runs)
	const hasStarted = Array.isArray(data.shuffle_item_runs)
	const hasPrevious = Array.isArray(data.previous_shuffle_item_runs)
	if (!hasRuns && !hasStarted && !hasPrevious) return null
	const started = itemRunsOf(data.shuffle_item_runs)
	const rows = rowsOf(data.runs, started, foreachItemLimit(nodeType) ?? MAX_SHUFFLE_FOREACH_ITEMS, data.items)
	return {
		rows,
		count: countOf(data.count),
		ok: countOf(data.ok),
		failed: countOf(data.failed),
		notSent: countOf(data.not_sent),
		stoppedAtInput: countOf(data.stopped_at_input),
		itemCap: itemCapOf(data.item_cap),
		started,
		previous: previousRunsOf(data.previous_shuffle_item_runs),
		allRunCapped: !isDatastoreForeachType(nodeType) && rows.length > 0 && rows.every(r => r.status === "not_sent" && isRunCapError(r.error))
	}
}

/**
 * The server's counts as words ("Ran for 3 · 2 ok · 1 failed · 0 not sent"); a count the server didn't send is left
 * out. SB-15: items stopped at a User Input step are said on their own ("1 stopped at a User Input step"), never added
 * to the failed or not-sent counts (those stay the server's numbers).
 */
export function foreachCountsText(
	v: Pick<ShuffleForeachView, "count" | "ok" | "failed" | "notSent"> & Partial<Pick<ShuffleForeachView, "stoppedAtInput">>
): string {
	const parts: string[] = []
	if (v.count !== null) parts.push(`Ran for ${v.count}`)
	if (v.ok !== null) parts.push(`${v.ok} ok`)
	if (v.failed !== null) parts.push(`${v.failed} failed`)
	if (typeof v.stoppedAtInput === "number" && v.stoppedAtInput > 0) parts.push(`${v.stoppedAtInput} stopped at a User Input step`)
	if (v.notSent !== null) parts.push(`${v.notSent} not sent`)
	return parts.join(" · ")
}
