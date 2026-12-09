import type { PlaybookNodeRun } from "@/types/playbooks.d"
/**
 * SB-28D on the recovery card: a Shuffle action or workflow block that failed offers "Recent Shuffle notifications for
 * this run", for the run's own customer: inside the card when the card shows (a check is offered), on its own when it
 * doesn't. Never on a datastore block, an ok or interrupted block, a dry run or a run with no customer. Once opened the
 * listing is filtered to the block's run: its execution id, else its workflow.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import NodeCards from "../NodeCards.vue"
import RecoveryCard from "../RecoveryCard.vue"
import { NO_RUN_MATCH_TEXT, WORKFLOW_FALLBACK_NOTE, WORKFLOW_SECTION_LABEL } from "../shuffleNotifications"

const api = vi.hoisted(() => ({ shuffleNotifications: vi.fn() }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

function shuffleRow(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "s1", node_type: "shuffle_action_read", status: "error", summary: "", data: { execution_id: "e-1", steps: [] }, ...over }
}
function ctx(status: Record<string, unknown> | null = { status: "failed", dry_run: false, customer_code: "acme" }) {
	return { deciding: ref(null), runStatus: ref(status) }
}
function render(result: PlaybookNodeRun, c: Record<string, unknown> = ctx()) {
	return mount(RecoveryCard, { props: { nodeId: result.node_id, result, risk: "read" }, global: { provide: { [BuilderKey]: c } } })
}
function note(over: Record<string, unknown>) {
	return { id: "n", title: "t", description: "", severity: "high", read: false, amount: 1, failure_reason: "", truncated: false, ...over }
}

beforeEach(() => {
	api.shuffleNotifications.mockReset()
	api.shuffleNotifications.mockImplementation(async () => ({
		data: {
			success: true,
			notifications: [note({ title: "this run", execution_id: "e-1" }), note({ title: "another run", execution_id: "e-2", workflow_id: "wf-1" })],
			listed: 2,
			more: false,
			unread_count: 2,
			note: ""
		}
	}))
})

describe("where the section shows", () => {
	it("on its own for a failed Shuffle read (no card), for an action and a workflow block", () => {
		for (const node_type of ["shuffle_action_read", "shuffle_action_change", "shuffle_workflow", "shuffle_workflow_read"]) {
			const w = render(shuffleRow({ node_type }))
			expect(w.find(".rb-recovery").exists()).toBe(false)
			expect(w.find("[data-test='recovery-notifications'] [data-test='sn']").exists()).toBe(true)
			expect(w.find("[data-test='sn-toggle']").text()).toContain("Recent Shuffle notifications for this run")
		}
	})

	it("inside the card when the card shows (a check is offered)", () => {
		const w = render(shuffleRow({ node_type: "shuffle_action_write", data: { execution_id: "e-1", may_have_run: true }, can_check_shuffle: true }))
		expect(w.find(".rb-recovery [data-test='sn']").exists()).toBe(true)
		expect(w.find("[data-test='recovery-notifications']").exists()).toBe(false)
	})

	it("never for a datastore block, an ok or interrupted block, a dry run or a run without a customer", () => {
		expect(render(shuffleRow({ node_type: "shuffle_datastore_read" })).find("[data-test='sn']").exists()).toBe(false)
		expect(render(shuffleRow({ status: "ok" })).find("[data-test='sn']").exists()).toBe(false)
		expect(render(shuffleRow({ status: "interrupted", can_settle: true, settle_outcomes: ["skip"] })).find("[data-test='sn']").exists()).toBe(false)
		expect(render(shuffleRow(), ctx({ status: "failed", dry_run: true, customer_code: "acme" })).find("[data-test='sn']").exists()).toBe(false)
		expect(render(shuffleRow(), ctx({ status: "failed", dry_run: false, customer_code: null })).find("[data-test='sn']").exists()).toBe(false)
		expect(render(shuffleRow(), ctx(null)).find("[data-test='sn']").exists()).toBe(false)
		expect(render(shuffleRow({ node_type: "virustotal_ioc" })).find("[data-test='sn']").exists()).toBe(false)
	})

	it("through NodeCards too, and nothing is asked until opened", () => {
		const w = mount(NodeCards, { props: { nodeId: "s1", result: shuffleRow(), risk: "read", untrusted: [], prompt: null }, global: { provide: { [BuilderKey]: ctx() } } })
		expect(w.find("[data-test='sn']").exists()).toBe(true)
		expect(api.shuffleNotifications).not.toHaveBeenCalled()
	})
})

describe("filtered to the block's run", () => {
	it("by execution id, for the run's own customer", async () => {
		const w = render(shuffleRow())
		await w.find("[data-test='sn-toggle']").trigger("click")
		await flushPromises()
		expect(api.shuffleNotifications.mock.calls[0].slice(0, 2)).toEqual(["acme", 50])
		expect(w.findAll("[data-test='sn-title']").map(t => t.text())).toEqual(["this run"])
	})

	it("else by workflow id, worded as the workflow's (another run's notifications are never called this run's)", async () => {
		const w = render(shuffleRow({ data: { workflow_id: "wf-1" } }))
		expect(w.find("[data-test='sn-toggle']").text()).toContain(WORKFLOW_SECTION_LABEL)
		expect(w.find("[data-test='sn-toggle']").text()).not.toContain("this run")
		await w.find("[data-test='sn-toggle']").trigger("click")
		await flushPromises()
		expect(w.findAll("[data-test='sn-title']").map(t => t.text())).toEqual(["another run"])
		expect(w.find("[data-test='sn-workflow-fallback']").text()).toBe(WORKFLOW_FALLBACK_NOTE)
	})

	it("none of this run's: says so", async () => {
		const w = render(shuffleRow({ data: { execution_id: "e-9" } }))
		await w.find("[data-test='sn-toggle']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='sn-empty']").text()).toBe(NO_RUN_MATCH_TEXT)
	})
})
