/**
 * SB-28D: the Shuffle notifications' pure model (shuffleNotifications.ts). Its limits and fixed texts mirror
 * domain/shuffle.py (read from the backend's source); the answer is read defensively; a severity is an icon plus a word
 * (never a colour alone); times are local with UTC; a link is only a safe https URL; hidden items are counted apart
 * (other organizations vs personal); what a failure means (the body's `message` first, then its `code`); and a failed
 * Shuffle block's own run picked out.
 */
import type { NotificationRow } from "../shuffleNotifications"
import { describe, expect, it } from "vitest"
import { SHARED_ORG_TEXT } from "../shuffle"
import {
	DEFAULT_NOTIFICATIONS_LIMIT,
	filterForRun,
	hiddenTexts,
	matchHasIds,
	MAX_NOTIFICATIONS_LIMIT,
	moreText,
	NO_RUN_MATCH_TEXT,
	NO_SEVERITY,
	NO_WORKFLOW_MATCH_TEXT,
	NOTIF_CODES,
	notificationRowView,
	NOTIFICATIONS_FAILED_TEXT,
	NOTIFICATIONS_ORDER_NOTE,
	NOTIFICATIONS_RATE_LIMITED,
	NOTIFICATIONS_TOO_LARGE,
	NOTIFICATIONS_UNREAD_ONLY_NOTE,
	NOTIFICATIONS_UNSUPPORTED,
	notificationsFailure,
	notificationsView,
	pickForRun,
	readView,
	RUN_SECTION_LABEL,
	runMatchBasis,
	runNotificationMatch,
	runTexts,
	severityView,
	WORKFLOW_FALLBACK_NOTE,
	WORKFLOW_SECTION_LABEL
} from "../shuffleNotifications"
import { pyText, SHUFFLE_PY } from "./fixtures/backendTexts"

function pyInt(name: string): number {
	const m = new RegExp(`^${name}\\s*=\\s*(\\d+)\\s*$`, "m").exec(SHUFFLE_PY)
	if (!m) throw new Error(`${name} not found`)
	return Number(m[1])
}

function refusal(status: number, data: Record<string, unknown>, headers: Record<string, string> = {}): Error {
	return Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data, headers } })
}

function row(over: Partial<NotificationRow> = {}): NotificationRow {
	return {
		id: "n1",
		title: "Workflow failed",
		description: "",
		severity: "high",
		createdAt: null,
		updatedAt: "2026-11-30T10:00:00+00:00",
		read: false,
		amount: 1,
		workflowId: null,
		workflowName: null,
		executionId: null,
		nodeId: null,
		appName: null,
		actionName: null,
		nodeLabel: null,
		failureReason: "",
		referenceUrl: null,
		truncated: false,
		...over
	}
}

describe("mirrors of the backend (domain/shuffle.py)", () => {
	it("the limits", () => {
		expect(MAX_NOTIFICATIONS_LIMIT).toBe(pyInt("MAX_NOTIFICATIONS_LIMIT"))
		expect(DEFAULT_NOTIFICATIONS_LIMIT).toBe(pyInt("DEFAULT_NOTIFICATIONS_LIMIT"))
	})

	it("the fixed texts and codes, word for word", () => {
		expect(NOTIFICATIONS_RATE_LIMITED).toBe(pyText("NOTIFICATIONS_RATE_LIMITED"))
		expect(NOTIFICATIONS_TOO_LARGE).toBe(pyText("NOTIFICATIONS_TOO_LARGE"))
		expect(NOTIFICATIONS_UNSUPPORTED).toBe(pyText("NOTIFICATIONS_UNSUPPORTED"))
		expect(NOTIFICATIONS_UNREAD_ONLY_NOTE).toBe(pyText("NOTIFICATIONS_UNREAD_ONLY_NOTE"))
		expect(NOTIFICATIONS_ORDER_NOTE).toBe(pyText("NOTIFICATIONS_ORDER_NOTE"))
		expect(NOTIF_CODES.unsupported).toBe(pyText("NOTIFICATIONS_UNSUPPORTED_CODE"))
		expect(NOTIF_CODES.tooLarge).toBe(pyText("NOTIFICATIONS_TOO_LARGE_CODE"))
	})
})

