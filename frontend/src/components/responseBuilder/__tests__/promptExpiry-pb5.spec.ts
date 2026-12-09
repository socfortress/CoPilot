/**
 * PB-5: a prompt nobody answers expires. The builder's texts are the backend's (prompt_expiry.py, read as source so they
 * can't drift), the age beside "Waiting since" reads in minutes, hours or days, and an expired prompt reads "Prompt
 * expired" with the server's "Expired — not answered within 24 hours" (never "Approval expired", a change's word) on
 * the timeline, in the run log and in the result viewer. The queue and the run page's prompt card show the age. Every
 * text is whole, and nothing is bound as HTML.
 */
import type { PlaybookNodeRun, PlaybookPromptItem } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { statusView } from "../blockView"
import NodeCards from "../NodeCards.vue"
import {
	expiredPromptSummary,
	isPromptData,
	PROMPT_EXPIRED_EMPTY,
	PROMPT_EXPIRED_SKIP_TEXT,
	PROMPT_EXPIRED_SUMMARY_TEMPLATE,
	PROMPT_EXPIRED_TEXT,
	PROMPT_EXPIRED_WORD,
	promptWindowText,
	waitedText
} from "../promptExpiry"
import PromptQueueItem from "../PromptQueueItem.vue"
import ResultViewer from "../ResultViewer.vue"
import { diffRun } from "../runLog"
import RunTimeline from "../RunTimeline.vue"
import { PROMPT_EXPIRY_PY, pyText } from "./fixtures/backendTexts"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const MIN = 60_000
const HOUR = 60 * MIN
const DAY = 24 * HOUR
const NOW = Date.UTC(2026, 11, 4, 12, 0, 0)

function expiredPrompt(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "p1",
		node_type: "prompt",
		status: "expired",
		summary: "Expired — not answered within 24 hours",
		data: { question: "Go on?", options: ["Yes", "No"] },
		started_at: "2026-11-17T10:00:00Z",
		finished_at: "2026-11-18T10:00:01Z",
		...over
	}
}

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
		awaiting_since: new Date(NOW - 17 * DAY).toISOString(),
		question: "Isolate the host?",
		options: ["Yes", "No"],
		untrusted_inputs: null,
		can_answer: true,
		needs_resume: false,
		mode_changed: null,
		...over
	}
}

describe("promptExpiry texts (PB-5)", () => {
	it("mirror the backend's fixed texts", () => {
		expect(PROMPT_EXPIRED_TEXT).toBe(pyText("PROMPT_EXPIRED_REFUSAL", PROMPT_EXPIRY_PY))
		expect(PROMPT_EXPIRED_SUMMARY_TEMPLATE).toBe(pyText("PROMPT_EXPIRED_SUMMARY", PROMPT_EXPIRY_PY))
		expect(PROMPT_EXPIRED_SKIP_TEXT).toBe(pyText("PROMPT_EXPIRED_SKIP", PROMPT_EXPIRY_PY))
	})

	it("say the window in hours, whole", () => {
		expect(expiredPromptSummary(24)).toBe("Expired — not answered within 24 hours")
		expect(promptWindowText(1)).toBe("1 hour")
		expect(promptWindowText(720)).toBe("720 hours")
		expect(expiredPromptSummary(1)).toBe("Expired — not answered within 1 hour")
	})

	it("the age reads in minutes, hours or days", () => {
		expect(waitedText(NOW - 59 * 1000, NOW)).toBe("waiting less than a minute")
		expect(waitedText(NOW + 5 * MIN, NOW)).toBe("waiting less than a minute")
		expect(waitedText(NOW - 5 * MIN, NOW)).toBe("waiting 5 min")
		expect(waitedText(NOW - 59 * MIN, NOW)).toBe("waiting 59 min")
		expect(waitedText(NOW - 3 * HOUR, NOW)).toBe("waiting 3 h")
		expect(waitedText(NOW - 47 * HOUR, NOW)).toBe("waiting 47 h")
		expect(waitedText(NOW - 48 * HOUR, NOW)).toBe("waiting 2 days")
		expect(waitedText(NOW - 17 * DAY, NOW)).toBe("waiting 17 days")
		expect(waitedText(Number.NaN, NOW)).toBe("")
	})

	it("a prompt's data is an object with its question as text", () => {
		expect(isPromptData({ question: "Go?", options: [] })).toBe(true)
		expect(isPromptData({ pending_inputs: {} })).toBe(false)
		expect(isPromptData(null)).toBe(false)
		expect(isPromptData(["question"])).toBe(false)
	})
})

