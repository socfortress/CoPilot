/**
 * RB-5D: on a run the engine crashed on ('failed') or a finished one ('completed'), an approval row still open offers
 * no Approve, Deny or Withdraw (the server's can_decide / can_withdraw decide them, false on such a run), no countdown,
 * and says why in the server's words; an open run keeps its usual lines.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { approvalCardView, ENDED_APPROVAL_TITLE, FAILED_DECISION_TEXT, FINISHED_DECISION_TEXT } from "../approvalCard"
import ApprovalCard from "../ApprovalCard.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const NOW = Date.parse("2026-11-23T10:00:00Z")

function awaiting(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "q1", node_type: "velociraptor_quarantine", status: "awaiting_approval", summary: "", approval_expires_in_seconds: 600, ...over }
}

describe("approvalCardView on a frozen run (RB-5D)", () => {
	const cases: [string, string][] = [
		["failed", `${FAILED_DECISION_TEXT}.`],
		["completed", `${FINISHED_DECISION_TEXT}.`],
		["cancelled", "This run was cancelled; nothing on it can be decided."]
	]
	for (const [runStatus, text] of cases) {
		it(`a ${runStatus} run offers nothing and shows no expiry, whatever the deadline`, () => {
			const v = approvalCardView({
				result: awaiting({ can_decide: false, can_withdraw: false }),
				risk: "change",
				deadlineMs: NOW + 5 * 60_000,
				nowMs: NOW,
				notice: null,
				runStatus
			})
			expect(v.mode).toBe("awaiting")
			expect(v.approve).toBe(false)
			expect(v.deny).toBe(false)
			expect(v.withdraw).toBe(false)
			expect(v.acknowledge).toBe(false)
			expect(v.expiry).toBeNull()
			expect(v.lockText).toBe(text)
			expect(v.ended).toBe(true)
		})
	}

	it("the buttons follow the server's flags alone (a stale can_decide is not second-guessed here)", () => {
		const v = approvalCardView({ result: awaiting({ can_decide: true, can_withdraw: true }), deadlineMs: null, nowMs: NOW, notice: null, runStatus: "awaiting_approval" })
		expect(v.approve && v.deny && v.withdraw).toBe(true)
	})

	it("an open run keeps its role line and its countdown", () => {
		const v = approvalCardView({
			result: awaiting({ can_decide: false, can_withdraw: false }),
			deadlineMs: NOW + 5 * 60_000,
			nowMs: NOW,
			notice: null,
			runStatus: "awaiting_approval"
		})
		expect(v.lockText).toBe("An admin or responder with access to this run's customer and host decides this action.")
		expect(v.expiry).not.toBeNull()
		expect(v.ended).toBe(false)
	})

	it("an interrupted run keeps its countdown and is not 'ended' (a resume may still decide it)", () => {
		const v = approvalCardView({
			result: awaiting({ can_decide: false, can_withdraw: false }),
			deadlineMs: NOW + 5 * 60_000,
			nowMs: NOW,
			notice: null,
			runStatus: "interrupted"
		})
		expect(v.expiry).not.toBeNull()
		expect(v.ended).toBe(false)
	})

	it("the cancelled and interrupted lines are unchanged", () => {
		const base = { result: awaiting({ can_decide: false, can_withdraw: false }), deadlineMs: null, nowMs: NOW, notice: null }
		expect(approvalCardView({ ...base, runStatus: "cancelled" }).lockText).toBe("This run was cancelled; nothing on it can be decided.")
		expect(approvalCardView({ ...base, runStatus: "interrupted" }).lockText).toBe("This run was interrupted; resume it before this action can be decided.")
	})
})

describe("approvalCard mounted on a failed run (RB-5D)", () => {
	it("shows no button and the failed text", () => {
		const c = {
			approveNode: vi.fn(),
			denyNode: vi.fn(),
			withdrawNode: vi.fn(),
			acknowledgeDrift: vi.fn(),
			approvalNotice: (): ApprovalNotice | null => null,
			onApprovalExpired: vi.fn(),
			deciding: ref(null),
			lastPollAt: ref(Date.now()),
			runStatus: ref({ status: "failed", created_at: null, simulated: false }),
			pollLost: ref(false),
			refreshRun: vi.fn()
		}
		const w = mount(ApprovalCard, {
			props: { nodeId: "q1", result: awaiting({ can_decide: false, can_withdraw: false }), risk: "change", untrusted: [] },
			global: { provide: { [BuilderKey]: c } }
		})
		for (const t of ["Approve & run", "Deny", "Withdraw"]) expect(w.findAll("button").find(b => b.text().trim() === t)).toBeUndefined()
		expect(w.text()).toContain(FAILED_DECISION_TEXT)
		expect(w.text()).not.toContain("decides this action")
		// nothing will ever decide it: no "Awaiting approval", and nothing about what approving would do
		expect(w.find(".rb-approval-head").text()).toContain(ENDED_APPROVAL_TITLE)
		expect(w.text()).not.toContain("Awaiting approval")
		expect(w.text()).not.toContain("once approved")
		expect(w.text()).not.toContain("Approving runs it")
	})

	it("on an ended run, tainted inputs are still listed, without 'Verify it before approving'", () => {
		const c = {
			approveNode: vi.fn(),
			denyNode: vi.fn(),
			withdrawNode: vi.fn(),
			acknowledgeDrift: vi.fn(),
			approvalNotice: (): ApprovalNotice | null => null,
			onApprovalExpired: vi.fn(),
			deciding: ref(null),
			lastPollAt: ref(Date.now()),
			runStatus: ref({ status: "completed", created_at: null, simulated: false }),
			pollLost: ref(false),
			refreshRun: vi.fn()
		}
		const w = mount(ApprovalCard, {
			props: {
				nodeId: "q1",
				result: awaiting({ can_decide: false, can_withdraw: false }),
				risk: "change",
				untrusted: [{ input: "hostname", source: "fetch1", blockType: "Wazuh alert" }]
			},
			global: { provide: { [BuilderKey]: c } }
		})
		expect(w.text()).toContain("These inputs are not analyst-typed:")
		expect(w.text()).not.toContain("Verify it before approving")
		expect(w.text()).toContain("fetch1")
	})
})
