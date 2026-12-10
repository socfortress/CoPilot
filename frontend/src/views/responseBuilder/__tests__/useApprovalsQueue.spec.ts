/**
 * The approvals queue's poll and decisions (D38), over a mocked API: `decidable` read on mount and every 30 s only
 * while the page is visible (at once when it comes back), `mine` only while the view shows that tab, a stale answer
 * dropped; Approve confirms first and then uses the existing route, with the run page's own refusal handling (the
 * self-approval and critical-asset prompts, R15's notices); Deny and Withdraw use theirs; every decision re-reads
 * the list, and the run open in the editor only when it is the same run.
 */
import type { ApprovalAttempt } from "@/components/responseBuilder/approvalCard"
import type { PlaybookApprovalItem, PlaybookApprovalScope } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { useApprovalsQueue } from "../useApprovalsQueue"

const api = vi.hoisted(() => ({
	listApprovals: vi.fn(),
	approveNode: vi.fn(),
	denyNode: vi.fn(),
	withdrawNode: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))

function item(over: Partial<PlaybookApprovalItem> = {}): PlaybookApprovalItem {
	return {
		run_id: "r1",
		node_id: "q1",
		node_type: "velociraptor_quarantine",
		node_name: null,
		playbook_name: "Contain",
		alert_id: 4,
		customer_code: "acme",
		requested_by: "ana",
		self_requested: false,
		simulated: false,
		awaiting_since: "2026-11-24T10:00:00Z",
		expires_in_seconds: 900,
		approval_expires_at: null,
		pending_inputs: { hostname: "dc01" },
		untrusted_inputs: null,
		target_snapshot: { hostname: "dc01", critical_asset: false },
		can_decide: true,
		can_withdraw: true,
		...over
	}
}

function answer(items: PlaybookApprovalItem[], empty: string | null = null) {
	return { data: { success: true, message: "", approvals: items, empty_reason: empty } }
}

function refusal(status: number, data: Record<string, unknown>) {
	return Object.assign(new Error("refused"), { response: { status, data, headers: {} } })
}

let visibility: DocumentVisibilityState = "visible"
function setVisibility(v: DocumentVisibilityState) {
	visibility = v
	document.dispatchEvent(new Event("visibilitychange"))
}

function harness(o: { viewShown?: boolean; openRunId?: string | null } = {}) {
	const message = { success: vi.fn(), info: vi.fn(), error: vi.fn() }
	interface WarnOpts { title: string; content: unknown; positiveText: string; negativeText: string; onPositiveClick: () => void }
	const dialog = { warning: vi.fn<(opts: WarnOpts) => void>() }
	const viewShown = ref(o.viewShown ?? false)
	const openRunId = ref<string | null>(o.openRunId ?? null)
	const refreshOpenRun = vi.fn()
	const askCritical = vi.fn<(attempt: ApprovalAttempt, host: string, resend: (typed: string) => void) => void>()
	let q: ReturnType<typeof useApprovalsQueue> | null = null
	const Host = defineComponent({
		setup() {
			q = useApprovalsQueue({
				message,
				dialog,
				typeLabels: ref({ velociraptor_quarantine: "Quarantine host" }),
				viewShown,
				openRunId,
				refreshOpenRun,
				askCritical
			})
			return () => h("div")
		}
	})
	const w = mount(Host)
	if (!q) throw new Error("no queue")
	return { w, q: q as ReturnType<typeof useApprovalsQueue>, message, dialog, viewShown, refreshOpenRun, askCritical }
}

function scopesCalled(): PlaybookApprovalScope[] {
	return api.listApprovals.mock.calls.map(c => c[0] as PlaybookApprovalScope)
}

beforeEach(() => {
	vi.useFakeTimers()
	visibility = "visible"
	Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility })
	for (const f of Object.values(api)) f.mockReset()
	api.listApprovals.mockResolvedValue(answer([item()]))
	api.approveNode.mockResolvedValue({ data: {} })
	api.denyNode.mockResolvedValue({ data: {} })
	api.withdrawNode.mockResolvedValue({ data: {} })
})
afterEach(() => {
	vi.useRealTimers()
})

