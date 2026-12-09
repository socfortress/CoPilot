// The approval card's decisions (D28, D29), pure so the specs pin them without mounting: who sees Approve, Deny
// and Withdraw (the server's per-caller `can_decide` / `can_withdraw`, never a role guessed in the browser),
// when the approval expires, and the drift diff an approver must acknowledge. ApprovalCard.vue renders it;
// useBuilder.ts keeps the refusal notices it is fed.
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { clockText, isoMs, own } from "./blockView"
import { DEST_MORE_ROUTES, isShuffleDatastoreType, isShuffleType, MORE_ROUTES_TEXT, NO_ROUTES_TEXT, NOT_RECORDED, SHARED_ORG_TEXT } from "./shuffle"
import { visibleText } from "./untrustedText"

/** Mirrors backend executor.APPROVAL_TTL_MINUTES; only a fallback when the server sent no expiry of its own. */
export const APPROVAL_TTL_MINUTES = 60
/** The drift fingerprint's shape (the approve route's own pattern): anything else is never sent back. */
export const FINGERPRINT_RE = /^[0-9a-f]{16}$/
/** Shown while an approved change action runs in the background (R12). */
export const RUNNING_APPROVED_TEXT = "Running approved action… the result appears here when it settles."
/** Shown instead once the poller gave up reading the run (a restart, the network): the result won't appear by itself. */
export const LOST_CONTACT_TEXT = "Lost contact with the run — the result won't appear here by itself. Refresh, or reopen the run from Recent runs."

/** One approval attempt as the builder sends it; kept with a refusal so a retry names the same run and node. */
export interface ApprovalAttempt {
	runId: string
	nodeId: string
	selfApprove: boolean
	confirmHostname?: string
	acknowledgeDrift?: boolean
	driftFingerprint?: string
}

/** One row of a drift diff, as text: the field's label, its value when the action was queued and now. */
export interface DriftRow {
	field: string
	label: string
	queued: string
	now: string
	/**
	 * SBD-2: a value that is a list (a workflow's routes, `dest_keys`), each item shown on its own line; absent for any
	 * other value. The text fields still carry the whole value.
	 */
	queuedList?: string[]
	nowList?: string[]
	/**
	 * SBD-2: the backend kept only the first routes (its DEST_MORE_ROUTES marker, taken off the list): the cell says so
	 * under the list (MORE_ROUTES_TEXT), as the workflow card does. Absent otherwise.
	 */
	queuedMore?: true
	nowMore?: true
}

/** A refusal the card keeps beside the node until the run moves on (never re-sent by itself). */
export type ApprovalNotice =
	| {
			kind: "drift"
			message: string
			rows: DriftRow[]
			fingerprint: string | null
			attempt: Omit<ApprovalAttempt, "acknowledgeDrift" | "driftFingerprint">
	  }
	| { kind: "closed"; code: ClosedRefusalCode; message: string; rows: DriftRow[] }
	| {
			/**
			 * RB-29D: a prompt answer the server couldn't save (503): kept on the prompt card, its options still enabled so
			 * the analyst can answer again. Never set on an approval card; `rows` is always empty.
			 */
			kind: "unsaved"
			message: string
			rows: DriftRow[]
	  }
	| {
			/** Approve is held until `untilMs`; Deny and Withdraw stay, and the block keeps waiting (never failed). */
			kind: "wait"
			code: WaitRefusalCode
			message: string
			retryAfterSeconds: number | null
			/** When Approve is offered again (ms): the refusal's Retry-After, else WAIT_NOTICE_SECONDS, from when it was received. */
			untilMs: number
			/** RB-14: on `host_locked`, the run holding the host's lock (a path-safe id), offered as "Open that run". */
			holderRunId?: string | null
	  }

/**
 * The refusals that can never succeed, so Approve goes for good and Deny / Withdraw stay: the target changed, the
 * host is already as the action would leave it, or (R47) the run was launched under another endpoint mode (simulated
 * or live) than the backend's switch says now.
 */
export type ClosedRefusalCode = "target_changed" | "already_in_state" | "mode_changed"
export const CLOSED_REFUSAL_CODES: readonly ClosedRefusalCode[] = ["target_changed", "already_in_state", "mode_changed"]

