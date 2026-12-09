// Cancelling a run (D33, R17) and recovering an interrupted one (D34, R18), as pure functions (no Vue, no I/O): what
// the cancel confirmation says stops, the interrupted-run banner's wording and reasons, the recovery card an
// interrupted block carries, and the confirmation a Re-run or Skip asks for. Every button these models offer comes
// from the server's per-caller flags (`can_cancel`, `can_resume`, `can_settle` + `settle_outcomes`), never a role
// guessed in the browser, and nothing is ever retried by itself. Labels are untrusted: each goes through visibleText.
import type { PlaybookNodeRun, PlaybookRunStatusResponse, PlaybookSettleOutcome } from "@/types/playbooks.d"
import { attemptText, clockText, isoMs } from "./blockView"
import { SHUFFLE_CHECK_DETAIL, SHUFFLE_CHECK_UNAVAILABLE } from "./shuffle"
import { FOREACH_NOT_CHECKABLE, isShuffleForeachResult, RERUN_BUDGET_NOTE } from "./shuffleForeach"
import {
	isShuffleWaiting,
	onlyWaitsForShuffleInput,
	WAITING_BANNER_REASON,
	WAITING_CARD_DETAIL,
	WAITING_INPUT_HINT,
	WAITING_INPUT_HINT_NO_CHECK,
	WAITING_INPUT_VIEW,
	WAITING_RUN_DETAIL,
	WAITING_RUN_HEADLINE,
	WAITING_SKIP_CONFIRM,
	waitingInputIds
} from "./shuffleWaiting"
import { deferredSkipIds, isExitJoin } from "./subplaybookRuns"
import { visibleText } from "./untrustedText"

// --- D33: cancel a run ---------------------------------------------------------------------------------------

/** What a cancel would do to the run as last read (the server decides; the run may have moved on since). */
export interface CancelPreview {
	/** Blocks that won't run: pending, awaiting approval, awaiting an answer, and skips only deferred behind them. */
	wontRun: number
	approvals: number
	prompts: number
	pending: number
	deferred: number
	/** Running blocks known to only read (risk read, logic or prompt): a cancel stops them. */
	runningReads: number
	/** Every other running block (write, change, or a risk the catalogue doesn't name): it finishes and records its result. */
	runningActions: number
	/** Interrupted blocks: a cancel leaves them as they are (they can't be settled afterwards). */
	interrupted: number
}

type RunLike = Pick<PlaybookRunStatusResponse, "nodes" | "graph">

/** Counts what a cancel stops, from the run as last read. Synthetic exit joins are never counted. */
export function cancelPreview(st: RunLike | null | undefined, riskOf: (type: string) => string | null): CancelPreview {
	const nodes = (st?.nodes || []).filter(n => !isExitJoin(n))
	const typeById = new Map<string, string>()
	for (const g of st?.graph?.nodes || []) typeById.set(g.id, g.type)
	for (const n of st?.nodes || []) {
		if (!typeById.has(n.node_id)) typeById.set(n.node_id, n.node_type)
	}
	const deferredIds = deferredSkipIds(st?.graph ?? null, st?.nodes || [], {
		runOpen: true,
		isChange: id => riskOf(typeById.get(id) ?? "") === "change"
	})
	const count = (status: string) => nodes.filter(n => n.status === status).length
	const approvals = count("awaiting_approval")
	const prompts = count("awaiting_prompt")
	const pending = count("pending")
	const deferred = nodes.filter(n => n.status === "skipped" && deferredIds.has(n.node_id)).length
	let runningReads = 0
	let runningActions = 0
	for (const n of nodes) {
		if (n.status !== "running") continue
		// Fail closed, as recoveryKind does: only a risk known to be read-only is "stopped"; an unknown one (the
		// catalogue not loaded, a type it doesn't list) may be an endpoint action, which the server lets finish.
		const risk = riskOf(n.node_type)
		if (risk === "read" || risk === "logic" || risk === "prompt") runningReads++
		else runningActions++
	}
	return {
		wontRun: approvals + prompts + pending + deferred,
		approvals,
		prompts,
		pending,
		deferred,
		runningReads,
		runningActions,
		interrupted: count("interrupted")
	}
}

/** `1 block` / `3 blocks`. */
function plural(n: number, one: string, many = `${one}s`): string {
	return `${n} ${n === 1 ? one : many}`
}

