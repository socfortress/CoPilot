/**
 * PB-5 review fixes: an expired prompt whose data the run read cut still reads "Prompt expired"; a run a prompt stopped
 * says so (never a plain "Completed"); an open prompt shows when it expires, and once past its deadline the run page
 * asks for the read that settles it; an interrupted run's prompt past its window says a resume would expire it; the
 * prompt card's age refreshes every minute and its timer is cleared on unmount. Texts mirror prompt_expiry.py.
 */
import type { PlaybookNodeRun, PlaybookPromptItem } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { PROMPT_EXPIRED_STOP_VIEW, runEndNotice, runStatusView, statusView } from "../blockView"
import NodeCards from "../NodeCards.vue"
import {
	isExpiredPrompt,
	PROMPT_EXPIRED_STOP_REASON,
	PROMPT_EXPIRED_STOP_WORD,
	PROMPT_EXPIRED_WORD,
	PROMPT_PAST_WINDOW_TEXT,
	promptDeadlineMs,
	promptExpiryText
} from "../promptExpiry"
import PromptQueueItem from "../PromptQueueItem.vue"
import { runDoneView } from "../runState"
import RunTimeline from "../RunTimeline.vue"
import { PROMPT_EXPIRY_PY, pyText } from "./fixtures/backendTexts"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const MIN = 60_000
const HOUR = 60 * MIN
const DAY = 24 * HOUR
const NOW = Date.UTC(2026, 11, 4, 12, 0, 0)

afterEach(() => {
	vi.useRealTimers()
})

function promptItem(over: Partial<PlaybookPromptItem> = {}): PlaybookPromptItem {
	return {
		kind: "prompt",
		run_id: "run_1",
		node_id: "p1",
		node_type: "prompt",
		node_name: "ask_analyst",
		playbook_name: null,
		alert_id: null,
		customer_code: "00001",
		requested_by: "ana",
		self_requested: false,
		simulated: false,
		awaiting_since: new Date(NOW - 3 * HOUR).toISOString(),
		expires_at: new Date(NOW + 21 * HOUR).toISOString(),
		expires_in_seconds: 21 * 3600,
		past_window: false,
		question: "Isolate the host?",
		options: ["Yes", "No"],
		untrusted_inputs: null,
		can_answer: true,
		needs_resume: false,
		mode_changed: null,
		...over
	}
}

function openPrompt(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "p1",
		node_type: "prompt",
		status: "awaiting_prompt",
		summary: "",
		awaiting_since: new Date(NOW - 3 * HOUR).toISOString(),
		prompt_expires_at: new Date(NOW + 21 * HOUR).toISOString(),
		prompt_expires_in_seconds: 21 * 3600,
		prompt_past_window: false,
		received_at: NOW,
		...over
	}
}

function queueCtx() {
	return { approvalsQueue: { deciding: ref(null), promptNotice: () => null, answer: vi.fn() }, openRun: vi.fn() }
}

function cardCtx() {
	return {
		deciding: ref(null),
		respondPrompt: vi.fn(),
		runStatus: ref({ status: "awaiting_approval" }),
		approvalNotice: () => null,
		cancelRun: vi.fn(),
		onApprovalExpired: vi.fn()
	}
}

