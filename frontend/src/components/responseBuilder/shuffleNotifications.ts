// SB-28D: this customer's Shuffle notifications (failed runs, app errors) in the builder, read only, as pure functions:
// no Vue, no I/O. The backend's GET /playbooks/shuffle/notifications (SB-28) lists the org's newest notifications, each
// scrubbed and bounded by the server. These read its answer defensively, word each row (a severity as icon plus word,
// local and UTC times, a link only when it is a safe https URL), say what a failure means (the body's `message` first,
// then its `code`, then the status) and pick out a failed Shuffle block's own run among them. Nothing here marks a
// notification read or clears it: CoPilot never does. Every string returned is untrusted (Shuffle's): the caller shows
// it through mustache and visibleText, never as markup, and never cuts it.
import type { StatusView } from "./blockView"
import type { BrowseFailure } from "./shuffleDatastoreBrowse"
import { safeHttpsUrl } from "./actionDoc"
import { clockText } from "./blockView"
import { isShuffleAction, isShuffleWorkflow } from "./shuffle"
import { browseFailure } from "./shuffleDatastoreBrowse"
import { shuffleForeachView } from "./shuffleForeach"
import { sourceErrorText } from "./useCatalog"

// interim: mirrors domain/shuffle.py MAX_NOTIFICATIONS_LIMIT and DEFAULT_NOTIFICATIONS_LIMIT (the route's 1..50, 20)
export const MAX_NOTIFICATIONS_LIMIT = 50
export const DEFAULT_NOTIFICATIONS_LIMIT = 20

// interim: the backend's fixed texts (domain/shuffle.py), word for word; the drift spec checks each one. Fallbacks only:
// the server's own `message` / `note` always wins.
export const NOTIFICATIONS_RATE_LIMITED = "Shuffle is rate-limiting this organization; its notifications were not read"
export const NOTIFICATIONS_TOO_LARGE = "Shuffle's notifications for this organization are too large for CoPilot to read"
export const NOTIFICATIONS_UNSUPPORTED = "This Shuffle has no notifications API; a newer Shuffle lists them"
export const NOTIFICATIONS_UNREAD_ONLY_NOTE = "Shuffle's full list was too large, so only unread notifications were read"
export const NOTIFICATIONS_ORDER_NOTE = "Newest first, as Shuffle last updated them; Shuffle lists at most its newest 1000"

// interim: mirrors domain/shuffle.py NOTIFICATIONS_UNSUPPORTED_CODE and NOTIFICATIONS_TOO_LARGE_CODE
export const NOTIF_CODES = {
	unsupported: "shuffle_notifications_unsupported",
	tooLarge: "shuffle_notifications_too_large"
} as const

/** The section's toggle on the Apps page (the Shuffle app's head). */
export const SECTION_LABEL = "Shuffle notifications"
/** The section's toggle on a failed Shuffle block's recovery card. */
export const RUN_SECTION_LABEL = "Recent Shuffle notifications for this run"
/** A failed block none of whose run's notifications were listed. */
export const NO_RUN_MATCH_TEXT = "No Shuffle notification for this run"
/** A run-mode list that read only the newest notifications: an older one for this run may exist. */
export const RUN_OLDER_NOTE = "Only Shuffle's newest notifications were read: an older one for this run may not be listed"
/** The section's toggle on a failed block whose result names its workflow but no Shuffle run (execution id). */
export const WORKFLOW_SECTION_LABEL = "Recent Shuffle notifications for this workflow"
/** Said above a workflow-matched list: these may be any of the workflow's runs, not this block's. */
export const WORKFLOW_FALLBACK_NOTE = "This block's result names no Shuffle execution id, so these are the workflow's notifications, from any of its runs"
/** A failed block none of whose workflow's notifications were listed. */
export const NO_WORKFLOW_MATCH_TEXT = "No Shuffle notification for this workflow"
/** A workflow-matched list that read only the newest notifications. */
export const WORKFLOW_OLDER_NOTE = "Only Shuffle's newest notifications were read: an older one for this workflow may not be listed"
/** The list's order in browse mode, and in run mode when nothing was moved. */
export const ORDER_NEWEST_TEXT = "Newest first"
/** The list's order when the failed step's notifications were moved to the top. */
export const ORDER_FAILED_FIRST_TEXT = "The failed step's first, then newest first"
/** A block whose result names neither its Shuffle run nor its workflow: nothing can be picked out. */
export const NO_RUN_IDS_TEXT = "This block's result names no Shuffle run or workflow, so its notifications can't be picked out"
/** Beside a row a text of which the server cut. */
export const SHORTENED_TAG = "Shortened by CoPilot"
/** Beside a list Shuffle read only the unread notifications of. */
export const UNREAD_ONLY_TAG = "Unread only"
/** A severity Shuffle didn't send, or one CoPilot doesn't know. */
export const NO_SEVERITY = "No severity"
/** Said when a failure carries no text of its own. */
export const NOTIFICATIONS_FAILED_TEXT = "this customer's Shuffle notifications could not be read"
/** An empty listing. */
export const NO_NOTIFICATIONS_TEXT = "Shuffle listed no notification for this organization"