describe("an expired prompt reads as one (PB-5)", () => {
	it("its status word is 'Prompt expired'; an expired change keeps 'Approval expired'", () => {
		expect(statusView("expired", { question: "Go?", options: [] }).word).toBe(PROMPT_EXPIRED_WORD)
		expect(statusView("expired", { pending_inputs: {} }).word).toBe("Approval expired")
		expect(statusView("expired").word).toBe("Approval expired")
	})

	it("the run log says 'prompt expired' with the whole summary", () => {
		const snap = {
			run_id: "r1",
			status: "completed",
			dry_run: false,
			created_at: "2026-11-17T10:00:00Z",
			completed_at: "2026-11-18T10:00:01Z",
			node_count: 1,
			ok_count: 0,
			nodes: [expiredPrompt()],
			entities: {},
			pollTime: NOW
		}
		const entry = diffRun(null, snap, { pollTime: NOW }).find(e => e.nodeId === "p1" && e.event.includes("expired"))
		expect(entry?.event).toBe("prompt expired")
		expect(entry?.text).toBe("Expired — not answered within 24 hours")
		const change = diffRun(null, { ...snap, nodes: [expiredPrompt({ node_type: "velociraptor_quarantine", data: { pending_inputs: {} }, summary: "Approval expired" })] }, { pollTime: NOW })
		expect(change.find(e => e.nodeId === "p1" && e.event.includes("expired"))?.event).toBe("approval expired")
	})

	it("the run timeline shows 'Prompt expired' and the server's summary, whole", () => {
		const w = mount(RunTimeline, { props: { nodes: [expiredPrompt()], labels: { p1: "ask_analyst" } } })
		expect(w.text()).toContain(PROMPT_EXPIRED_WORD)
		expect(w.text()).toContain("Expired — not answered within 24 hours")
		expect(w.text()).not.toContain("Approval expired")
		expect(w.html()).not.toContain("…")
	})

	it("the result viewer says the prompt expired", () => {
		const w = mount(ResultViewer, { props: { result: { status: "expired", node_type: "prompt", data: null }, nodeId: "p1", label: "ask_analyst" } })
		expect(w.text()).toContain(PROMPT_EXPIRED_EMPTY)
		// the server keeps the question and options on the expired row: the status chip reads it as a prompt
		const kept = mount(ResultViewer, { props: { result: { status: "expired", node_type: "prompt", data: { question: "Go on?", options: ["Yes"] } }, nodeId: "p1", label: "ask_analyst" } })
		expect(kept.find(".rv-status").text()).toBe(PROMPT_EXPIRED_WORD)
		const change = mount(ResultViewer, { props: { result: { status: "expired", node_type: "velociraptor_quarantine", data: null }, nodeId: "q1", label: "quarantine" } })
		expect(change.text()).toContain("Not run: approval expired")
	})
})

describe("the age beside 'Waiting since' (PB-5)", () => {
	it("the approvals queue's prompt shows how long it has waited", () => {
		const ctx = { approvalsQueue: { deciding: ref(null), promptNotice: () => null, answer: vi.fn() }, openRun: vi.fn() }
		const w = mount(PromptQueueItem, { props: { item: promptItem(), scope: "decidable", receivedAt: NOW }, global: { provide: { [BuilderKey]: ctx } } })
		expect(w.text()).toContain("Waiting since")
		expect(w.find("[data-test=prompt-age]").text()).toBe("waiting 17 days")
		const fresh = mount(PromptQueueItem, {
			props: { item: promptItem({ awaiting_since: new Date(NOW - 3 * HOUR).toISOString() }), scope: "decidable", receivedAt: NOW },
			global: { provide: { [BuilderKey]: ctx } }
		})
		expect(fresh.find("[data-test=prompt-age]").text()).toBe("waiting 3 h")
	})

	it("the run page's prompt card shows when it began waiting and for how long", () => {
		vi.useFakeTimers()
		vi.setSystemTime(NOW)
		try {
			const c = { deciding: ref(null), respondPrompt: vi.fn(), runStatus: ref({ status: "awaiting_approval" }), approvalNotice: () => null, cancelRun: vi.fn() }
			const result: PlaybookNodeRun = {
				node_id: "p1",
				node_type: "prompt",
				status: "awaiting_prompt",
				summary: "",
				awaiting_since: new Date(NOW - 3 * HOUR).toISOString()
			}
			const w = mount(NodeCards, {
				props: { nodeId: "p1", result, risk: "prompt", untrusted: [], prompt: { question: "Continue?", options: ["Yes", "No"] } },
				global: { provide: { [BuilderKey]: c } }
			})
			const since = w.find("[data-test=prompt-since]")
			expect(since.text()).toContain("Waiting since")
			expect(since.text()).toContain("waiting 3 h")
			const none = mount(NodeCards, {
				props: { nodeId: "p1", result: { ...result, awaiting_since: null }, risk: "prompt", untrusted: [], prompt: { question: "Continue?", options: ["Yes"] } },
				global: { provide: { [BuilderKey]: c } }
			})
			expect(none.find("[data-test=prompt-since]").exists()).toBe(false)
			w.unmount()
			none.unmount()
		} finally {
			vi.useRealTimers()
		}
	})

	it("binds no HTML and cuts nothing", () => {
		const dir = join(__dirname, "..")
		for (const f of ["PromptQueueItem.vue", "NodeCards.vue", "ResultViewer.vue", "promptExpiry.ts"]) {
			const src = readFileSync(join(dir, f), "utf8")
			expect(src).not.toContain("v-html")
			expect(src).not.toMatch(/line-clamp|text-overflow:\s*ellipsis/)
		}
	})
})