describe("texts (PB-5 review)", () => {
	it("the past-window notice mirrors the backend's", () => {
		expect(PROMPT_PAST_WINDOW_TEXT).toBe(pyText("PROMPT_PAST_WINDOW_NOTICE", PROMPT_EXPIRY_PY))
	})

	it("the time left reads in minutes, hours or days, then 'past its answer window'", () => {
		expect(promptExpiryText(NOW + 30 * 1000, NOW)).toBe("expires in 1 min")
		expect(promptExpiryText(NOW + 59 * MIN, NOW)).toBe("expires in 59 min")
		expect(promptExpiryText(NOW + HOUR, NOW)).toBe("expires in 1 h")
		expect(promptExpiryText(NOW + 23 * HOUR + 59 * MIN, NOW)).toBe("expires in 23 h")
		expect(promptExpiryText(NOW + 30 * DAY, NOW)).toBe("expires in 30 days")
		expect(promptExpiryText(NOW, NOW)).toBe("past its answer window")
		expect(promptExpiryText(Number.NaN, NOW)).toBe("")
	})

	it("the deadline is the seconds left anchored at the read, else the ISO time, else unknown", () => {
		expect(promptDeadlineMs(60, "2000-01-01T00:00:00Z", NOW)).toBe(NOW + 60_000)
		expect(promptDeadlineMs(null, new Date(NOW + HOUR).toISOString(), Number.NaN)).toBe(NOW + HOUR)
		expect(promptDeadlineMs(undefined, undefined, NOW)).toBeNaN()
	})
})

describe("an expired prompt whose data was cut (PB-5 review)", () => {
	it("reads 'Prompt expired' from its type", () => {
		const cut = { unstorable: true }
		expect(statusView("expired", cut, { nodeType: "prompt" }).word).toBe(PROMPT_EXPIRED_WORD)
		expect(statusView("expired", cut, { nodeType: "velociraptor_quarantine" }).word).toBe("Approval expired")
		expect(isExpiredPrompt({ status: "expired", data: cut, node_type: "prompt" })).toBe(true)
		expect(isExpiredPrompt({ status: "skipped", data: null, node_type: "prompt" })).toBe(false)
	})

	it("the timeline reads it as a prompt", () => {
		const row: PlaybookNodeRun = { node_id: "p1", node_type: "prompt", status: "expired", summary: "Expired — not answered within 24 hours", data: { unstorable: true } }
		const w = mount(RunTimeline, { props: { nodes: [row], labels: { p1: "ask_analyst" } } })
		expect(w.text()).toContain(PROMPT_EXPIRED_WORD)
		expect(w.text()).toContain("Expired — not answered within 24 hours")
		expect(w.text()).not.toContain("Approval expired")
	})
})

describe("a run a prompt stopped (PB-5 review)", () => {
	const nodes: PlaybookNodeRun[] = [
		{ node_id: "p1", node_type: "prompt", status: "expired", summary: "Expired — not answered within 24 hours", data: { unstorable: true } },
		{ node_id: "t", node_type: "comment", status: "skipped", summary: "Skipped: the prompt before it expired without an answer" }
	]

	it("reads 'Stopped: prompt not answered', with its reason, and the toast says so", () => {
		expect(runStatusView("completed", { nodes })).toEqual(PROMPT_EXPIRED_STOP_VIEW)
		expect(PROMPT_EXPIRED_STOP_VIEW.word).toBe(PROMPT_EXPIRED_STOP_WORD)
		expect(PROMPT_EXPIRED_STOP_VIEW.tone).toBe("warning")
		expect(runEndNotice({ status: "completed", nodes })).toEqual({ view: PROMPT_EXPIRED_STOP_VIEW, reason: PROMPT_EXPIRED_STOP_REASON })
		const done = runDoneView({ status: "completed", dry_run: false, nodes, node_count: 2, simulated: false, mode_changed: null })
		expect(done.type).toBe("warning")
		expect(done.text).toContain("Run stopped: a prompt wasn't answered in time")
	})

	it("a run without an expired prompt reads as before", () => {
		expect(runStatusView("completed", { nodes: [{ status: "ok" }] }).word).toBe("Completed")
		expect(runEndNotice({ status: "completed", nodes: [{ status: "ok" }] })).toBeNull()
	})
})