describe("notificationsView", () => {
	it("reads an answer defensively, in the server's order", () => {
		const v = notificationsView({
			notifications: [{ id: "b", title: "second", read: true, amount: 3 }, "junk", null, { title: 5, description: ["x"], amount: -1 }, { id: "a", title: "first" }],
			listed: 30,
			more: true,
			dropped: 4,
			dropped_personal: 1,
			unread_count: 7,
			unread_only: true,
			note: NOTIFICATIONS_UNREAD_ONLY_NOTE,
			checked_at: "2026-11-30T10:00:00+00:00"
		})
		expect(v.rows.map(r => r.title)).toEqual(["second", "", "first"])
		expect(v.rows[0]).toMatchObject({ id: "b", read: true, amount: 3 })
		expect(v.rows[1]).toMatchObject({ description: "", amount: 0, id: null })
		expect(v).toMatchObject({ count: 3, listed: 30, more: true, dropped: 4, droppedPersonal: 1, unreadCount: 7, unreadOnly: true, note: NOTIFICATIONS_UNREAD_ONLY_NOTE })
	})

	it("an empty or broken answer is an empty list, never a throw", () => {
		for (const d of [null, undefined, "x", [], { notifications: "no" }]) {
			const v = notificationsView(d)
			expect(v.rows).toEqual([])
			expect(v.more).toBe(false)
			expect(v.note).toBeNull()
		}
	})

	it("personal never exceeds the dropped total", () => {
		expect(notificationsView({ dropped: 1, dropped_personal: 5 }).droppedPersonal).toBe(1)
	})
})

describe("severity and read tags", () => {
	it("each severity is an icon plus a word in its tone", () => {
		expect(severityView("critical")).toMatchObject({ word: "Critical", tone: "error" })
		expect(severityView("high")).toMatchObject({ word: "High", tone: "error" })
		expect(severityView("medium")).toMatchObject({ word: "Medium", tone: "warning" })
		expect(severityView("low")).toMatchObject({ word: "Low", tone: "info" })
		expect(severityView("info")).toMatchObject({ word: "Info", tone: "muted" })
		for (const s of ["critical", "high", "medium", "low", "info"]) expect(severityView(s).icon).toMatch(/^carbon:/)
	})

	it("upper case reads the same; unknown or missing is No severity", () => {
		expect(severityView("HIGH").word).toBe("High")
		for (const s of [null, undefined, "", "urgent", 3]) expect(severityView(s).word).toBe(NO_SEVERITY)
	})

	it("read and unread", () => {
		expect(readView(false)).toMatchObject({ word: "Unread", tone: "primary" })
		expect(readView(true)).toMatchObject({ word: "Read", tone: "muted" })
	})
})

describe("notificationRowView", () => {
	it("times are local, with UTC for the title; created when no update", () => {
		const v = notificationRowView(row(), 0)
		expect(v.timeWord).toBe("Updated")
		expect(v.time?.utc).toBe("2026-11-30T10:00:00.000Z")
		const c = notificationRowView(row({ updatedAt: null, createdAt: "2026-11-29T08:00:00Z" }), 0)
		expect(c.timeWord).toBe("Created")
		expect(c.time?.utc).toBe("2026-11-29T08:00:00.000Z")
		expect(notificationRowView(row({ updatedAt: "garbage" }), 0).time).toBeNull()
	})

	it("an https link is kept; http, javascript:, credentials, whitespace and relative links are not", () => {
		expect(notificationRowView(row({ referenceUrl: "https://shuffle.example/workflows/wf-1" }), 0).referenceUrl).toBe("https://shuffle.example/workflows/wf-1")
		for (const bad of ["http://shuffle.example/x", "javascript:alert(1)", "https://u:p@shuffle.example/x", "https://shuffle.example/a b", "/workflows/wf-1"]) {
			expect(notificationRowView(row({ referenceUrl: bad }), 0).referenceUrl).toBeNull()
		}
	})

	it("opensRun when the link carries the run's execution id", () => {
		expect(notificationRowView(row({ referenceUrl: "https://s.example/workflows/wf-1?execution_id=e-1&view=executions" }), 0).opensRun).toBe(true)
		expect(notificationRowView(row({ referenceUrl: "https://s.example/workflows/wf-1" }), 0).opensRun).toBe(false)
	})

	it("the workflow's name, else its id; the app line; amount; details; shortened", () => {
		expect(notificationRowView(row({ workflowName: "Enrich", workflowId: "wf-1" }), 0).workflowText).toBe("Enrich")
		expect(notificationRowView(row({ workflowId: "wf-1" }), 0).workflowText).toBe("wf-1")
		expect(notificationRowView(row(), 0).workflowText).toBeNull()
		expect(notificationRowView(row({ appName: "http", actionName: "GET", nodeLabel: "fetch" }), 0).appLine).toBe("http / GET / fetch")
		expect(notificationRowView(row({ amount: 3 }), 0).amountText).toBe("×3")
		expect(notificationRowView(row({ amount: 1 }), 0).amountText).toBeNull()
		expect(notificationRowView(row({ failureReason: "boom" }), 0).hasDetails).toBe(true)
		expect(notificationRowView(row({ description: "  " }), 0).hasDetails).toBe(false)
		expect(notificationRowView(row({ truncated: true }), 0).truncated).toBe(true)
	})

	it("keeps every text whole", () => {
		const long = "x".repeat(1000)
		const v = notificationRowView(row({ title: long, description: long }), 0)
		expect(v.title).toBe(long)
		expect(v.description).toBe(long)
	})
})

