// "Post summary" for a Response Builder run: when it is offered, and the confirmation it asks for.
//
// The summary lands on the run's *own* alert (the backend posts to the run's alert_id), so everything here
// reads the run, never the alert the builder happens to be open on. Alert comments are visible to the
// customer in their portal, so posting is always confirmed first, naming the alert and its customer.
//
// CF-5: a run's summary is posted once, for a final run only. The backend refuses anything else (409
// summary_not_final / summary_already_posted) and records who posted it in the run itself, so "posted" comes
// from the run's status (`summary_posted`) and survives a reload or another session.
import type { PlaybookSummaryPosted } from "@/types/playbooks.d"
import { clockText } from "@/components/responseBuilder/blockView"

/** The run statuses a summary may be posted for (mirrors the backend's TERMINAL_RUN_STATUSES; interrupted is not final). */
export const SUMMARY_FINAL_STATUSES: readonly string[] = ["completed", "failed", "cancelled"]

export interface SummaryRunState {
	runId: string | null
	/** The alert the run was launched from (from the run's status), or null. */
	runAlertId: number | null
	/** The run's customer (pinned to its alert's by the backend). */
	runCustomer: string | null
	/** The alert the builder was opened from (?alert=), or null. */
	builderAlertId: number | null
	running: boolean
	dryRun: boolean
	/** The run's status as the server last reported it, or null before the first read. */
	runStatus: string | null
	/** How many of the run's blocks are still running (a cancelled run's approved action may still finish). */
	inFlight: number
	/** Who posted the run's summary and when, as recorded on the run by the server; null when not posted. */
	posted: PlaybookSummaryPosted | null
}

export type SummaryButtonState = "hidden" | "ready" | "posted"

/**
 * Whether the button shows, and how. Hidden for a dry run (nothing executed), for a run with no alert, and for
 * a reopened run of another alert than the one the builder was opened from. "posted" whenever the server says the
 * run's summary was posted; otherwise hidden until the run is final (completed, failed or cancelled) with no block
 * still running, since the backend refuses anything else.
 */
export function summaryButtonState(s: SummaryRunState): SummaryButtonState {
	if (!s.runId || s.dryRun || s.runAlertId == null) return "hidden"
	if (s.builderAlertId != null && s.builderAlertId !== s.runAlertId) return "hidden"
	if (s.posted) return "posted"
	if (s.running || s.runStatus == null || !SUMMARY_FINAL_STATUSES.includes(s.runStatus) || s.inFlight > 0) return "hidden"
	return "ready"
}

/**
 * The button's text: "Summary posted by X at T" (in full, local time) once posted, else "Post summary". `fmt` turns
 * the ISO time into the text shown (a test can pass a stub).
 */
export function summaryButtonText(
	state: SummaryButtonState,
	posted: PlaybookSummaryPosted | null,
	fmt: (iso: string) => string = iso => clockText(iso)?.local ?? ""
): string {
	if (state !== "posted") return "Post summary"
	const by = posted?.by ? posted.by : ""
	const at = posted?.at ? fmt(posted.at) : ""
	if (by && at) return `Summary posted by ${by} at ${at}`
	if (by) return `Summary posted by ${by}`
	return "Summary posted"
}

/**
 * The posted record's tooltip, with the time in UTC (the shown text is local time with no zone), e.g.
 * "Posted to alert #17 by alice at 2026-11-24T10:00:00.000Z". `fmtUtc` turns the ISO time into the text shown.
 */
export function summaryPostedTitle(
	alertId: number | null,
	posted: PlaybookSummaryPosted | null,
	fmtUtc: (iso: string) => string = iso => clockText(iso)?.utc ?? ""
): string {
	if (!posted) return ""
	const where = alertId != null ? ` to alert #${alertId}` : ""
	const by = posted.by ? ` by ${posted.by}` : ""
	const atText = posted.at ? fmtUtc(posted.at) : ""
	const at = atText ? ` at ${atText}` : ""
	return `Posted${where}${by}${at}`
}

export function summaryConfirmTitle(): string {
	return "Post the run summary to the alert?"
}

export function summaryConfirmText(alertId: number, customerCode: string | null): string {
	const customer = customerCode ? ` (customer ${customerCode})` : ""
	return (
		`This adds one comment to alert #${alertId}${customer}, under your name, listing each block's result. ` +
		"Alert comments are visible to the customer in their portal. Secret-looking values are redacted and " +
		"fetched text is shown as plain text, but review the results before posting."
	)
}

/** The part of naive-ui's dialog API this needs (so a test can pass a stub). */
export interface WarningDialog {
	warning: (options: {
		title: string
		content: string
		positiveText: string
		negativeText: string
		onPositiveClick: () => void
	}) => unknown
}

/** Ask for confirmation; `submit` runs only on the positive click. Returns false when nothing can be posted. */
export function confirmSummaryPost(dialog: WarningDialog, s: SummaryRunState, submit: () => void): boolean {
	if (summaryButtonState(s) !== "ready" || s.runAlertId == null) return false
	dialog.warning({
		title: summaryConfirmTitle(),
		content: summaryConfirmText(s.runAlertId, s.runCustomer),
		positiveText: "Post comment",
		negativeText: "Cancel",
		onPositiveClick: () => {
			submit()
		}
	})
	return true
}

/** An API error's text: CoPilot's handler answers {success, message}; `detail` is a fallback. */
export function apiErrorText(err: any, fallback: string): string {
	const data = err?.response?.data
	return (data && (data.message || data.detail)) || fallback
}