/** Whether a refusal code (as sent, unchecked) is one that closes Approve for good. */
export function isClosedRefusalCode(code: unknown): code is ClosedRefusalCode {
	return typeof code === "string" && (CLOSED_REFUSAL_CODES as readonly string[]).includes(code)
}

/**
 * The refusals that only ask the approver to wait, so Approve is held for a while and Deny / Withdraw stay: a host
 * lock, the lock store not answering, the approver cap (R15), and the Shuffle refusals (SH3 `shuffle_check_failed`,
 * SB-1 `shuffle_org_shared`, SB-4 `shuffle_runs_blocked`). Each is retryable: the block stays awaiting approval and
 * nothing ran.
 */
export type WaitRefusalCode =
	| "host_locked"
	| "lock_unavailable"
	| "rate_limited"
	| "shuffle_check_failed"
	| "shuffle_org_shared"
	| "shuffle_runs_blocked"
export const WAIT_REFUSAL_CODES: readonly WaitRefusalCode[] = [
	"host_locked",
	"lock_unavailable",
	"rate_limited",
	"shuffle_check_failed",
	"shuffle_org_shared",
	"shuffle_runs_blocked"
]

/** Whether a refusal code (as sent, unchecked) is one that only holds Approve for a while. */
export function isWaitRefusalCode(code: unknown): code is WaitRefusalCode {
	return typeof code === "string" && (WAIT_REFUSAL_CODES as readonly string[]).includes(code)
}

/** SBD-1: the wait refusals that come from Shuffle (the card adds its title and says the action is still waiting). */
export const SHUFFLE_WAIT_CODES = ["shuffle_check_failed", "shuffle_org_shared", "shuffle_runs_blocked"] as const

/** Whether a refusal code (as sent, unchecked) is one of the Shuffle wait refusals. */
export function isShuffleWaitCode(code: unknown): boolean {
	return typeof code === "string" && (SHUFFLE_WAIT_CODES as readonly string[]).includes(code)
}

/** SBD-1: the heading of a `shuffle_check_failed` notice (SH3: Shuffle couldn't be asked; nothing ran). */
export const SHUFFLE_CHECK_FAILED_TITLE = "CoPilot couldn't check this with Shuffle right now; try again"
/** SBD-1: what a `shuffle_check_failed` notice says when the server sent no message of its own. */
export const SHUFFLE_CHECK_FAILED_TEXT = "Couldn't check it in Shuffle; try again"
/** SBD-1: the heading of a `shuffle_org_shared` notice (SB-1). */
export const SHUFFLE_ORG_SHARED_TITLE = "Not approved: this customer's Shuffle organization is shared"
/** SBD-1: the heading of a `shuffle_runs_blocked` notice (SB-4). */
export const SHUFFLE_RUNS_BLOCKED_TITLE = "Not approved: Shuffle is refusing runs"
/** SB-4's refusal text, word for word (backend domain/shuffle.py RUNS_BLOCKED_NOT_APPROVED): the fallback when the server sent none. */
export const RUNS_BLOCKED_NOT_APPROVED_TEXT =
	"Shuffle is refusing runs: the organization's app-run limit is reached, so this was not approved and nothing ran; approve it again once Shuffle accepts runs, or deny it"
/**
 * SBD-1: under a Shuffle wait notice, so the approver knows the block is still theirs to decide. The next step is the
 * server's text and the retry time (a check-failed or runs-blocked refusal says when Approve comes back).
 */
export const SHUFFLE_WAIT_KEPT_TEXT = "Nothing ran and nothing was spent; the action is still waiting."
/**
 * SBD-1: the same under a `shuffle_org_shared` notice. A shared organization is an admin's configuration and doesn't
 * clear in seconds, so it never invites a quick retry (the server's text already says Deny closes the action). SB-14D:
 * neutral about why: the org may be shared with another customer, or be a parent with sub-organizations that may serve
 * other customers (the server treats both as shared), so it never says "its own Shuffle organization".
 */
