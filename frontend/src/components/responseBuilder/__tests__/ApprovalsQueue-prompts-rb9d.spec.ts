/**
 * RB-9D: the approvals queue view lists the open prompts as their own cards below the approvals, over the real queue
 * composable and a mocked API: the approvals' badge counts approvals only, and the prompts get their own worded count;
 * `prompts_truncated` says more prompts than listed; with prompts but no approval the empty line says no change is
 * waiting (never "Nothing is waiting"); the "I requested" tab shows its own prompts; no prompts, no section.
 */
import type { PlaybookApprovalItem, PlaybookPromptItem } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, provide, ref } from "vue"
import { useApprovalsQueue } from "@/views/responseBuilder/useApprovalsQueue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { DECIDABLE_EMPTY, DECIDABLE_EMPTY_CHANGES, PROMPTS_TITLE, PROMPTS_TRUNCATED } from "../approvalsQueue"
import ApprovalsQueue from "../ApprovalsQueue.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const api = vi.hoisted(() => ({
	listApprovals: vi.fn(),
	approveNode: vi.fn(),
	denyNode: vi.fn(),
	withdrawNode: vi.fn(),
	respondNode: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))

function hostItem(over: Partial<PlaybookApprovalItem> = {}): PlaybookApprovalItem {
	return {
		run_id: "r1",
		node_id: "q1",
		node_type: "velociraptor_quarantine",
		node_name: "quarantine_host",
		playbook_name: "Contain host",
		alert_id: 42,
		customer_code: "acme",
		requested_by: "ana",
		self_requested: false,
		simulated: false,
		awaiting_since: "2026-11-24T10:00:00Z",
		expires_in_seconds: 1500,
		approval_expires_at: null,
		pending_inputs: { hostname: "dc01" },
		untrusted_inputs: null,
		target_snapshot: { hostname: "dc01", customer_code: "acme", os: "Windows", critical_asset: false },
		can_decide: true,
		can_withdraw: false,
		...over
	}
}

function prompt(over: Partial<PlaybookPromptItem> = {}): PlaybookPromptItem {
	return {
		kind: "prompt",
		run_id: "r5",
		node_id: "p1",
		node_type: "prompt",
		node_name: null,
		playbook_name: "Triage",
		alert_id: 9,
		customer_code: "acme",
		requested_by: "bo",
		self_requested: false,
		simulated: false,
		awaiting_since: "2026-11-24T10:00:00Z",
		question: "Escalate?",
		options: ["Yes", "No"],
		untrusted_inputs: null,
		can_answer: true,
		needs_resume: false,
		mode_changed: null,
		...over
	}
}

function answer(items: PlaybookApprovalItem[], prompts: PlaybookPromptItem[] = [], extra: Record<string, unknown> = {}) {
	return { data: { success: true, message: "", approvals: items, empty_reason: null, prompts, prompt_count: prompts.filter(p => p.can_answer).length, ...extra } }
}

function render() {
	const Host = defineComponent({
		setup() {
			const approvalsQueue = useApprovalsQueue({
				message: { success: vi.fn(), info: vi.fn(), error: vi.fn() },
				dialog: { warning: vi.fn() },
				typeLabels: ref({ velociraptor_quarantine: "Quarantine host" }),
				viewShown: ref(true),
				openRunId: ref(null),
				refreshOpenRun: vi.fn(),
				askCritical: vi.fn()
			})
			provide(BuilderKey as symbol, {
				approvalsQueue,
				typeLabels: ref({ velociraptor_quarantine: "Quarantine host" }),
				openRun: vi.fn(),
				deciding: ref(null),
				respondPrompt: vi.fn()
			})
			return () => h(ApprovalsQueue)
		}
	})
	return mount(Host, { attachTo: document.body })
}

beforeEach(() => {
	for (const f of Object.values(api)) f.mockReset()
	api.respondNode.mockResolvedValue({ data: {} })
})
afterEach(() => {
	document.body.innerHTML = ""
})