describe("polling", () => {
	it("reads decidable on mount and every 30 s; the badge counts what this caller may decide", async () => {
		api.listApprovals.mockResolvedValue(answer([item(), item({ node_id: "q2", can_decide: false }), item({ run_id: "r2" })]))
		const { q, w } = harness()
		await flushPromises()
		expect(scopesCalled()).toEqual(["decidable"])
		expect(q.badge.value).toBe(2)
		expect(q.lists.decidable.loaded).toBe(true)
		await vi.advanceTimersByTimeAsync(30_000)
		expect(scopesCalled()).toEqual(["decidable", "decidable"])
		w.unmount()
		await vi.advanceTimersByTimeAsync(90_000)
		expect(api.listApprovals).toHaveBeenCalledTimes(2)
	})

	it("reads nothing while the page is hidden, and at once when it is visible again", async () => {
		const { w } = harness()
		await flushPromises()
		setVisibility("hidden")
		await vi.advanceTimersByTimeAsync(90_000)
		expect(api.listApprovals).toHaveBeenCalledTimes(1)
		setVisibility("visible")
		await flushPromises()
		expect(api.listApprovals).toHaveBeenCalledTimes(2)
		w.unmount()
	})

	it("reads mine only while the view shows that tab", async () => {
		const { q, viewShown, w } = harness()
		await flushPromises()
		q.tab.value = "mine"
		await flushPromises()
		await vi.advanceTimersByTimeAsync(30_000)
		expect(scopesCalled()).not.toContain("mine")
		viewShown.value = true
		await flushPromises()
		expect(scopesCalled()).toContain("mine")
		const before = scopesCalled().filter(s => s === "mine").length
		await vi.advanceTimersByTimeAsync(30_000)
		expect(scopesCalled().filter(s => s === "mine").length).toBe(before + 1)
		w.unmount()
	})

	it("drops a stale answer, and never toasts a read failure (it keeps the last items)", async () => {
		const { q, message, w } = harness()
		await flushPromises()
		let first: (v: unknown) => void = () => {}
		api.listApprovals.mockImplementationOnce(() => new Promise(r => (first = r)))
		api.listApprovals.mockResolvedValueOnce(answer([item({ node_id: "newer" })]))
		const slow = q.refresh("decidable")
		const fast = q.refresh("decidable")
		await fast
		first(answer([item({ node_id: "older" })]))
		await slow
		expect(q.lists.decidable.items.map(i => i.node_id)).toEqual(["newer"])
		api.listApprovals.mockRejectedValueOnce(refusal(500, { message: "Database unavailable" }))
		await q.refresh("decidable")
		expect(q.lists.decidable.error).toBe("Database unavailable")
		expect(q.lists.decidable.items.map(i => i.node_id)).toEqual(["newer"])
		expect(message.error).not.toHaveBeenCalled()
		w.unmount()
	})
})