/** A naive-ui dialog's texts. */
export interface ConfirmText {
	title: string
	content: string
	positiveText: string
	negativeText: string
}

/** The cancel confirmation: what stops, what finishes, and that a cancelled run can't be resumed. */
export function cancelConfirm(p: CancelPreview): ConfirmText {
	const parts: string[] = []
	if (p.wontRun > 0) {
		const decisions: string[] = []
		if (p.approvals > 0) decisions.push(plural(p.approvals, "pending approval"))
		if (p.prompts > 0) decisions.push(plural(p.prompts, "prompt"))
		parts.push(
			decisions.length
				? `${plural(p.wontRun, "block")} won't run; ${decisions.join(" and ")} ${p.approvals + p.prompts === 1 ? "is" : "are"} cancelled.`
				: `${plural(p.wontRun, "block")} won't run.`
		)
	} else {
		parts.push("No more blocks will start.")
	}
	if (p.runningReads > 0) parts.push(`${plural(p.runningReads, "read")} still running ${p.runningReads === 1 ? "is" : "are"} stopped.`)
	if (p.runningActions > 0) {
		parts.push(`${plural(p.runningActions, "action")} already running ${p.runningActions === 1 ? "finishes and records its" : "finish and record their"} result.`)
	}
	if (p.interrupted > 0) {
		parts.push(
			`${plural(p.interrupted, "interrupted block")} ${p.interrupted === 1 ? "stays" : "stay"} as ${p.interrupted === 1 ? "it is" : "they are"} and can't be re-run or skipped after a cancel.`
		)
	}
	parts.push("A cancelled run can't be resumed.")
	// "Don't cancel", not "Keep running": a run waiting on a person, or interrupted, isn't running.
	return { title: "Cancel this run?", content: parts.join(" "), positiveText: "Cancel run", negativeText: "Don't cancel" }
}

/** The toast after a cancel: how many blocks are still running and will finish (whoever they run as). */
export function cancelledToast(inFlight: number): string {
	if (!(inFlight > 0)) return "Run cancelled"
	return `Run cancelled — ${plural(inFlight, "block")} still running will finish and record ${inFlight === 1 ? "its" : "their"} result`
}

// --- D34: an interrupted run ---------------------------------------------------------------------------------

/** The banner's headline, by what interrupted the run (R18 `interrupted_by`). */
export const INTERRUPTED_TEXT = {
	restart: "This run was interrupted by a backend restart",
	timeout: "This run was interrupted because a block timed out",
	both: "This run was interrupted by a backend restart and by a block that timed out",
	unrecorded: "This run was interrupted: an approved action ran but its result couldn't be saved",
	other: "This run was interrupted"
} as const

/** PB-10: a skip a lost resume left behind reads this (backend runs.LOST_RESUME_SKIP_SUMMARY); it names no restart. */
export const LOST_RESUME_SKIP_SUMMARY = "Not run yet: the run was interrupted before it reached this block; Resume runs it"

export const INTERRUPTED_DETAIL =
	"Nothing more runs until it is resumed. Resume runs interrupted lookups and pending blocks again and puts interrupted change actions back for a fresh approval; writes that may have run wait for you to Re-run or Skip them."

/** A dry run's banner detail: resuming it re-runs every interrupted block (the server never asks to settle one). */
export const INTERRUPTED_DRY_DETAIL = "Dry run: nothing ran for real. Resume re-runs every interrupted block as a dry run."

/** What re-running a dry run's change or write does. */
export const DRY_RERUN_TEXT = "It re-runs as a dry run; nothing changes on the endpoint."

export const RESUME_BLOCKED_TEXT = "Resume isn't possible yet"

export const RESUME_NOT_OFFERED_TEXT =
	"Resume isn't offered to you on this run: only its launcher, an admin or someone who can decide one of its blocks may resume it, and only while the endpoint mode it was launched in still applies."

export interface BannerReason {
	text: string
	blocks: { id: string; label: string }[]
}

export interface InterruptedBanner {
	headline: string
	canResume: boolean
	detail: string
	/** Set when Resume isn't offered: the line above the reasons. */
	blockedText: string
	reasons: BannerReason[]
	/** SB-15: the run only waits for a User Input answer in Shuffle (the banner's icon says so). */
	waiting: boolean
}

/** The headline for an `interrupted_by` value; an unknown or missing one is worded generically. */
export function interruptedHeadline(by: unknown): string {
	if (by === "restart" || by === "timeout" || by === "both" || by === "unrecorded") return INTERRUPTED_TEXT[by]
	return INTERRUPTED_TEXT.other
}