describe("when an open prompt expires (PB-5 review)", () => {
	it("the queue shows the time left, and an interrupted run's prompt past its window says a resume expires it", () => {
		const ctx = queueCtx()
		const w = mount(PromptQueueItem, { props: { item: promptItem(), scope: "mine", receivedAt: NOW }, global: { provide: { [BuilderKey]: ctx } } })
		expect(w.find("[data-test=prompt-expires]").text()).toBe("expires in 21 h")
		expect(w.find("[data-test=prompt-past-window]").exists()).toBe(false)
		const past = mount(PromptQueueItem, {
			props: {
				item: promptItem({ past_window: true, expires_in_seconds: 0, needs_resume: true, can_answer: false, awaiting_since: new Date(NOW - 17 * DAY).toISOString() }),
				scope: "mine",
				receivedAt: NOW
			},
			global: { provide: { [BuilderKey]: ctx } }
		})
		expect(past.find("[data-test=prompt-past-window]").text()).toBe(PROMPT_PAST_WINDOW_TEXT)
		expect(past.find("[data-test=prompt-expires]").exists()).toBe(false)
		expect(past.find("[data-test=prompt-age]").text()).toBe("waiting 17 days")
	})

	it("the run page's card shows the time left and asks for one read once the deadline passes", () => {
		vi.useFakeTimers()
		vi.setSystemTime(NOW)
		const c = cardCtx()
		const props = { nodeId: "p1", result: openPrompt({ prompt_expires_in_seconds: 90, prompt_expires_at: new Date(NOW + 90_000).toISOString() }), risk: "prompt", untrusted: [], prompt: { question: "Continue?", options: ["Yes"] } }
		const w = mount(NodeCards, { props, global: { provide: { [BuilderKey]: c } } })
		expect(w.find("[data-test=prompt-expires]").text()).toBe("expires in 2 min")
		expect(c.onApprovalExpired).not.toHaveBeenCalled()
		vi.advanceTimersByTime(60_000)
		return w.vm.$nextTick().then(() => {
			expect(w.find("[data-test=prompt-expires]").text()).toBe("expires in 1 min")
			vi.advanceTimersByTime(60_000)
			return w.vm.$nextTick().then(() => {
				expect(c.onApprovalExpired).toHaveBeenCalledTimes(1)
				expect(c.onApprovalExpired).toHaveBeenCalledWith("p1", NOW + 90_000)
				w.unmount()
			})
		})
	})

	it("an interrupted run's prompt past its window says a resume expires it, and asks for no read", () => {
		vi.useFakeTimers()
		vi.setSystemTime(NOW)
		const c = cardCtx()
		const result = openPrompt({ prompt_past_window: true, prompt_expires_in_seconds: 0, prompt_expires_at: new Date(NOW - DAY).toISOString(), awaiting_since: new Date(NOW - 2 * DAY).toISOString() })
		const w = mount(NodeCards, { props: { nodeId: "p1", result, risk: "prompt", untrusted: [], prompt: { question: "Continue?", options: ["Yes"] } }, global: { provide: { [BuilderKey]: c } } })
		expect(w.find("[data-test=prompt-past-window]").text()).toBe(PROMPT_PAST_WINDOW_TEXT)
		expect(w.find("[data-test=prompt-expires]").exists()).toBe(false)
		expect(c.onApprovalExpired).not.toHaveBeenCalled()
		w.unmount()
	})

	it("the card's age refreshes every minute and its timer is cleared on unmount", async () => {
		vi.useFakeTimers()
		vi.setSystemTime(NOW)
		const clear = vi.spyOn(globalThis, "clearInterval")
		const c = cardCtx()
		const result = openPrompt({ awaiting_since: new Date(NOW - 59 * MIN).toISOString() })
		const w = mount(NodeCards, { props: { nodeId: "p1", result, risk: "prompt", untrusted: [], prompt: { question: "Continue?", options: ["Yes"] } }, global: { provide: { [BuilderKey]: c } } })
		expect(w.find("[data-test=prompt-since]").text()).toContain("waiting 59 min")
		vi.advanceTimersByTime(60_000)
		await w.vm.$nextTick()
		expect(w.find("[data-test=prompt-since]").text()).toContain("waiting 1 h")
		const before = clear.mock.calls.length
		w.unmount()
		expect(clear.mock.calls.length).toBe(before + 1)
		clear.mockRestore()
	})
})
