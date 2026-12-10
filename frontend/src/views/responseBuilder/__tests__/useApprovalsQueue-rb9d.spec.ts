/**
 * RB-9D: the queue's prompts over a mocked API: each read stores its prompts, count and truncation per scope; the
 * prompt badge follows the decidable count and the approvals' badge never adds it; an answer calls the respond route
 * with the prompt's own run, node and option, re-reads the list and the run open in the editor when it is the same
 * run; a 409 `mode_changed` is kept on the card (no toast) while the prompt is listed; any other refusal is a toast
 * with the server's message first; one decision at a time.
 */
import type { PlaybookApprovalScope, PlaybookPromptItem } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { promptQueueView } from "@/components/responseBuilder/approvalsQueue"
import { useApprovalsQueue } from "../useApprovalsQueue"

const api = vi.hoisted(() => ({
	listApprovals: vi.fn(),
	approveNode: vi.fn(),
	denyNode: vi.fn(),
	withdrawNode: vi.fn(),
	respondNode: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))

function prompt(over: Partial<PlaybookPromptItem> = {}): PlaybookPromptItem {
	return {
		kind: "prompt",
		run_id: "r1",
		node_id: "p1",
		node_type: "prompt",
		node_name: null,
		playbook_name: "Triage",
		alert_id: 7,
		customer_code: "acme",
		requested_by: "ana",
		self_requested: true,
		simulated: false,
		awaiting_since: "2026-11-24T10:00:00Z",
		question: "Isolate?",
		options: ["Yes", "No"],
		untrusted_inputs: null,
		can_answer: true,
		needs_resume: false,
		mode_changed: null,
		...over
	}
}

function answer(prompts: PlaybookPromptItem[], extra: Record<string, unknown> = {}) {
	return { data: { success: true, message: "", approvals: [], empty_reason: null, prompts, ...extra } }
}

function refusal(status: number, data: Record<string, unknown>) {
	return Object.assign(new Error("refused"), { response: { status, data, headers: {} } })
}

function harness(o: { openRunId?: string | null; viewShown?: boolean } = {}) {
	const message = { success: vi.fn(), info: vi.fn(), error: vi.fn() }
	const dialog = { warning: vi.fn() }
	const refreshOpenRun = vi.fn()
	let q: ReturnType<typeof useApprovalsQueue> | null = null
	const Host = defineComponent({
		setup() {
			q = useApprovalsQueue({
				message,
				dialog,
				typeLabels: ref({}),
				viewShown: ref(o.viewShown ?? true),
				openRunId: ref(o.openRunId ?? null),
				refreshOpenRun,
				askCritical: vi.fn()
			})
			return () => h("div")
		}
	})
	const w = mount(Host)
	if (!q) throw new Error("no queue")
	return { w, q: q as ReturnType<typeof useApprovalsQueue>, message, refreshOpenRun }
}

function scopesCalled(): PlaybookApprovalScope[] {
	return api.listApprovals.mock.calls.map(c => c[0] as PlaybookApprovalScope)
}

let visibility: DocumentVisibilityState = "visible"
beforeEach(() => {
	vi.useFakeTimers()
	visibility = "visible"
	Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility })
	for (const f of Object.values(api)) f.mockReset()
	api.listApprovals.mockImplementation((scope: string) =>
		Promise.resolve(
			scope === "mine"
				? answer([prompt({ node_id: "m1", can_answer: false, needs_resume: true })], { prompt_count: 0 })
				: answer([prompt(), prompt({ run_id: "r2", node_id: "p2" })], { prompt_count: 2, prompts_truncated: true })
		)
	)
	api.respondNode.mockResolvedValue({ data: {} })
})
afterEach(() => {
	vi.useRealTimers()
})