export const SHUFFLE_ORG_SHARED_KEPT_TEXT =
	"Nothing ran and nothing was spent; the action is still waiting. Deny it, or approve it once an admin fixes this customer's Shuffle organization."

/** The kept-waiting line under a wait notice: one for each Shuffle refusal, none for a lock or the approver cap. */
export function shuffleKeptText(code: WaitRefusalCode): string {
	if (code === "shuffle_org_shared") return SHUFFLE_ORG_SHARED_KEPT_TEXT
	return isShuffleWaitCode(code) ? SHUFFLE_WAIT_KEPT_TEXT : ""
}

/**
 * Whether a wait notice names the time Approve comes back (waitText: "You can try again at HH:MM:SS"). Not for a shared organization:
 * an admin has to change it, so a retry time would only invite a refusal (each one audited).
 */
export function waitShowsTime(code: WaitRefusalCode): boolean {
	return code !== "shuffle_org_shared"
}

/** A wait notice's heading: one for each Shuffle refusal, none for a lock or the approver cap (they look as before). */
export function waitNoticeTitle(code: WaitRefusalCode): string {
	if (code === "shuffle_check_failed") return SHUFFLE_CHECK_FAILED_TITLE
	if (code === "shuffle_org_shared") return SHUFFLE_ORG_SHARED_TITLE
	if (code === "shuffle_runs_blocked") return SHUFFLE_RUNS_BLOCKED_TITLE
	return ""
}

/**
 * A wait notice's message. A lock or the approver cap keeps the server's `message` as sent (unchanged). A Shuffle
 * refusal shows the server's `message` (trimmed) when it sent one, else its fixed text (SB-1D's shared-organization
 * text, SB-4's runs-blocked text, the check-failed text).
 */
export function waitNoticeMessage(code: WaitRefusalCode, message: string): string {
	const given = typeof message === "string" ? message : ""
	if (!isShuffleWaitCode(code)) return given
	const text = given.trim()
	if (text) return text
	if (code === "shuffle_org_shared") return SHARED_ORG_TEXT
	if (code === "shuffle_runs_blocked") return RUNS_BLOCKED_NOT_APPROVED_TEXT
	return SHUFFLE_CHECK_FAILED_TEXT
}

/** RB-5: what an approval card on a run the engine crashed on ('failed') says (mirrors executor.py `_FAILED_DECISION`). */
export const FAILED_DECISION_TEXT =
	"This run stopped because CoPilot hit an internal error, so its blocks can't be decided. Re-launch the playbook to act"
/** RB-5: what an approval card on a finished ('completed') run says (mirrors executor.py `_FINISHED_DECISION`). */
export const FINISHED_DECISION_TEXT = "This run has finished, so its blocks can't be decided"
/** RB-5: the run statuses on which nothing is decided any more: the card shows no expiry and no button. */
const TERMINAL_RUN: ReadonlySet<string> = new Set(["completed", "failed", "cancelled"])

/** RB-5: the heading of an approval card whose run ended (completed, failed, cancelled) with the row still open. */
export const ENDED_APPROVAL_TITLE = "Not decided — run ended"

/** The heading of the notice a run launched under another endpoint mode shows on its approval cards (R47). */
export const MODE_CHANGED_TITLE = "Endpoint mode changed since launch"

/**
 * R47: the run status's `mode_changed` text (fixed, from the server: the run was launched under another endpoint
 * mode than the current one, so an approval is refused 409 `mode_changed`; Deny and Withdraw still work). Read
 * without trusting the run's shape (an older backend has no such field); '' when absent, null or blank.
 */
export function runModeChanged(run: unknown): string {
	if (run === null || typeof run !== "object" || Array.isArray(run)) return ""
	const v = own(run as Record<string, unknown>, "mode_changed")
	return typeof v === "string" ? v.trim() : ""
}

/** How long a lock refusal with no Retry-After keeps Approve away (a lock is held for one action's run, not longer). */
export const WAIT_NOTICE_SECONDS = 30
/** SBD-1: how long a `shuffle_org_shared` refusal with no Retry-After keeps Approve away (an admin's change, not seconds). */
export const SHARED_ORG_WAIT_SECONDS = 300

