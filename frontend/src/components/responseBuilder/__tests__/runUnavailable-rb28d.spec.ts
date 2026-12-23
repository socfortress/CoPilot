/**
 * RB-28D: since RB-28 a run can become invisible to the analyst while it is open (their customers or alert tags
 * changed, or they only shared the launcher's name): its read answers 404. Pure: only a 404 is "gone" (a network error
 * or a 5xx is retried), and the notice shows the server's text (message first, then detail) before the fixed sentence.
 * Components: the notice renders its lines as text; the waiting and interrupted banners, the block's decision card
 * (BlockDecisions, under the block's row in the Run pane), a sub-playbook's inner cards and Cancel run all go while it
 * is set.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, reactive, ref, unref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockDecisions from "../BlockDecisions.vue"
import DebuggerPanel from "../DebuggerPanel.vue"
import RunRecoveryBanner from "../RunRecoveryBanner.vue"
import { RUN_UNAVAILABLE_TEXT, runUnavailableNotice } from "../runState"
import RunUnavailableNotice from "../RunUnavailableNotice.vue"
import RunWaitingBanner from "../RunWaitingBanner.vue"
import SubplaybookInner from "../SubplaybookInner.vue"
import { gatherInnerRuns, innerRows, rollupResult } from "../subplaybookRuns"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

function refusal(status: number | undefined, data?: unknown) {
	return Object.assign(new Error("refused"), status === undefined ? {} : { response: { status, data } })
}
const NOTICE = { runId: "r1", lines: ["Run not found", RUN_UNAVAILABLE_TEXT] }

describe("runUnavailableNotice (pure)", () => {
	it("is null for anything but a 404: a network error, a 5xx, a 403 or a 409 is retried as before", () => {
		expect(runUnavailableNotice(new Error("Network Error"), "r1")).toBeNull()
		expect(runUnavailableNotice(null, "r1")).toBeNull()
		for (const status of [500, 502, 403, 409, 400]) expect(runUnavailableNotice(refusal(status, { message: "Run not found" }), "r1")).toBeNull()
	})

	it("a 404 gives the server's message first, then the fixed sentence", () => {
		expect(runUnavailableNotice(refusal(404, { success: false, message: "Run not found" }), "r1")).toEqual(NOTICE)
	})

	it("message wins over detail; detail is used when message is missing", () => {
		expect(runUnavailableNotice(refusal(404, { message: "From message", detail: "From detail" }), "r1")?.lines).toEqual(["From message", RUN_UNAVAILABLE_TEXT])
		expect(runUnavailableNotice(refusal(404, { detail: "  From detail  " }), "r1")?.lines).toEqual(["From detail", RUN_UNAVAILABLE_TEXT])
		expect(runUnavailableNotice(refusal(404, { message: "   ", detail: "From detail" }), "r1")?.lines).toEqual(["From detail", RUN_UNAVAILABLE_TEXT])
	})

	it("only the fixed sentence for no text, blank text, non-string text, or the sentence itself", () => {
		for (const data of [undefined, null, "Not Found", {}, { message: "" }, { message: "  " }, { message: 404, detail: ["x"] }, { message: RUN_UNAVAILABLE_TEXT }]) {
			expect(runUnavailableNotice(refusal(404, data), "r9")).toEqual({ runId: "r9", lines: [RUN_UNAVAILABLE_TEXT] })
		}
	})

	it("the fixed sentence is the one the item names", () => {
		expect(RUN_UNAVAILABLE_TEXT).toBe("This run is no longer available to you.")
	})
})

function mountWith(component: Parameters<typeof mount>[0], c: Record<string, unknown>, props: Record<string, unknown> = {}) {
	return mount(component, { props, global: { provide: { [BuilderKey]: c } } })
}

describe("runUnavailableNotice component", () => {
	it("renders nothing from a context without the notice, or with none set", () => {
		expect(mountWith(RunUnavailableNotice, {}).find("[data-testid=rb-run-unavailable]").exists()).toBe(false)
		expect(mountWith(RunUnavailableNotice, { runUnavailableNotice: ref(null) }).find("[data-testid=rb-run-unavailable]").exists()).toBe(false)
	})

	it("shows every line as text, the server's first, never truncated", () => {
		const w = mountWith(RunUnavailableNotice, { runUnavailableNotice: ref(NOTICE) })
		expect(w.find("[data-testid=rb-run-unavailable]").exists()).toBe(true)
		expect(w.findAll(".rb-unavail-line").map(l => l.text())).toEqual(["Run not found", RUN_UNAVAILABLE_TEXT])
		expect(w.html()).not.toMatch(/line-clamp|ellipsis/)
		expect(w.text()).not.toContain("…")
	})

	it("untrusted server text is shown as text: no markup is created, hidden characters are made visible", () => {
		const w = mountWith(RunUnavailableNotice, { runUnavailableNotice: ref({ runId: "r1", lines: ["<img src=x onerror=alert(1)>‮gnp.exe", RUN_UNAVAILABLE_TEXT] }) })
		expect(w.find("img").exists()).toBe(false)
		expect(w.text()).toContain("<img src=x onerror=alert(1)>")
		expect(w.text()).toContain("⟨U+202E⟩gnp.exe")
		expect(w.text()).not.toContain("‮")
	})

	it("only the live copy is a status region, and it is there before its text, so it is announced once", async () => {
		const notice = ref<typeof NOTICE | null>(null)
		const live = mountWith(RunUnavailableNotice, { runUnavailableNotice: notice }, { live: true })
		const region = live.find("[data-testid=rb-run-unavailable-live]")
		expect(region.exists()).toBe(true)
		expect(region.attributes("role")).toBe("status")
		expect(region.find("[data-testid=rb-run-unavailable]").exists()).toBe(false)
		notice.value = NOTICE
		await flushPromises()
		const same = live.find("[data-testid=rb-run-unavailable-live]")
		expect(same.element).toBe(region.element)
		expect(same.find("[data-testid=rb-run-unavailable]").text()).toContain(RUN_UNAVAILABLE_TEXT)
		expect(live.findAll("[role=status]")).toHaveLength(1)

		// the copies inside panes carry no live role at all
		for (const props of [{}, { compact: true }]) {
			const w = mountWith(RunUnavailableNotice, { runUnavailableNotice: ref(NOTICE) }, props)
			expect(w.find("[data-testid=rb-run-unavailable]").exists()).toBe(true)
			expect(w.findAll("[role]")).toHaveLength(0)
			expect(w.find("[data-testid=rb-run-unavailable-live]").exists()).toBe(false)
		}
	})

	it("the compact variant (inside a pane) carries its own class", () => {
		const w = mountWith(RunUnavailableNotice, { runUnavailableNotice: ref(NOTICE) }, { compact: true })
		expect(w.find(".rb-unavail--compact").exists()).toBe(true)
	})
})

const awaiting = { run_id: "r1", status: "awaiting_approval", nodes: [{ node_id: "q1", node_type: "velociraptor_quarantine", status: "awaiting_approval" }] }
const interrupted = { run_id: "r1", status: "interrupted", interrupted_by: "restart", can_resume: true, nodes: [] }

describe("the run's banners while it is gone", () => {
	it("the waiting banner (and its timer's Refresh) is not shown for a gone run", () => {
		const base = { runId: ref("r1"), runStatus: ref(awaiting), deciding: ref(null), lastPollAt: ref(Date.now()), refreshRun: vi.fn() }
		expect(mountWith(RunWaitingBanner, base).find("[data-testid=rb-run-waiting]").exists()).toBe(true)
		const gone = mountWith(RunWaitingBanner, { ...base, runUnavailableNotice: ref(NOTICE) })
		expect(gone.find("[data-testid=rb-run-waiting]").exists()).toBe(false)
		expect(gone.find("[data-testid=rb-run-waiting-refresh]").exists()).toBe(false)
	})

	it("the interrupted banner offers no Resume or Check again for a gone run", () => {
		const base = { runId: ref("r1"), runStatus: ref(interrupted), deciding: ref(null), resumeRun: vi.fn(), refreshRun: vi.fn(), selectLogBlock: vi.fn(), runBlockLabel: (id: string) => id }
		expect(mountWith(RunRecoveryBanner, base).find(".rb-recover-banner").exists()).toBe(true)
		const gone = mountWith(RunRecoveryBanner, { ...base, runUnavailableNotice: ref(NOTICE) })
		expect(gone.find(".rb-recover-banner").exists()).toBe(false)
		expect(gone.findAll("button")).toHaveLength(0)
	})
})

// BlockDecisions over the stub the approval spec uses (BlockConfig.approval.spec.ts): a change block awaiting approval.
function changeNode() {
	return {
		id: "q1",
		data: {
			def: { label: "Quarantine host", description: "Isolate the endpoint", risk: "change", type: "velociraptor_quarantine", inputs: [] },
			bindings: {},
			params: {},
			result: { status: "awaiting_approval", can_decide: true, can_withdraw: false, data: { untrusted_inputs: { hostname: "host_details_1" } } }
		}
	}
}
function blockStub(over: Record<string, unknown> = {}) {
	const node = ref(changeNode())
	return {
		selectedNode: node,
		selectedId: ref<string | null>("q1"),
		duplicateNode: vi.fn(),
		removeNode: vi.fn(),
		untrustedInputs: () => [],
		approvingId: ref<string | null>(null),
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: () => null,
		onApprovalExpired: vi.fn(),
		deciding: ref(null),
		lastPollAt: ref(Date.now()),
		promptQuestion: () => "",
		promptOptions: () => [],
		respondingId: ref<string | null>(null),
		respondPrompt: vi.fn(),
		blockNameError: () => "",
		setBlockName: vi.fn(),
		useAutoName: vi.fn(),
		setBlockNotes: vi.fn(),
		BLOCK_NOTES_MAX: 500,
		nodes: computed(() => [node.value]),
		edges: ref([]),
		customerCode: ref(""),
		runStatus: ref(null),
		cat: { model: ref({ apps: [], entries: [], byKey: new Map() }) },
		blockRef: (id: string) => id,
		currentArtifact: () => "",
		currentAction: () => "",
		selectedActionDesc: () => "",
		selectedActionParams: () => [],
		selectedArtifactParams: () => [],
		onSelectArtifact: vi.fn(),
		onSelectAction: vi.fn(),
		paramValue: () => "",
		setParam: vi.fn(),
		setActionParam: vi.fn(),
		actionsUnavailableText: ref(""),
		actionCatalog: ref([]),
		actionCatalogLoading: ref(false),
		isSubplaybookInput: () => false,
		playbookOptionsLoading: ref(false),
		currentSubplaybook: () => "",
		subplaybookOptions: ref([]),
		onSelectSubplaybook: vi.fn(),
		subplaybookLabel: () => "",
		foreachNodeOptions: () => [],
		setForeachNode: vi.fn(),
		foreachText: () => "",
		setForeachPath: vi.fn(),
		outgoingEdges: () => [],
		setEdgeBranch: vi.fn(),
		EDGE_BRANCH_OPTIONS: [],
		removeEdgeById: vi.fn(),
		...over
	} as Record<string, unknown>
}

/** The block's decisions in a run (the Run pane mounts them under the block's timeline row): the context's block. */
function mountDecisions(c: Record<string, unknown>) {
	return mountWith(BlockDecisions, c, { node: unref(c.selectedNode) })
}

