/**
 * SB-28D: the Shuffle notifications section. Collapsed and asked nothing until opened; one read of the newest 20 (a
 * failed block's card: 50, then filtered to its run). Each row: a severity and a read tag as icon plus word, the title
 * as text, the time local with UTC, the workflow, the execution id (copyable), a safe link, the details in full. The
 * refusals: a shared org (no retry, never asked again), an unconfirmed org (Try again), a rate limit (a countdown), no
 * notifications API (a quiet line), any other failure (Try again). Nothing but the read is ever called.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import {
	NO_RUN_IDS_TEXT,
	NO_RUN_MATCH_TEXT,
	NO_WORKFLOW_MATCH_TEXT,
	NOTIFICATIONS_ORDER_NOTE,
	NOTIFICATIONS_RATE_LIMITED,
	NOTIFICATIONS_UNREAD_ONLY_NOTE,
	NOTIFICATIONS_UNSUPPORTED,
	ORDER_FAILED_FIRST_TEXT,
	ORDER_NEWEST_TEXT,
	SHORTENED_TAG,
	WORKFLOW_FALLBACK_NOTE,
	WORKFLOW_OLDER_NOTE,
	WORKFLOW_SECTION_LABEL
} from "../shuffleNotifications"
import ShuffleNotifications from "../ShuffleNotifications.vue"

const api = vi.hoisted(() => ({ shuffleNotifications: vi.fn() }))
const clip = vi.hoisted(() => ({ writeClipboard: vi.fn(async () => true) }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("../clipboard", () => clip)
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const SHARED = "This customer's Shuffle organization is shared with other customers, so CoPilot won't use it for this customer"

function note(over: Record<string, unknown> = {}) {
	return {
		id: "n1",
		title: "Workflow Enrich failed",
		description: "",
		severity: "high",
		created_at: "2026-11-30T09:00:00+00:00",
		updated_at: "2026-11-30T10:00:00+00:00",
		read: false,
		amount: 1,
		workflow_id: "wf-1",
		workflow_name: null,
		execution_id: null,
		node_id: null,
		app_name: null,
		action_name: null,
		node_label: null,
		failure_reason: "",
		reference_url: null,
		truncated: false,
		...over
	}
}
function answer(notifications: Record<string, unknown>[], over: Record<string, unknown> = {}) {
	return {
		data: {
			success: true,
			message: "n",
			notifications,
			count: notifications.length,
			limit: 20,
			listed: notifications.length,
			more: false,
			dropped: 0,
			dropped_personal: 0,
			unread_count: notifications.filter(n => n.read !== true).length,
			unread_only: false,
			note: NOTIFICATIONS_ORDER_NOTE,
			checked_at: "2026-11-30T10:01:00+00:00",
			...over
		}
	}
}
function refusal(status: number, data: Record<string, unknown>, headers: Record<string, string> = {}): Error {
	return Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data, headers } })
}

const mounted: VueWrapper[] = []
function render(props: Record<string, unknown> = {}) {
	const w = mount(ShuffleNotifications, { props: { customer: "acme", mode: "browse", ...props }, attachTo: document.body })
	mounted.push(w)
	return w
}
async function openIt(w: VueWrapper) {
	await w.find("[data-test='sn-toggle']").trigger("click")
	await flushPromises()
}

beforeEach(() => {
	api.shuffleNotifications.mockReset()
	clip.writeClipboard.mockClear()
	api.shuffleNotifications.mockImplementation(async () => answer([note()]))
})
afterEach(() => {
	for (const w of mounted.splice(0)) w.unmount()
	document.body.innerHTML = ""
	vi.useRealTimers()
})

describe("asking", () => {
	it("asks nothing while collapsed, then once on open: (customer, 20) here", async () => {
		const w = render()
		await flushPromises()
		expect(w.find("[data-test='sn-toggle']").attributes("aria-expanded")).toBe("false")
		expect(api.shuffleNotifications).not.toHaveBeenCalled()
		await openIt(w)
		expect(api.shuffleNotifications).toHaveBeenCalledTimes(1)
		expect(api.shuffleNotifications.mock.calls[0].slice(0, 2)).toEqual(["acme", 20])
		expect(api.shuffleNotifications.mock.calls[0][2]).toMatchObject({ keepOnNavigation: true })
		// closing and opening again reads nothing more; Refresh reads again
		await w.find("[data-test='sn-toggle']").trigger("click")
		await openIt(w)
		expect(api.shuffleNotifications).toHaveBeenCalledTimes(1)
		await w.find("[data-test='sn-refresh']").trigger("click")
		await flushPromises()
		expect(api.shuffleNotifications).toHaveBeenCalledTimes(2)
	})

	it("without a customer, says where to set one and asks nothing", async () => {
		const openRunInputs = vi.fn()
		const w = render({ customer: null, openRunInputs })
		await openIt(w)
		expect(w.find("[data-test='sn-no-customer']").exists()).toBe(true)
		await w.find("[data-test='sn-open-run-inputs']").trigger("click")
		expect(openRunInputs).toHaveBeenCalled()
		expect(api.shuffleNotifications).not.toHaveBeenCalled()
	})

	it("another customer resets what was read and reads its own", async () => {
		const w = render()
		await openIt(w)
		expect(w.findAll("[data-test='sn-row']")).toHaveLength(1)
		api.shuffleNotifications.mockImplementation(async () => answer([]))
		await w.setProps({ customer: "globex" })
		await flushPromises()
		expect(api.shuffleNotifications.mock.calls[1][0]).toBe("globex")
		expect(w.findAll("[data-test='sn-row']")).toHaveLength(0)
	})

	it("an aborted request is ignored", async () => {
		api.shuffleNotifications.mockRejectedValueOnce(Object.assign(new Error("canceled"), { code: "ERR_CANCELED" }))
		const w = render()
		await openIt(w)
		expect(w.find("[data-test='sn-failure']").exists()).toBe(false)
	})

	it("calls nothing but the read (never mark-as-read or clear)", async () => {
		const w = render()
		await openIt(w)
		expect(Object.keys(api)).toEqual(["shuffleNotifications"])
		expect(w.text()).not.toMatch(/mark (as )?read|clear/i)
	})
})

describe("rows", () => {
	it("severity and read as icon plus word, the title as text, times, workflow, app line", async () => {
		api.shuffleNotifications.mockImplementation(async () =>
			answer([note({ title: "<b>x</b> failed", app_name: "http", action_name: "GET", node_label: "fetch", amount: 4 })])
		)
		const w = render()
		await openIt(w)
		const r = w.find("[data-test='sn-row']")
		const sev = r.find("[data-test='sn-severity']")
		expect(sev.text()).toBe("High")
		expect(sev.find(".icon-stub").exists()).toBe(true)
		expect(r.find("[data-test='sn-read']").text()).toBe("Unread")
		expect(r.find("[data-test='sn-title']").text()).toBe("<b>x</b> failed")
		expect(r.find("b").exists()).toBe(false)
		expect(r.find("[data-test='sn-amount']").text()).toBe("×4")
		const time = r.find("[data-test='sn-time']")
		expect(time.attributes("datetime")).toBe("2026-11-30T10:00:00.000Z")
		expect(time.attributes("title")).toBe("UTC 2026-11-30T10:00:00.000Z")
		expect(r.find("[data-test='sn-workflow']").text()).toContain("wf-1")
		expect(r.find("[data-test='sn-app']").text()).toBe("http / GET / fetch")
	})

	it("the details in full, as pre-wrapped text, with the Shortened tag", async () => {
		const long = `${"line one\n".repeat(3)}${"y".repeat(1000)}`
		api.shuffleNotifications.mockImplementation(async () => answer([note({ description: long, failure_reason: "<img src=x>", truncated: true })]))
		const w = render()
		await openIt(w)
		expect(w.find("[data-test='sn-shortened']").text()).toBe(SHORTENED_TAG)
		const t = w.find("[data-test='sn-details-toggle']")
		expect(t.attributes("aria-expanded")).toBe("false")
		await t.trigger("click")
		expect(t.attributes("aria-expanded")).toBe("true")
		const d = w.find("[data-test='sn-description']")
		expect(d.text()).toContain("y".repeat(1000))
		expect(d.classes()).toContain("rb-sn-pre")
		expect(d.element.textContent).toContain("line one\nline one")
		expect(w.find("[data-test='sn-failure-reason']").text()).toBe("<img src=x>")
		expect(w.find("img").exists()).toBe(false)
		expect(w.html()).not.toContain("…")
	})

	it("an https link opens in a new tab without referrer; http gets none", async () => {
		api.shuffleNotifications.mockImplementation(async () =>
			answer([
				note({ id: "a", reference_url: "https://shuffle.example/workflows/wf-1?execution_id=e-1&view=executions" }),
				note({ id: "b", reference_url: "https://shuffle.example/workflows/wf-1" }),
				note({ id: "c", reference_url: "http://shuffle.example/workflows/wf-1" })
			])
		)
		const w = render()
		await openIt(w)
		const rows = w.findAll("[data-test='sn-row']")
		const a = rows[0].find("[data-test='sn-link']")
		expect(a.attributes("href")).toBe("https://shuffle.example/workflows/wf-1?execution_id=e-1&view=executions")
		expect(a.attributes("target")).toBe("_blank")
		expect(a.attributes("rel")).toBe("noopener noreferrer")
		expect(a.text()).toBe("Open this run in Shuffle")
		expect(rows[1].find("[data-test='sn-link']").text()).toBe("Open in Shuffle")
		expect(rows[2].find("[data-test='sn-link']").exists()).toBe(false)
	})

	it("copies the execution id", async () => {
		api.shuffleNotifications.mockImplementation(async () => answer([note({ execution_id: "e-123" })]))
		const w = render()
		await openIt(w)
		expect(w.find("[data-test='sn-exec']").text()).toContain("e-123")
		await w.find("[data-test='sn-copy']").trigger("click")
		await flushPromises()
		expect(clip.writeClipboard).toHaveBeenCalledWith("e-123")
		expect(w.find("[data-test='sn-copied']").exists()).toBe(true)
	})

	it("'copied' shows beside the row copied, not every row with the same id", async () => {
		api.shuffleNotifications.mockImplementation(async () => answer([note({ id: "a", execution_id: "e-1" }), note({ id: "b", execution_id: "e-1" })]))
		const w = render()
		await openIt(w)
		await w.findAll("[data-test='sn-copy']")[1].trigger("click")
		await flushPromises()
		const rows = w.findAll("[data-test='sn-row']")
		expect(rows[0].find("[data-test='sn-copied']").exists()).toBe(false)
		expect(rows[1].find("[data-test='sn-copied']").exists()).toBe(true)
	})

	it("'Open this run in Shuffle' only for a Shuffle URL carrying execution_id", async () => {
		api.shuffleNotifications.mockImplementation(async () =>
			answer([
				note({ id: "a", reference_url: "https://shuffle.example/workflows/wf-1?execution_id=e-1&view=executions&node=n-1" }),
				note({ id: "b", reference_url: "https://shuffle.example/workflows/wf-1?view=executions&node=n-1" })
			])
		)
		const w = render()
		await openIt(w)
		expect(w.findAll("[data-test='sn-link']").map(a => a.text())).toEqual(["Open this run in Shuffle", "Open in Shuffle"])
	})

	it("the unread badge, the server's note, unread only, more and the hidden counts", async () => {
		api.shuffleNotifications.mockImplementation(async () =>
			answer([note(), note({ id: "n2", read: true })], { unread_count: 9, unread_only: true, note: NOTIFICATIONS_UNREAD_ONLY_NOTE, more: true, listed: 12, dropped: 3, dropped_personal: 1 })
		)
		const w = render()
		await openIt(w)
		expect(w.find("[data-test='sn-unread-badge']").text()).toBe("9 unread")
		expect(w.find("[data-test='sn-note']").text()).toBe(NOTIFICATIONS_UNREAD_ONLY_NOTE)
		expect(w.find("[data-test='sn-unread-only']").exists()).toBe(true)
		expect(w.find("[data-test='sn-more']").text()).toBe("10 more in Shuffle")
		expect(w.findAll("[data-test='sn-hidden']").map(p => p.text())).toEqual([
			"2 notifications of other organizations (or naming none) were not shown",
			"1 personal notification was not shown"
		])
		expect(w.findAll("[data-test='sn-read']").map(c => c.text())).toEqual(["Unread", "Read"])
	})
})

describe("refusals", () => {
	it("a shared org given by the catalogue: its text, nothing asked", async () => {
		const w = render({ sharedText: SHARED })
		await openIt(w)
		expect(w.find("[data-test='sn-shared']").text()).toBe(SHARED)
		expect(api.shuffleNotifications).not.toHaveBeenCalled()
		expect(w.find("[data-test='sn-shared'] button").exists()).toBe(false)
	})

	it("a 409 shared org: the server's text, no button, never asked again", async () => {
		api.shuffleNotifications.mockRejectedValue(refusal(409, { success: false, message: "Shared org (server text)", code: "shuffle_org_shared" }))
		const w = render()
		await openIt(w)
		expect(w.find("[data-test='sn-shared']").text()).toBe("Shared org (server text)")
		expect(w.find("[data-test='sn-refresh']").exists()).toBe(false)
		expect(w.find("[data-test='sn-retry']").exists()).toBe(false)
		await w.find("[data-test='sn-toggle']").trigger("click")
		await openIt(w)
		expect(api.shuffleNotifications).toHaveBeenCalledTimes(1)
	})

	it("an unconfirmed org: a calm notice whose Try again asks again", async () => {
		api.shuffleNotifications.mockRejectedValueOnce(refusal(502, { success: false, message: "couldn't confirm", code: "shuffle_org_unconfirmed" }))
		const w = render()
		await openIt(w)
		const f = w.find("[data-test='sn-failure']")
		expect(f.attributes("data-kind")).toBe("unconfirmed")
		expect(f.attributes("role")).toBe("status")
		await w.find("[data-test='sn-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleNotifications).toHaveBeenCalledTimes(2)
		expect(w.findAll("[data-test='sn-row']")).toHaveLength(1)
	})

	it("a rate limit counts down from retry_after_seconds before Try again works", async () => {
		vi.useFakeTimers()
		api.shuffleNotifications.mockRejectedValueOnce(refusal(503, { success: false, message: "rate limited", code: "shuffle_rate_limited", retry_after_seconds: 3 }))
		const w = render()
		await openIt(w)
		const btn = () => w.find("[data-test='sn-retry']")
		expect(btn().attributes("aria-disabled")).toBe("true")
		expect(w.find("[data-test='sn-retry-wait']").text()).toBe("in 3 s")
		expect(w.find("[data-test='sn-retry-wait']").attributes("aria-hidden")).toBe("true")
		await btn().trigger("click")
		// one control counts down: Refresh is hidden while the rate limit shows
		expect(w.find("[data-test='sn-refresh']").exists()).toBe(false)
		expect(w.findAll("[data-test='sn-retry-wait']")).toHaveLength(1)
		expect(api.shuffleNotifications).toHaveBeenCalledTimes(1)
		await vi.advanceTimersByTimeAsync(3100)
		expect(btn().attributes("aria-disabled")).toBeUndefined()
		expect(w.find("[data-test='sn-wait-over']").text()).toBe("You can try again")
		await btn().trigger("click")
		await flushPromises()
		expect(api.shuffleNotifications).toHaveBeenCalledTimes(2)
		expect(w.findAll("[data-test='sn-row']")).toHaveLength(1)
		expect(w.find("[data-test='sn-refresh']").exists()).toBe(true)
	})

	it("a 429 with Retry-After and no body code: the notifications' text and a countdown", async () => {
		vi.useFakeTimers()
		api.shuffleNotifications.mockRejectedValueOnce(refusal(429, {}, { "retry-after": "5" }))
		const w = render()
		await openIt(w)
		expect(w.find("[data-test='sn-failure']").attributes("data-kind")).toBe("rate_limited")
		expect(w.find("[data-test='sn-failure-text']").text()).toBe(NOTIFICATIONS_RATE_LIMITED)
		expect(w.find("[data-test='sn-retry-wait']").text()).toBe("in 5 s")
		expect(w.find("[data-test='sn-retry']").attributes("aria-disabled")).toBe("true")
	})

	it("a rate limit naming no wait at all waits 30 s", async () => {
		vi.useFakeTimers()
		api.shuffleNotifications.mockRejectedValueOnce(refusal(503, { success: false, code: "shuffle_rate_limited" }))
		const w = render()
		await openIt(w)
		expect(w.find("[data-test='sn-retry-wait']").text()).toBe("in 30 s")
		await vi.advanceTimersByTimeAsync(29_000)
		expect(w.find("[data-test='sn-retry']").attributes("aria-disabled")).toBe("true")
		await vi.advanceTimersByTimeAsync(1_500)
		expect(w.find("[data-test='sn-retry']").attributes("aria-disabled")).toBeUndefined()
	})

	it("no notifications API: a quiet line, no button", async () => {
		api.shuffleNotifications.mockRejectedValue(refusal(502, { success: false, message: NOTIFICATIONS_UNSUPPORTED, code: "shuffle_notifications_unsupported" }))
		const w = render()
		await openIt(w)
		const f = w.find("[data-test='sn-failure']")
		expect(f.text()).toBe(NOTIFICATIONS_UNSUPPORTED)
		expect(f.attributes("role")).toBe("status")
		expect(f.find("button").exists()).toBe(false)
	})

	it("any other 502: the server's text and Try again", async () => {
		api.shuffleNotifications.mockRejectedValueOnce(refusal(502, { success: false, message: "Shuffle is unreachable", detail: "no", code: "shuffle_failed" }))
		const w = render()
		await openIt(w)
		const f = w.find("[data-test='sn-failure']")
		expect(f.attributes("role")).toBe("alert")
		expect(w.find("[data-test='sn-failure-text']").text()).toBe("Shuffle is unreachable")
		await w.find("[data-test='sn-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleNotifications).toHaveBeenCalledTimes(2)
	})

	it("a 2xx that says success false is a retryable failure with its message", async () => {
		api.shuffleNotifications.mockResolvedValueOnce({ data: { success: false, message: "odd" } })
		const w = render()
		await openIt(w)
		expect(w.find("[data-test='sn-failure-text']").text()).toBe("odd")
		expect(w.find("[data-test='sn-retry']").exists()).toBe(true)
	})
})

describe("run mode (a failed block's card)", () => {
	const match = { executionIds: ["e-1"], workflowIds: ["wf-1"], failedStepLabels: ["fetch"] }

	it("asks for 50 and shows only this run's, the failed step's first", async () => {
		api.shuffleNotifications.mockImplementation(async () =>
			answer([note({ id: "a", execution_id: "e-1", title: "first" }), note({ id: "b", execution_id: "e-2", title: "other run" }), note({ id: "c", execution_id: "e-1", node_label: "fetch", title: "the step" })])
		)
		const w = render({ mode: "run", match })
		expect(w.find("[data-test='sn-toggle']").text()).toContain("Recent Shuffle notifications for this run")
		await openIt(w)
		expect(api.shuffleNotifications.mock.calls[0].slice(0, 2)).toEqual(["acme", 50])
		expect(w.findAll("[data-test='sn-title']").map(t => t.text())).toEqual(["the step", "first"])
	})

	it("none of this run's: says so; more listed: says older ones may exist", async () => {
		api.shuffleNotifications.mockImplementation(async () => answer([note({ execution_id: "e-9" })], { more: true, listed: 80 }))
		const w = render({ mode: "run", match })
		await openIt(w)
		expect(w.find("[data-test='sn-empty']").text()).toBe(NO_RUN_MATCH_TEXT)
		expect(w.find("[data-test='sn-run-older']").exists()).toBe(true)
		expect(w.find("[data-test='sn-more']").exists()).toBe(false)
	})

	it("the badge and head count only the run's rows, never the organization's unread count; no org-wide hidden lines", async () => {
		api.shuffleNotifications.mockImplementation(async () => answer([note({ execution_id: "e-9" })], { unread_count: 9, dropped: 3, dropped_personal: 1 }))
		const w = render({ mode: "run", match })
		await openIt(w)
		expect(w.find("[data-test='sn-empty']").text()).toBe(NO_RUN_MATCH_TEXT)
		expect(w.find("[data-test='sn-unread-badge']").exists()).toBe(false)
		expect(w.find("[data-test='sn-unread']").text()).toBe("0 unread")
		expect(w.find("[data-test='sn-hidden']").exists()).toBe(false)
		api.shuffleNotifications.mockImplementation(async () =>
			answer([note({ id: "a", execution_id: "e-1" }), note({ id: "b", execution_id: "e-1", read: true }), note({ id: "c", execution_id: "e-2" })], { unread_count: 9 })
		)
		await w.find("[data-test='sn-refresh']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='sn-unread-badge']").text()).toBe("1 unread")
		expect(w.find("[data-test='sn-unread']").text()).toBe("1 unread")
	})

	it("the head says when the failed step's row was moved to the top", async () => {
		api.shuffleNotifications.mockImplementation(async () => answer([note({ id: "a", execution_id: "e-1" }), note({ id: "c", execution_id: "e-1", node_label: "fetch" })]))
		const w = render({ mode: "run", match })
		await openIt(w)
		expect(w.find("[data-test='sn-order']").text()).toBe(ORDER_FAILED_FIRST_TEXT)
		const b = render({ mode: "run", match: { ...match, failedStepLabels: [] } })
		await openIt(b)
		expect(b.find("[data-test='sn-order']").text()).toBe(ORDER_NEWEST_TEXT)
	})

	it("matched by workflow only: worded as the workflow's, with a note, never as this run's", async () => {
		api.shuffleNotifications.mockImplementation(async () => answer([note({ id: "a", workflow_id: "wf-1", execution_id: "e-other" })], { more: true, listed: 80 }))
		const w = render({ mode: "run", match: { executionIds: [], workflowIds: ["wf-1"], failedStepLabels: [] } })
		expect(w.find("[data-test='sn-toggle']").text()).toContain(WORKFLOW_SECTION_LABEL)
		expect(w.find("[data-test='sn-toggle']").text()).not.toContain("this run")
		await openIt(w)
		expect(w.find("[data-test='sn-workflow-fallback']").text()).toBe(WORKFLOW_FALLBACK_NOTE)
		expect(w.findAll("[data-test='sn-row']")).toHaveLength(1)
		expect(w.find("[data-test='sn-run-older']").text()).toBe(WORKFLOW_OLDER_NOTE)
		api.shuffleNotifications.mockImplementation(async () => answer([note({ workflow_id: "wf-2" })]))
		await w.find("[data-test='sn-refresh']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='sn-empty']").text()).toBe(NO_WORKFLOW_MATCH_TEXT)
	})

	it("matched by execution id: no workflow note", async () => {
		const w = render({ mode: "run", match })
		await openIt(w)
		expect(w.find("[data-test='sn-workflow-fallback']").exists()).toBe(false)
	})

	it("a block naming no run or workflow: says so, asks nothing", async () => {
		const w = render({ mode: "run", match: { executionIds: [], workflowIds: [], failedStepLabels: [] } })
		await openIt(w)
		expect(w.find("[data-test='sn-no-ids']").text()).toBe(NO_RUN_IDS_TEXT)
		expect(api.shuffleNotifications).not.toHaveBeenCalled()
	})
})
