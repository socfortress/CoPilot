import type { SummaryRunState } from "../summaryPost"
/**
 * Response Builder "Post summary" (S15): the summary is a customer-visible comment on the run's own alert,
 * so it is offered only for a real (not dry) run with an alert, confirmed first naming that alert and its
 * customer and saying the customer sees it in their portal, and posted only on the positive click.
 */
import { describe, expect, it, vi } from "vitest"
import outcomeSrc from "@/components/responseBuilder/RunOutcome.vue?raw"
import topBarSrc from "@/components/responseBuilder/TopBar.vue?raw"
import {
	apiErrorText,
	confirmSummaryPost,
	SUMMARY_FINAL_STATUSES,
	summaryButtonState,
	summaryButtonText,
	summaryConfirmText,
	summaryPostedTitle
} from "../summaryPost"
import builderSrc from "../useBuilder.ts?raw"

function state(over: Partial<SummaryRunState> = {}): SummaryRunState {
	return {
		runId: "run-1",
		runAlertId: 17,
		runCustomer: "acme",
		builderAlertId: 17,
		running: false,
		dryRun: false,
		runStatus: "completed",
		inFlight: 0,
		posted: null,
		...over
	}
}

describe("summaryButtonState", () => {
	it("is ready for a finished real run with an alert", () => {
		expect(summaryButtonState(state())).toBe("ready")
		// a builder opened without ?alert still offers it for a reopened run that has one
		expect(summaryButtonState(state({ builderAlertId: null }))).toBe("ready")
	})

	it("is hidden for a dry run, while running, without a run or without an alert", () => {
		expect(summaryButtonState(state({ dryRun: true }))).toBe("hidden")
		expect(summaryButtonState(state({ running: true }))).toBe("hidden")
		expect(summaryButtonState(state({ runId: null }))).toBe("hidden")
		expect(summaryButtonState(state({ runAlertId: null }))).toBe("hidden")
	})

	it("is hidden for a reopened run of another alert than the builder's", () => {
		expect(summaryButtonState(state({ builderAlertId: 42, runAlertId: 17 }))).toBe("hidden")
	})

	it("is ready only for a final run (completed, failed, cancelled) with nothing still running (CF-5)", () => {
		expect(SUMMARY_FINAL_STATUSES).toEqual(["completed", "failed", "cancelled"])
		for (const runStatus of ["completed", "failed", "cancelled"]) expect(summaryButtonState(state({ runStatus }))).toBe("ready")
		for (const runStatus of ["running", "awaiting_approval", "interrupted"]) expect(summaryButtonState(state({ runStatus }))).toBe("hidden")
		// a cancelled run whose approved action is still finishing: the backend refuses until it settles
		expect(summaryButtonState(state({ runStatus: "cancelled", inFlight: 1 }))).toBe("hidden")
		// before the first status read
		expect(summaryButtonState(state({ runStatus: null }))).toBe("hidden")
	})

	it("reads 'posted' from the run's own record, with no session memory (as after a reload) (CF-5)", () => {
		const posted = { by: "alice", at: "2026-11-24T10:00:00.000Z" }
		expect(summaryButtonState(state({ posted }))).toBe("posted")
		// still not offered for a reopened run of another alert, nor for a dry run
		expect(summaryButtonState(state({ posted, builderAlertId: 42 }))).toBe("hidden")
		expect(summaryButtonState(state({ posted, dryRun: true }))).toBe("hidden")
	})
})

describe("confirmSummaryPost", () => {
	it("asks first, naming the run's alert, its customer and the portal, and posts only on confirm", () => {
		const warning = vi.fn()
		const submit = vi.fn()
		expect(confirmSummaryPost({ warning }, state({ builderAlertId: null }), submit)).toBe(true)
		expect(warning).toHaveBeenCalledTimes(1)
		const opts = warning.mock.calls[0][0]
		expect(opts.content).toContain("alert #17")
		expect(opts.content).toContain("acme")
		expect(opts.content).toContain("visible to the customer in their portal")
		expect(opts.negativeText).toBe("Cancel")
		expect(submit).not.toHaveBeenCalled() // Cancel (or closing) posts nothing
		opts.onPositiveClick()
		expect(submit).toHaveBeenCalledTimes(1)
	})

	it("opens nothing for a dry run, a posted run, or a run of another alert", () => {
		const warning = vi.fn()
		const submit = vi.fn()
		expect(confirmSummaryPost({ warning }, state({ dryRun: true }), submit)).toBe(false)
		expect(confirmSummaryPost({ warning }, state({ posted: { by: "alice", at: null } }), submit)).toBe(false)
		expect(confirmSummaryPost({ warning }, state({ runStatus: "awaiting_approval" }), submit)).toBe(false)
		expect(confirmSummaryPost({ warning }, state({ runStatus: "interrupted" }), submit)).toBe(false)
		expect(confirmSummaryPost({ warning }, state({ builderAlertId: 42 }), submit)).toBe(false)
		expect(warning).not.toHaveBeenCalled()
		expect(submit).not.toHaveBeenCalled()
	})

	it("names no customer when the run has none", () => {
		expect(summaryConfirmText(5, null)).toContain("alert #5,")
	})
})