/** How long a wait refusal of this code keeps Approve away when it carries no Retry-After. */
export function waitDefaultSeconds(code: WaitRefusalCode): number {
	return code === "shuffle_org_shared" ? SHARED_ORG_WAIT_SECONDS : WAIT_NOTICE_SECONDS
}

/** When a wait refusal received at `receivedAtMs` lets Approve back: its Retry-After, else `defaultSeconds`. */
export function waitUntilMs(retryAfterSeconds: number | null, receivedAtMs: number, defaultSeconds: number = WAIT_NOTICE_SECONDS): number {
	const ok = typeof retryAfterSeconds === "number" && Number.isFinite(retryAfterSeconds) && retryAfterSeconds >= 0
	return receivedAtMs + (ok ? retryAfterSeconds : defaultSeconds) * 1000
}

/** Whether a drift notice can be acknowledged: it names what changed and carries a well-formed fingerprint. */
export function isAcknowledgeable(notice: ApprovalNotice | null | undefined): boolean {
	return notice?.kind === "drift" && notice.rows.length > 0 && FINGERPRINT_RE.test(notice.fingerprint ?? "")
}

/**
 * The notice still in force at `nowMs`: a wait notice lapses at its `untilMs` (the lock or the approver cap has had
 * its time; a fresh attempt is judged afresh), and a drift that can't be acknowledged (no diff, or no fingerprint:
 * the host went back to how it was queued) is no notice at all, so a plain Approve is offered again.
 */
export function activeNotice(notice: ApprovalNotice | null | undefined, nowMs: number): ApprovalNotice | null {
	if (!notice) return null
	if (notice.kind === "wait" && nowMs >= notice.untilMs) return null
	if (notice.kind === "drift" && !isAcknowledgeable(notice)) return null
	return notice
}

/** "You can try again at 14:02:10": when a wait notice lets Approve back, in local time. */
export function waitText(notice: Extract<ApprovalNotice, { kind: "wait" }>): string {
	const at = clockText(new Date(notice.untilMs).toISOString())?.local
	return at ? `You can try again at ${at}.` : "You can try again shortly."
}

/** The labels of the target-host fields a drift diff names (mirrors backend executor.FIELD_LABELS). */
export const DRIFT_FIELD_LABELS: Record<string, string> = {
	customer_code: "Customer",
	agent_id: "Wazuh agent ID",
	velociraptor_id: "Velociraptor client ID",
	os: "OS",
	quarantined: "Quarantine state",
	critical_asset: "Critical-asset flag",
	baseline: "Record of the host when it was queued",
	// SH4: a queued Shuffle change's drift keys, as SH3's snapshot_diff names them (backend shuffle.SNAPSHOT_FIELD_LABELS)
	organization: "Shuffle organization",
	app_name: "Shuffle app",
	app_version: "App version",
	action_title: "Action title",
	risk: "Shuffle risk",
	hint_read_only: "Read-only hint",
	hint_destructive: "Destructive hint",
	hint_idempotent: "Idempotent hint",
	hint_open_world: "Open-world hint",
	input_schema: "Action inputs",
	credential_id: "Credential",
	credential: "Credential label",
	environment: "Runner",
	workflow_name: "Workflow name",
	workflow_definition: "Workflow definition",
	workflow_steps: "Workflow steps",
	// SBD-2: SB-2's routes (backend shuffle.SNAPSHOT_FIELD_LABELS "dest_keys" word for word, capitalised like its neighbours)
	dest_keys: "Where the workflow sends CoPilot's arguments (an address, recipient, URL or header)",
	// SB-5: a queued datastore delete's one drift key (backend shuffle.SNAPSHOT_FIELD_LABELS "stored value")
	value_digest: "Stored value"
}

/** How a Shuffle change's missing queue-time record is named (the diff key stays `baseline`). */
export const SHUFFLE_BASELINE_LABEL = "Record of the Shuffle action or workflow when it was queued"
/**
 * SB-5: the same for a datastore delete, worded like SHUFFLE_BASELINE_LABEL (the row's queued cell already says "not
 * recorded"; the backend's shuffle.SNAPSHOT_BASELINE_LABEL_DATASTORE names the same entry).
 */