describe("hidden and more", () => {
	it("other organizations and personal ones are counted apart, singular and plural", () => {
		expect(hiddenTexts({ dropped: 0, droppedPersonal: 0 })).toEqual([])
		expect(hiddenTexts({ dropped: 1, droppedPersonal: 0 })).toEqual(["1 notification of other organizations (or naming none) was not shown"])
		expect(hiddenTexts({ dropped: 5, droppedPersonal: 2 })).toEqual([
			"3 notifications of other organizations (or naming none) were not shown",
			"2 personal notifications were not shown"
		])
		expect(hiddenTexts({ dropped: 1, droppedPersonal: 1 })).toEqual(["1 personal notification was not shown"])
	})

	it("n more in Shuffle", () => {
		expect(moreText({ listed: 50, count: 20, more: true })).toBe("30 more in Shuffle")
		expect(moreText({ listed: 20, count: 20, more: true })).toBe("More in Shuffle")
		expect(moreText({ listed: 50, count: 20, more: false })).toBeNull()
	})
})

describe("notificationsFailure", () => {
	it("a 409 shared org: the server's text, no retry", () => {
		const f = notificationsFailure(refusal(409, { success: false, message: "Shared, says the server", code: "shuffle_org_shared" }))
		expect(f).toEqual({ kind: "shared", message: "Shared, says the server", retryable: false, retryAfterSeconds: null })
		expect(notificationsFailure(refusal(409, { success: false, code: "shuffle_org_shared" })).message).toBe(SHARED_ORG_TEXT)
	})

	it("an unconfirmed org is retryable", () => {
		const f = notificationsFailure(refusal(502, { success: false, message: "couldn't confirm", code: "shuffle_org_unconfirmed" }))
		expect(f).toMatchObject({ kind: "unconfirmed", message: "couldn't confirm", retryable: true })
	})

	it("a rate limit waits retry_after_seconds, else Retry-After, else 30 s", () => {
		const body = { success: false, message: NOTIFICATIONS_RATE_LIMITED, code: "shuffle_rate_limited" }
		expect(notificationsFailure(refusal(503, { ...body, retry_after_seconds: 12 }))).toMatchObject({ kind: "rate_limited", retryAfterSeconds: 12, retryable: true })
		expect(notificationsFailure(refusal(503, body, { "retry-after": "7" })).retryAfterSeconds).toBe(7)
		expect(notificationsFailure(refusal(503, body)).retryAfterSeconds).toBe(30)
		expect(notificationsFailure(refusal(503, { code: "shuffle_rate_limited" })).message).toBe(NOTIFICATIONS_RATE_LIMITED)
	})

	it("no notifications API: a calm line, no retry", () => {
		const f = notificationsFailure(refusal(502, { success: false, message: NOTIFICATIONS_UNSUPPORTED, code: "shuffle_notifications_unsupported" }))
		expect(f).toEqual({ kind: "unsupported", message: NOTIFICATIONS_UNSUPPORTED, retryable: false, retryAfterSeconds: null })
		expect(notificationsFailure(refusal(502, { code: "shuffle_notifications_unsupported" })).message).toBe(NOTIFICATIONS_UNSUPPORTED)
	})

	it("too large and any other 502: the text and a retry", () => {
		expect(notificationsFailure(refusal(502, { message: NOTIFICATIONS_TOO_LARGE, code: "shuffle_notifications_too_large" }))).toMatchObject({
			kind: "failed",
			message: NOTIFICATIONS_TOO_LARGE,
			retryable: true
		})
		expect(notificationsFailure(refusal(502, { code: "shuffle_notifications_too_large" })).message).toBe(NOTIFICATIONS_TOO_LARGE)
		expect(notificationsFailure(refusal(502, { message: "Shuffle is unreachable", code: "shuffle_failed" }))).toMatchObject({ kind: "failed", message: "Shuffle is unreachable", retryable: true })
		expect(notificationsFailure(new Error("network")).message).toBe(NOTIFICATIONS_FAILED_TEXT)
	})

	it("message is read before detail; no Shuffle and a customer refusal are not retried", () => {
		expect(notificationsFailure(refusal(502, { message: "from message", detail: "from detail" })).message).toBe("from message")
		expect(notificationsFailure(refusal(409, { message: "No Shuffle", code: "no_shuffle" }))).toMatchObject({ kind: "no_shuffle", retryable: false })
		expect(notificationsFailure(refusal(403, { message: "not yours", code: "customer_refused" }))).toMatchObject({ kind: "customer", retryable: false })
	})

	it("a timeout has its own words", () => {
		expect(notificationsFailure(Object.assign(new Error("t"), { code: "ECONNABORTED" })).message).toMatch(/^Timed out after/)
	})
})

