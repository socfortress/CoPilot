// The approvals queue (D38, R22's frontend half), pure so the specs pin it without mounting: the list
// `GET /playbooks/approvals?scope=decidable|mine` answers, read without trusting its shape; each item as the
// run result the existing approval card stack renders (NodeCards → ShuffleApprovalTarget / the inputs as
// launched / ApprovalCard); the badge count; the empty and error texts; and the confirmation an Approve asks,
// built from the server's record. Every server string is untrusted and only ever shown as text (visibleText).
import type { ApprovalNotice } from "./approvalCard"
import type { UntrustedSourceRow } from "./blockNames"
import type { PromptCardView } from "./promptCard"
import type { PlaybookApprovalItem, PlaybookApprovalScope, PlaybookNodeRun, PlaybookPromptItem } from "@/types/playbooks.d"
import { DRIFT_FIELD_LABELS } from "./approvalCard"
import { blockSubtitle, untrustedSourceRows } from "./blockNames"
import { own } from "./blockView"
import { promptCardView } from "./promptCard"
import { isShuffleDatastoreType, isShuffleType, NOT_RECORDED, shuffleDatastoreView, shuffleSnapshotView } from "./shuffle"
import { DATASTORE_DEFAULT_CATEGORY, normCategory } from "./shuffleDatastore"
import { visibleText } from "./untrustedText"

/** How often the queue is read while the page is visible. */
export const QUEUE_POLL_MS = 30_000
/** The empty "Waiting for me" list, when the server gives no reason of its own. */
export const DECIDABLE_EMPTY = "Nothing is waiting for your decision."
/** The empty "I requested" list, when the server gives no reason of its own. */
export const MINE_EMPTY = "None of your runs has a change waiting for a decision."
/** A backend without the queue route (before R22) answers 404. */
/** SBD-10: the server listed only the newest approvals (`truncated`). */
export const QUEUE_TRUNCATED = "More approvals than listed: the newest are shown first, up to CoPilot's limit. Decide some, then refresh to see the rest."
/**
 * SBD-10: the server stopped at its limit of blocks to check without finding one to list here. "Nothing is waiting"
 * would be wrong, and a refresh checks the same newest blocks again, so it points at the runs instead.
 */
export const QUEUE_TRUNCATED_EMPTY =
	"CoPilot checked the newest blocks waiting for a decision, up to its limit, and none of them is listed here. Older ones may still be waiting: open them from their runs."
/** A critical host's line in a queue item's target, when the card offers Approve. */
export const CRITICAL_ASSET_APPROVE = "Critical asset: Approve asks you to re-type the hostname"
/** The same line when the card offers no Approve (SBD-10: the run's endpoint mode changed, R47). */
export const CRITICAL_ASSET = "Critical asset"
export const QUEUE_UNAVAILABLE = "The approvals queue isn't available on this CoPilot backend yet."

/** The two lists, as their tabs name them. */
export const QUEUE_TABS: readonly { scope: PlaybookApprovalScope; label: string }[] = [
	{ scope: "decidable", label: "Waiting for me" },
	{ scope: "mine", label: "I requested" }
]

