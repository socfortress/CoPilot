/**
 * SBD-10: the approvals queue reads each item's `mode_changed` (R47: an approval would be refused now) and the answer's
 * `truncated`. The item's approval card shows R47's notice exactly as the run page card does (no Approve, Deny still
 * offered), and a truncated list says only the newest approvals are listed; an empty truncated list says, in one line,
 * that none of the newest checked is listed here (never "Nothing is waiting").
 */
import type { PlaybookApprovalItem } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, provide, ref } from "vue"
import { useApprovalsQueue } from "@/views/responseBuilder/useApprovalsQueue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { MODE_CHANGED_TITLE } from "../approvalCard"
import { CRITICAL_ASSET, CRITICAL_ASSET_APPROVE, DECIDABLE_EMPTY, QUEUE_TRUNCATED, QUEUE_TRUNCATED_EMPTY, readApprovals } from "../approvalsQueue"
import ApprovalsQueue from "../ApprovalsQueue.vue"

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

const MODE_TEXT = "Launched in simulate mode; endpoint actions are live now"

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

function answer(items: PlaybookApprovalItem[], extra: Record<string, unknown> = {}) {
	return { data: { success: true, message: "", approvals: items, empty_reason: null, ...extra } }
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

function button(w: ReturnType<typeof render>, text: string) {
	return w.findAll("button").find(b => b.text().trim() === text)
}

beforeEach(() => {
	for (const f of Object.values(api)) f.mockReset()
	api.listApprovals.mockImplementation(() => Promise.resolve(answer([])))
})
afterEach(() => {
	document.body.innerHTML = ""
})

describe("the model (SBD-10)", () => {
	it("reads mode_changed trimmed and truncated only when it is a real true", () => {
		const read = readApprovals({ approvals: [{ run_id: "r", node_id: "n", node_type: "t", mode_changed: "  Launched in simulate mode  " }], truncated: true })
		expect(read.items[0].mode_changed).toBe("Launched in simulate mode")
		expect(read.truncated).toBe(true)
		expect(readApprovals({ approvals: [{ run_id: "r", node_id: "n", node_type: "t", mode_changed: 3 }] }).items[0].mode_changed).toBeNull()
		expect(readApprovals({ approvals: [{ run_id: "r", node_id: "n", node_type: "t", mode_changed: "   " }] }).items[0].mode_changed).toBeNull()
		expect(readApprovals({ approvals: [], truncated: "yes" }).truncated).toBe(false)
		expect(readApprovals(null).truncated).toBe(false)
	})
})

describe("approvalsQueue view (SBD-10)", () => {
	it("an item whose run's endpoint mode changed shows R47's notice and no Approve; Deny is still offered", async () => {
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([hostItem({ mode_changed: MODE_TEXT })])))
		const w = render()
		await flushPromises()
		const item = w.find('[data-test="queue-item-q1"]')
		const notice = item.find(".rb-approval-mode")
		expect(notice.exists()).toBe(true)
		expect(notice.text()).toContain(MODE_CHANGED_TITLE)
		expect(notice.text()).toContain(MODE_TEXT)
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Deny")).toBeDefined()
	})

	it("an item without it still offers Approve and shows no notice", async () => {
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([hostItem()])))
		const w = render()
		await flushPromises()
		expect(w.find(".rb-approval-mode").exists()).toBe(false)
		expect(button(w, "Approve & run")).toBeDefined()
	})

	it("a critical host's line names no Approve while mode_changed hides it, and names it otherwise", async () => {
		const critical = { hostname: "dc01", customer_code: "acme", os: "Windows", critical_asset: true }
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([hostItem({ mode_changed: MODE_TEXT, target_snapshot: critical })])))
		const changed = render()
		await flushPromises()
		const line = changed.find("[data-test=queue-critical]")
		expect(line.text()).toBe(CRITICAL_ASSET)
		expect(changed.text()).not.toContain("Approve asks you")
		expect(button(changed, "Approve & run")).toBeUndefined()
		changed.unmount()
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([hostItem({ target_snapshot: critical })])))
		const open = render()
		await flushPromises()
		expect(open.find("[data-test=queue-critical]").text()).toBe(CRITICAL_ASSET_APPROVE)
	})

	it("a truncated answer says more approvals exist than are listed", async () => {
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([hostItem()], { truncated: true })))
		const w = render()
		await flushPromises()
		const note = w.find("[data-test=queue-truncated]")
		expect(note.exists()).toBe(true)
		expect(note.attributes("role")).toBe("note")
		expect(note.text()).toBe(QUEUE_TRUNCATED)
	})

	it("an empty truncated list says one coherent thing, and nothing when the answer isn't truncated", async () => {
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([], { truncated: true })))
		const empty = render()
		await flushPromises()
		// one line: no "Decide some, then refresh" note beside a list with nothing to decide
		expect(empty.find("[data-test=queue-truncated]").exists()).toBe(false)
		const line = empty.find('[data-test="queue-empty"]')
		expect(line.exists()).toBe(true)
		expect(line.text()).toBe(QUEUE_TRUNCATED_EMPTY)
		expect(empty.text()).not.toContain(DECIDABLE_EMPTY)
		expect(empty.text()).not.toContain("Decide some")
		empty.unmount()
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([hostItem()], { truncated: false })))
		const full = render()
		await flushPromises()
		expect(full.find("[data-test=queue-truncated]").exists()).toBe(false)
		full.unmount()
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([hostItem()])))
		const missing = render()
		await flushPromises()
		expect(missing.find("[data-test=queue-truncated]").exists()).toBe(false)
	})
})