describe("runNotificationMatch", () => {
	it("null for anything but a failed Shuffle action or workflow block", () => {
		expect(runNotificationMatch("virustotal_ioc", "error", {})).toBeNull()
		expect(runNotificationMatch("shuffle_datastore_read", "error", { execution_id: "e1" })).toBeNull()
		expect(runNotificationMatch("shuffle_action_read", "ok", { execution_id: "e1" })).toBeNull()
		expect(runNotificationMatch("shuffle_action_write", "interrupted", { execution_id: "e1" })).toBeNull()
	})

	it("collects the block's, its start record's and each item run's execution ids, and its workflow ids", () => {
		const m = runNotificationMatch("shuffle_workflow", "error", {
			execution_id: "e-top",
			shuffle_run: { execution_id: "e-start", workflow_id: "wf-1" },
			workflow_id: "wf-1",
			shuffle_item_runs: [{ item: 0, execution_id: "e-item0" }],
			runs: [{ item: "a", status: "failed", execution_id: "e-row1" }],
			steps: [
				{ label: "fetch", status: "FAILURE" },
				{ label: "ok step", status: "SUCCESS" },
				{ label: "abort", status: "aborted" }
			]
		})
		expect(m?.executionIds).toEqual(expect.arrayContaining(["e-top", "e-start", "e-item0"]))
		expect(m?.workflowIds).toEqual(["wf-1"])
		expect(m?.failedStepLabels).toEqual(["fetch", "abort"])
	})

	it("ids outside Shuffle's form are never matched", () => {
		const m = runNotificationMatch("shuffle_action_read", "error", { execution_id: "../x", workflow_id: "a b" })
		expect(m).toEqual({ executionIds: [], workflowIds: [], failedStepLabels: [] })
		expect(m && matchHasIds(m)).toBe(false)
	})
})