/**
 * What interrupted the run, from its interrupted blocks other than those waiting for a User Input answer in Shuffle
 * (SB-15), as backend runs.interrupted_cause words it: a block's `data.restarted` is a restart, `data.unrecorded`
 * (PB-10) an approved action whose result couldn't be saved, any other a timeout; a skip a lost resume left behind
 * (`LOST_RESUME_SKIP_SUMMARY`) is worded generically, never as a restart.
 */
function causeWithoutWaiting(
	nodes: readonly (Pick<PlaybookNodeRun, "status" | "data"> & { summary?: string | null })[]
): "restart" | "timeout" | "both" | "unrecorded" | "other" | null {
	let restarted = false
	let timedOut = false
	let unrecorded = false
	let lost = false
	for (const n of nodes) {
		if (n.status === "skipped" && n.summary === LOST_RESUME_SKIP_SUMMARY) {
			lost = true
			continue
		}
		if (n.status !== "interrupted" || isShuffleWaiting(n.status, n.data)) continue
		const data = recordOf(n.data)
		if (data?.unrecorded === true) unrecorded = true
		else if (data?.restarted) restarted = true
		else timedOut = true
	}
	if (restarted && timedOut) return "both"
	if (unrecorded) return "unrecorded"
	if (lost) return "other"
	if (timedOut) return "timeout"
	return restarted ? "restart" : null
}

/**
 * The permanent banner an interrupted run carries, worded by its cause; null for any other run. SB-15: with the run's
 * blocks (`nodes`), a block waiting for a User Input answer in Shuffle is listed apart (never "may have run"), and a run
 * that only waits reads "Waiting for a User Input answer in Shuffle", never a timeout.
 */
export function interruptedBanner(
	st:
		| (Pick<PlaybookRunStatusResponse, "status" | "can_resume" | "interrupted_by" | "needs_settle" | "waiting_for_lock" | "still_finishing" | "dry_run"> &
			Partial<Pick<PlaybookRunStatusResponse, "nodes">>)
		| null
		| undefined,
	label: (id: string) => string
): InterruptedBanner | null {
	if (!st || st.status !== "interrupted") return null
	const canResume = st.can_resume === true
	const name = (id: string) => ({ id, label: visibleText(label(id)) })
	const reasons: BannerReason[] = []
	const nodes = Array.isArray(st.nodes) ? st.nodes : []
	const waitingIds = new Set(st.dry_run === true ? [] : waitingInputIds(nodes))
	const listed = Array.isArray(st.needs_settle) ? st.needs_settle.filter(id => typeof id === "string") : []
	const settle = listed.filter(id => !waitingIds.has(id))
	// SB-15: a block parked at a User Input step in Shuffle waits for a person there; Skip or a check settles it
	if (waitingIds.size) reasons.push({ text: WAITING_BANNER_REASON, blocks: [...waitingIds].map(name) })
	// With Resume offered, the server resumes the rest and leaves these waiting; without it they come first.
	if (settle.length) {
		reasons.push({
			text: canResume ? "May have run: Resume leaves these for you to Re-run or Skip" : "May have run: Re-run or Skip these first",
			blocks: settle.map(name)
		})
	}
	const locks = st.waiting_for_lock && typeof st.waiting_for_lock === "object" ? Object.entries(st.waiting_for_lock) : []
	for (const [id, iso] of locks) {
		const when = typeof iso === "string" ? clockText(iso) : null
		reasons.push({
			text: when
				? `Waits for its host's change lock until ${when.local} (this view reads the run again then)`
				: "Waits for its host's change lock (the lock store didn't answer; use Check again)",
			blocks: [name(id)]
		})
	}
	const finishing = Array.isArray(st.still_finishing) ? st.still_finishing.filter(id => typeof id === "string") : []
	if (finishing.length) reasons.push({ text: "Still finishing in the background", blocks: finishing.map(name) })
	if (!reasons.length && !canResume) reasons.push({ text: RESUME_NOT_OFFERED_TEXT, blocks: [] })
	let headline = interruptedHeadline(st.interrupted_by)
	let detail = st.dry_run === true ? INTERRUPTED_DRY_DETAIL : INTERRUPTED_DETAIL
	const waiting = waitingIds.size > 0 && onlyWaitsForShuffleInput(nodes)
	if (waiting) {
		headline = WAITING_RUN_HEADLINE
		detail = WAITING_RUN_DETAIL
	} else if (waitingIds.size) {
		// the cause is read from the other interrupted blocks: a waiting block never makes a run "timed out"
		headline = interruptedHeadline(causeWithoutWaiting(nodes))
	}
	return {
		headline,
		canResume,
		detail,
		blockedText: canResume ? "" : RESUME_BLOCKED_TEXT,
		reasons,
		waiting
	}
}