/** One item's identity across reads (a run's node). */
export function itemKey(item: Pick<PlaybookApprovalItem, "run_id" | "node_id">): string {
	return `${item.run_id}|${item.node_id}`
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

function str(v: unknown): string | null {
	if (typeof v !== "string") return null
	const t = v.trim()
	return t || null
}

function num(v: unknown): number | null {
	return typeof v === "number" && Number.isFinite(v) ? v : null
}

function obj(v: unknown): Record<string, unknown> | null {
	return isPlainObject(v) ? v : null
}

/** One listed item, or null when it names no run, node or block type (it could not be decided). */
function readItem(raw: unknown): PlaybookApprovalItem | null {
	if (!isPlainObject(raw)) return null
	const runId = str(raw.run_id)
	const nodeId = str(raw.node_id)
	const nodeType = str(raw.node_type)
	if (!runId || !nodeId || !nodeType) return null
	const alert = num(raw.alert_id)
	return {
		run_id: runId,
		node_id: nodeId,
		node_type: nodeType,
		node_name: str(raw.node_name),
		playbook_name: str(raw.playbook_name),
		alert_id: alert != null && Number.isInteger(alert) ? alert : null,
		customer_code: str(raw.customer_code),
		requested_by: str(raw.requested_by) ?? "",
		self_requested: raw.self_requested === true,
		simulated: raw.simulated === true,
		awaiting_since: str(raw.awaiting_since) ?? "",
		expires_in_seconds: num(raw.expires_in_seconds),
		approval_expires_at: str(raw.approval_expires_at),
		pending_inputs: obj(raw.pending_inputs),
		untrusted_inputs: obj(raw.untrusted_inputs),
		target_snapshot: obj(raw.target_snapshot),
		can_decide: raw.can_decide === true,
		can_withdraw: raw.can_withdraw === true,
		mode_changed: str(raw.mode_changed)
	}
}

/** The queue as the server answered it: the items it could read (in its order, each once) and its empty reason. */
export function readApprovals(data: unknown): { items: PlaybookApprovalItem[]; emptyReason: string | null; truncated: boolean } {
	const body = isPlainObject(data) ? data : {}
	const list = Array.isArray(body.approvals) ? body.approvals : []
	const seen = new Set<string>()
	const items: PlaybookApprovalItem[] = []
	for (const raw of list) {
		const item = readItem(raw)
		if (!item || seen.has(itemKey(item))) continue
		seen.add(itemKey(item))
		items.push(item)
	}
	return { items, emptyReason: str(body.empty_reason), truncated: body.truncated === true }
}

/**
 * The item's untrusted inputs in the shape a run result carries: origin objects become `untrusted_sources` (with the
 * ids kept in `untrusted_inputs`), plain block ids stay `untrusted_inputs`.
 */
function untrustedData(item: Pick<PlaybookApprovalItem, "untrusted_inputs">): Record<string, unknown> {
	const raw = item.untrusted_inputs
	if (!raw) return {}
	const entries = Object.entries(raw)
	if (!entries.length) return {}
	if (entries.some(([, v]) => isPlainObject(v))) {
		const ids: Record<string, string> = {}
		const sources: Record<string, unknown> = {}
		for (const [input, v] of entries) {
			const src = isPlainObject(v) ? v : { block_id: typeof v === "string" ? v : String(v) }
			sources[input] = src
			ids[input] = typeof src.block_id === "string" ? src.block_id : ""
		}
		return { untrusted_inputs: ids, untrusted_sources: sources }
	}
	const ids: Record<string, string> = {}
	for (const [input, v] of entries) ids[input] = typeof v === "string" ? v : String(v)
	return { untrusted_inputs: ids }
}

/** The item as the run result the approval card stack reads (`receivedAt` anchors its seconds-left). */
export function toNodeRun(item: PlaybookApprovalItem, receivedAt: number): PlaybookNodeRun {
	return {
		node_id: item.node_id,
		node_type: item.node_type,
		status: "awaiting_approval",
		summary: "",
		name: item.node_name,
		can_decide: item.can_decide,
		can_withdraw: item.can_withdraw,
		awaiting_since: item.awaiting_since || null,
		approval_expires_at: item.approval_expires_at,
		approval_expires_in_seconds: item.expires_in_seconds,
		target_snapshot: item.target_snapshot,
		received_at: receivedAt,
		data: { pending_inputs: item.pending_inputs, ...untrustedData(item) }
	}
}

/**
 * The untrusted inputs as the approval card lists them: each input and the block it came from. `names` (block names by
 * id, empty for the queue, which has none) names a block the item gives by id only; a name the item carries wins.
 */
export function untrustedRows(item: Pick<PlaybookApprovalItem, "untrusted_inputs">, names: Record<string, string> = {}): UntrustedSourceRow[] {
	return untrustedSourceRows(untrustedData(item), names)
}

/**
 * RB-39D: the run page's prompt card says what the queue says: an awaiting prompt row's `untrusted_inputs` (the field
 * and shape of the queue's PromptItemOut) read through the queue's own untrustedRows; none otherwise. `names` lets the
 * run page name a block the server gave by id only (its fail-closed form names the prompt itself).
 */
export function promptQuestionTaint(
	result: Pick<PlaybookNodeRun, "status" | "untrusted_inputs"> | null | undefined,
	names: Record<string, string> = {}
): UntrustedSourceRow[] {
	if (!result || result.status !== "awaiting_prompt") return []
	return untrustedRows({ untrusted_inputs: obj(result.untrusted_inputs) }, names)
}

function isShuffleSnapshot(snap: Record<string, unknown> | null): boolean {
	const kind = snap ? own(snap, "kind") : undefined
	// SB-5: a datastore delete's record is Shuffle's too (shuffleDatastoreView reads it), never a host
	return kind === "shuffle_action" || kind === "shuffle_workflow" || kind === "shuffle_datastore"
}

function snapText(v: unknown): string | null {
	if (typeof v === "string") return v.trim() ? v : null
	if (typeof v === "number" && Number.isFinite(v)) return String(v)
	return null
}

/** The host a change acts on, as the server recorded it; null for a Shuffle change (SH4's own target shows it). */
export interface QueueHostTarget {
	hostname: string
	customer: string
	os: string
	critical: boolean
	labels: { customer: string; os: string; critical: string }
}

export function hostTarget(item: PlaybookApprovalItem): QueueHostTarget | null {
	const snap = item.target_snapshot
	// a Shuffle change (an action, a workflow or a datastore delete) acts in Shuffle, never on a host, whatever its record
	if (isShuffleType(item.node_type) || isShuffleDatastoreType(item.node_type) || isShuffleSnapshot(snap)) return null
	const pending = item.pending_inputs
	const hostname = snapText(snap ? own(snap, "hostname") : undefined) ?? snapText(pending ? own(pending, "hostname") : undefined)
	if (!hostname && !snap) return null
	return {
		hostname: hostname ?? NOT_RECORDED,
		customer: snapText(snap ? own(snap, "customer_code") : undefined) ?? item.customer_code ?? NOT_RECORDED,
		os: snapText(snap ? own(snap, "os") : undefined) ?? NOT_RECORDED,
		critical: !!snap && own(snap, "critical_asset") === true,
		labels: {
			customer: DRIFT_FIELD_LABELS.customer_code,
			os: DRIFT_FIELD_LABELS.os,
			critical: DRIFT_FIELD_LABELS.critical_asset
		}
	}
}

/** The host a critical-asset refusal asks to re-type: the recorded `pending_inputs.hostname` (as the run page reads it). */
export function criticalHost(item: PlaybookApprovalItem): string {
	const h = item.pending_inputs ? own(item.pending_inputs, "hostname") : undefined
	return typeof h === "string" ? h : h == null ? "" : String(h)
}

/** The "Waiting for me" badge: how many listed items this caller may decide. */
export function badgeCount(items: readonly Pick<PlaybookApprovalItem, "can_decide">[]): number {
	return items.filter(i => i.can_decide === true).length
}

/**
 * The top bar's badge text: the count, with a "+" when the server listed only the newest approvals (SBD-10), since
 * the count is then only what was listed. Empty when there is nothing to count.
 */
export function badgeText(count: number, more: boolean): string {
	if (!count) return ""
	return more ? `${count}+` : String(count)
}

/** The Approvals button's accessible name, saying "more than" when the count is only what was listed (SBD-10). */
export function badgeLabel(count: number, more: boolean): string {
	if (more && count) return `Approvals, more than ${count} waiting for your decision`
	return count === 1 ? "Approvals, 1 waiting for your decision" : `Approvals, ${count} waiting for your decision`
}

/** An empty list's line: QUEUE_TRUNCATED_EMPTY when the server stopped at its limit, else its reason as text, else the tab's own. */
export function emptyText(reason: string | null | undefined, scope: PlaybookApprovalScope, truncated = false): string {
	if (truncated) return QUEUE_TRUNCATED_EMPTY
	const r = typeof reason === "string" ? visibleText(reason.trim()) : ""
	if (r) return r
	return scope === "mine" ? MINE_EMPTY : DECIDABLE_EMPTY
}

/** Why the queue couldn't be read: a missing route says so in fixed words, else the server's message first. */
export function queueErrorText(err: unknown): string {
	const response = isPlainObject(err) && isPlainObject(err.response) ? err.response : null
	if (response && response.status === 404) return QUEUE_UNAVAILABLE
	const data = response && isPlainObject(response.data) ? response.data : null
	const message = data ? (str(data.message) ?? str(data.detail)) : null
	return message ? visibleText(message) : "Couldn't read the approvals queue"
}

/**
 * What a queued action does, named from the record the way the canvas card names it (blockSubtitle): a
 * quarantine block's recorded `action` ("Release host" for `remove_quarantine`), a CoPilot Action's
 * `action_name`, a command's shell; else the block type's label (else the type itself). Always as text.
 */
export function actionLabel(item: Pick<PlaybookApprovalItem, "node_type" | "pending_inputs">, typeLabels: Record<string, string>): string {
	const label = own(typeLabels, item.node_type) ?? item.node_type
	const recorded = blockSubtitle({ type: item.node_type, label }, item.pending_inputs ?? {}).action
	return visibleText(recorded || label)
}

/** SB-5: a datastore delete's target in words: the recorded entry, else the inputs as launched, else the record's name. */
function datastoreTargetText(item: PlaybookApprovalItem): string | null {
	const view = shuffleDatastoreView({ target_snapshot: item.target_snapshot })
	if (view && view.key !== NOT_RECORDED) return `Shuffle datastore key ${visibleText(view.key)} (${visibleText(view.category)})`
	if (!isShuffleDatastoreType(item.node_type)) return null
	const pending = item.pending_inputs
	const key = snapText(pending ? own(pending, "key") : undefined)
	if (key) {
		const raw = pending ? own(pending, "category") : undefined
		const category = typeof raw === "string" && raw.trim() ? normCategory(raw) || raw.trim() : DATASTORE_DEFAULT_CATEGORY
		return `Shuffle datastore key ${visibleText(key.trim())} (${visibleText(category)})`
	}
	return "the recorded Shuffle datastore entry"
}

/** SBD-5: said after an unavailable Shuffle snapshot's target in the confirm. */
const UNREAD_SUFFIX = "(Shuffle wasn't read when it was queued)"

/** SBD-5: an unread Shuffle target named from the inputs as launched (`workflow_id`, or `app_id` and `action`), else generically. */
function unreadShuffleTarget(target: "workflow" | "action", pending: PlaybookApprovalItem["pending_inputs"]): string {
	const input = (name: string) => {
		const v = snapText(pending ? own(pending, name) : undefined)
		return v && v.trim() ? visibleText(v.trim()) : null
	}
	if (target === "workflow") {
		const id = input("workflow_id")
		return id ? `Shuffle workflow ${id}` : "a Shuffle workflow"
	}
	const app = input("app_id")
	const action = input("action")
	if (app && action) return `Shuffle ${app} · ${action}`
	if (app) return `Shuffle ${app}`
	if (action) return `a Shuffle action ${action}`
	return "a Shuffle action"
}

/** What the change acts on, in words, from the record. */
export function targetText(item: PlaybookApprovalItem): string {
	const datastore = datastoreTargetText(item)
	if (datastore) return datastore
	const shuffle = isShuffleSnapshot(item.target_snapshot) ? shuffleSnapshotView({ target_snapshot: item.target_snapshot }) : null
	if (shuffle?.kind === "workflow") return `Shuffle workflow ${visibleText(shuffle.name)}`
	if (shuffle?.kind === "action") return `Shuffle ${visibleText(shuffle.app)} · ${visibleText(shuffle.action)}`
	// SBD-5: nothing was read as it was queued, so the confirm never claims "the recorded target": the inputs as launched
	// name it when they can (as a datastore delete's do), each value as text
	if (shuffle?.kind === "unavailable") return `${unreadShuffleTarget(shuffle.target, item.pending_inputs)} ${UNREAD_SUFFIX}`
	const host = hostTarget(item)
	if (host && host.hostname !== NOT_RECORDED) return `${visibleText(host.hostname)}${host.critical ? " (critical asset)" : ""}`
	return "the recorded target"
}

/** What a self-requested approval's one confirmation says (the run page's self-approval wording). */
export const SELF_APPROVAL_NOTE =
	"Normally a different admin approves a change action. Approving it yourself is recorded as a self-approval in the audit trail."

/** The record lines every decision's confirm names: the action (and the block's name), its target and the customer. */
export function confirmLines(item: PlaybookApprovalItem, typeLabels: Record<string, string>): string[] {
	const name = item.node_name ? ` "${visibleText(item.node_name)}"` : ""
	return [
		`Action: ${actionLabel(item, typeLabels)}${name}`,
		`Target: ${targetText(item)}`,
		`Customer: ${item.customer_code ? visibleText(item.customer_code) : NOT_RECORDED}`
	]
}

/**
 * The dialog an Approve asks first, naming the action, its target and the customer from the server's record. A
 * self-requested item says it is a self-approval in this one dialog (the approve then confirms that to the server).
 */
export function approveConfirm(
	item: PlaybookApprovalItem,
	typeLabels: Record<string, string>
): { title: string; content: string; positiveText: string; negativeText: string } {
	const lines = confirmLines(item, typeLabels)
	if (item.simulated) lines.push("Simulated run: the change should be faked, and its result will say whether it was.")
	if (item.self_requested) {
		lines.push(`You requested this change. ${SELF_APPROVAL_NOTE}`)
		return { title: "Approve your own change?", content: lines.join("\n"), positiveText: "Self-approve & run", negativeText: "Cancel" }
	}
	return { title: "Approve and run this change?", content: lines.join("\n"), positiveText: "Approve & run", negativeText: "Cancel" }
}

/** RB-10D: what a denied or withdrawn change does next, said in its confirm. */
export const DECISION_SKIPS_TEXT = "It will not run. Blocks that need its result are skipped; a Join can still run through another branch, and an optional input uses its default."

/**
 * RB-10D: the dialog a Deny or a Withdraw asks first, naming the action, its target and the customer from the record as
 * the approve confirm does (the optional reason field is added below it by the caller).
 */
export function decisionConfirm(
	kind: "deny" | "withdraw",
	item: PlaybookApprovalItem,
	typeLabels: Record<string, string>
): { title: string; content: string; positiveText: string; negativeText: string } {
	const lines = confirmLines(item, typeLabels)
	lines.push(DECISION_SKIPS_TEXT)
	const content = lines.join("\n")
	if (kind === "deny") return { title: "Deny this change?", content, positiveText: "Deny", negativeText: "Cancel" }
	return { title: "Withdraw your change?", content, positiveText: "Withdraw", negativeText: "Keep it" }
}

/** The run fields `runApprovalItem` reads. */
export interface RunApprovalView {
	customer_code?: string | null
	simulated?: boolean | null
	created_by?: string | null
	alert_id?: number | null
	playbook_name?: string | null
}

/**
 * RB-10D: a run page's awaiting block as an approvals-queue item, so its Approve, Deny and Withdraw confirm exactly as the
 * queue's do: the record's name, inputs as launched and target, the run's customer, and `self_requested` when the run's
 * launcher is the signed-in user (unknown either way: false, and the server's self-approval refusal still asks).
 */
export function runApprovalItem(
	row: PlaybookNodeRun,
	run: RunApprovalView | null | undefined,
	runId: string,
	userName: string | null | undefined
): PlaybookApprovalItem {
	const data = row.data && typeof row.data === "object" && !Array.isArray(row.data) ? (row.data as Record<string, unknown>) : null
	const rawPending = data ? own(data, "pending_inputs") : undefined
	const pending = isPlainObject(rawPending) ? rawPending : null
	const snapshot = isPlainObject(row.target_snapshot) ? row.target_snapshot : null
	const user = typeof userName === "string" && userName ? userName : null
	return {
		run_id: runId,
		node_id: row.node_id,
		node_type: row.node_type,
		node_name: typeof row.name === "string" && row.name ? row.name : null,
		playbook_name: typeof run?.playbook_name === "string" ? run.playbook_name : null,
		alert_id: typeof run?.alert_id === "number" ? run.alert_id : null,
		customer_code: typeof run?.customer_code === "string" && run.customer_code ? run.customer_code : null,
		requested_by: typeof run?.created_by === "string" ? run.created_by : "",
		self_requested: !!user && run?.created_by === user,
		simulated: run?.simulated === true,
		awaiting_since: typeof row.awaiting_since === "string" ? row.awaiting_since : "",
		expires_in_seconds: typeof row.approval_expires_in_seconds === "number" ? row.approval_expires_in_seconds : null,
		approval_expires_at: typeof row.approval_expires_at === "string" ? row.approval_expires_at : null,
		pending_inputs: pending,
		untrusted_inputs: null,
		target_snapshot: snapshot,
		can_decide: row.can_decide === true,
		can_withdraw: row.can_withdraw === true
	}
}

// --- RB-9D: open prompts in the queue ----------------------------------------------------------------------------

/** The prompts section's heading and lede. */
export const PROMPTS_TITLE = "Prompts waiting for an answer"
export const PROMPTS_LEDE = "Prompt blocks of open runs. Answering continues the run as you; the run page's rules apply."
/** RB-9: the server listed only the newest prompts (`prompts_truncated`). */
export const PROMPTS_TRUNCATED =
	"More prompts than listed: the newest are shown first, up to CoPilot's limit. Answer some, then refresh to see the rest."
/** A listed prompt this caller may not answer (mirrors run_access.can_answer_prompt). */
export const PROMPT_NOT_ANSWERABLE = "Only the run's launcher, an admin or a responder with the run's customer can answer this prompt."
/** Beside an interrupted run's lock: the run page is where it is resumed. */
export const PROMPT_RESUME_HINT = "Open the run to resume it."
export const PROMPT_NO_OPTIONS = "This prompt has no options to answer with. Open the run to see it."
/** The fetched-data warning above a question that echoes a bound value. */
export const PROMPT_TAINT_TITLE = "The question includes data fetched from external / endpoint sources."
export const PROMPT_TAINT_LEAD = "Check it before answering: it is not analyst-typed:"
/**
 * The queue card's close hint for a prompt nobody can answer: the card has no Cancel and doesn't know `can_cancel`,
 * so it sends the analyst to the run page, which offers Cancel to those allowed (run_access.cancel_basis).
 */
export const PROMPT_QUEUE_CLOSE_HINT =
	"To close this prompt, open the run and cancel it there: the run's launcher, an admin or someone who can decide one of its blocks can."
/** The decidable tab's empty approvals line while prompts are listed below it. */
export const DECIDABLE_EMPTY_CHANGES = "No change action is waiting for your decision."

/** One listed prompt, or null when it isn't a prompt or names no run, node or block type. */
function readPrompt(raw: unknown): PlaybookPromptItem | null {
	if (!isPlainObject(raw)) return null
	if (raw.kind !== undefined && raw.kind !== "prompt") return null
	const runId = str(raw.run_id)
	const nodeId = str(raw.node_id)
	const nodeType = str(raw.node_type)
	if (!runId || !nodeId || !nodeType) return null
	const alert = num(raw.alert_id)
	const options = Array.isArray(raw.options) ? raw.options.filter((o): o is string => typeof o === "string") : []
	return {
		kind: "prompt",
		run_id: runId,
		node_id: nodeId,
		node_type: nodeType,
		node_name: str(raw.node_name),
		playbook_name: str(raw.playbook_name),
		alert_id: alert != null && Number.isInteger(alert) ? alert : null,
		customer_code: str(raw.customer_code),
		requested_by: str(raw.requested_by) ?? "",
		self_requested: raw.self_requested === true,
		simulated: raw.simulated === true,
		awaiting_since: str(raw.awaiting_since) ?? "",
		// PB-5: when it expires, and an interrupted run's prompt already past that time
		expires_at: str(raw.expires_at),
		expires_in_seconds: num(raw.expires_in_seconds),
		past_window: raw.past_window === true,
		question: typeof raw.question === "string" ? raw.question : "",
		options,
		untrusted_inputs: obj(raw.untrusted_inputs),
		can_answer: raw.can_answer === true,
		needs_resume: raw.needs_resume === true,
		mode_changed: str(raw.mode_changed)
	}
}

/**
 * RB-9D: the open prompts the queue answered beside the approvals: those it could read (in its order, each once), how
 * many the caller may answer (`prompt_count`, else counted from `can_answer`) and whether more matched than listed.
 */
export function readPrompts(data: unknown): { prompts: PlaybookPromptItem[]; promptCount: number; promptsTruncated: boolean } {
	const body = isPlainObject(data) ? data : {}
	const list = Array.isArray(body.prompts) ? body.prompts : []
	const seen = new Set<string>()
	const prompts: PlaybookPromptItem[] = []
	for (const raw of list) {
		const item = readPrompt(raw)
		if (!item || seen.has(itemKey(item))) continue
		seen.add(itemKey(item))
		prompts.push(item)
	}
	const n = body.prompt_count
	const promptCount = typeof n === "number" && Number.isInteger(n) && n >= 0 ? n : prompts.filter(p => p.can_answer).length
	return { prompts, promptCount, promptsTruncated: body.prompts_truncated === true }
}

/**
 * RB-9D: what a queued prompt's card offers, by RB-6D's rules (promptCardView): an interrupted run (`needs_resume`) says
 * to resume it; a changed endpoint mode, or a kept 409 `mode_changed` refusal, disables the options with the mode notice;
 * then a prompt the caller may not answer says who may. The queue doesn't know `can_cancel`: the run page decides.
 */
export function promptQueueView(
	item: Pick<PlaybookPromptItem, "needs_resume" | "mode_changed" | "can_answer">,
	notice: ApprovalNotice | null | undefined
): PromptCardView {
	const card = promptCardView({ runStatus: item.needs_resume ? "interrupted" : null, modeChanged: item.mode_changed, notice, canCancel: null })
	// the queue card offers no Cancel and can't tell whether this caller may cancel: it says where, and who can
	const base: PromptCardView = card.modeNotice ? { ...card, modeNotice: { ...card.modeNotice, hint: PROMPT_QUEUE_CLOSE_HINT, cancel: false } } : card
	if (!base.answerable) return base
	if (!item.can_answer) return { answerable: false, lockText: PROMPT_NOT_ANSWERABLE, modeNotice: null }
	return base
}

/** The approvals' empty line: on the decidable tab with prompts listed (and no reason of the server's), it says no change is waiting. */
export function approvalsEmptyText(
	list: { emptyReason: string | null; truncated: boolean; prompts?: readonly unknown[] },
	scope: PlaybookApprovalScope
): string {
	const hasPrompts = !!list.prompts && list.prompts.length > 0
	if (scope === "decidable" && hasPrompts && !list.truncated && !(typeof list.emptyReason === "string" && list.emptyReason.trim())) {
		return DECIDABLE_EMPTY_CHANGES
	}
	return emptyText(list.emptyReason, scope, list.truncated)
}

/** "1 prompt" / "N prompts"; "N+ prompts" when the server listed only the newest (`prompts_truncated`). */
export function promptCountText(n: number, more = false): string {
	if (more && n) return `${n}+ prompts`
	return n === 1 ? "1 prompt" : `${n} prompts`
}

/** The top bar's prompt phrase for the Approvals button's name ("more than" when only the newest were listed). */
export function promptBadgeLabel(count: number, more: boolean): string {
	if (more && count) return `more than ${count} prompts waiting for your answer`
	return count === 1 ? "1 prompt waiting for your answer" : `${count} prompts waiting for your answer`
}
