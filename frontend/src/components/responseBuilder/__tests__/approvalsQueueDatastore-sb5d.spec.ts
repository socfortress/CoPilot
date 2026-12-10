/**
 * SB-5D: a queued Shuffle datastore delete in the approvals queue. It has no host card (hostTarget is null whatever
 * its record), its target reads "Shuffle datastore key <key> (<category>)" from the record (else from the inputs as
 * launched) and the Approve confirmation names it; mounted, the item shows the entry it deletes: key, category, the
 * value's preview with its line breaks, and its size.
 */
import type { PlaybookApprovalItem } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, provide, ref } from "vue"
import { useApprovalsQueue } from "@/views/responseBuilder/useApprovalsQueue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { approveConfirm, hostTarget, targetText } from "../approvalsQueue"
import ApprovalsQueue from "../ApprovalsQueue.vue"
import { datastoreApprovalItem, datastoreSnapshot } from "./fixtures/shuffleDatastore"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const api = vi.hoisted(() => ({
	listApprovals: vi.fn(),
	approveNode: vi.fn(),
	denyNode: vi.fn(),
	withdrawNode: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))

const LABELS = { shuffle_datastore_delete: "Delete from the Shuffle datastore" }

describe("a datastore delete's target (SB-5D)", () => {
	it("has no host card: a datastore record, a null record, a malformed one", () => {
		expect(hostTarget(datastoreApprovalItem())).toBeNull()
		expect(hostTarget(datastoreApprovalItem({ target_snapshot: null }))).toBeNull()
		expect(hostTarget(datastoreApprovalItem({ target_snapshot: { kind: "shuffle_datastore", hostname: "dc01" } }))).toBeNull()
		expect(hostTarget(datastoreApprovalItem({ target_snapshot: { hostname: "dc01" }, pending_inputs: { hostname: "dc01" } }))).toBeNull()
	})

	it("reads Shuffle datastore key <key> (<category>) from the record, else the inputs as launched", () => {
		expect(targetText(datastoreApprovalItem())).toBe("Shuffle datastore key isolated:WIN-01 (copilot)")
		expect(targetText(datastoreApprovalItem({ target_snapshot: null }))).toBe("Shuffle datastore key isolated:WIN-01 (copilot)")
		expect(targetText(datastoreApprovalItem({ target_snapshot: null, pending_inputs: { key: "a", category: "Copilot_X" } }))).toBe(
			"Shuffle datastore key a (copilot_x)"
		)
		expect(targetText(datastoreApprovalItem({ target_snapshot: null, pending_inputs: null }))).toBe("the recorded Shuffle datastore entry")
	})

	it("shows a hidden character in the key as its marker", () => {
		const item = datastoreApprovalItem({ target_snapshot: datastoreSnapshot({ key: "exe‮txt" }) })
		expect(targetText(item)).toBe("Shuffle datastore key exe⟨U+202E⟩txt (copilot)")
	})

	it("names it in the Approve confirmation", () => {
		const c = approveConfirm(datastoreApprovalItem(), LABELS)
		expect(c.content).toContain("Action: Delete from the Shuffle datastore \"forget_isolation\"")
		expect(c.content).toContain("Target: Shuffle datastore key isolated:WIN-01 (copilot)")
		expect(c.content).toContain("Customer: acme")
	})
})

function answer(items: PlaybookApprovalItem[]) {
	return { data: { success: true, message: "", approvals: items, empty_reason: null } }
}

function render() {
	const dialog = { warning: vi.fn() }
	const message = { success: vi.fn(), info: vi.fn(), error: vi.fn() }
	const Host = defineComponent({
		setup() {
			const approvalsQueue = useApprovalsQueue({
				message,
				dialog,
				typeLabels: ref(LABELS),
				viewShown: ref(true),
				openRunId: ref(null),
				refreshOpenRun: vi.fn(),
				askCritical: vi.fn()
			})
			provide(BuilderKey as symbol, {
				approvalsQueue,
				typeLabels: ref(LABELS),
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
	api.listApprovals.mockResolvedValue(answer([datastoreApprovalItem()]))
})
afterEach(() => {
	document.body.innerHTML = ""
})

describe("the approvals queue with a datastore delete (SB-5D)", () => {
	it("a shuffle_datastore snapshot gets no host card and shows key, category, value preview and size", async () => {
		const w = render()
		await flushPromises()
		const item = w.find("[data-test=\"queue-item-ds1\"]")
		expect(item.exists()).toBe(true)
		expect(item.find("[data-test=\"queue-host\"]").exists()).toBe(false)
		expect(item.find("[data-test=\"shuffle-approval-target\"]").exists()).toBe(false)
		expect(item.find("[data-test=\"shuffle-datastore-target\"]").exists()).toBe(true)
		expect(item.find("[data-test=\"ds-key\"]").text()).toBe("isolated:WIN-01")
		expect(item.find("[data-test=\"ds-category\"]").text()).toBe("copilot")
		const preview = item.find("[data-test=\"ds-preview\"]")
		expect(preview.element.tagName).toBe("PRE")
		expect(preview.element.textContent).toBe("{\"by\":\"playbook\",\n\"host\":\"WIN-01\"}")
		expect(item.find("[data-test=\"ds-size\"]").text()).toBe("1,234 bytes")
		// the card names the datastore, never the endpoint
		expect(item.text()).toContain("This deletes an entry from the customer's Shuffle datastore")
		expect(item.text()).not.toContain("changes the endpoint")
	})
})
