// SB-16: a Shuffle workflow block's own result of each step (backend domain/shuffle.py step_results), as pure functions
// (no Vue, no I/O): the entries of a block's (or a for-each runs row's) `step_results` as a view sorted by the run's
// order, a step's status as a pill, and the keys the datapath picker offers for a picked workflow, read from the
// customer's workflow listing (`step_keys`, aligned by index with `steps_detail`).
//
// Every string here is Shuffle's, scrubbed by CoPilot: untrusted. Callers show it through `visibleText`, mustache or
// JsonTree, never as markup. Keys are checked against the server's own rule (STEP_KEY_RE), so a key is always a safe
// path segment and a safe object key.
import type { ShuffleStepKeyView, ShuffleStepView } from "./shuffle"
import { isShuffleWorkflow, STEP_KEY_RE, stepSubline } from "./shuffle"
import { shuffleNameRef } from "./shuffleLabels"

// --- fixed texts ------------------------------------------------------------------------------------------------------
export const STEP_RESULTS_TITLE = "Step results"
/** Said in the picker when no listed workflow is chosen, so its steps can't be named. */
export const STEP_KEYS_HINT = "choose the workflow to list its steps"
/** The customer's Shuffle listing is still being read. */
export const STEP_KEYS_LOADING = "loading the workflow's steps"
/** The listing failed: the step keys can still be typed. */
export const STEP_KEYS_FAILED = "Shuffle could not be read; type step_results.<key>.result in Custom path"
/** Shuffle can't be used for this customer (no customer set, not configured, a shared org refused). */
export const STEP_KEYS_UNAVAILABLE = "Shuffle isn't available for this customer; type step_results.<key>.result in Custom path"
/** A literal workflow that the listing doesn't carry (or whose steps it doesn't name). */
export const STEP_KEYS_UNLISTED = "this workflow's steps aren't in the customer's Shuffle list; type step_results.<key>.result in Custom path"
export const STEP_DUPLICATE_LABEL = "Label repeated: numbered in the workflow's order"
export const STEP_RESULT_CUT = "Result cut at 16 KB"
export const STEP_RESULT_OMITTED = "Result not kept: too large, or the steps' results together passed the block's limit"
export const STEP_UNMATCHED = "Step not in the workflow definition: matched by its label, this step isn't in the workflow as CoPilot read it"
export const STEP_REPEATED = "This step ran more than once; the last run is shown"
export const STEP_RESULTS_CUT_BANNER = "Some steps' results were cut or left out, or the run had more steps than are listed"
/** A for-each runs row re-bounds its step results (backend domain/shuffle.py bound_step_results). */
export const ROW_STEPS_NOTE = "A run row keeps at most 16 KB of step results in all"
export const STEP_NO_RESULT = "No result"

function isRecord(v: unknown): v is Record<string, unknown> {
	return v !== null && typeof v === "object" && !Array.isArray(v)
}

function str(v: unknown): string {
	return typeof v === "string" ? v : ""
}

// --- a block's step results -------------------------------------------------------------------------------------------
export interface StepResultView {
	key: string
	/** The run-order position (0-based, the server's); null when it sent none usable. */
	index: number | null
	label: string
	app: string
	action: string
	status: string
	/** `{}` when the step returned nothing; null when it was left out. */
	result: Record<string, unknown> | null
	resultTruncated: boolean
	resultOmitted: boolean
	duplicateLabel: boolean
	unmatched: boolean
	repeated: boolean
}

export interface StepResultsView {
	steps: StepResultView[]
	/** The block's (or row's) `step_results_truncated`. */
	truncated: boolean
}

/**
 * The `step_results` of a workflow block's ok data (or of one for-each runs row), sorted by `index` (never by the
 * object's key order; an entry without a usable index last, ties by key), or null when `data` carries none. Only the
 * known fields are copied; an entry whose key isn't a step key or whose value isn't an object is dropped. Pure.
 */
export function stepResultsView(data: unknown): StepResultsView | null {
	if (!isRecord(data) || !isRecord(data.step_results)) return null
	const steps: StepResultView[] = []
	for (const [key, raw] of Object.entries(data.step_results)) {
		if (!STEP_KEY_RE.test(key) || !isRecord(raw)) continue
		const index = typeof raw.index === "number" && Number.isSafeInteger(raw.index) && raw.index >= 0 ? raw.index : null
		steps.push({
			key,
			index,
			label: str(raw.label),
			app: str(raw.app),
			action: str(raw.action),
			status: str(raw.status),
			result: isRecord(raw.result) ? raw.result : null,
			resultTruncated: raw.result_truncated === true,
			resultOmitted: raw.result_omitted === true,
			duplicateLabel: raw.duplicate_label === true,
			unmatched: raw.unmatched === true,
			repeated: raw.repeated === true
		})
	}
	steps.sort((a, b) => {
		if (a.index !== b.index) {
			if (a.index === null) return 1
			if (b.index === null) return -1
			return a.index - b.index
		}
		return a.key < b.key ? -1 : a.key > b.key ? 1 : 0
	})
	return { steps, truncated: data.step_results_truncated === true }
}