describe("blockDecisions while the run is gone", () => {
	it("shows the approval card normally, and the compact notice instead of it once the run is gone", () => {
		const live = mountDecisions(blockStub())
		expect(live.text()).toContain("Approve & run")
		expect(live.find("[data-testid=rb-run-unavailable]").exists()).toBe(false)

		const gone = mountDecisions(blockStub({ runUnavailableNotice: ref(NOTICE) }))
		expect(gone.text()).not.toContain("Approve & run")
		expect(gone.findAll("button").some(b => b.text().trim() === "Deny")).toBe(false)
		const notice = gone.find("[data-testid=rb-run-unavailable]")
		expect(notice.exists()).toBe(true)
		expect(notice.classes()).toContain("rb-unavail--compact")
		expect(notice.text()).toContain(RUN_UNAVAILABLE_TEXT)
	})

	for (const [status, extra, controls] of [
		["awaiting_prompt", {}, ["Contain", "Leave it"]],
		["interrupted", { can_settle: true, settle_outcomes: ["rerun", "skip"], data: { may_have_run: true, restarted: true } }, ["Skip"]]
	] as const) {
		it(`a block ${status}: its card (${controls.join(", ")}) goes, and the compact notice says why`, () => {
			const make = () => {
				const node = changeNode()
				return { ...node, data: { ...node.data, result: { status, can_decide: false, can_withdraw: false, data: null, ...extra } } }
			}
			const prompt = { promptQuestion: () => "Contain the host?", promptOptions: () => ["Contain", "Leave it"], settleBlock: vi.fn() }
			const labels = (w: ReturnType<typeof mountWith>) => w.findAll("button").map(b => b.text().trim())
			const live = mountDecisions(blockStub({ selectedNode: ref(make()), ...prompt }))
			for (const c of controls) expect(labels(live)).toContain(c)
			expect(live.find("[data-testid=rb-run-unavailable]").exists()).toBe(false)

			const gone = mountDecisions(blockStub({ selectedNode: ref(make()), ...prompt, runUnavailableNotice: ref(NOTICE) }))
			for (const c of controls) expect(labels(gone)).not.toContain(c)
			expect(labels(gone).some(l => l.startsWith("Re-run"))).toBe(false)
			expect(gone.find(".rb-prompt").exists()).toBe(false)
			expect(gone.find(".rb-recovery").exists()).toBe(false)
			expect(gone.find("[data-testid=rb-run-unavailable]").text()).toContain(RUN_UNAVAILABLE_TEXT)
		})
	}

	it("a sub-playbook block (its result a rollup of its inner blocks) shows the notice too, and no inner card", () => {
		const sub = subCtx({ runUnavailableNotice: ref(NOTICE) })
		const rolled = sub.nodes.value[0]
		const block = { ...rolled, data: { ...rolled.data, def: { ...rolled.data.def, description: "", risk: "read", inputs: [] }, bindings: {}, params: {} } }
		const w = mountDecisions(blockStub({ ...sub, selectedNode: ref(block), selectedId: ref("sp"), nodes: computed(() => [block]) }))
		expect(w.find(".rb-inner-row[data-node-id=\"sp/q\"]").exists()).toBe(true)
		expect(w.text()).not.toContain("Approve & run")
		expect(w.find("[data-testid=rb-run-unavailable]").text()).toContain(RUN_UNAVAILABLE_TEXT)
	})

	it("a block with no result of this run shows no notice", () => {
		const node = changeNode()
		const plain = { ...node, data: { ...node.data, result: null } }
		const w = mountDecisions(blockStub({ selectedNode: ref(plain), runUnavailableNotice: ref(NOTICE) }))
		expect(w.find("[data-testid=rb-run-unavailable]").exists()).toBe(false)
		expect(w.find(".rb-decisions").exists()).toBe(false)
	})
})

