/**
 * SB-5D: the approval card of a queued Shuffle datastore delete shows the entry it deletes from the run's record:
 * key, category, the value's preview as text (line breaks kept, never cut here; a caption when the record holds only
 * its first 500 characters), size, when Shuffle last edited it and the organization's reference. NodeCards renders it
 * for a datastore delete and keeps SH4's target for a Shuffle action.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import NodeCards from "../NodeCards.vue"
import { shuffleDatastoreView } from "../shuffle"
import ShuffleDatastoreTarget from "../ShuffleDatastoreTarget.vue"
import { datastoreSnapshot } from "./fixtures/shuffleDatastore"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

function target(over: Record<string, unknown> = {}) {
	const view = shuffleDatastoreView({ target_snapshot: datastoreSnapshot(over) })
	if (!view) throw new Error("no view")
	return mount(ShuffleDatastoreTarget, { props: { view } })
}

describe("shuffleDatastoreTarget (SB-5D)", () => {
	it("renders every recorded field", () => {
		const w = target()
		expect(w.text()).toContain("What Approve deletes in the Shuffle datastore (as recorded)")
		expect(w.find("[data-test='ds-key']").text()).toBe("isolated:WIN-01")
		expect(w.find("[data-test='ds-category']").text()).toBe("copilot")
		expect(w.find("[data-test='ds-preview']").element.textContent).toBe("{\"by\":\"playbook\",\n\"host\":\"WIN-01\"}")
		expect(w.find("[data-test='ds-size']").text()).toBe("1,234 bytes")
		expect(w.find("[data-test='ds-org']").text()).toBe("ref 0123456789ab")
		const edited = w.find("[data-test='ds-edited'] span")
		expect(edited.attributes("title")).toBe(new Date(1764150000 * 1000).toISOString())
		expect(w.find("[data-test='ds-captured']").exists()).toBe(true)
		expect(w.find("[data-test='ds-preview-caption']").exists()).toBe(false)
		expect(w.find("[data-test='ds-hidden']").exists()).toBe(false)
	})

	it("says an empty value, a missing preview, a cut preview and an unrecorded edit", () => {
		expect(target({ value_bytes: 0, value_preview: "" }).find("[data-test='ds-preview-empty']").text()).toBe("Empty value")
		expect(target({ value_preview: "" }).find("[data-test='ds-preview-none']").text()).toBe("No preview recorded")
		const cut = target({ value_preview: "x".repeat(500), value_preview_truncated: true, value_bytes: 70000 })
		expect(cut.find("[data-test='ds-preview-caption']").text()).toBe("Preview: first 500 characters of 70,000 bytes")
		expect(cut.find("[data-test='ds-preview']").text()).toHaveLength(500)
		expect(target({ edited: null }).find("[data-test='ds-edited']").text()).toBe("not recorded")
		expect(target({ edited: 9e300 }).find("[data-test='ds-edited']").text()).toBe(String(9e300))
	})

	it("shows untrusted text as text, its hidden characters marked, with the warning", () => {
		const w = target({ key: "exe‮txt", value_preview: "<b>x</b>" })
		expect(w.find("[data-test='ds-hidden']").exists()).toBe(true)
		expect(w.find("[data-test='ds-key']").text()).not.toContain("‮")
		expect(w.find("[data-test='ds-preview'] b").exists()).toBe(false)
		expect(w.find("[data-test='ds-preview']").text()).toBe("<b>x</b>")
	})

	it("is never markup, never clamped and never cut by a style", () => {
		const src = readFileSync(join(__dirname, "../ShuffleDatastoreTarget.vue"), "utf8")
		expect(src).not.toContain("v-html")
		expect(src).not.toMatch(/max-height|line-clamp|text-overflow:\s*ellipsis|overflow:\s*hidden/)
	})
})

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

function cards(result: PlaybookNodeRun) {
	return mount(NodeCards, {
		props: { nodeId: result.node_id, result, risk: "change", untrusted: [], prompt: null },
		global: { provide: { [BuilderKey]: ctx() } }
	})
}

describe("nodeCards with a datastore delete (SB-5D)", () => {
	it("renders the datastore target, never SH4's Shuffle action target", () => {
		const w = cards({
			node_id: "ds1",
			node_type: "shuffle_datastore_delete",
			status: "awaiting_approval",
			summary: "",
			approval_expires_in_seconds: 600,
			can_decide: true,
			target_snapshot: datastoreSnapshot(),
			data: { pending_inputs: { key: "isolated:WIN-01", category: "" } }
		})
		expect(w.find("[data-test='shuffle-datastore-target']").exists()).toBe(true)
		expect(w.find("[data-test='shuffle-approval-target']").exists()).toBe(false)
		expect(w.text()).toContain("This deletes an entry from the customer's Shuffle datastore. Approving runs it as you.")
	})

	it("still renders SH4's target for a Shuffle action change (regression)", () => {
		const w = cards({
			node_id: "s1",
			node_type: "shuffle_action_change",
			status: "awaiting_approval",
			summary: "",
			approval_expires_in_seconds: 600,
			can_decide: true,
			target_snapshot: { kind: "shuffle_action", app_name: "TheHive 5", action: "delete_case", risk: "change" },
			data: { pending_inputs: { app_id: "a", action: "delete_case" } }
		})
		expect(w.find("[data-test='shuffle-approval-target']").exists()).toBe(true)
		expect(w.find("[data-test='shuffle-datastore-target']").exists()).toBe(false)
	})

	it("never reads a datastore record on another block", () => {
		const w = cards({
			node_id: "q1",
			node_type: "velociraptor_quarantine",
			status: "awaiting_approval",
			summary: "",
			approval_expires_in_seconds: 600,
			can_decide: true,
			target_snapshot: datastoreSnapshot(),
			data: { pending_inputs: { hostname: "dc01" } }
		})
		expect(w.find("[data-test='shuffle-datastore-target']").exists()).toBe(false)
	})
})