export type StepTone = "success" | "error" | "warning" | "muted"

/**
 * A step's status as a pill: its tone, an icon and a word (never colour alone). The same word rules as the Shuffle run
 * summary; the word is Shuffle's own status in sentence case, "No status" when it sent none.
 */
export function stepStatusView(status: string): { word: string; tone: StepTone; icon: string } {
	const s = status.trim().toLowerCase()
	if (!s) return { word: "No status", tone: "muted", icon: "carbon:circle-dash" }
	const spaced = s.replace(/_/g, " ")
	const word = spaced.charAt(0).toUpperCase() + spaced.substring(1)
	if (s === "success" || s === "finished" || s === "ok" || s === "completed") return { word, tone: "success", icon: "carbon:checkmark-filled" }
	if (s.includes("fail") || s.includes("error") || s.includes("abort")) return { word, tone: "error", icon: "carbon:warning-filled" }
	if (s === "executing" || s === "running" || s === "waiting" || s === "skipped") return { word, tone: "warning", icon: "carbon:warning-alt" }
	return { word, tone: "muted", icon: "carbon:circle-dash" }
}

/** A step's "app · action" line, or null when Shuffle stated neither. */
export function stepResultSubline(s: Pick<StepResultView, "app" | "action">): string | null {
	if (!s.app && !s.action) return null
	return stepSubline({ app: s.app || null, action: s.action || null })
}

/** The datapath a step's result is bound by. */
export function stepResultPath(key: string, field: "result" | "status" | "label" = "result"): string {
	return `step_results.${key}.${field}`
}

// --- the picker's step keys -------------------------------------------------------------------------------------------
/** As much of the catalogue model as the picker reads: its Shuffle workflow entries. */
export interface WorkflowListingLike {
	entries: readonly {
		displayName: string
		identifier: string
		meta: {
			kind: string
			shuffle?: { customer: string; stepKeys?: readonly (ShuffleStepKeyView | null)[]; stepsDetail?: readonly ShuffleStepView[] }
		}
	}[]
}

export interface StepKeyRow {
	key: string
	/** The step's label (untrusted), else its listed label, else its key. */
	label: string
	duplicate: boolean
	/** "app · action" from the listing; null when the step isn't described. */
	sub: string | null
	resultPath: string
}

/** Whether a block type carries `step_results` (the three workflow run blocks). */
export function isStepResultsBlock(type: unknown): boolean {
	return isShuffleWorkflow(type)
}

/**
 * The steps a workflow block offers in the picker: one row per usable key of the listed workflow its literal
 * `workflow_id` names (by id, or by name for a template's `name:<Workflow>`, as Configure matches it), for the
 * customer whose Shuffle is read. Null when no workflow is chosen, the binding isn't a literal, no customer is known,
 * the workflow isn't listed, or the listing names none of its steps' keys. Pure.
 */
export function stepKeyRowsFor(model: WorkflowListingLike | null | undefined, customer: string | null | undefined, workflowId: unknown): StepKeyRow[] | null {
	if (!model || !customer || typeof workflowId !== "string" || !workflowId.trim()) return null
	const ref = shuffleNameRef(workflowId)
	const entry = model.entries.find(
		e => e.meta.kind === "shuffle_workflow" && e.meta.shuffle?.customer === customer && (ref ? e.displayName === ref : e.identifier === workflowId)
	)
	const keys = entry?.meta.shuffle?.stepKeys ?? []
	const detail = entry?.meta.shuffle?.stepsDetail ?? []
	const rows: StepKeyRow[] = []
	keys.forEach((k, i) => {
		if (!k) return
		const step = detail[i]
		rows.push({
			key: k.key,
			label: k.label || step?.label || k.key,
			duplicate: k.duplicate,
			sub: step ? stepSubline(step) : null,
			resultPath: stepResultPath(k.key)
		})
	})
	return rows.length ? rows : null
}

/**
 * Why a workflow block offers no step rows, as a fixed text: no literal workflow chosen (or one bound to another
 * block's output), the customer's Shuffle listing still loading (or not asked for yet), failed, unavailable, or a
 * listed workflow whose steps aren't named. `appStatus` is the catalogue's Shuffle app status (undefined when the
 * catalogue has none). Only called when `stepKeyRowsFor` gave null. Pure.
 */
export function stepKeysHint(workflowId: unknown, appStatus: string | undefined): string {
	if (typeof workflowId !== "string" || !workflowId.trim()) return STEP_KEYS_HINT
	if (appStatus === "loading" || appStatus === "idle") return STEP_KEYS_LOADING
	// degraded: the workflows (or apps) couldn't be read; unknown: Shuffle couldn't confirm the org (retryable)
	if (appStatus === "error" || appStatus === "degraded" || appStatus === "unknown") return STEP_KEYS_FAILED
	if (appStatus === "not_configured" || appStatus === "simulated") return STEP_KEYS_UNAVAILABLE
	return STEP_KEYS_UNLISTED
}