// SubplaybookInner over the stub its own spec uses (SubplaybookInner.spec.ts): an inner change awaiting approval.
function subCtx(over: Record<string, unknown> = {}) {
	const runs: PlaybookNodeRun[] = [
		{ node_id: "sp/q", node_type: "velociraptor_quarantine", status: "awaiting_approval", summary: "", can_decide: true, approval_expires_in_seconds: 600 }
	]
	const inner = gatherInnerRuns([{ id: "sp", type: "subplaybook" }], runs)
	const block = { id: "sp", data: { def: { type: "subplaybook", label: "Sub-playbook" }, result: rollupResult("sp", inner.get("sp") ?? [], { live: false }) } }
	return {
		nodes: ref([block]),
		subplaybookInner: (id: string) => innerRows(inner.get(id) ?? [], { typeLabels: { velociraptor_quarantine: "Quarantine host" }, riskOf: () => "change", names: {} }),
		innerFocusId: ref<string | null>(null),
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: () => null,
		onApprovalExpired: vi.fn(),
		deciding: ref(null),
		lastPollAt: ref(Date.now()),
		runStatus: ref(null),
		pollLost: ref(false),
		refreshRun: vi.fn(),
		respondPrompt: vi.fn(),
		...over
	}
}

describe("subplaybookInner while the run is gone", () => {
	it("an inner row keeps its line but shows no decision card", () => {
		const live = mountWith(SubplaybookInner, subCtx(), { blockId: "sp" })
		expect(live.text()).toContain("Approve & run")
		const gone = mountWith(SubplaybookInner, subCtx({ runUnavailableNotice: ref(NOTICE) }), { blockId: "sp" })
		expect(gone.find(".rb-inner-row[data-node-id=\"sp/q\"]").exists()).toBe(true)
		expect(gone.text()).not.toContain("Approve & run")
		expect(gone.findAll("button").some(b => b.text().trim() === "Deny")).toBe(false)
	})
})