describe("queue prompts (RB-9D)", () => {
	it("stores each scope's prompts, count and truncation; the prompt badge stays apart from the approvals' badge", async () => {
		const { q } = harness()
		await flushPromises()
		expect(q.lists.decidable.prompts.map(p => p.node_id)).toEqual(["p1", "p2"])
		expect(q.lists.decidable.promptCount).toBe(2)
		expect(q.lists.decidable.promptsTruncated).toBe(true)
		expect(q.promptBadge.value).toBe(2)
		expect(q.promptBadgeMore.value).toBe(true)
		expect(q.badge.value).toBe(0)
		q.tab.value = "mine"
		await flushPromises()
		expect(q.lists.mine.prompts.map(p => p.node_id)).toEqual(["m1"])
		expect(q.lists.mine.promptCount).toBe(0)
		expect(q.promptBadge.value).toBe(2)
	})

	it("answers through the respond route with the prompt's own run, node and option, then re-reads", async () => {
		const { q, message, refreshOpenRun } = harness({ openRunId: "r1" })
		await flushPromises()
		const before = api.listApprovals.mock.calls.length
		await q.answer(q.lists.decidable.prompts[0], "Yes")
		expect(api.respondNode).toHaveBeenCalledWith("r1", "p1", "Yes")
		expect(message.success).toHaveBeenCalledWith("Answered: Yes")
		expect(api.listApprovals.mock.calls.length).toBeGreaterThan(before)
		expect(scopesCalled().slice(before)).toContain("decidable")
		expect(refreshOpenRun).toHaveBeenCalledTimes(1)
		expect(q.decided.value).toMatchObject({ key: "r1|p1", index: 0, list: "prompts" })
		expect(q.deciding.value).toBeNull()
	})

	it("doesn't read the open run again when the answered prompt is another run's", async () => {
		const { q, refreshOpenRun } = harness({ openRunId: "r9" })
		await flushPromises()
		await q.answer(q.lists.decidable.prompts[1], "No")
		expect(api.respondNode).toHaveBeenCalledWith("r2", "p2", "No")
		expect(refreshOpenRun).not.toHaveBeenCalled()
	})

	it("keeps a 409 mode_changed on the card without a toast, while the prompt is still listed", async () => {
		api.respondNode.mockRejectedValueOnce(refusal(409, { success: false, message: "Endpoint mode changed.", code: "mode_changed" }))
		const { q, message } = harness()
		await flushPromises()
		const p = q.lists.decidable.prompts[0]
		await q.answer(p, "Yes")
		expect(message.error).not.toHaveBeenCalled()
		expect(q.promptNotice(p)).toMatchObject({ kind: "closed", code: "mode_changed", message: "Endpoint mode changed." })
		// the re-read still lists it, so the notice stays
		expect(q.promptNotice(q.lists.decidable.prompts[0])).not.toBeNull()
	})

	it("says any other refusal as a toast with the server's message first", async () => {
		api.respondNode.mockRejectedValueOnce(refusal(409, { success: false, message: "This run was cancelled, so its prompts can't be answered" }))
		const { q, message } = harness()
		await flushPromises()
		await q.answer(q.lists.decidable.prompts[0], "Yes")
		expect(message.error).toHaveBeenCalledWith("This run was cancelled, so its prompts can't be answered")
		expect(q.promptNotice(q.lists.decidable.prompts[0])).toBeNull()
	})

	it("falls back to a fixed line without a server message", async () => {
		api.respondNode.mockRejectedValueOnce(new Error("Network Error"))
		const { q, message } = harness()
		await flushPromises()
		await q.answer(q.lists.decidable.prompts[0], "Yes")
		expect(message.error).toHaveBeenCalledWith("Couldn't submit the answer")
	})

	it("refuses a second decision while one is in flight", async () => {
		let release: (v: unknown) => void = () => {}
		api.respondNode.mockImplementationOnce(() => new Promise(resolve => (release = resolve)))
		const { q, message } = harness()
		await flushPromises()
		const first = q.answer(q.lists.decidable.prompts[0], "Yes")
		expect(q.deciding.value).toMatchObject({ runId: "r1", nodeId: "p1", kind: "respond", option: "Yes" })
		await q.answer(q.lists.decidable.prompts[1], "No")
		expect(api.respondNode).toHaveBeenCalledTimes(1)
		expect(message.info).toHaveBeenCalledWith("Another decision is still being sent; try again when it finishes")
		release({ data: {} })
		await first
	})
})