describe("decisions", () => {
	it("approve confirms first, then POSTs the existing route, re-reads the list and the open run only when it is the same", async () => {
		const { q, dialog, message, refreshOpenRun, w } = harness({ openRunId: "r1" })
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		q.approve(it1)
		expect(api.approveNode).not.toHaveBeenCalled()
		expect(dialog.warning).toHaveBeenCalledTimes(1)
		const opts = dialog.warning.mock.calls[0][0]
		expect(opts.title).toBe("Approve and run this change?")
		expect(opts.positiveText).toBe("Approve & run")
		api.listApprovals.mockClear()
		opts.onPositiveClick()
		await flushPromises()
		expect(api.approveNode).toHaveBeenCalledWith("r1", "q1", {
			selfApprove: false,
			confirmHostname: undefined,
			acknowledgeDrift: undefined,
			driftFingerprint: undefined
		})
		expect(message.success).toHaveBeenCalledWith("Approved — the action is running")
		expect(scopesCalled()).toEqual(["decidable"])
		expect(refreshOpenRun).toHaveBeenCalledTimes(1)

		// another run's approval leaves the open run alone
		q.approve(item({ run_id: "r9" }))
		dialog.warning.mock.calls[1][0].onPositiveClick()
		await flushPromises()
		expect(api.approveNode).toHaveBeenLastCalledWith("r9", "q1", expect.objectContaining({ selfApprove: false }))
		expect(refreshOpenRun).toHaveBeenCalledTimes(1)
		w.unmount()
	})

	it("a 403 'launched this run' asks the self-approval and re-sends with selfApprove", async () => {
		const { q, dialog, w } = harness()
		await flushPromises()
		api.approveNode.mockRejectedValueOnce(refusal(403, { success: false, message: "You launched this run; self-approval needs confirming" }))
		q.approve(q.lists.decidable.items[0])
		dialog.warning.mock.calls[0][0].onPositiveClick()
		await flushPromises()
		expect(dialog.warning).toHaveBeenCalledTimes(2)
		expect(dialog.warning.mock.calls[1][0].title).toBe("Approve your own change?")
		dialog.warning.mock.calls[1][0].onPositiveClick()
		await flushPromises()
		expect(api.approveNode).toHaveBeenLastCalledWith("r1", "q1", expect.objectContaining({ selfApprove: true }))
		w.unmount()
	})

	it("a 409 'critical asset' the record didn't say asks for the recorded hostname, and resend sends it", async () => {
		const { q, dialog, askCritical, w } = harness()
		await flushPromises()
		api.approveNode.mockRejectedValueOnce(refusal(409, { success: false, message: "dc01 is a critical asset: confirm its hostname" }))
		q.approve(q.lists.decidable.items[0])
		dialog.warning.mock.calls[0][0].onPositiveClick()
		await flushPromises()
		expect(askCritical).toHaveBeenCalledTimes(1)
		const [attempt, host, resend] = askCritical.mock.calls[0]
		expect(attempt).toMatchObject({ runId: "r1", nodeId: "q1", selfApprove: false })
		expect(host).toBe("dc01")
		resend("dc01")
		await flushPromises()
		expect(api.approveNode).toHaveBeenLastCalledWith("r1", "q1", expect.objectContaining({ confirmHostname: "dc01" }))
		w.unmount()
	})

	it("a self-requested item says self-approval in its one confirmation and sends selfApprove at once", async () => {
		api.listApprovals.mockResolvedValue(answer([item({ self_requested: true })]))
		const { q, dialog, w } = harness()
		await flushPromises()
		q.approve(q.lists.decidable.items[0])
		const opts = dialog.warning.mock.calls[0][0]
		expect(opts.title).toBe("Approve your own change?")
		expect(opts.positiveText).toBe("Self-approve & run")
		opts.onPositiveClick()
		await flushPromises()
		expect(api.approveNode).toHaveBeenCalledTimes(1)
		expect(api.approveNode).toHaveBeenCalledWith("r1", "q1", expect.objectContaining({ selfApprove: true }))
		expect(dialog.warning).toHaveBeenCalledTimes(1)
		w.unmount()
	})

	it("a recorded critical asset asks for its hostname right after the confirmation, before anything is sent", async () => {
		api.listApprovals.mockResolvedValue(answer([item({ self_requested: true, target_snapshot: { hostname: "dc01", critical_asset: true } })]))
		const { q, dialog, askCritical, w } = harness()
		await flushPromises()
		q.approve(q.lists.decidable.items[0])
		dialog.warning.mock.calls[0][0].onPositiveClick()
		await flushPromises()
		expect(api.approveNode).not.toHaveBeenCalled()
		expect(askCritical).toHaveBeenCalledTimes(1)
		const [attempt, host, resend] = askCritical.mock.calls[0]
		expect(attempt).toMatchObject({ runId: "r1", nodeId: "q1", selfApprove: true })
		expect(host).toBe("dc01")
		resend("dc01")
		await flushPromises()
		expect(api.approveNode).toHaveBeenCalledTimes(1)
		expect(api.approveNode).toHaveBeenCalledWith("r1", "q1", expect.objectContaining({ selfApprove: true, confirmHostname: "dc01" }))
		expect(dialog.warning).toHaveBeenCalledTimes(1)
		w.unmount()
	})

	it("keeps the decided item locked until the list re-read lands, then records where it was", async () => {
		api.listApprovals.mockResolvedValue(answer([item({ node_id: "q0" }), item()]))
		const { q, dialog, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[1]
		let reread: (v: unknown) => void = () => {}
		api.listApprovals.mockImplementationOnce(() => new Promise(r => (reread = r)))
		q.approve(it1)
		dialog.warning.mock.calls[0][0].onPositiveClick()
		await flushPromises()
		expect(api.approveNode).toHaveBeenCalledTimes(1)
		// answered, but the list isn't read again yet: the card still waits
		expect(q.deciderFor(() => it1, "decidable").deciding.value).toEqual({ nodeId: "q1", kind: "approve" })
		expect(q.decided.value).toBeNull()
		reread(answer([item({ node_id: "q0" })]))
		await flushPromises()
		expect(q.deciding.value).toBeNull()
		expect(q.decided.value).toMatchObject({ key: "r1|q1", index: 1 })
		// deny holds it the same way
		let reread2: (v: unknown) => void = () => {}
		api.listApprovals.mockImplementationOnce(() => new Promise(r => (reread2 = r)))
		const denying = q.other(q.lists.decidable.items[0], "deny")
		await flushPromises()
		expect(api.denyNode).toHaveBeenCalledTimes(1)
		expect(q.deciding.value).toMatchObject({ nodeId: "q0", kind: "deny" })
		reread2(answer([]))
		await denying
		expect(q.deciding.value).toBeNull()
		expect(q.decided.value).toMatchObject({ key: "r1|q0", index: 0 })
		w.unmount()
	})

	it("a coded drift is the item's notice; acknowledging re-sends with its fingerprint and no second confirmation", async () => {
		const { q, dialog, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		const decider = q.deciderFor(() => it1, "decidable")
		api.approveNode.mockRejectedValueOnce(
			refusal(409, {
				success: false,
				message: "The host changed since queued",
				code: "drift",
				diff: { os: { queued: "Windows", now: "Linux" } },
				drift_fingerprint: "0123456789abcdef"
			})
		)
		decider.approveNode("q1")
		dialog.warning.mock.calls[0][0].onPositiveClick()
		await flushPromises()
		const notice = decider.approvalNotice("q1")
		expect(notice?.kind).toBe("drift")
		decider.acknowledgeDrift("q1")
		await flushPromises()
		expect(dialog.warning).toHaveBeenCalledTimes(1)
		expect(api.approveNode).toHaveBeenLastCalledWith("r1", "q1", expect.objectContaining({ acknowledgeDrift: true, driftFingerprint: "0123456789abcdef" }))
		w.unmount()
	})

	it("target_changed becomes a closed notice", async () => {
		const { q, dialog, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		api.approveNode.mockRejectedValueOnce(refusal(409, { success: false, message: "The host moved customer", code: "target_changed" }))
		q.approve(it1)
		dialog.warning.mock.calls[0][0].onPositiveClick()
		await flushPromises()
		expect(q.deciderFor(() => it1, "decidable").approvalNotice("q1")).toMatchObject({ kind: "closed", code: "target_changed" })
		w.unmount()
	})

	it("deny and withdraw use their routes and re-read; a refusal is said with the server's message", async () => {
		const { q, message, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		api.listApprovals.mockClear()
		await q.other(it1, "deny")
		expect(api.denyNode).toHaveBeenCalledWith("r1", "q1")
		expect(message.info).toHaveBeenCalledWith("Action denied")
		expect(scopesCalled()).toEqual(["decidable"])
		await q.other(it1, "withdraw")
		expect(api.withdrawNode).toHaveBeenCalledWith("r1", "q1")
		expect(message.success).toHaveBeenCalledWith("Action withdrawn — it will not run")
		api.denyNode.mockRejectedValueOnce(refusal(409, { success: false, message: "Already decided" }))
		await q.other(it1, "deny")
		expect(message.error).toHaveBeenCalledWith("Already decided")
		w.unmount()
	})

	it("a second click while a decision is in flight is refused with the busy message", async () => {
		const { q, message, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		let release: (v: unknown) => void = () => {}
		api.denyNode.mockImplementationOnce(() => new Promise(r => (release = r)))
		const first = q.other(it1, "deny")
		expect(q.deciderFor(() => it1, "decidable").deciding.value).toEqual({ nodeId: "q1", kind: "deny" })
		expect(q.deciderFor(() => item({ run_id: "r2" }), "decidable").deciding.value).toEqual({ nodeId: "", kind: "deny" })
		await q.other(it1, "withdraw")
		expect(api.withdrawNode).not.toHaveBeenCalled()
		expect(message.info).toHaveBeenCalledWith("Another decision is still being sent; try again when it finishes")
		release({ data: {} })
		await first
		w.unmount()
	})

	it("an expired approval re-reads the list once", async () => {
		const { q, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		const decider = q.deciderFor(() => it1, "decidable")
		api.listApprovals.mockClear()
		decider.onApprovalExpired("q1", 1_000_000)
		decider.onApprovalExpired("q1", 1_000_000)
		await vi.advanceTimersByTimeAsync(1100)
		expect(api.listApprovals).toHaveBeenCalledTimes(1)
		w.unmount()
	})
})

// SBD-1: a Shuffle refusal from the queue is the item's wait notice; the item stays listed and Deny still works.
describe("shuffle approval refusals in the queue (SBD-1)", () => {
	for (const code of ["shuffle_check_failed", "shuffle_org_shared", "shuffle_runs_blocked"] as const) {
		it(`${code} is a wait notice with the server's message, never an error toast`, async () => {
			const { q, dialog, message, w } = harness()
			await flushPromises()
			const it1 = q.lists.decidable.items[0]
			const decider = q.deciderFor(() => it1, "decidable")
			api.listApprovals.mockClear()
			api.approveNode.mockRejectedValueOnce(refusal(409, { success: false, message: "srv text", detail: "not this", code }))
			q.approve(it1)
			dialog.warning.mock.calls[0][0].onPositiveClick()
			await flushPromises()
			expect(decider.approvalNotice("q1")).toMatchObject({ kind: "wait", code, message: "srv text" })
			expect(message.error).not.toHaveBeenCalled()
			expect(api.listApprovals).toHaveBeenCalled()
			expect(q.lists.decidable.items.map(i => i.node_id)).toEqual(["q1"])
			expect(decider.approvalNotice("q1")).toMatchObject({ kind: "wait", code })
			await q.other(it1, "deny")
			expect(api.denyNode).toHaveBeenCalledWith("r1", "q1")
			w.unmount()
		})
	}
})