describe("approvalsQueue prompts (RB-9D)", () => {
	it("lists prompts as their own cards, counted apart from the approvals' badge", async () => {
		api.listApprovals.mockResolvedValue(answer([hostItem()], [prompt(), prompt({ node_id: "p2" })]))
		const w = render()
		await flushPromises()
		expect(w.find("[data-test=\"queue-badge\"]").text()).toBe("1")
		expect(w.find("[data-test=\"queue-tab-decidable\"] [data-test=\"queue-prompt-count\"]").text()).toBe("2 prompts")
		const section = w.find("[data-test=\"queue-prompts\"]")
		expect(section.find("h3").text()).toBe(PROMPTS_TITLE)
		expect(section.findAll("[data-test^=\"queue-prompt-p\"]").map(c => c.attributes("data-test"))).toEqual(["queue-prompt-p1", "queue-prompt-p2"])
		expect(w.find("[data-test=\"queue-item-q1\"]").exists()).toBe(true)
		w.unmount()
	})

	it("says more prompts than listed when the server truncated them", async () => {
		api.listApprovals.mockResolvedValue(answer([], [prompt()], { prompts_truncated: true }))
		const w = render()
		await flushPromises()
		expect(w.find("[data-test=\"queue-prompts-truncated\"]").text()).toContain(PROMPTS_TRUNCATED)
		w.unmount()
	})

	it("with prompts but no approval, the empty line says no change is waiting", async () => {
		api.listApprovals.mockResolvedValue(answer([], [prompt()]))
		const w = render()
		await flushPromises()
		expect(w.find("[data-test=\"queue-empty\"]").text()).toBe(DECIDABLE_EMPTY_CHANGES)
		expect(w.text()).not.toContain(DECIDABLE_EMPTY)
		w.unmount()
	})

	it("the I requested tab shows its own prompts", async () => {
		api.listApprovals.mockImplementation((scope: string) =>
			Promise.resolve(scope === "mine" ? answer([], [prompt({ node_id: "m1", self_requested: true, can_answer: false, needs_resume: true })]) : answer([]))
		)
		const w = render()
		await flushPromises()
		expect(w.find("[data-test=\"queue-prompts\"]").exists()).toBe(false)
		await w.find("[data-test=\"queue-tab-mine\"]").trigger("click")
		await flushPromises()
		expect(w.find("[data-test=\"queue-prompt-m1\"]").exists()).toBe(true)
		// can_answer false: not counted in that tab's prompt count
		expect(w.find("[data-test=\"queue-tab-mine\"] [data-test=\"queue-prompt-count\"]").exists()).toBe(false)
		w.unmount()
	})

	it("without prompts there is no prompts section and the approvals read as before", async () => {
		api.listApprovals.mockResolvedValue(answer([hostItem()]))
		const w = render()
		await flushPromises()
		expect(w.find("[data-test=\"queue-prompts\"]").exists()).toBe(false)
		expect(w.find("[data-test=\"queue-prompt-count\"]").exists()).toBe(false)
		expect(w.find("[data-test=\"queue-badge\"]").text()).toBe("1")
		w.unmount()
	})

	it("answering a prompt from its card goes through the respond route of its own run", async () => {
		api.listApprovals.mockResolvedValue(answer([], [prompt()]))
		const w = render()
		await flushPromises()
		const yes = w.find("[data-test=\"queue-prompt-p1\"]").findAll("button").find(b => b.text().trim() === "Yes")
		await yes?.trigger("click")
		await flushPromises()
		expect(api.respondNode).toHaveBeenCalledWith("r5", "p1", "Yes")
		w.unmount()
	})
	it("a truncated prompt count reads N+ in the tab, with a name saying more than N", async () => {
		api.listApprovals.mockResolvedValue(answer([], [prompt(), prompt({ node_id: "p2" })], { prompts_truncated: true, prompt_count: 2 }))
		const w = render()
		await flushPromises()
		const chip = w.find("[data-test=\"queue-tab-decidable\"] [data-test=\"queue-prompt-count\"]")
		expect(chip.text()).toBe("2+ prompts")
		expect(chip.attributes("aria-label")).toBe("more than 2 prompts waiting for your answer")
		w.unmount()
	})

	it("the lede names prompts as well as change actions", async () => {
		api.listApprovals.mockResolvedValue(answer([]))
		const w = render()
		await flushPromises()
		const lede = w.find(".rb-queue-lede").text().replace(/\s+/g, " ")
		expect(lede).toContain("prompts waiting for an answer")
		expect(lede).toContain("Approving or answering continues the run as you")
		w.unmount()
	})

	it("after an answered prompt leaves the list, focus lands on the prompt now in its place", async () => {
		api.listApprovals
			.mockResolvedValueOnce(answer([hostItem()], [prompt(), prompt({ node_id: "p2" })]))
			.mockResolvedValue(answer([hostItem()], [prompt({ node_id: "p2" })]))
		const w = render()
		await flushPromises()
		const yes = w.find("[data-test=\"queue-prompt-p1\"]").findAll("button").find(b => b.text().trim() === "Yes")
		;(document.activeElement as HTMLElement | null)?.blur()
		await yes?.trigger("click")
		await flushPromises()
		await flushPromises()
		expect(w.find("[data-test=\"queue-prompt-p1\"]").exists()).toBe(false)
		expect(document.activeElement?.getAttribute("data-test")).toBe("queue-prompt-p2")
		w.unmount()
	})

	it("after the last prompt is answered, focus falls back to the last approval card", async () => {
		api.listApprovals
			.mockResolvedValueOnce(answer([hostItem()], [prompt()]))
			.mockResolvedValue(answer([hostItem()], []))
		const w = render()
		await flushPromises()
		const yes = w.find("[data-test=\"queue-prompt-p1\"]").findAll("button").find(b => b.text().trim() === "Yes")
		;(document.activeElement as HTMLElement | null)?.blur()
		await yes?.trigger("click")
		await flushPromises()
		await flushPromises()
		expect(w.find("[data-test=\"queue-prompts\"]").exists()).toBe(false)
		expect(document.activeElement?.classList.contains("rb-qi")).toBe(true)
		w.unmount()
	})

	it("with nothing left, focus lands on the empty line", async () => {
		api.listApprovals
			.mockResolvedValueOnce(answer([], [prompt()]))
			.mockResolvedValue(answer([], []))
		const w = render()
		await flushPromises()
		const yes = w.find("[data-test=\"queue-prompt-p1\"]").findAll("button").find(b => b.text().trim() === "Yes")
		;(document.activeElement as HTMLElement | null)?.blur()
		await yes?.trigger("click")
		await flushPromises()
		await flushPromises()
		expect(document.activeElement?.getAttribute("data-test")).toBe("queue-empty")
		w.unmount()
	})
})