export const SHUFFLE_DATASTORE_BASELINE_LABEL = "Record of the Shuffle datastore entry when it was queued"

/**
 * SH4: drift keys whose values are digests (16 hex characters over what the action takes, or what the workflow runs):
 * a digest tells the approver nothing, so the row says in words what changed.
 */
const DIGEST_FIELD_TEXT: Record<string, { queued: string; now: string }> = {
	input_schema: { queued: "as queued", now: "The action's inputs changed in Shuffle" },
	workflow_definition: { queued: "as queued", now: "The workflow's steps, triggers or branches changed in Shuffle" }
}

/** SH4: a Shuffle hint (a boolean, or null when Shuffle sets none) in words. */
function hintValueText(v: unknown): string {
	if (v === true) return "yes"
	if (v === false) return "no"
	return "not set by Shuffle"
}

type ExpiryFields = Pick<PlaybookNodeRun, "status" | "approval_expires_in_seconds" | "approval_expires_at" | "awaiting_since">

/**
 * When an awaiting approval expires (ms), as the server decides it: its seconds left anchored at when the
 * answer was received, else its `approval_expires_at`, else `awaiting_since` + the TTL, else the run's launch
 * + the TTL; null when nothing says, or the block isn't awaiting approval.
 */
export function approvalDeadlineMs(result: ExpiryFields, receivedAtMs: number, runCreatedAt?: string | null): number | null {
	if (result.status !== "awaiting_approval") return null
	const secs = result.approval_expires_in_seconds
	if (typeof secs === "number" && Number.isFinite(secs) && secs >= 0) return receivedAtMs + secs * 1000
	const at = isoMs(result.approval_expires_at)
	if (Number.isFinite(at)) return at
	const ttl = APPROVAL_TTL_MINUTES * 60_000
	const since = isoMs(result.awaiting_since)
	if (Number.isFinite(since)) return since + ttl
	const created = isoMs(runCreatedAt)
	if (Number.isFinite(created)) return created + ttl
	return null
}

/** The expiry in words: "expires in N min" (rounded up, never 0), or "expired"; `at` is the local time for a title. */
export function expiryView(deadlineMs: number, nowMs: number): { expired: boolean; text: string; at: string | null } {
	const left = deadlineMs - nowMs
	const at = clockText(new Date(deadlineMs).toISOString())?.local ?? null
	if (left <= 0) return { expired: true, text: "expired", at }
	return { expired: false, text: `expires in ${Math.max(1, Math.ceil(left / 60_000))} min`, at }
}

/** When the expiry text next changes (ms from now), or null once expired. */
export function nextExpiryTickMs(deadlineMs: number, nowMs: number): number | null {
	const left = deadlineMs - nowMs
	if (left <= 0) return null
	return (left % 60_000 || 60_000) + 50
}

/** When the card next needs to look again (ms from now): the countdown's next minute or a wait notice lapsing. */
export function nextCardTickMs(deadlineMs: number | null, notice: ApprovalNotice | null | undefined, nowMs: number): number | null {
	const waits: number[] = []
	if (deadlineMs != null) {
		const t = nextExpiryTickMs(deadlineMs, nowMs)
		if (t != null) waits.push(t)
	}
	if (notice?.kind === "wait" && notice.untilMs > nowMs) waits.push(notice.untilMs - nowMs + 50)
	return waits.length ? Math.min(...waits) : null
}

