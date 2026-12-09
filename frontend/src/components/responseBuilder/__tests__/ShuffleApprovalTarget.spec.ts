/**
 * SH4: the approval card of a queued Shuffle change shows what Approve runs in Shuffle from the run's record (its
 * snapshot), never the canvas: an action's app and version, title and name, risk, Shuffle's hints in words, the
 * credential and the runner; a workflow's name and steps with their risk. The exact arguments stay in the monospace
 * "inputs as launched" list. A Shuffle drift refusal reads "What changed in Shuffle" with Acknowledge and approve;
 * target_changed takes Approve away. Every value is text, never markup.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { driftRows } from "../approvalCard"
import ApprovalCard from "../ApprovalCard.vue"
import NodeCards from "../NodeCards.vue"
import { shuffleSnapshotView } from "../shuffle"
import ShuffleApprovalTarget from "../ShuffleApprovalTarget.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const ACTION_SNAPSHOT = {
	kind: "shuffle_action",
	app_name: "TheHive 5",
	app_version: "1.2.0",
	action: "delete_case",
	title: "Delete <b>case</b>",
	risk: "change",
	hints: { destructive: true, idempotent: false, open_world: true },
	credential_label: "TheHive prod",
	environment: "onprem-1"
}

// Exactly the flat shape backend domain/shuffle.py:action_snapshot / workflow_snapshot write (SH3).
const SH3_ACTION = {
	kind: "shuffle_action",
	org_ref: "0123456789ab",
	app_id: "app-thehive",
	app_name: "TheHive 5",
	app_version: "1.2.0",
	action: "delete_case",
	action_title: "Delete case",
	risk: "change",
	hint_read_only: false,
	hint_destructive: true,
	hint_idempotent: false,
	hint_open_world: null,
	input_schema: "3fa1b2c3d4e5f607",
	credential_id: "cred-1",
	credential: "TheHive prod",
	environment: "Cloud",
	environment_chosen: false,
	captured_at: "2026-11-24T10:00:00+00:00"
}

const SH3_WORKFLOW = {
	kind: "shuffle_workflow",
	org_ref: "0123456789ab",
	workflow_id: "wf-2",
	workflow_name: "Contain host",
	risk: "change",
	workflow_definition: "9c0d1e2f3a4b5c6d",
	workflow_steps: [
		{ label: "Look up", app: "OpenCTI", action: "search", risk: "read" },
		{ label: "", app: "", action: "", risk: "change" }
	],
	step_count: 80,
	captured_at: "2026-11-24T10:00:00+00:00"
}

const WORKFLOW_SNAPSHOT = {
	kind: "shuffle_workflow",
	name: "Block on firewall",
	steps: [
		{ label: "Look up IP", app: "OpenCTI", action: "search", risk: "read" },
		{ label: "Block it", app: "Fortinet", action: "block_ip", risk: "change" }
	]
}

function ctx(over: Record<string, unknown> = {}) {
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
		refreshRun: vi.fn(),
		...over
	}
}

function awaiting(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "s1",
		node_type: "shuffle_action_change",
		status: "awaiting_approval",
		summary: "",
		approval_expires_in_seconds: 600,
		can_decide: true,
		target_snapshot: ACTION_SNAPSHOT,
		data: { pending_inputs: { app_id: "app-thehive", action: "delete_case", arguments: { case_id: "7" }, environment: "onprem-1" } },
		...over
	}
}

function cards(result: PlaybookNodeRun, c = ctx()) {
	return mount(NodeCards, {
		props: { nodeId: "s1", result, risk: "change", untrusted: [], prompt: null },
		global: { provide: { [BuilderKey]: c } }
	})
}

describe("shuffleApprovalTarget (SH4)", () => {
	it("renders an action snapshot: app and version, title and name, risk, hints in words, credential and runner", () => {
		const view = shuffleSnapshotView({ target_snapshot: ACTION_SNAPSHOT })
		if (!view) throw new Error("no view")
		const w = mount(ShuffleApprovalTarget, { props: { view } })
		expect(w.text()).toContain("What Approve runs in Shuffle (as recorded)")
		expect(w.find("[data-test='sh-app']").text()).toBe("TheHive 5 1.2.0")
		expect(w.find("[data-test='sh-action']").text()).toContain("Delete <b>case</b>")
		expect(w.find("[data-test='sh-action']").text()).toContain("delete_case")
		expect(w.find("b").exists()).toBe(false)
		expect(w.find("[data-test='sh-risk']").text()).toBe("Changes (needs approval)")
		expect(w.find("[data-test='sh-hints']").text()).toBe(
			"Destructive · Not idempotent: running it again may act again · Reaches outside Shuffle (open world)"
		)
		expect(w.find("[data-test='sh-credential']").text()).toBe("TheHive prod")
		expect(w.find("[data-test='sh-runner']").text()).toBe("onprem-1")
	})

	it("says no hints, no credential and the automatic runner when the record says none", () => {
		const snap = { kind: "shuffle_action", app_name: "Wazuh", action: "restart", risk: "change", credential_id: null, credential: null, environment: "" }
		const view = shuffleSnapshotView({ target_snapshot: snap })
		if (!view) throw new Error("no view")
		const w = mount(ShuffleApprovalTarget, { props: { view } })
		expect(w.find("[data-test='sh-hints']").text()).toBe("Shuffle gave no hints")
		expect(w.find("[data-test='sh-credential']").text()).toBe("None")
		expect(w.find("[data-test='sh-runner']").text()).toBe("Automatic (the runner this customer's workflows use)")
	})

	it("says not recorded, never None or Automatic, for a credential or runner the record doesn't carry", () => {
		const view = shuffleSnapshotView({ target_snapshot: { kind: "shuffle_action", app_name: "Wazuh", action: "restart", risk: "change" } })
		if (!view) throw new Error("no view")
		const w = mount(ShuffleApprovalTarget, { props: { view } })
		expect(w.find("[data-test='sh-credential']").text()).toBe("not recorded")
		expect(w.find("[data-test='sh-runner']").text()).toBe("not recorded")
	})

	it("renders SH3's real action snapshot: the title, hints from its flags, the credential label, an automatic runner", () => {
		const view = shuffleSnapshotView({ target_snapshot: SH3_ACTION })
		if (!view) throw new Error("no view")
		const w = mount(ShuffleApprovalTarget, { props: { view } })
		expect(w.find("[data-test='sh-action']").text()).toContain("Delete case")
		expect(w.find("[data-test='sh-hints']").text()).toBe("Destructive · Not idempotent: running it again may act again")
		expect(w.find("[data-test='sh-credential']").text()).toBe("TheHive prod")
		expect(w.find("[data-test='sh-runner']").text()).toBe("Cloud (automatic: the server chose it)")
	})

	it("renders SH3's real workflow snapshot: its name, every step and that the list is the first of its steps", () => {
		const view = shuffleSnapshotView({ target_snapshot: SH3_WORKFLOW })
		if (!view) throw new Error("no view")
		const w = mount(ShuffleApprovalTarget, { props: { view } })
		expect(w.find("[data-test='sh-workflow']").text()).toBe("Contain host")
		const steps = w.find("[data-test='shuffle-steps']")
		expect(steps.findAll("li").length).toBe(2)
		expect(steps.text()).toContain("Unnamed step (Shuffle gave no details)")
		expect(steps.text()).toContain("App and action not stated")
		expect(steps.text()).toContain("first 2 of 80 steps (Shuffle lists at most 2)")
	})

	it("renders a workflow snapshot: its name and steps with their risk badges", () => {
		const view = shuffleSnapshotView({ target_snapshot: WORKFLOW_SNAPSHOT })
		if (!view) throw new Error("no view")
		const w = mount(ShuffleApprovalTarget, { props: { view } })
		expect(w.find("[data-test='sh-workflow']").text()).toBe("Block on firewall")
		const steps = w.find("[data-test='shuffle-steps']")
		expect(steps.findAll("li").length).toBe(2)
		expect(steps.text()).toContain("Look up IP")
		expect(steps.text()).toContain("OpenCTI · search")
		expect(steps.text()).toContain("Read")
		expect(steps.text()).toContain("Fortinet · block_ip")
		expect(steps.text()).toContain("Changes (needs approval)")
	})
})

describe("nodeCards: a Shuffle change awaiting approval (SH4)", () => {
	it("shows the recorded Shuffle target above the exact arguments as launched", () => {
		const w = cards(awaiting())
		expect(w.find("[data-test='shuffle-approval-target']").exists()).toBe(true)
		const launched = w.find(".rb-launched")
		expect(launched.text()).toContain("Inputs as launched: what Approve runs")
		expect(launched.text()).toContain("arguments")
		expect(launched.text()).toContain("case_id")
		expect(launched.text()).toContain("onprem-1")
		expect(w.text()).toContain("This changes data in the customer's tools through Shuffle. Approving runs it as you.")
	})

	it("shows a workflow's recorded steps", () => {
		const w = cards(awaiting({ node_type: "shuffle_workflow_change", target_snapshot: WORKFLOW_SNAPSHOT, data: { pending_inputs: { workflow_id: "wf-2" } } }))
		expect(w.find("[data-test='sh-workflow']").text()).toBe("Block on firewall")
		expect(w.find("[data-test='shuffle-steps']").findAll("li").length).toBe(2)
	})

	it("reads only the node run's target_snapshot, never one inside data", () => {
		const w = cards(awaiting({ node_type: "shuffle_workflow_change", target_snapshot: null, data: { shuffle_snapshot: WORKFLOW_SNAPSHOT, pending_inputs: { workflow_id: "wf-2" } } }))
		expect(w.find("[data-test='shuffle-approval-target']").exists()).toBe(false)
	})

	it("never shows a Shuffle target on an endpoint change, whatever its record carries", () => {
		const w = cards(awaiting({ node_type: "velociraptor_quarantine", target_snapshot: SH3_ACTION }))
		expect(w.find("[data-test='shuffle-approval-target']").exists()).toBe(false)
	})

	it("shows nothing of Shuffle for a host change", () => {
		const w = cards(awaiting({ node_type: "velociraptor_quarantine", target_snapshot: { customer_code: "acme", os: "Windows" } }))
		expect(w.find("[data-test='shuffle-approval-target']").exists()).toBe(false)
		expect(w.text()).toContain("This changes the endpoint. Approving runs it as you.")
	})
})

describe("approvalCard: a Shuffle change's refusals (SH4)", () => {
	function card(c: Record<string, unknown>) {
		return mount(ApprovalCard, { props: { nodeId: "s1", result: awaiting(), risk: "change", untrusted: [] }, global: { provide: { [BuilderKey]: c } } })
	}
	const button = (w: ReturnType<typeof card>, t: string) => w.findAll("button").find(b => b.text().trim() === t)

	it("a drift reads 'What changed in Shuffle', labels Shuffle's fields, and only Acknowledge and approve approves", async () => {
		const notice: ApprovalNotice = {
			kind: "drift",
			message: "The action changed in Shuffle since it was queued.",
			rows: [
				{ field: "risk", label: "Risk", queued: "write", now: "change" },
				{ field: "environment", label: "Runner", queued: "Cloud", now: "<i>onprem-1</i>" }
			],
			fingerprint: "0123456789abcdef",
			attempt: { runId: "r1", nodeId: "s1", selfApprove: false }
		}
		const c = ctx({ approvalNotice: () => notice })
		const w = card(c)
		expect(w.find("caption").text()).toBe("What changed in Shuffle")
		expect(w.text()).toContain("Runner")
		expect(w.text()).toContain("<i>onprem-1</i>")
		expect(w.find("i:not(.icon-stub)").exists()).toBe(false)
		expect(button(w, "Approve & run")).toBeUndefined()
		await button(w, "Acknowledge and approve")?.trigger("click")
		expect(c.acknowledgeDrift).toHaveBeenCalledWith("s1")
	})

	it("labels SH3's real diff keys and says a changed input schema in words, never as a digest", () => {
		const diff = {
			hint_destructive: { queued: null, now: true },
			input_schema: { queued: "3fa1b2c3d4e5f607", now: "9c0d1e2f3a4b5c6d" },
			credential_id: { queued: "cred-1", now: "cred-2" },
			baseline: { queued: "none", now: "present" }
		}
		const notice: ApprovalNotice = {
			kind: "drift",
			message: "The action changed in Shuffle since it was queued.",
			rows: driftRows(diff),
			fingerprint: "0123456789abcdef",
			attempt: { runId: "r1", nodeId: "s1", selfApprove: false }
		}
		const w = card(ctx({ approvalNotice: () => notice }))
		const text = w.find("table").text()
		expect(text).toContain("Destructive hint")
		expect(text).toContain("not set by Shuffle")
		expect(text).toContain("Action inputs")
		expect(text).toContain("The action's inputs changed in Shuffle")
		expect(text).toContain("Credential")
		expect(text).toContain("Record of the Shuffle action or workflow when it was queued")
		expect(text).not.toMatch(/hint_|input_schema|credential_id|[0-9a-f]{16}/)
	})

	it("target_changed says its message and takes Approve away, keeping Deny", () => {
		const notice: ApprovalNotice = { kind: "closed", code: "target_changed", message: "The Shuffle action is gone. Deny it to close this action.", rows: [] }
		const w = card(ctx({ approvalNotice: () => notice }))
		expect(w.text()).toContain("The Shuffle action is gone.")
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Deny")).toBeDefined()
	})
})