/** How an interrupted block is recovered, by its risk (mirrors backend runs.recovery_kind; unknown fails closed to write). */
export type RecoveryKind = "change" | "write" | "read"
export function recoveryKind(risk: string | null | undefined): RecoveryKind {
	if (risk === "change") return "change"
	if (risk === "read" || risk === "logic" || risk === "prompt") return "read"
	return "write"
}

function recordOf(v: unknown): Record<string, unknown> | null {
	return v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null
}

/** The settle outcomes the server offers this caller, keeping only the two the UI knows. */
export function offeredOutcomes(r: Pick<PlaybookNodeRun, "can_settle" | "settle_outcomes">): PlaybookSettleOutcome[] {
	if (r.can_settle !== true || !Array.isArray(r.settle_outcomes)) return []
	const out: PlaybookSettleOutcome[] = []
	if (r.settle_outcomes.includes("rerun")) out.push("rerun")
	if (r.settle_outcomes.includes("skip")) out.push("skip")
	return out
}

export interface RecoveryCardView {
	show: boolean
	kind: RecoveryKind
	headline: string
	cause: string
	detail: string
	rerun: boolean
	skip: boolean
	rerunLabel: string
	note: string
	attempt: string
	/** SB-3: the server offers this caller a check of this Shuffle block in Shuffle (`can_check_shuffle`). */
	checkShuffle: boolean
	/**
	 * SB-7: why Check in Shuffle isn't offered for a for-each Shuffle block (the server never offers it: a read has
	 * nothing to settle), as the server words it; '' for any other block.
	 */
	notCheckable: string
	/** SB-15: the block waits for a User Input answer in Shuffle (only Skip and Check in Shuffle are offered). */
	waiting: boolean
	/**
	 * SB-7: beside a Re-run of a for-each Shuffle block, that the interrupted attempt stays counted against the run's 10
	 * Shuffle app runs, so a Re-run may send nothing; '' when Re-run isn't offered or for any other block.
	 */
	rerunBudget: string
}

const FINISHED_RUN: ReadonlySet<string> = new Set(["cancelled", "completed", "failed"])

/**
 * The recovery card an interrupted block carries: what happened, what Re-run / Skip would do, and only the buttons
 * offered. SB-3: an error that may have run carries it too when the server offers this caller a check in Shuffle
 * (`can_check_shuffle`), or while the answer of a check it just sent is shown (`hasCheckNote`).
 */