const SEVERITY_VIEWS: Readonly<Record<string, StatusView>> = {
	critical: { word: "Critical", icon: "carbon:warning-filled", tone: "error" },
	high: { word: "High", icon: "carbon:warning-alt-filled", tone: "error" },
	medium: { word: "Medium", icon: "carbon:warning-alt", tone: "warning" },
	low: { word: "Low", icon: "carbon:information", tone: "info" },
	info: { word: "Info", icon: "carbon:information", tone: "muted" }
}
const NO_SEVERITY_VIEW: StatusView = { word: NO_SEVERITY, icon: "carbon:help", tone: "muted" }
const UNREAD_VIEW: StatusView = { word: "Unread", icon: "carbon:email", tone: "primary" }
const READ_VIEW: StatusView = { word: "Read", icon: "carbon:checkmark-outline", tone: "muted" }

/** Shuffle's id form (domain/shuffle.py SHUFFLE_ID): what a block's run or workflow id must look like to be matched. */
const SHUFFLE_ID = /^[A-Z0-9-]{1,64}$/i

function isObj(v: unknown): v is Record<string, unknown> {
	return typeof v === "object" && v !== null && !Array.isArray(v)
}
function str(v: unknown): string {
	return typeof v === "string" ? v : ""
}
function optStr(v: unknown): string | null {
	return typeof v === "string" && v.trim() ? v : null
}
function count(v: unknown): number {
	return typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : 0
}
function idOf(v: unknown): string | null {
	return typeof v === "string" && SHUFFLE_ID.test(v) ? v : null
}

/** One notification read defensively (every field its type or its empty value). */
export interface NotificationRow {
	id: string | null
	title: string
	description: string
	severity: string | null
	createdAt: string | null
	updatedAt: string | null
	read: boolean
	amount: number
	workflowId: string | null
	workflowName: string | null
	executionId: string | null
	nodeId: string | null
	appName: string | null
	actionName: string | null
	nodeLabel: string | null
	failureReason: string
	referenceUrl: string | null
	truncated: boolean
}

export interface NotificationsView {
	/** In the server's order (newest first, as Shuffle last updated them). */
	rows: NotificationRow[]
	count: number
	listed: number
	more: boolean
	dropped: number
	droppedPersonal: number
	unreadCount: number
	unreadOnly: boolean
	/** The server's note, as given (the order note, or the unread-only one). */
	note: string | null
	checkedAt: string | null
}

