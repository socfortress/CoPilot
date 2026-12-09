/**
 * RB-10D: the approvals queue's Deny and Withdraw confirm first (the action, target and customer from the record, and an
 * optional reason bounded by `decision_reason_max`): nothing is sent until confirmed, a reason goes only when non-empty
 * (cleaned as the server cleans it), a reason the server would refuse keeps the dialog open and sends nothing, and a
 * refusal is said with the server's `message`, never its `detail`.
 */
import type { VNodeChild } from "vue"
import type { PlaybookApprovalItem } from "@/types/playbooks.d"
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

interface WarnOpts {
	title: string
	content: string | (() => VNodeChild)
	positiveText: string
	negativeText: string
	onPositiveClick: () => boolean | void
}

function harness(max = 500) {
	const message = { success: vi.fn(), info: vi.fn(), error: vi.fn() }
	const dialog = { warning: vi.fn<(opts: WarnOpts) => void>() }
	let q: ReturnType<typeof useApprovalsQueue> | null = null
	const Host = defineComponent({
		setup() {
			q = useApprovalsQueue({
				message,
				dialog,
				typeLabels: ref({ velociraptor_quarantine: "Quarantine host" }),
				viewShown: ref(false),
				openRunId: ref(null),
				refreshOpenRun: vi.fn(),
				askCritical: vi.fn(),
				decisionReasonMax: ref(max)
			})
			return () => h("div")
		}
	})
	const w = mount(Host)
	if (!q) throw new Error("not mounted")
	return { q: q as ReturnType<typeof useApprovalsQueue>, dialog, message, w }
}

/** The dialog's body, mounted so the reason can be typed into it. */
function body(opts: WarnOpts) {
	const content = opts.content
	if (typeof content === "string") throw new TypeError("expected a render function")
	return mount(defineComponent({ setup: () => () => h("div", [content()]) }))
}

beforeEach(() => {
	vi.useFakeTimers()
	for (const f of Object.values(api)) f.mockReset()
	api.listApprovals.mockResolvedValue({ data: { success: true, message: "", approvals: [item()], empty_reason: null } })
	api.denyNode.mockResolvedValue({ data: {} })
	api.withdrawNode.mockResolvedValue({ data: {} })
})
afterEach(() => {
	vi.useRealTimers()
})

describe("useApprovalsQueue deny / withdraw confirm (RB-10D)", () => {
	it("deny opens a confirm naming the record and sends nothing; confirmed empty, it POSTs with no reason", async () => {
		const { q, dialog, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		q.deciderFor(() => it1, "decidable").denyNode("q1")
		expect(api.denyNode).not.toHaveBeenCalled()
		const opts = dialog.warning.mock.calls[0][0]
		expect(opts.title).toBe("Deny this change?")
		expect(opts.positiveText).toBe("Deny")
		const b = body(opts)
		expect(b.text()).toContain("Action: Quarantine host")
		expect(b.text()).toContain("Target: dc01")
		expect(b.text()).toContain("Customer: acme")
		expect(b.text()).toContain("0 / 500")
		expect(opts.onPositiveClick()).toBeUndefined()
		await flushPromises()
		expect(api.denyNode).toHaveBeenCalledTimes(1)
		expect(api.denyNode.mock.calls[0]).toEqual(["r1", "q1"])
		b.unmount()
		w.unmount()
	})

	it("sends the reason cleaned as the server cleans it", async () => {
		const { q, dialog, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		q.deciderFor(() => it1, "decidable").denyNode("q1")
		const opts = dialog.warning.mock.calls[0][0]
		const b = body(opts)
		await b.find("textarea").setValue("  false positive\r\n")
		expect(b.text()).toContain("14 / 500")
		opts.onPositiveClick()
		await flushPromises()
		expect(api.denyNode).toHaveBeenCalledWith("r1", "q1", "false positive")
		b.unmount()
		w.unmount()
	})

	it("keeps the dialog open and sends nothing for a reason the server would refuse", async () => {
		const { q, dialog, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		q.deciderFor(() => it1, "decidable").withdrawNode("q1")
		const opts = dialog.warning.mock.calls[0][0]
		expect(opts.title).toBe("Withdraw your change?")
		const b = body(opts)
		await b.find("textarea").setValue(`ok${String.fromCharCode(0x202E)}evil`)
		expect(b.find('[data-test="decision-reason-error"]').exists()).toBe(true)
		expect(opts.onPositiveClick()).toBe(false)
		await flushPromises()
		expect(api.withdrawNode).not.toHaveBeenCalled()
		// fixed: the same dialog now sends
		await b.find("textarea").setValue("wrong host")
		opts.onPositiveClick()
		await flushPromises()
		expect(api.withdrawNode).toHaveBeenCalledWith("r1", "q1", "wrong host")
		b.unmount()
		w.unmount()
	})

	it("bounds the reason by decision_reason_max", async () => {
		const { q, dialog, w } = harness(5)
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		q.deciderFor(() => it1, "decidable").denyNode("q1")
		const opts = dialog.warning.mock.calls[0][0]
		const b = body(opts)
		await b.find("textarea").setValue("123456")
		expect(b.text()).toContain("6 / 5")
		expect(b.text()).toContain("A reason is at most 5 characters")
		expect(opts.onPositiveClick()).toBe(false)
		expect(api.denyNode).not.toHaveBeenCalled()
		b.unmount()
		w.unmount()
	})

	it("says a 422 with the server's message, never its detail", async () => {
		const { q, dialog, message, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		api.denyNode.mockRejectedValueOnce(
			Object.assign(new Error("422"), {
				response: { status: 422, data: { success: false, message: "A reason is at most 500 characters", detail: "x" }, headers: {} }
			})
		)
		q.deciderFor(() => it1, "decidable").denyNode("q1")
		dialog.warning.mock.calls[0][0].onPositiveClick()
		await flushPromises()
		expect(message.error).toHaveBeenCalledWith("A reason is at most 500 characters")
		w.unmount()
	})

	it("confirmDecision: approve goes through the existing approve confirm, deny and withdraw through the reason confirm", async () => {
		const { q, dialog, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		const decider = q.deciderFor(() => it1, "decidable")
		expect(decider.confirmDecision).toBeTypeOf("function")
		decider.confirmDecision?.("q1", "approve")
		expect(dialog.warning.mock.calls[0][0].title).toBe("Approve and run this change?")
		expect(api.approveNode).not.toHaveBeenCalled()
		decider.confirmDecision?.("q1", "deny")
		expect(dialog.warning.mock.calls[1][0].title).toBe("Deny this change?")
		decider.confirmDecision?.("q1", "withdraw")
		expect(dialog.warning.mock.calls[2][0].title).toBe("Withdraw your change?")
		expect(api.denyNode).not.toHaveBeenCalled()
		expect(api.withdrawNode).not.toHaveBeenCalled()
		w.unmount()
	})

	it("while a decision is being sent, no second confirm opens", async () => {
		const { q, dialog, message, w } = harness()
		await flushPromises()
		const it1 = q.lists.decidable.items[0]
		let release: (v: unknown) => void = () => {}
		api.denyNode.mockImplementationOnce(() => new Promise(r => (release = r)))
		const decider = q.deciderFor(() => it1, "decidable")
		decider.denyNode("q1")
		dialog.warning.mock.calls[0][0].onPositiveClick()
		decider.withdrawNode("q1")
		expect(dialog.warning).toHaveBeenCalledTimes(1)
		expect(message.info).toHaveBeenCalledWith("Another decision is still being sent; try again when it finishes")
		release({ data: {} })
		await flushPromises()
		w.unmount()
	})
})