// RB-29D: an answer the server couldn't save (503) is kept on the queue's card as an error notice (the server's message
// first), the options still enabled, and toasted with the same message; answering again clears it first.
const NOT_SAVED = "The answer wasn't saved. The prompt is still waiting: answer it again"

describe("queue prompts: an answer the server couldn't save (RB-29D)", () => {
	it("keeps the 503's message on the card while the prompt is listed, toasts it, and leaves the options enabled", async () => {
		const { q, message } = harness()
		await flushPromises()
		const p = q.lists.decidable.prompts[0]
		api.respondNode.mockRejectedValueOnce(refusal(503, { success: false, message: NOT_SAVED, detail: "not this" }))
		await q.answer(p, "Yes")
		await flushPromises()
		expect(q.promptNotice(p)).toEqual({ kind: "unsaved", message: NOT_SAVED, rows: [] })
		expect(message.error).toHaveBeenCalledWith(NOT_SAVED)
		expect(promptQueueView(p, q.promptNotice(p))).toMatchObject({ answerable: true, errorText: NOT_SAVED })
		expect(q.deciding.value).toBeNull()
	})

	it("a second answer clears the notice before sending, and a success leaves none", async () => {
		const { q } = harness()
		await flushPromises()
		const p = q.lists.decidable.prompts[0]
		api.respondNode.mockRejectedValueOnce(refusal(503, { success: false, message: NOT_SAVED }))
		await q.answer(p, "Yes")
		await flushPromises()
		expect(q.promptNotice(p)?.kind).toBe("unsaved")
		let seen: unknown = "unset"
		api.respondNode.mockImplementationOnce(async () => {
			seen = q.promptNotice(p)
			return { data: {} }
		})
		await q.answer(p, "Yes")
		await flushPromises()
		expect(seen).toBeNull()
		expect(q.promptNotice(p)).toBeNull()
	})

	it("drops the notice once the prompt is no longer listed", async () => {
		const { q } = harness()
		await flushPromises()
		const p = q.lists.decidable.prompts[0]
		api.respondNode.mockRejectedValueOnce(refusal(503, { success: false, message: NOT_SAVED }))
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([], { prompt_count: 0 })))
		await q.answer(p, "Yes")
		await flushPromises()
		expect(q.promptNotice(p)).toBeNull()
	})
})

// RB-29D review: a "may not have been saved" 503 leaves the prompt's row running, so the re-read no longer lists it and
// its card goes with the notice; a bare 503 (no CoPilot body) is a toast only, never the "wasn't saved" notice.
const MAYBE_NOT_SAVED = "The answer may not have been saved. If the prompt stays stuck, Resume the run to be asked again"

describe("queue prompts: other 503s (RB-29D review)", () => {
	it("a 'may not have been saved' answer toasts the server's advice and the prompt leaves the queue on the re-read", async () => {
		const { q, message } = harness()
		await flushPromises()
		const p = q.lists.decidable.prompts[0]
		const rest = q.lists.decidable.prompts.slice(1) // rb-allow-slice: the other listed prompts
		api.respondNode.mockRejectedValueOnce(refusal(503, { success: false, message: MAYBE_NOT_SAVED }))
		api.listApprovals.mockImplementation(() => Promise.resolve(answer(rest, { prompt_count: rest.length })))
		await q.answer(p, "Yes")
		await flushPromises()
		expect(message.error).toHaveBeenCalledWith(MAYBE_NOT_SAVED)
		expect(q.lists.decidable.prompts.some(x => x.run_id === p.run_id && x.node_id === p.node_id)).toBe(false)
		expect(q.promptNotice(p)).toBeNull()
	})

	it("a bare 503 with no message is a plain toast and leaves no notice", async () => {
		const { q, message } = harness()
		await flushPromises()
		const p = q.lists.decidable.prompts[0]
		api.respondNode.mockRejectedValueOnce(Object.assign(new Error("Service Unavailable"), { response: { status: 503, data: "<html>gateway</html>" } }))
		await q.answer(p, "Yes")
		await flushPromises()
		expect(q.promptNotice(p)).toBeNull()
		expect(message.error).toHaveBeenCalledWith("Couldn't submit the answer")
		expect(promptQueueView(p, q.promptNotice(p)).errorText).toBeUndefined()
	})
})