function rowOf(n: Record<string, unknown>): NotificationRow {
	const amount = n.amount
	return {
		id: optStr(n.id),
		title: str(n.title),
		description: str(n.description),
		severity: typeof n.severity === "string" ? n.severity : null,
		createdAt: optStr(n.created_at),
		updatedAt: optStr(n.updated_at),
		read: n.read === true,
		amount: typeof amount === "number" && Number.isInteger(amount) && amount > 0 ? amount : 0,
		workflowId: optStr(n.workflow_id),
		workflowName: optStr(n.workflow_name),
		executionId: optStr(n.execution_id),
		nodeId: optStr(n.node_id),
		appName: optStr(n.app_name),
		actionName: optStr(n.action_name),
		nodeLabel: optStr(n.node_label),
		failureReason: str(n.failure_reason),
		referenceUrl: optStr(n.reference_url),
		truncated: n.truncated === true
	}
}

/** A notifications answer read defensively: a non-object entry is dropped; everything else is kept as sent. Pure. */
export function notificationsView(data: unknown): NotificationsView {
	const d = isObj(data) ? data : {}
	const raw = Array.isArray(d.notifications) ? d.notifications : []
	const rows = raw.filter(isObj).map(rowOf)
	const dropped = count(d.dropped)
	return {
		rows,
		count: rows.length,
		listed: count(d.listed),
		more: d.more === true,
		dropped,
		droppedPersonal: Math.min(count(d.dropped_personal), dropped),
		unreadCount: count(d.unread_count),
		unreadOnly: d.unread_only === true,
		note: optStr(d.note),
		checkedAt: optStr(d.checked_at)
	}
}

/** A severity as icon plus word (upper case accepted); anything else "No severity", never a colour alone. Pure. */
export function severityView(severity: unknown): StatusView {
	const key = typeof severity === "string" ? severity.trim().toLowerCase() : ""
	return SEVERITY_VIEWS[key] ?? NO_SEVERITY_VIEW
}

/** Read or unread, as icon plus word. Pure. */
export function readView(read: boolean): StatusView {
	return read ? READ_VIEW : UNREAD_VIEW
}

export interface NotificationRowView {
	key: string
	title: string
	severity: StatusView
	readTag: StatusView
	/** "×3" when Shuffle recorded it more than once; null otherwise. */
	amountText: string | null
	/** The time shown: Shuffle's last update, else its creation. Local, with UTC for the title attribute. */
	time: { local: string; utc: string } | null
	/** Shuffle marked it read. */
	read: boolean
	/** "Updated" or "Created": which time is shown. */
	timeWord: string
	created: { local: string; utc: string } | null
	/** The workflow's name, else its id; null when neither. */
	workflowText: string | null
	executionId: string | null
	/** "app / action / step", from what Shuffle named. */
	appLine: string | null
	description: string
	failureReason: string
	hasDetails: boolean
	/** A safe https link (Shuffle's UI as the server rebuilt it), else null: never another scheme. */
	referenceUrl: string | null
	/** The link opens the failed run (it carries `execution_id`). */
	opensRun: boolean
	truncated: boolean
}

/** One row as it is shown. Pure. */
export function notificationRowView(n: NotificationRow, index: number): NotificationRowView {
	const updated = clockText(n.updatedAt)
	const created = clockText(n.createdAt)
	const url = safeHttpsUrl(n.referenceUrl)
	let opensRun = false
	if (url) {
		try {
			opensRun = new URL(url).searchParams.has("execution_id")
		} catch {
			opensRun = false
		}
	}
	const appParts = [n.appName, n.actionName, n.nodeLabel].filter((p): p is string => !!p)
	return {
		key: `${index}-${n.id ?? ""}`,
		title: n.title,
		severity: severityView(n.severity),
		readTag: readView(n.read),
		read: n.read,
		amountText: n.amount > 1 ? `×${n.amount.toLocaleString()}` : null,
		time: updated ?? created,
		timeWord: updated ? "Updated" : "Created",
		created,
		workflowText: n.workflowName ?? n.workflowId,
		executionId: n.executionId,
		appLine: appParts.length ? appParts.join(" / ") : null,
		description: n.description,
		failureReason: n.failureReason,
		hasDetails: !!n.description.trim() || !!n.failureReason.trim(),
		referenceUrl: url,
		opensRun,
		truncated: n.truncated
	}
}