describe("summaryButtonText (CF-5)", () => {
	const fmt = (iso: string) => `<${iso}>`

	it("reads Post summary until posted", () => {
		expect(summaryButtonText("ready", null, fmt)).toBe("Post summary")
		expect(summaryButtonText("hidden", null, fmt)).toBe("Post summary")
	})

	it("names who posted it and when, in full", () => {
		const by = "a-very-long-analyst-username-that-is-never-shortened@example.com"
		expect(summaryButtonText("posted", { by, at: "2026-11-24T10:00:00.000Z" }, fmt)).toBe(
			`Summary posted by ${by} at <2026-11-24T10:00:00.000Z>`
		)
	})

	it("falls back when the record lacks a name or a time", () => {
		expect(summaryButtonText("posted", { by: "alice", at: null }, fmt)).toBe("Summary posted by alice")
		expect(summaryButtonText("posted", { by: "", at: "2026-11-24T10:00:00.000Z" }, fmt)).toBe("Summary posted")
		expect(summaryButtonText("posted", null, fmt)).toBe("Summary posted")
		// an unreadable time formats to nothing: the name still shows
		expect(summaryButtonText("posted", { by: "alice", at: "not a time" })).toBe("Summary posted by alice")
	})

	it("formats the time with the builder's clock text by default", () => {
		const text = summaryButtonText("posted", { by: "alice", at: "2026-11-24T10:00:00.000Z" })
		expect(text).toMatch(/^Summary posted by alice at \d{4}-\d\d-\d\d \d\d:\d\d:00$/) // DE-9: no milliseconds
	})
})

describe("summaryPostedTitle (CF-5)", () => {
	it("names the alert, who posted and the time in UTC", () => {
		expect(summaryPostedTitle(17, { by: "alice", at: "2026-11-24T10:00:00.000Z" })).toBe("Posted to alert #17 by alice at 2026-11-24T10:00:00.000Z")
	})
	it("leaves out what it doesn't know, and is empty when nothing was posted", () => {
		expect(summaryPostedTitle(null, { by: "alice", at: null })).toBe("Posted by alice")
		expect(summaryPostedTitle(17, { by: "", at: "not a time" })).toBe("Posted to alert #17")
		expect(summaryPostedTitle(17, null)).toBe("")
	})
})

describe("apiErrorText", () => {
	it("reads CoPilot's message before detail", () => {
		expect(apiErrorText({ response: { data: { message: "m", detail: "d" } } }, "x")).toBe("m")
		expect(apiErrorText({ response: { data: { detail: "d" } } }, "x")).toBe("d")
		expect(apiErrorText(new Error("boom"), "x")).toBe("x")
		// CF-5's 409s arrive as {success, message, code}: the message is what is shown
		const refusal = { success: false, message: "This run's summary was already posted to its alert.", code: "summary_already_posted" }
		expect(apiErrorText({ response: { data: refusal } }, "x")).toBe(refusal.message)
	})
})

describe("responseBuilder wiring", () => {
	it("drives the button and the dialog from the run's own state", () => {
		// the summary wiring moved into useBuilder.ts (D07); the button's v-if is the run's outcome's (RunOutcome.vue, the
		// Run pane): the one place a summary is posted from
		expect(builderSrc).toMatch(/summaryButtonState\(summaryState\.value\)/)
		// only a ready run gets a button that can be pressed (before the run ends it is off, saying when it comes); a posted
		// one shows who posted it as text (CF-5). What shows follows the builder's summaryButton.
		expect(outcomeSrc).toMatch(/if \(summaryButton\.value === "posted"\) return "posted"/)
		expect(outcomeSrc).toMatch(/if \(summaryButton\.value === "ready"\) return "ready"/)
		expect(outcomeSrc).toMatch(/data-test="post-summary"\s+:disabled="summaryKind === 'pending' \|\| postingSummary"/)
		expect(outcomeSrc).toMatch(/<div v-if="summaryKind === 'posted'" class="rb-end-posted" data-testid="rb-summary-posted"/)
		// the button asks first (postSummary wraps confirmSummaryPost), never posts by itself
		expect(outcomeSrc).toMatch(/@click="postSummary"/)
		expect(outcomeSrc).not.toContain("submitSummary")
		// the top bar offers none
		expect(topBarSrc).not.toContain("summaryButton")
		expect(topBarSrc).not.toContain("postSummary")
		expect(builderSrc).toMatch(/confirmSummaryPost\(dialog, summaryState\.value, submitSummary\)/)
		// the run's alert comes from the run's status, never only from the builder's URL
		expect(builderSrc).toMatch(/runAlertId\.value = st\.alert_id \?\? null/)
		expect(builderSrc).not.toMatch(/alert #\$\{launchedAlertId/)
		// CF-5: "posted" comes from the run's status, never a per-session marker
		expect(builderSrc).not.toContain("summaryPostedFor")
		expect(builderSrc).toMatch(/posted: runStatus\.value\?\.summary_posted \?\? null/)
		expect(outcomeSrc.match(/\{\{ summaryButtonLabel \}\}/g)).toHaveLength(2)
	})
})
