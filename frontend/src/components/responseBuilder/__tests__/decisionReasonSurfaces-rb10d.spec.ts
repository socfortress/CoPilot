/**
 * RB-10D: a denied or withdrawn block's reason (the decider's own words, stored as the block's `error`) is shown as text
 * wherever the block's outcome is: the run log's "decided" entry, the timeline's note, the canvas card's result line (not
 * the error tone), the result viewer (a "Reason:" line, never the error block) and a sub-playbook's inner row. And an
 * approval card asks its decider's confirm first when it has one.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { RunSnapshot } from "../runLog"
import type { PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import ApprovalCard from "../ApprovalCard.vue"
import PlaybookNode from "../PlaybookNode.vue"
import ResultViewer from "../ResultViewer.vue"
import { diffRun } from "../runLog"
import RunTimeline from "../RunTimeline.vue"
import SubplaybookInner from "../SubplaybookInner.vue"
import { gatherInnerRuns, innerRows, rollupResult } from "../subplaybookRuns"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String, id: String }, setup: () => () => h("span") }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => vi.stubGlobal("ResizeObserver", NoResize))
afterAll(() => vi.unstubAllGlobals())

const RLO = String.fromCharCode(0x202E)
const HOSTILE = `<b>FP</b>${RLO}`

function denied(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "q1",
		node_type: "velociraptor_quarantine",
		status: "denied",
		summary: "Denied",
		error: HOSTILE,
		decided_by: "ana",
		started_at: "2026-11-23T10:00:01Z",
		finished_at: "2026-11-23T10:00:02Z",
		...over
	}
}

function snap(nodes: PlaybookNodeRun[]): RunSnapshot {
	return {
		run_id: "r1",
		status: "completed",
		dry_run: false,
		created_at: "2026-11-23T10:00:00Z",
		completed_at: "2026-11-23T10:00:05Z",
		node_count: nodes.length,
		ok_count: 0,
		entities: {},
		pollTime: 1_700_000_000_000,
		nodes
	}
}

function noRawMarkup(html: string) {
	expect(html).not.toContain("<b>FP</b>")
	expect(html).not.toContain(RLO)
}

describe("the reason wherever a decided block's outcome is shown (RB-10D)", () => {
	it("the run log's decided entry carries it", () => {
		const entry = diffRun(null, snap([denied()]), { pollTime: 1_700_000_000_000 }).find(e => e.event === "decided")
		expect(entry?.text).toBe(`denied by ana · Reason: ${HOSTILE}`)
		const plain = diffRun(null, snap([denied({ status: "withdrawn", error: null })]), { pollTime: 1_700_000_000_000 }).find(e => e.event === "decided")
		expect(plain?.text).toBe("withdrawn by ana")
	})

	it("the timeline's note carries it as text", () => {
		const w = mount(RunTimeline, { props: { nodes: [denied()] } })
		const note = w.find(".rb-tl-note").text()
		expect(note).toContain("Reason: <b>FP</b>")
		expect(note).toContain("U+202E")
		noRawMarkup(w.html())
		const none = mount(RunTimeline, { props: { nodes: [denied({ status: "withdrawn", error: null })] } })
		expect(none.find(".rb-tl-note").text()).not.toContain("Reason")
	})

	it("the canvas card's result line carries it, not in the error tone", () => {
		const def: PlaybookNodeType = {
			type: "velociraptor_quarantine",
			label: "Quarantine host",
			category: "response",
			description: "",
			inputs: [],
			required_scopes: [],
			output_kind: "result",
			risk: "change"
		}
		const w = mount(PlaybookNode, { props: { id: "q1", data: { def, bindings: {}, result: denied() } } })
		const line = w.find(".pb-result")
		expect(line.classes()).not.toContain("pb-result-err")
		expect(line.text()).toContain("Denied · Reason: <b>FP</b>")
		noRawMarkup(w.html())
	})

	it("the result viewer shows a Reason line, never the error block", async () => {
		const w = mount(ResultViewer, { props: { result: denied() as never, nodeId: "q1", label: "q1" }, attachTo: document.body })
		await flushPromises()
		const reason = w.find('[data-test="rv-decision-reason"]')
		expect(reason.text()).toContain("Reason: <b>FP</b>")
		expect(w.find(".rv-err").exists()).toBe(false)
		noRawMarkup(w.html())
		w.unmount()
		const err = mount(ResultViewer, { props: { result: denied({ status: "error", error: "boom" }) as never, nodeId: "q1", label: "q1" }, attachTo: document.body })
		await flushPromises()
		expect(err.find('[data-test="rv-decision-reason"]').exists()).toBe(false)
		expect(err.find(".rv-err").text()).toBe("boom")
		err.unmount()
	})

	it("a sub-playbook's inner row carries it", () => {
		const runs = [denied({ node_id: "sp/q" })]
		const inner = gatherInnerRuns([{ id: "sp", type: "subplaybook" }], runs)
		const entries = inner.get("sp") ?? []
		const c = {
			nodes: ref([{ id: "sp", data: { def: { type: "subplaybook", label: "Sub-playbook" }, result: rollupResult("sp", entries, { live: false }) } }]),
			subplaybookInner: (id: string) => innerRows(inner.get(id) ?? [], { typeLabels: { velociraptor_quarantine: "Quarantine host" }, riskOf: () => "change", names: {} }),
			innerFocusId: ref<string | null>(null),
			approveNode: vi.fn(),
			denyNode: vi.fn(),
			withdrawNode: vi.fn(),
			acknowledgeDrift: vi.fn(),
			approvalNotice: (): ApprovalNotice | null => null,
			onApprovalExpired: vi.fn(),
			deciding: ref(null),
			lastPollAt: ref(Date.now()),
			runStatus: ref(null),
			pollLost: ref(false),
			refreshRun: vi.fn(),
			respondPrompt: vi.fn()
		}
		const w = mount(SubplaybookInner, { props: { blockId: "sp" }, global: { provide: { [BuilderKey]: c } } })
		expect(w.text()).toContain("Denied · Reason: <b>FP</b>")
		noRawMarkup(w.html())
	})
})

describe("approvalCard asks the decider's confirm first (RB-10D)", () => {
	function ctx(over: Record<string, unknown> = {}) {
		return {
			approveNode: vi.fn(),
			denyNode: vi.fn(),
			withdrawNode: vi.fn(),
			acknowledgeDrift: vi.fn(),
			approvalNotice: (): ApprovalNotice | null => null,
			onApprovalExpired: vi.fn(),
			deciding: ref(null),
			lastPollAt: ref(Date.now()),
			runStatus: ref(null),
			pollLost: ref(false),
			refreshRun: vi.fn(),
			...over
		}
	}
	const awaiting: PlaybookNodeRun = {
		node_id: "q1",
		node_type: "velociraptor_quarantine",
		status: "awaiting_approval",
		summary: "",
		approval_expires_in_seconds: 600,
		can_decide: true,
		can_withdraw: true
	}
	function render(c: Record<string, unknown>) {
		return mount(ApprovalCard, { props: { nodeId: "q1", result: awaiting, risk: "change", untrusted: [] }, global: { provide: { [BuilderKey]: c } } })
	}
	function button(w: ReturnType<typeof render>, text: string) {
		return w.findAll("button").find(b => b.text().trim() === text)
	}

	it("with confirmDecision, every button asks it and never decides directly", async () => {
		const confirmDecision = vi.fn()
		const c = ctx({ confirmDecision })
		const w = render(c)
		await button(w, "Approve & run")?.trigger("click")
		await button(w, "Deny")?.trigger("click")
		await button(w, "Withdraw")?.trigger("click")
		expect(confirmDecision.mock.calls).toEqual([
			["q1", "approve"],
			["q1", "deny"],
			["q1", "withdraw"]
		])
		expect(c.approveNode).not.toHaveBeenCalled()
		expect(c.denyNode).not.toHaveBeenCalled()
		expect(c.withdrawNode).not.toHaveBeenCalled()
	})

	it("without it, the decider decides at once (as before)", async () => {
		const c = ctx()
		const w = render(c)
		await button(w, "Deny")?.trigger("click")
		expect(c.denyNode).toHaveBeenCalledWith("q1")
	})
})