/** The lines for items Shuffle answered that are not shown: other organizations' (or naming none), and personal ones. */
export function hiddenTexts(view: Pick<NotificationsView, "dropped" | "droppedPersonal">): string[] {
	const out: string[] = []
	const other = Math.max(0, view.dropped - view.droppedPersonal)
	if (other > 0) {
		out.push(`${other.toLocaleString()} ${other === 1 ? "notification" : "notifications"} of other organizations (or naming none) ${other === 1 ? "was" : "were"} not shown`)
	}
	if (view.droppedPersonal > 0) {
		const n = view.droppedPersonal
		out.push(`${n.toLocaleString()} personal ${n === 1 ? "notification was" : "notifications were"} not shown`)
	}
	return out
}

/** "N more in Shuffle" when the page holds fewer than Shuffle listed; null when there are no more. */
export function moreText(view: Pick<NotificationsView, "listed" | "count" | "more">): string | null {
	if (!view.more) return null
	const n = Math.max(0, view.listed - view.count)
	return n > 0 ? `${n.toLocaleString()} more in Shuffle` : "More in Shuffle"
}

export type NotificationsFailureKind = BrowseFailure["kind"] | "unsupported"

export interface NotificationsFailure {
	kind: NotificationsFailureKind
	message: string
	retryable: boolean
	retryAfterSeconds: number | null
}

/**
 * What a failed notifications request means, as the datastore browse reads it (browseFailure: `message` first, a shared
 * org SB-1's text with no retry, an unconfirmed org and any other failure retryable, a rate limit's wait), plus: a
 * Shuffle without a notifications API is a calm line with no retry, and the fallback texts are the notifications' own.
 */
export function notificationsFailure(err: unknown): NotificationsFailure {
	const response = isObj(err) && isObj(err.response) ? err.response : null
	const data = response && isObj(response.data) ? response.data : null
	const code = data && typeof data.code === "string" ? data.code : ""
	if (code === NOTIF_CODES.unsupported) {
		return { kind: "unsupported", message: sourceErrorText(err, NOTIFICATIONS_UNSUPPORTED), retryable: false, retryAfterSeconds: null }
	}
	const f = browseFailure(err)
	if (f.kind === "shared") return f
	const fallback =
		f.kind === "rate_limited" ? NOTIFICATIONS_RATE_LIMITED : code === NOTIF_CODES.tooLarge ? NOTIFICATIONS_TOO_LARGE : NOTIFICATIONS_FAILED_TEXT
	const kind = f.kind === "too_large" ? "failed" : f.kind
	return { kind, message: sourceErrorText(err, fallback), retryable: kind === "failed" || kind === "unconfirmed" || kind === "rate_limited", retryAfterSeconds: f.retryAfterSeconds }
}

// --- a failed Shuffle block's own notifications -------------------------------------------------------------------------

export interface RunMatch {
	executionIds: string[]
	workflowIds: string[]
	/** The labels of the block's steps Shuffle reported failed: their notification comes first. */
	failedStepLabels: string[]
}

const FAILED_STEP = new Set(["FAILURE", "FAILED", "ABORTED", "ERROR"])
// interim: mirrors domain/shuffle.py APP_ERROR_STATUS: a step whose app refused (CF-B1) reads "APP ERROR (HTTP 404)"
const APP_ERROR_STATUS = "APP ERROR"

function pushId(out: string[], v: unknown) {
	const id = idOf(v)
	if (id && !out.includes(id)) out.push(id)
}

/**
 * What picks out a failed Shuffle block's run among the notifications: its execution ids (the block's, its start
 * record's and each for-each item's), its workflow ids, and its failed steps' labels. Null for anything but a Shuffle
 * action or workflow block (never a datastore one) that ended in `error`. Pure.
 */