function dbgCtx(over: Record<string, unknown> = {}) {
	return {
		runId: ref("r1"),
		runStatus: ref({ run_id: "r1", status: "awaiting_approval", dry_run: false }),
		runNodes: ref([]),
		nodeLabels: ref({}),
		typeLabels: ref({}),
		selectedId: ref(null),
		nodes: ref([]),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref(null),
		runLog: ref([]),
		replayRunId: ref(null),
		replayFrom: ref(null),
		replayWiring: ref(true),
		history: ref([]),
		loadHistory: vi.fn(() => Promise.resolve()),
		openRun: vi.fn(),
		launch: vi.fn(),
		testAgainstAlert: vi.fn(),
		selectLogBlock: vi.fn(),
		editAsNewPlaybook: vi.fn(),
		canCancelRun: ref(false),
		cancelRun: vi.fn(),
		deciding: ref(null),
		...over
	}
}

describe("debuggerPanel while the run is gone", () => {
	it("says the run is no longer available, in the run header, and offers no Cancel run", async () => {
		const w = mount(DebuggerPanel, { props: { variant: "debugger" }, global: { provide: { [BuilderKey]: dbgCtx({ runUnavailableNotice: ref(NOTICE) }) } }, attachTo: document.body })
		await flushPromises()
		const notice = w.find("[data-test=dbg-run-unavailable]")
		expect(notice.exists()).toBe(true)
		expect(notice.text()).toContain("Run not found")
		expect(notice.text()).toContain(RUN_UNAVAILABLE_TEXT)
		expect(w.findAll("button").some(b => b.text().trim() === "Cancel run")).toBe(false)
		w.unmount()
	})

	it("the Run pane's half (variant 'run') says it too, above the run's controls, and offers no Cancel run", async () => {
		const w = mount(DebuggerPanel, { props: { variant: "run" }, global: { provide: { [BuilderKey]: dbgCtx({ runUnavailableNotice: ref(NOTICE) }) } }, attachTo: document.body })
		await flushPromises()
		const notice = w.find("[data-test=dbg-run-unavailable]")
		expect(notice.exists()).toBe(true)
		expect(notice.text()).toContain("Run not found")
		expect(notice.text()).toContain(RUN_UNAVAILABLE_TEXT)
		expect(w.find("[data-test=cancel-run]").exists()).toBe(false)
		w.unmount()
	})

	it("shows nothing of it for a run that is still readable", async () => {
		const w = mount(DebuggerPanel, { props: { variant: "debugger" }, global: { provide: { [BuilderKey]: dbgCtx({ runUnavailableNotice: ref(null) }) } }, attachTo: document.body })
		await flushPromises()
		expect(w.find("[data-test=dbg-run-unavailable]").exists()).toBe(false)
		w.unmount()
	})
})
