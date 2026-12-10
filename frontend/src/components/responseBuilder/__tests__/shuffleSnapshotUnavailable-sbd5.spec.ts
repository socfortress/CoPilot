/**
 * SBD-5: a queued Shuffle change whose snapshot CoPilot couldn't read (`{kind, unavailable: true}`, backend
 * services/shuffle_approval.py:capture_snapshot) says so on the approval card ("approving will compare against Shuffle
 * now and show what changed") instead of a card of "not recorded" fields and "Shuffle gave no hints"; the approvals
 * queue's confirm doesn't claim "the recorded target", and a datastore delete's card says the same.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookApprovalItem, PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { approveConfirm, targetText } from "../approvalsQueue"
import NodeCards from "../NodeCards.vue"
import { NOT_RECORDED, shuffleDatastoreView, shuffleSnapshotView, SNAPSHOT_UNAVAILABLE_TEXT } from "../shuffle"
import ShuffleApprovalTarget from "../ShuffleApprovalTarget.vue"
import ShuffleDatastoreTarget from "../ShuffleDatastoreTarget.vue"
import { datastoreApprovalItem, datastoreSnapshot } from "./fixtures/shuffleDatastore"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const WF_UNAVAILABLE = { kind: "shuffle_workflow", unavailable: true }
const ACTION_UNAVAILABLE = { kind: "shuffle_action", unavailable: true }
const NO_HINTS = "Shuffle gave no hints"

function ctx() {
	return {
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: (): ApprovalNotice | null => null,
		onApprovalExpired: vi.fn(),
		deciding: ref(null),
		respondPrompt: vi.fn(),
		lastPollAt: ref(Date.now()),
		runStatus: ref(null),
		pollLost: ref(false),
		refreshRun: vi.fn()
	}
}

function awaiting(nodeType: string, snapshot: Record<string, unknown>): PlaybookNodeRun {
	return {
		node_id: "s1",
		node_type: nodeType,
		status: "awaiting_approval",
		summary: "",
		approval_expires_in_seconds: 600,
		can_decide: true,
		target_snapshot: snapshot,
		data: { pending_inputs: { workflow_id: "wf-9" } }
	}
}

function queueItem(
	nodeType: string,
	snapshot: Record<string, unknown> | null,
	pending: Record<string, unknown> | null = { workflow_id: "wf-9" }
): PlaybookApprovalItem {
	return { ...datastoreApprovalItem(), node_type: nodeType, target_snapshot: snapshot, pending_inputs: pending }
}

describe("shuffleSnapshotView: an unavailable snapshot (SBD-5)", () => {
	it("reads {kind, unavailable: true} as the unavailable view, for a workflow and an action", () => {
		expect(shuffleSnapshotView({ target_snapshot: WF_UNAVAILABLE })).toEqual({ kind: "unavailable", target: "workflow" })
		expect(shuffleSnapshotView({ target_snapshot: ACTION_UNAVAILABLE })).toEqual({ kind: "unavailable", target: "action" })
	})

	it("leaves a recorded snapshot as it was, and unavailable: false is not unavailable", () => {
		const v = shuffleSnapshotView({ target_snapshot: { kind: "shuffle_workflow", unavailable: false, workflow_name: "Contain" } })
		expect(v?.kind).toBe("workflow")
		expect(shuffleSnapshotView({ target_snapshot: { kind: "host", unavailable: true } })).toBeNull()
	})
})

describe("the approval card for an unavailable snapshot (SBD-5)", () => {
	it("says Shuffle wasn't read, and shows no 'not recorded' field or hint line", () => {
		for (const snap of [WF_UNAVAILABLE, ACTION_UNAVAILABLE]) {
			const view = shuffleSnapshotView({ target_snapshot: snap })
			if (!view) throw new Error("no view")
			const w = mount(ShuffleApprovalTarget, { props: { view } })
			expect(w.find("[data-test='sh-unavailable']").text()).toBe(SNAPSHOT_UNAVAILABLE_TEXT)
			expect(w.text()).not.toContain(NOT_RECORDED)
			expect(w.text()).not.toContain(NO_HINTS)
			expect(w.find("dl").exists()).toBe(false)
		}
	})

	it("is what an awaiting Shuffle block's card shows", () => {
		const w = mount(NodeCards, {
			props: { nodeId: "s1", result: awaiting("shuffle_workflow_change", WF_UNAVAILABLE), risk: "change", untrusted: [], prompt: null },
			global: { provide: { [BuilderKey]: ctx() } }
		})
		expect(w.find("[data-test='sh-unavailable']").text()).toBe(SNAPSHOT_UNAVAILABLE_TEXT)
		expect(w.text()).not.toContain(NO_HINTS)
		expect(w.find("[data-test='sh-workflow']").exists()).toBe(false)
	})

	it("titles the card without '(as recorded)' and says it as a note with an icon, not a muted line", () => {
		const view = shuffleSnapshotView({ target_snapshot: WF_UNAVAILABLE })
		if (!view) throw new Error("no view")
		const w = mount(ShuffleApprovalTarget, { props: { view } })
		expect(w.find("[data-test='sh-title']").text()).toBe("What Approve runs in Shuffle")
		expect(w.attributes("aria-label")).toBe("What Approve runs in Shuffle")
		const note = w.find("[data-test='sh-unavailable']")
		expect(note.attributes("role")).toBe("note")
		expect(note.classes()).not.toContain("rb-sh-target-none")
		expect(note.find(".icon-stub").attributes("data-icon")).toBe("carbon:warning-alt")
		// a recorded one keeps its title
		const recorded = shuffleSnapshotView({ target_snapshot: { kind: "shuffle_workflow", workflow_name: "Contain" } })
		if (!recorded) throw new Error("no view")
		expect(mount(ShuffleApprovalTarget, { props: { view: recorded } }).find("[data-test='sh-title']").text()).toBe(
			"What Approve runs in Shuffle (as recorded)"
		)
	})

	it("the approvals queue names the target from the inputs as launched, never 'the recorded target'", () => {
		const unread = "(Shuffle wasn't read when it was queued)"
		expect(targetText(queueItem("shuffle_workflow_change", WF_UNAVAILABLE))).toBe(`Shuffle workflow wf-9 ${unread}`)
		expect(targetText(queueItem("shuffle_action_change", ACTION_UNAVAILABLE, { app_id: "IRIS", action: "close_case" }))).toBe(
			`Shuffle IRIS · close_case ${unread}`
		)
		expect(targetText(queueItem("shuffle_action_change", ACTION_UNAVAILABLE, { app_id: "IRIS" }))).toBe(`Shuffle IRIS ${unread}`)
		// nothing launched to name it by: said generically
		expect(targetText(queueItem("shuffle_workflow_change", WF_UNAVAILABLE, null))).toBe(`a Shuffle workflow ${unread}`)
		expect(targetText(queueItem("shuffle_action_change", ACTION_UNAVAILABLE, { workflow_id: "wf-9" }))).toBe(`a Shuffle action ${unread}`)
		expect(targetText(queueItem("shuffle_workflow_change", WF_UNAVAILABLE, { workflow_id: "  " }))).toBe(`a Shuffle workflow ${unread}`)
		// an id carrying a bidi override is shown with it made visible, never applied
		const text = targetText(queueItem("shuffle_workflow_change", WF_UNAVAILABLE, { workflow_id: "wf\u202E9" }))
		expect(text).not.toContain("\u202E")
		expect(text.startsWith("Shuffle workflow wf")).toBe(true)
	})

	it("the Approve dialog names the launched workflow and never 'the recorded target'", () => {
		const c = approveConfirm(queueItem("shuffle_workflow_change", WF_UNAVAILABLE), {})
		expect(c.content).toContain("Target: Shuffle workflow wf-9 (Shuffle wasn't read when it was queued)")
		expect(c.content).not.toContain("the recorded target")
	})
})

describe("a datastore delete with an unavailable snapshot (SBD-5)", () => {
	it("reads as unavailable and its card says so instead of its fields", () => {
		const view = shuffleDatastoreView({ target_snapshot: { kind: "shuffle_datastore", unavailable: true } })
		if (!view) throw new Error("no view")
		expect(view.unavailable).toBe(true)
		const w = mount(ShuffleDatastoreTarget, { props: { view } })
		expect(w.find("[data-test='ds-unavailable']").text()).toBe(SNAPSHOT_UNAVAILABLE_TEXT)
		expect(w.find("dl").exists()).toBe(false)
		expect(w.text()).not.toContain(NOT_RECORDED)
	})

	it("a recorded one is unchanged", () => {
		const view = shuffleDatastoreView({ target_snapshot: datastoreSnapshot() })
		expect(view?.unavailable).toBe(false)
		if (!view) throw new Error("no view")
		const w = mount(ShuffleDatastoreTarget, { props: { view } })
		expect(w.find("[data-test='ds-unavailable']").exists()).toBe(false)
		expect(w.find("[data-test='ds-key']").exists()).toBe(true)
	})

	it("the queue falls back to the inputs as launched", () => {
		const item = datastoreApprovalItem({ target_snapshot: { kind: "shuffle_datastore", unavailable: true } })
		expect(targetText(item)).toBe("Shuffle datastore key isolated:WIN-01 (copilot)")
	})

	it("titles its card without '(as recorded)', the notice a note with an icon", () => {
		const view = shuffleDatastoreView({ target_snapshot: { kind: "shuffle_datastore", unavailable: true } })
		if (!view) throw new Error("no view")
		const w = mount(ShuffleDatastoreTarget, { props: { view } })
		expect(w.find("[data-test='ds-title']").text()).toBe("What Approve deletes in the Shuffle datastore")
		const note = w.find("[data-test='ds-unavailable']")
		expect(note.classes()).toContain("rb-ds-target-warn")
		expect(note.find(".icon-stub").exists()).toBe(true)
	})

	it("the Approve dialog an approver sees names the launched entry, never 'the recorded target'", () => {
		const item = datastoreApprovalItem({ target_snapshot: { kind: "shuffle_datastore", unavailable: true } })
		const c = approveConfirm(item, {})
		expect(c.content).toContain("Target: Shuffle datastore key isolated:WIN-01 (copilot)")
		expect(c.content).not.toContain("the recorded target")
		expect(c.positiveText).toBeTruthy()
	})
})