export function recoveryCardView(
	r: Pick<PlaybookNodeRun, "status" | "data" | "can_settle" | "settle_outcomes" | "lock_held_until" | "still_finishing" | "attempt" | "can_check_shuffle"> &
		Partial<Pick<PlaybookNodeRun, "node_type">>,
	opts: { risk?: string | null; runStatus?: string | null; dryRun?: boolean; hasCheckNote?: boolean }
): RecoveryCardView {
	const kind = recoveryKind(opts.risk)
	const data = recordOf(r.data) ?? {}
	const mayHaveRun = data.may_have_run === true
	// SB-15: parked at a User Input step in Shuffle: it waits for a person there (never re-run, never "timed out")
	const waiting = !opts.dryRun && isShuffleWaiting(r.status, r.data)
	let headline = "Interrupted before it finished"
	if (opts.dryRun) headline = "Interrupted (dry run: nothing ran for real)"
	else if (waiting) headline = WAITING_INPUT_VIEW.word
	else if (mayHaveRun) headline = kind === "change" ? "Outcome unknown — it may have changed the endpoint" : "Outcome unknown — it may have run"
	let cause = ""
	const seconds = data.timeout_seconds
	if (data.timed_out === true && typeof seconds === "number" && Number.isFinite(seconds)) cause = `It timed out after ${seconds}s.`
	else if (data.timed_out === true) cause = "It timed out."
	else if (data.restarted === true) cause = "The backend restarted while it ran."
	// RB-5: the engine crashed while this write or change ran (the server settled it 'interrupted', may have run)
	else if (data.engine_error === true) cause = "CoPilot hit an internal error while it ran."
	else if (data.cancelled === true) cause = "It was stopped when the run was cancelled."
	// PB-10: the approved action ran, then saving its result failed (CoPilot never learned how it went)
	else if (data.unrecorded === true) cause = "It ran as approved, but CoPilot couldn't save its result."
	let detail = "Check whether it took effect before you choose: Re-run may repeat it."
	if (kind === "read") detail = "Re-run reads again; nothing on an endpoint, alert or case changes."
	else if (opts.dryRun) detail = DRY_RERUN_TEXT
	else if (kind === "change") detail = "Re-queue puts it back for a fresh approval; it never runs again without one. Resuming the run does the same."
	const checkShuffle = r.can_check_shuffle === true
	if (waiting) {
		cause = `${checkShuffle ? WAITING_INPUT_HINT : WAITING_INPUT_HINT_NO_CHECK}.`
		detail = WAITING_CARD_DETAIL
	}
	const offered = offeredOutcomes(r)
	// Only an interrupted block is re-run or skipped (SB-3's error card offers the check alone). SB-15: a waiting
	// block is never re-run, whatever a stale answer lists (a second run would start while the first one waits).
	const rerun = !waiting && r.status === "interrupted" && offered.includes("rerun")
	const skip = r.status === "interrupted" && offered.includes("skip")
	let note = ""
	const runStatus = String(opts.runStatus ?? "")
	const finished = FINISHED_RUN.has(runStatus)
	if (finished && !waiting) {
		// RB-5: a finished run offers no Re-run, Re-queue, Skip or Resume: the detail never words what they would do
		if (opts.dryRun) detail = "Dry run: nothing ran for real."
		else if (kind === "read") detail = "It only read; nothing on an endpoint, alert or case changed."
		else if (kind === "change") detail = "Check whether it changed the endpoint before you act on it again."
		else detail = "Check whether it took effect before you act on it again."
	}
	if (runStatus === "failed") {
		// RB-5: a run only fails when the engine hit an internal error: said plainly, never "This run is failed"
		note = "This run stopped because CoPilot hit an internal error, so this block can't be re-run or skipped here. Check its target yourself."
	} else if (FINISHED_RUN.has(runStatus)) {
		note = `This run is ${runStatus}, so this block can't be re-run or skipped here. Check its target yourself.`
	} else if (r.still_finishing === true) {
		note = "Still finishing in the background; nothing can be done with it yet."
	} else if (waiting) {
		// the lock and for-each notes explain a missing Re-run, which a waiting block lacks for its own reason
		note = r.can_settle !== true ? "Only the run's launcher, an admin or someone who can decide one of its blocks can skip it." : ""
	} else if (typeof r.lock_held_until === "string" && r.lock_held_until) {
		const when = clockText(r.lock_held_until)
		const verb = kind === "change" && !opts.dryRun ? "Re-queue" : "Re-run"
		note = `Its host's change lock from the interrupted attempt is held until ${when ? when.local : visibleText(r.lock_held_until)}; ${verb} is offered after that (this view reads the run again then).`
	} else if (kind === "change" && !opts.dryRun && skip && !rerun) {
		// The server drops rerun when it couldn't read the host's change lock, and then sends no lock_held_until.
		note = "Couldn't read its host's change lock; Re-queue is offered once the lock can be read (Check again)."
	} else if (kind === "write" && skip && !rerun) {
		note = "A for-each write can only be skipped: re-running it would repeat every item that already ran."
	} else if (r.can_settle !== true) {
		note = "Only the run's launcher, an admin or someone who can decide one of its blocks can re-run or skip it."
	}
	const attempt = attemptText(r.attempt)
	const shuffleLoop = isShuffleForeachResult(r.node_type, r.data)
	if (r.status === "error") {
		// SB-3: an error has no Re-run / Skip; the card is only Shuffle's check (the notes above are about those two).
		// A Shuffle block acts in Shuffle and the systems behind it, never on a CoPilot endpoint.
		headline = mayHaveRun ? "Outcome unknown — it may have run in Shuffle" : "Shuffle run ended with an error"
		// Without the button (the server no longer offers the check), the card names no button: the check's note says why.
		detail = checkShuffle ? SHUFFLE_CHECK_DETAIL : SHUFFLE_CHECK_UNAVAILABLE
		note = ""
	} else if (checkShuffle) {
		if (!waiting) detail += " Check in Shuffle reads Shuffle's own record first."
		if (runStatus === "failed") {
			// RB-5: worded as the internal error it was, never "This run is failed"
			note = "This run stopped because CoPilot hit an internal error, so this block can't be re-run or skipped here. Check in Shuffle can still settle it from Shuffle's record."
		} else if (finished) {
			note = `This run is ${runStatus}, so this block can't be re-run or skipped here. Check in Shuffle can still settle it from Shuffle's record.`
		}
	}
	return {
		show: r.status === "interrupted" || (r.status === "error" && (checkShuffle || opts.hasCheckNote === true)),
		kind,
		headline,
		cause,
		detail,
		rerun,
		skip,
		rerunLabel: kind !== "read" && opts.dryRun ? "Re-run (dry run)" : kind === "change" ? "Re-queue for approval" : "Re-run",
		note,
		attempt,
		checkShuffle,
		waiting,
		notCheckable: shuffleLoop ? FOREACH_NOT_CHECKABLE : "",
		rerunBudget: shuffleLoop && rerun ? RERUN_BUDGET_NOTE : ""
	}
}

