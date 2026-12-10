/**
 * SB-5D: the approval card's wording for a queued Shuffle datastore delete. Its drift diff names the stored value
 * ("Stored value", the server's text kept whole) and its missing record (the backend's baseline label), under "What
 * changed in the Shuffle datastore entry"; its hint, lock and re-queued lines name the customer's Shuffle datastore,
 * never the endpoint. The endpoint and Shuffle action wording is unchanged.
 */
import type { ApprovalNotice, ApprovalTarget } from "../approvalCard"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import {
	approvalCardView,
	approvalHint,
	approvalTargetOf,
	diffCaption,
	driftRows,
	isShuffleTarget,
	requeuedNote,
	rowsForTarget,
	SHUFFLE_BASELINE_LABEL,
	SHUFFLE_DATASTORE_BASELINE_LABEL
} from "../approvalCard"
import ApprovalCard from "../ApprovalCard.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const DIGEST_TEXT = "{\"by\":\"playbook\"} (ref a1b2c3d4, 17 bytes)"
const DIGEST_NOW = "{\"by\":\"someone else\",\n\"n\":2} (ref 99887766, 29 bytes)"

describe("the datastore target's words (SB-5D)", () => {
	it("knows a datastore block from a Shuffle action and an endpoint block", () => {
		expect(approvalTargetOf("shuffle_datastore_delete")).toBe("shuffle_datastore")
		expect(approvalTargetOf("shuffle_action_change")).toBe("shuffle")
		expect(approvalTargetOf("velociraptor_quarantine")).toBe("endpoint")
		expect(isShuffleTarget("shuffle_datastore")).toBe(true)
		expect(isShuffleTarget("shuffle")).toBe(true)
		expect(isShuffleTarget("endpoint")).toBe(false)
	})

	it("labels the stored value and keeps the server's text whole, line breaks included", () => {
		const rows = driftRows({ value_digest: { queued: DIGEST_TEXT, now: DIGEST_NOW } })
		expect(rows).toEqual([{ field: "value_digest", label: "Stored value", queued: DIGEST_TEXT, now: DIGEST_NOW }])
	})

	it("names a missing record by target", () => {
		const rows = driftRows({ baseline: { queued: null, now: "present" } })
		expect(rowsForTarget(rows, "shuffle_datastore")[0].label).toBe(SHUFFLE_DATASTORE_BASELINE_LABEL)
		expect(rowsForTarget(rows, "shuffle")[0].label).toBe(SHUFFLE_BASELINE_LABEL)
		expect(rowsForTarget(rows, "endpoint")[0].label).toBe("Record of the host when it was queued")
	})

	it("says what changed, what approving does, the expiry and a re-queue in the datastore's words", () => {
		const targets: ApprovalTarget[] = ["endpoint", "shuffle", "shuffle_datastore"]
		expect(targets.map(diffCaption)).toEqual(["What changed on the host", "What changed in Shuffle", "What changed in the Shuffle datastore entry"])
		const can = { approve: true, acknowledge: false }
		const cannot = { approve: false, acknowledge: false }
		expect(approvalHint(can, false, "shuffle_datastore")).toBe("This deletes an entry from the customer's Shuffle datastore. Approving runs it as you.")
		expect(approvalHint(cannot, false, "shuffle_datastore")).toBe("This deletes an entry from the customer's Shuffle datastore once approved.")
		// unchanged for the others
		expect(approvalHint(can, false, "shuffle")).toBe("This changes data in the customer's tools through Shuffle. Approving runs it as you.")
		expect(approvalHint(can, false, "endpoint")).toBe("This changes the endpoint. Approving runs it as you.")
		const expired = approvalCardView({
			result: { status: "awaiting_approval", can_decide: true },
			deadlineMs: 0,
			nowMs: 1,
			notice: null,
			target: "shuffle_datastore"
		})
		expect(expired.lockText).toBe("This approval expired. Re-launch the playbook to act in Shuffle as it is now.")
		const locked = approvalCardView({ result: { status: "awaiting_approval", can_decide: false }, deadlineMs: null, nowMs: 1, notice: null, target: "shuffle_datastore" })
		expect(locked.lockText).toBe("An admin or responder with access to this run's customer decides this action.")
		const result = { status: "awaiting_approval" as const, data: { requeued: { previous_decided_by: "bo" } } }
		expect(requeuedNote(result, "shuffle_datastore")).toContain("Check the entry in the customer's Shuffle datastore before approving it again.")
		expect(requeuedNote(result, "shuffle")).toContain("Check the customer's tools in Shuffle")
		expect(requeuedNote(result, "endpoint")).toContain("Check the host")
	})
})

function ctx(notice: ApprovalNotice | null) {
	return {
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: (): ApprovalNotice | null => notice,
		onApprovalExpired: vi.fn(),
		deciding: ref(null),
		lastPollAt: ref(Date.now()),
		runStatus: ref(null),
		pollLost: ref(false),
		refreshRun: vi.fn()
	}
}

function render(notice: ApprovalNotice | null = null) {
	const result: PlaybookNodeRun = {
		node_id: "ds1",
		node_type: "shuffle_datastore_delete",
		status: "awaiting_approval",
		summary: "",
		approval_expires_in_seconds: 600,
		can_decide: true
	}
	return mount(ApprovalCard, { props: { nodeId: "ds1", result, risk: "change", untrusted: [] }, global: { provide: { [BuilderKey]: ctx(notice) } } })
}

describe("approvalCard for a datastore delete (SB-5D)", () => {
	it("shows the datastore hint and never says it changes the endpoint", () => {
		const w = render()
		expect(w.text()).toContain("This deletes an entry from the customer's Shuffle datastore. Approving runs it as you.")
		expect(w.text()).not.toContain("changes the endpoint")
	})

	it("captions a drift diff in the datastore's words, the stored value whole", () => {
		const notice: ApprovalNotice = {
			kind: "drift",
			message: "The Shuffle datastore entry changed since it was queued.",
			rows: driftRows({ value_digest: { queued: DIGEST_TEXT, now: DIGEST_NOW }, baseline: { queued: null, now: "present" } }),
			fingerprint: "0123456789abcdef",
			attempt: { runId: "r1", nodeId: "ds1", selfApprove: false }
		}
		const w = render(notice)
		expect(w.find("caption").text()).toBe("What changed in the Shuffle datastore entry")
		const cells = w.findAll("td.rb-diff-now").map(c => c.element.textContent)
		expect(cells[0]).toBe(DIGEST_NOW)
		expect(w.text()).toContain("Stored value")
		expect(w.text()).toContain(SHUFFLE_DATASTORE_BASELINE_LABEL)
	})
})