describe("filterForRun", () => {
	const rows = [
		row({ id: "1", executionId: "e1", workflowId: "wf-1", nodeLabel: "other" }),
		row({ id: "2", executionId: "e2", workflowId: "wf-1" }),
		row({ id: "3", executionId: "e1", workflowId: "wf-1", nodeLabel: "fetch" }),
		row({ id: "4", workflowId: "wf-2" })
	]

	it("by execution id first", () => {
		expect(filterForRun(rows, { executionIds: ["e1"], workflowIds: ["wf-1"], failedStepLabels: [] }).map(r => r.id)).toEqual(["1", "3"])
	})

	it("else by workflow id", () => {
		expect(filterForRun(rows, { executionIds: [], workflowIds: ["wf-1"], failedStepLabels: [] }).map(r => r.id)).toEqual(["1", "2", "3"])
	})

	it("nothing to match by: nothing", () => {
		expect(filterForRun(rows, { executionIds: [], workflowIds: [], failedStepLabels: [] })).toEqual([])
	})

	it("the failed step's notification first, the rest in order", () => {
		expect(filterForRun(rows, { executionIds: ["e1", "e2"], workflowIds: [], failedStepLabels: ["fetch"] }).map(r => r.id)).toEqual(["3", "1", "2"])
	})
})

describe("review fixes", () => {
	it("a 429 (or a 503 with Retry-After) and no body code is still a rate limit, with the notifications' own text", () => {
		const f = notificationsFailure(refusal(429, {}, { "retry-after": "5" }))
		expect(f).toMatchObject({ kind: "rate_limited", retryAfterSeconds: 5, retryable: true, message: NOTIFICATIONS_RATE_LIMITED })
		expect(notificationsFailure(refusal(429, {})).retryAfterSeconds).toBe(30)
		expect(notificationsFailure(refusal(503, {}, { "retry-after": "9" }))).toMatchObject({ kind: "rate_limited", retryAfterSeconds: 9, message: NOTIFICATIONS_RATE_LIMITED })
	})

	it("a step the vendor refused (APP ERROR, refused) counts as the failed step", () => {
		const m = runNotificationMatch("shuffle_action_read", "error", {
			execution_id: "e1",
			steps: [
				{ label: "lookup", status: "APP ERROR (HTTP 404)", refused: true, shuffle_status: "SUCCESS" },
				{ label: "flagged", status: "SUCCESS", refused: true },
				{ label: "fine", status: "SUCCESS" }
			]
		})
		expect(m?.failedStepLabels).toEqual(["lookup", "flagged"])
	})

	it("says what it matched by; a workflow match is never worded as this run's", () => {
		expect(runMatchBasis(null)).toBeNull()
		expect(runMatchBasis({ executionIds: ["e1"], workflowIds: ["wf-1"], failedStepLabels: [] })).toBe("execution")
		expect(runMatchBasis({ executionIds: [], workflowIds: ["wf-1"], failedStepLabels: [] })).toBe("workflow")
		expect(runMatchBasis({ executionIds: [], workflowIds: [], failedStepLabels: [] })).toBeNull()
		expect(runTexts("execution")).toEqual(expect.objectContaining({ label: RUN_SECTION_LABEL, empty: NO_RUN_MATCH_TEXT, fallbackNote: null }))
		const w = runTexts("workflow")
		expect(w).toEqual(expect.objectContaining({ label: WORKFLOW_SECTION_LABEL, empty: NO_WORKFLOW_MATCH_TEXT, fallbackNote: WORKFLOW_FALLBACK_NOTE }))
		expect(`${w.label} ${w.empty} ${w.older}`).not.toMatch(/this run/)
	})

	it("pickForRun says when the failed step's row was moved ahead of newer ones", () => {
		const rows = [row({ id: "1", executionId: "e1" }), row({ id: "2", executionId: "e1", nodeLabel: "fetch" })]
		expect(pickForRun(rows, { executionIds: ["e1"], workflowIds: [], failedStepLabels: ["fetch"] })).toMatchObject({ basis: "execution", reordered: true })
		expect(pickForRun(rows, { executionIds: ["e1"], workflowIds: [], failedStepLabels: ["other"] }).reordered).toBe(false)
		const first = [row({ id: "2", executionId: "e1", nodeLabel: "fetch" }), row({ id: "1", executionId: "e1" })]
		expect(pickForRun(first, { executionIds: ["e1"], workflowIds: [], failedStepLabels: ["fetch"] }).reordered).toBe(false)
		expect(pickForRun(rows, { executionIds: [], workflowIds: ["wf-x"], failedStepLabels: [] }).basis).toBe("workflow")
	})

	it("a row view carries whether it was read", () => {
		expect(notificationRowView(row({ read: true }), 0).read).toBe(true)
		expect(notificationRowView(row({ read: false }), 0).read).toBe(false)
	})
})