/**
 * The confirmation a Re-run or Skip asks for. A re-run of a write always says it may repeat the side effect. SB-15: a
 * Skip of a block waiting for a User Input answer in Shuffle says its Shuffle run stays parked and can still go on.
 */
export function settleConfirm(o: {
	outcome: PlaybookSettleOutcome
	kind: RecoveryKind
	label: string
	dryRun?: boolean
	runInterrupted?: boolean
	/** SB-15: the block waits for a User Input answer in Shuffle (its Shuffle run is still alive). */
	waiting?: boolean
}): ConfirmText {
	const name = visibleText(o.label)
	let title: string
	let content: string
	let positiveText: string
	if (o.outcome === "skip" && o.waiting) {
		// SB-15: skipping doesn't stop the Shuffle run: answered later in Shuffle, the rest of its workflow still runs there
		title = `Skip “${name}”?`
		content = WAITING_SKIP_CONFIRM
		positiveText = "Skip"
	} else if (o.outcome === "skip") {
		title = `Skip “${name}”?`
		content = "It won't run again and the blocks that read its result are skipped. If it ran, its effect stays: check it yourself."
		positiveText = "Skip"
	} else if (o.dryRun && o.kind !== "read") {
		title = `Run “${name}” again?`
		content = DRY_RERUN_TEXT
		positiveText = "Re-run (dry run)"
	} else if (o.kind === "change") {
		title = `Put “${name}” back for approval?`
		content =
			"It may have changed the endpoint already. It runs again only if someone gives it a fresh approval, and approving may repeat the change on the host."
		positiveText = "Re-queue for approval"
	} else if (o.kind === "write") {
		title = `Run “${name}” again?`
		content =
			"Its earlier attempt was interrupted and may have run. Running it again may repeat its side effect, for example a second comment or another change to the alert. Check first whether it took effect. Nothing is retried automatically."
		positiveText = "Re-run"
	} else {
		title = `Run “${name}” again?`
		content = "It only reads data."
		positiveText = "Re-run"
	}
	if (o.runInterrupted) content += " Settling it resumes the rest of the run."
	return { title, content, positiveText, negativeText: "Not now" }
}

/**
 * The earliest host change-lock expiry an interrupted run reports (the run's `waiting_for_lock` and its interrupted
 * blocks' `lock_held_until`), as epoch ms, so the builder can read the run again once Re-run / Resume may be offered.
 * Null when the run isn't interrupted or names no readable expiry.
 */
export function nextLockExpiry(st: Pick<PlaybookRunStatusResponse, "status" | "waiting_for_lock" | "nodes"> | null | undefined): number | null {
	if (!st || st.status !== "interrupted") return null
	const isos: unknown[] = []
	if (st.waiting_for_lock && typeof st.waiting_for_lock === "object") isos.push(...Object.values(st.waiting_for_lock))
	for (const n of st.nodes || []) {
		if (n.status === "interrupted") isos.push(n.lock_held_until)
	}
	let best: number | null = null
	for (const iso of isos) {
		if (typeof iso !== "string" || !iso) continue
		const ms = isoMs(iso)
		if (Number.isFinite(ms) && (best === null || ms < best)) best = ms
	}
	return best
}
