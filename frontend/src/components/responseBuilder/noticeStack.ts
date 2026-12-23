// RB-41: the top bar's notices (its banners, the interrupted run's and the waiting run's), as pure functions. On a short
// window the stack took most of the canvas's height, so only the most severe notices are shown expanded and the rest
// fold into one "N more notices" disclosure that names every one of them in full and lists them when opened (each
// still reachable, nothing cut). RunRecoveryBanner and RunWaitingBanner read their models from here too, so the
// stack's count can never drift from what they render.
import type { InterruptedBanner } from "./runRecovery"
import type { WaitingBannerModel } from "./runState"
import type { Banner } from "./workspace"
import type { PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { interruptedBanner } from "./runRecovery"
import { waitingBanner } from "./runState"

export type NoticeKind = Banner["kind"] | "recovery" | "waiting"

export interface Notice {
	key: string
	kind: NoticeKind
	/** The notice's name in the folded summary line. */
	title: string
	/** The banner itself, for the top bar's plain banners; null for the run's own two (they render themselves). */
	banner: Banner | null
	/**
	 * Carries an alert that must be seen and heard now (the waiting run couldn't be read): it is always shown expanded,
	 * first, whatever the budget, since a folded notice sits in display: none where no live region is announced.
	 */
	urgent: boolean
}

/** Most severe first: a simulated run that may have changed something, then what a run waits for, then warnings. */
export const NOTICE_ORDER: readonly NoticeKind[] = ["simulated-run-live", "recovery", "waiting", "actions", "simulated-run", "artifacts", "simulate"]

export const NOTICE_TITLE: Readonly<Record<Banner["kind"], string>> = {
	simulate: "Simulation mode",
	artifacts: "Velociraptor unreachable",
	actions: "CoPilot Actions unavailable",
	"simulated-run": "Simulated run",
	"simulated-run-live": "Simulated run: a change may have run"
}

/**
 * Notices that only inform: the bar's status, the block's card and the Run pane's tags already say what they say, and the
 * boards keep the space over the canvas free. They take one line together (named, opened by Show); a run that couldn't
 * be read is urgent and shown in full (collectNotices).
 */
export const QUIET_NOTICES: ReadonlySet<NoticeKind> = new Set<NoticeKind>(["waiting", "simulated-run", "simulate"])

/** The tone a notice is drawn in (its banner's colour), so the folded line takes its most severe folded notice's. */
export const NOTICE_TONE: Readonly<Record<NoticeKind, "error" | "warning">> = {
	"simulated-run-live": "error",
	actions: "error",
	recovery: "warning",
	waiting: "warning",
	"simulated-run": "warning",
	artifacts: "warning",
	simulate: "warning"
}

/**
 * RB-40: how a plain banner is said to screen readers: only "a change may have run live" as an alert; everything else,
 * CoPilot Actions unavailable included (shown in the error colour, but a configuration notice), politely, so opening the
 * builder on a deployment without CoPilot Actions never interrupts, and an Actions text that changes never re-says
 * the may-have-run-live warning.
 */
export const NOTICE_LIVE: Readonly<Record<Banner["kind"], "alert" | "status">> = {
	"simulated-run-live": "alert",
	actions: "status",
	"simulated-run": "status",
	artifacts: "status",
	simulate: "status"
}

/**
 * RB-40: the text of the top bar's two always-mounted live regions: every banner's full text, folded or not, in the
 * order given, joined by a space ("" for a group with none). The same banners give the same strings, so a poll that
 * rebuilds them changes nothing in the regions and announces nothing again.
 */
export function bannerAnnouncements(banners: readonly Banner[]): { alert: string; status: string } {
	const alert: string[] = []
	const status: string[] = []
	for (const b of banners) (NOTICE_LIVE[b.kind] === "alert" ? alert : status).push(b.text)
	return { alert: alert.join(" "), status: status.join(" ") }
}

/** The folded line's tone: error when any folded notice is an error, else warning; null when nothing is folded. */
export function foldedTone(folded: readonly Pick<Notice, "kind">[]): "error" | "warning" | null {
	if (!folded.length) return null
	return folded.some(n => NOTICE_TONE[n.kind] === "error") ? "error" : "warning"
}

/** A window at least this tall shows two notices expanded; a shorter one shows one. */
export const TALL_WINDOW = 900

/**
 * The playbook name's most rows on a window `windowHeight` px tall: 2 under TALL_WINDOW, else 4 (0 or less: not measured,
 * counted as tall). A longer name scrolls inside its field, every character of it still there.
 */
export function nameMaxRows(windowHeight: number): number {
	return windowHeight > 0 && windowHeight < TALL_WINDOW ? 2 : 4
}

/**
 * How many notices are shown expanded on a window `windowHeight` px tall (0 or less: not measured, counted as tall).
 * The run-unavailable notice, when shown, takes one of those places.
 */
export function noticeBudget(windowHeight: number, unavailable: boolean): number {
	const base = !(windowHeight > 0) || windowHeight >= TALL_WINDOW ? 2 : 1
	return Math.max(0, base - (unavailable ? 1 : 0))
}

function rank(kind: NoticeKind): number {
	const at = NOTICE_ORDER.indexOf(kind)
	return at < 0 ? NOTICE_ORDER.length : at
}

/**
 * Every notice the top bar carries, most severe first (a stable sort: two banners of one kind keep their order). An
 * urgent notice (the waiting run whose read failed: `waitingReadFailed`) comes before all of them.
 */
export function collectNotices(o: {
	banners: readonly Banner[]
	recovery: Pick<InterruptedBanner, "headline"> | null
	waiting: Pick<WaitingBannerModel, "title"> | null
	waitingReadFailed?: boolean
}): Notice[] {
	const list: Notice[] = []
	// a banner's key is its kind (a second of the same kind gets "-2"): never its place, so another banner coming or going
	// never renames it (a renamed key would remount it)
	const seen = new Map<string, number>()
	for (const b of o.banners) {
		const n = (seen.get(b.kind) ?? 0) + 1
		seen.set(b.kind, n)
		list.push({ key: n > 1 ? `b-${b.kind}-${n}` : `b-${b.kind}`, kind: b.kind, title: NOTICE_TITLE[b.kind] ?? b.kind, banner: b, urgent: false })
	}
	if (o.recovery) list.push({ key: "recovery", kind: "recovery", title: o.recovery.headline, banner: null, urgent: false })
	if (o.waiting) list.push({ key: "waiting", kind: "waiting", title: o.waiting.title, banner: null, urgent: !!o.waitingReadFailed })
	return list
		.map((n, i) => ({ n, i }))
		.sort((a, b) => Number(b.n.urgent) - Number(a.n.urgent) || rank(a.n.kind) - rank(b.n.kind) || a.i - b.i)
		.map(x => x.n)
}

/**
 * The first `budget` notices shown expanded, the rest folded behind the disclosure. An urgent notice is always shown and
 * takes none of the budget, so it never pushes the most severe notice into the fold. A quiet one always folds, unless it
 * is the only notice and a plain banner: that is one line already.
 */
export function planNotices(list: readonly Notice[], budget: number): { shown: Notice[]; folded: Notice[] } {
	const shown: Notice[] = []
	const folded: Notice[] = []
	let used = 0
	const oneLine = list.length === 1 && !!list[0].banner
	for (const n of list) {
		if (n.urgent) {
			shown.push(n)
		} else if (used < Math.max(0, budget) && (oneLine || !QUIET_NOTICES.has(n.kind))) {
			shown.push(n)
			used++
		} else {
			folded.push(n)
		}
	}
	return { shown, folded }
}

/** One row of the stack: a notice (shown, or folded behind the disclosure) or the disclosure's own line. */
export type NoticeRow = { key: string; notice: Notice; folded: boolean } | { key: "more"; notice: null; folded: false }

/**
 * The stack as one keyed list, in reading order: the shown notices, the disclosure line (when something is folded),
 * then the folded notices. A notice keeps its key whether it is shown or folded, so it is never remounted when it moves
 * from one to the other (a focused Refresh is kept, a live region isn't announced again); folding only hides it.
 */
export function noticeRows(plan: { shown: readonly Notice[]; folded: readonly Notice[] }): NoticeRow[] {
	const rows: NoticeRow[] = plan.shown.map(n => ({ key: n.key, notice: n, folded: false }))
	if (plan.folded.length) rows.push({ key: "more", notice: null, folded: false })
	for (const n of plan.folded) rows.push({ key: n.key, notice: n, folded: true })
	return rows
}

/** The keys that fold now and were not folded before: a notice holding focus among them opens the disclosure. */
export function newlyFolded(before: readonly string[], after: readonly string[]): string[] {
	return after.filter(k => !before.includes(k))
}

/** The disclosure's line: how many notices are folded ("more" when others are shown above it) and every one's name in full; "" when none are. */
export function foldedSummary(folded: readonly Pick<Notice, "title">[], others = true): string {
	const n = folded.length
	if (!n) return ""
	return `${n}${others ? " more" : ""} notice${n === 1 ? "" : "s"}: ${folded.map(f => f.title).join(" · ")}`
}

/**
 * The interrupted run's banner model: none while the open run is unavailable (RB-28D) or for another run than the one
 * on screen, else runRecovery.interruptedBanner's.
 */
export function recoveryModel(
	st: PlaybookRunStatusResponse | null | undefined,
	runId: string | null | undefined,
	unavailable: boolean,
	label: (id: string) => string
): InterruptedBanner | null {
	if (unavailable) return null
	if (!st || st.run_id !== runId) return null
	return interruptedBanner(st, label)
}

/** The waiting run's banner model: none while the open run is unavailable (RB-28D), else runState.waitingBanner's. */
export function waitingModel(st: PlaybookRunStatusResponse | null | undefined, runId: string | null | undefined, unavailable: boolean): WaitingBannerModel | null {
	return unavailable ? null : waitingBanner(st ?? null, runId ?? null)
}