/** A drift value as text: yes/no for a flag, "none" for nothing, JSON for anything structured. */
export function driftValueText(v: unknown): string {
	if (v === true) return "yes"
	if (v === false) return "no"
	if (v === null || v === undefined || v === "") return "none"
	if (typeof v === "number") return String(v)
	if (typeof v === "string") return v
	try {
		return JSON.stringify(v) ?? String(v)
	} catch {
		return String(v)
	}
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

/** The drift field whose values are lists of route lines (SB-2). */
const ROUTES_FIELD = "dest_keys"
/**
 * Where the backend's "; "-joined routes (shuffle._routes_text) split: only before a route line's own start, so a step
 * label holding "; " is cut only when a route prefix follows it (every character is still shown either way).
 */
const ROUTE_SPLIT = /; (?=argument |the whole argument |another step's output or a variable |more routes not shown$)/

/** A routes value as its lines: an array's non-blank strings, or a joined text split back; undefined for none. */
export function routeList(v: unknown): string[] | undefined {
	if (Array.isArray(v)) {
		const items = v.filter((x): x is string => typeof x === "string" && x.trim() !== "")
		return items.length ? items : undefined
	}
	if (typeof v !== "string" || v === "" || v === "none" || v === NOT_RECORDED) return undefined
	return v.split(ROUTE_SPLIT)
}

/**
 * A routes value as a drift cell shows it: null (a baseline refusal's queued side) and "not recorded" read
 * NOT_RECORDED; a recorded empty list ("none", "" or []) reads NO_ROUTES_TEXT, the card's own hedged words, never a
 * bare "none"; otherwise the routes as a list, the trailing DEST_MORE_ROUTES marker taken off into `more`.
 */
function routeCell(v: unknown): { text: string; list?: string[]; more: boolean } {
	if (v === null || v === undefined || v === NOT_RECORDED) return { text: NOT_RECORDED, more: false }
	const items = routeList(v)
	if (!items) {
		if (v === "none" || v === "" || Array.isArray(v)) return { text: NO_ROUTES_TEXT, more: false }
		return { text: driftValueText(v), more: false }
	}
	const more = items[items.length - 1] === DEST_MORE_ROUTES
	// the marker is the backend's, not a route: taken off a copy, every route kept
	const list = [...items]
	if (more) list.pop()
	if (!list.length) return { text: MORE_ROUTES_TEXT, more: false }
	return { text: typeof v === "string" ? driftValueText(v) : list.join("; "), list, more }
}

/** The refusal's diff as rows in the server's order (an entry that isn't `{queued, now}` is skipped). */
export function driftRows(diff: unknown): DriftRow[] {
	if (!isPlainObject(diff)) return []
	const rows: DriftRow[] = []
	for (const [field, entry] of Object.entries(diff)) {
		if (!isPlainObject(entry)) continue
		if (field === ROUTES_FIELD) {
			const queued = routeCell(entry.queued)
			const now = routeCell(entry.now)
			rows.push({
				field,
				label: DRIFT_FIELD_LABELS[ROUTES_FIELD],
				queued: queued.text,
				now: now.text,
				...(queued.list ? { queuedList: queued.list } : {}),
				...(now.list ? { nowList: now.list } : {}),
				...(queued.more ? { queuedMore: true as const } : {}),
				...(now.more ? { nowMore: true as const } : {})
			})
			continue
		}
		const digest = own(DIGEST_FIELD_TEXT, field)
		const hint = field.startsWith("hint_")
		rows.push({
			field,
			label: own(DRIFT_FIELD_LABELS, field) ?? field,
			queued: digest ? digest.queued : hint ? hintValueText(entry.queued) : driftValueText(entry.queued),
			now: digest ? digest.now : hint ? hintValueText(entry.now) : driftValueText(entry.now)
		})
	}
	return rows
}

/**
 * What a change acts on: an endpoint (a host), the customer's tools through Shuffle (SH4), or one entry of the
 * customer's Shuffle datastore (SB-5).
 */
export type ApprovalTarget = "endpoint" | "shuffle" | "shuffle_datastore"

/** Whether the change acts in Shuffle (an action, a workflow or a datastore entry), never on an endpoint. */
export function isShuffleTarget(t: ApprovalTarget | null | undefined): boolean {
	return t === "shuffle" || t === "shuffle_datastore"
}

/** What a block of this type acts on (the card's wording follows it). */
export function approvalTargetOf(nodeType: unknown): ApprovalTarget {
	if (isShuffleDatastoreType(nodeType)) return "shuffle_datastore"
	if (isShuffleType(nodeType)) return "shuffle"
	return "endpoint"
}

/** The caption above a drift diff's rows. */
export function diffCaption(target: ApprovalTarget): string {
	if (target === "shuffle_datastore") return "What changed in the Shuffle datastore entry"
	if (target === "shuffle") return "What changed in Shuffle"
	return "What changed on the host"
}

/** SH4: a drift diff's rows as a Shuffle change's card names them (its missing record is Shuffle's, not a host's). */
export function rowsForTarget(rows: readonly DriftRow[], target: ApprovalTarget): DriftRow[] {
	if (!isShuffleTarget(target)) return [...rows]
	const label = target === "shuffle_datastore" ? SHUFFLE_DATASTORE_BASELINE_LABEL : SHUFFLE_BASELINE_LABEL
	return rows.map(row => (row.field === "baseline" ? { ...row, label } : row))
}

type CardResult = Pick<PlaybookNodeRun, "status" | "can_decide" | "can_withdraw" | "decided_by">

/**
 * The line under the card's head: what approving does. On a simulated run the change should be faked, but the
 * action reads the simulation switch again when it runs, so only its result says whether it was; "runs it as you"
 * only for a caller who can approve.
 */
export function approvalHint(
	view: Pick<ApprovalCardView, "approve" | "acknowledge">,
	simulated: boolean,
	target: ApprovalTarget = "endpoint"
): string {
	const canApprove = view.approve || view.acknowledge
	// SB-5: a datastore delete removes one entry of the customer's Shuffle datastore
	if (target === "shuffle_datastore" && !simulated) {
		return canApprove
			? "This deletes an entry from the customer's Shuffle datastore. Approving runs it as you."
			: "This deletes an entry from the customer's Shuffle datastore once approved."
	}
	// SH4: a Shuffle change acts in the customer's tools through Shuffle, not on an endpoint
	if (target === "shuffle" && !simulated) {
		return canApprove
			? "This changes data in the customer's tools through Shuffle. Approving runs it as you."
			: "This changes data in the customer's tools through Shuffle once approved."
	}
	if (simulated) {
		return canApprove
			? "Simulated run: approving should fake this change, and its result will say whether it did. It runs as you."
			: "Simulated run: this change should be faked once approved, and its result will say whether it was."
	}
	return canApprove ? "This changes the endpoint. Approving runs it as you." : "This changes the endpoint once approved."
}

export interface ApprovalCardView {
	/** `awaiting` (a decision is open), `running-approved` (approved and running in the background) or `hidden`. */
	mode: "awaiting" | "running-approved" | "hidden"
	expiry: { expired: boolean; text: string; at: string | null } | null
	approve: boolean
	deny: boolean
	withdraw: boolean
	acknowledge: boolean
	lockText: string
	decidedBy: string
	/**
	 * RB-5: the run has ended (completed, failed or cancelled) with this row still open: nothing will ever decide it, so
	 * the card heads "Not decided — run ended" and drops what approving would do.
	 */
	ended: boolean
}

/**
 * What the card shows. Approve and Deny only when the server says this caller may decide (`can_decide`), and
 * Withdraw only for the launcher (`can_withdraw`); nothing once the approval expired. A drift notice swaps
 * Approve for "Acknowledge and approve" (only with its rows and a well-formed fingerprint; a drift without them is
 * no notice, see activeNotice); a refusal that can never succeed (`closed`) takes Approve away and leaves Deny /
 * Withdraw; a lock, the approver cap or a Shuffle refusal (`wait`: SH3's check, SB-1's shared organization, SB-4's
 * blocked runs) takes it away until its time is up, the block still awaiting approval.
 */
export function approvalCardView(o: {
	result: CardResult
	risk?: string | null
	deadlineMs: number | null
	nowMs: number
	notice: ApprovalNotice | null
	/**
	 * The run's status: on an interrupted, cancelled, failed or finished run nothing is decided (the server says so with
	 * can_decide / can_withdraw, which alone decide the buttons; this only words the lock and drops the expiry).
	 */
	runStatus?: string | null
	/** R47: the run's `mode_changed` text (runModeChanged): while set, Approve is refused, so it is never offered. */
	modeChanged?: string | null
	/** SH4: a Shuffle change's lock lines name the customer's tools in Shuffle, never a host. */
	target?: ApprovalTarget
}): ApprovalCardView {
	const { result } = o
	const notice = activeNotice(o.notice, o.nowMs)
	const decidedBy = typeof result.decided_by === "string" ? result.decided_by.trim() : ""
	const none: ApprovalCardView = {
		mode: "hidden",
		expiry: null,
		approve: false,
		deny: false,
		withdraw: false,
		acknowledge: false,
		lockText: "",
		decidedBy,
		ended: false
	}
	if (result.status === "running" && o.risk === "change" && decidedBy) return { ...none, mode: "running-approved" }
	if (result.status !== "awaiting_approval") return none
	// RB-5: a finished, failed or cancelled run's open row never expires into anything: no countdown on it
	const terminal = TERMINAL_RUN.has(String(o.runStatus ?? ""))
	const expiry = o.deadlineMs == null || terminal ? null : expiryView(o.deadlineMs, o.nowMs)
	const expired = !!expiry?.expired
	const canDecide = result.can_decide === true
	const canWithdraw = result.can_withdraw === true
	const modeChanged = typeof o.modeChanged === "string" && o.modeChanged.trim() !== ""
	const shuffle = isShuffleTarget(o.target)
	const scope = shuffle ? "this run's customer" : "this run's customer and host"
	let lockText = ""
	if (expired) {
		lockText = shuffle
			? "This approval expired. Re-launch the playbook to act in Shuffle as it is now."
			: "This approval expired. Re-launch the playbook to act on the host as it is now."
	} else if (o.runStatus === "interrupted") {
		lockText = "This run was interrupted; resume it before this action can be decided."
	} else if (o.runStatus === "cancelled") {
		lockText = "This run was cancelled; nothing on it can be decided."
	} else if (o.runStatus === "failed") {
		lockText = `${FAILED_DECISION_TEXT}.`
	} else if (o.runStatus === "completed") {
		lockText = `${FINISHED_DECISION_TEXT}.`
	} else if (!canDecide && canWithdraw) {
		lockText = `An admin or responder with access to ${scope} approves this. You launched it, so you can withdraw it.`
	} else if (!canDecide) {
		lockText = `An admin or responder with access to ${scope} decides this action.`
	}
	return {
		mode: "awaiting",
		expiry,
		// Approve stays away while a refusal holds: a target that changed (for good), a drift (only "Acknowledge and
		// approve"), a lock or the approver cap (until its time is up: a click would only be refused and audited again).
		// R47: a run launched under another endpoint mode can't be approved at all; Deny and Withdraw still close it.
		approve: canDecide && !expired && !notice && !modeChanged,
		deny: canDecide && !expired,
		withdraw: canWithdraw && !expired,
		acknowledge: canDecide && !expired && !modeChanged && isAcknowledgeable(notice),
		lockText,
		decidedBy,
		ended: terminal
	}
}

/**
 * D34: the line an approval card shows when its change action was put back for a fresh approval after an interrupted
 * attempt (R18 `data.requeued`): that attempt may already have changed the host, so the approver checks it first. Names
 * who approved that attempt and when, as the server recorded it. '' for any other block.
 */
export function requeuedNote(
	result: Pick<PlaybookNodeRun, "status" | "data"> | null | undefined,
	target: ApprovalTarget = "endpoint"
): string {
	if (!result || result.status !== "awaiting_approval") return ""
	const data = result.data
	if (data === null || typeof data !== "object" || Array.isArray(data)) return ""
	const requeued: unknown = own(data as Record<string, unknown>, "requeued")
	if (requeued === null || typeof requeued !== "object" || Array.isArray(requeued)) return ""
	const info = requeued as Record<string, unknown>
	const by = own(info, "previous_decided_by")
	let who = ""
	if (typeof by === "string" && by.trim()) {
		const at = own(info, "previous_decided_at")
		const when = typeof at === "string" ? clockText(at) : null
		who = ` (approved by ${visibleText(by)}${when ? ` at ${when.local}` : ""})`
	}
	let check = "Check the host"
	if (target === "shuffle_datastore") check = "Check the entry in the customer's Shuffle datastore"
	else if (target === "shuffle") check = "Check the customer's tools in Shuffle"
	return `Fresh approval needed: an earlier attempt was interrupted and may have run${who}. ${check} before approving it again.`
}