export function runNotificationMatch(nodeType: unknown, status: unknown, data: unknown): RunMatch | null {
	if (!(isShuffleAction(nodeType) || isShuffleWorkflow(nodeType)) || status !== "error") return null
	const d = isObj(data) ? data : {}
	const start = isObj(d.shuffle_run) ? d.shuffle_run : {}
	const executionIds: string[] = []
	const workflowIds: string[] = []
	pushId(executionIds, d.execution_id)
	pushId(executionIds, start.execution_id)
	const loop = shuffleForeachView(d, nodeType)
	if (loop) {
		for (const s of loop.started) pushId(executionIds, s.executionId)
		for (const r of loop.rows) pushId(executionIds, r.executionId)
	}
	pushId(workflowIds, d.workflow_id)
	pushId(workflowIds, start.workflow_id)
	const failedStepLabels: string[] = []
	const steps = Array.isArray(d.steps) ? d.steps : []
	for (const s of steps) {
		if (!isObj(s)) continue
		const label = optStr(s.label)
		const st = typeof s.status === "string" ? s.status.trim().toUpperCase() : ""
		const failed = FAILED_STEP.has(st) || st.startsWith(APP_ERROR_STATUS) || s.refused === true
		if (label && failed && !failedStepLabels.includes(label)) failedStepLabels.push(label)
	}
	return { executionIds, workflowIds, failedStepLabels }
}

/** Whether a block's match names anything to pick its notifications out by. Pure. */
export function matchHasIds(match: RunMatch): boolean {
	return match.executionIds.length > 0 || match.workflowIds.length > 0
}

/** What a block's notifications are picked out by: its run (execution id), else its workflow; null: nothing. Pure. */
export type RunMatchBasis = "execution" | "workflow"
export function runMatchBasis(match: RunMatch | null): RunMatchBasis | null {
	if (!match) return null
	if (match.executionIds.length) return "execution"
	return match.workflowIds.length ? "workflow" : null
}

export interface RunPick {
	rows: NotificationRow[]
	basis: RunMatchBasis | null
	/** The failed step's notifications were moved ahead of newer ones: the list is no longer newest first. */
	reordered: boolean
}

/**
 * The block's own notifications: by execution id when the block names one, else by workflow id (said: `basis`); the
 * failed step's notification first (its `node_label`), the rest in the server's order. Pure.
 */
export function pickForRun(rows: readonly NotificationRow[], match: RunMatch): RunPick {
	const basis = runMatchBasis(match)
	let picked: NotificationRow[]
	if (basis === "execution") picked = rows.filter(r => !!r.executionId && match.executionIds.includes(r.executionId))
	else if (basis === "workflow") picked = rows.filter(r => !!r.workflowId && match.workflowIds.includes(r.workflowId))
	else picked = []
	if (!match.failedStepLabels.length) return { rows: picked, basis, reordered: false }
	const first = picked.filter(r => !!r.nodeLabel && match.failedStepLabels.includes(r.nodeLabel))
	const ordered = [...first, ...picked.filter(r => !first.includes(r))]
	return { rows: ordered, basis, reordered: ordered.some((r, i) => r !== picked[i]) }
}

/** pickForRun's rows alone. Pure. */
export function filterForRun(rows: readonly NotificationRow[], match: RunMatch): NotificationRow[] {
	return pickForRun(rows, match).rows
}

/** The run-mode section's words for what it was matched by: a workflow match never claims to be this run's. Pure. */
export function runTexts(basis: RunMatchBasis | null): { label: string; hint: string; empty: string; older: string; fallbackNote: string | null } {
	if (basis === "workflow") {
		return { label: WORKFLOW_SECTION_LABEL, hint: "What Shuffle recorded about this workflow (read only)", empty: NO_WORKFLOW_MATCH_TEXT, older: WORKFLOW_OLDER_NOTE, fallbackNote: WORKFLOW_FALLBACK_NOTE }
	}
	return { label: RUN_SECTION_LABEL, hint: "What Shuffle recorded about this run (read only)", empty: NO_RUN_MATCH_TEXT, older: RUN_OLDER_NOTE, fallbackNote: null }
}
