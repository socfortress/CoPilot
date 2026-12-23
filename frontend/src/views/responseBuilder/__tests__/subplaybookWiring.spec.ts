/**
 * D24, the builder's own wiring of a sub-playbook's inner run state (createBuilder, the API mocked): the block takes a
 * rollup of its namespaced inner rows (`sub/ask`…, R10), an inner prompt is answered from the block through the same
 * respond path as a top-level one (`respondNode(run, "sub/ask", …)`, which the API wrapper percent-encodes) and the
 * parent continues without a reload; a gate before the sub-playbook keeps it pending, never skipped; an inner change's
 * critical-asset refusal names its host; a log or timeline click on an inner block selects its sub-playbook block;
 * a sub-playbook that expanded to nothing settles empty.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { FlowNode } from "../useBuilder"
import type { PlaybookGraph, PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { createBuilder } from "../useBuilder"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	libraryItem: vi.fn(),
	validateGraph: vi.fn(),
	run: vi.fn(),
	runStatus: vi.fn(),
	runHistory: vi.fn(),
	approveNode: vi.fn(),
	denyNode: vi.fn(),
	respondNode: vi.fn(),
	withdrawNode: vi.fn(),
	updateLibrary: vi.fn(),
	saveLibrary: vi.fn(),
	alertContext: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", canRespond: true, isAdmin: true, $onAction: () => () => {} }) }))
// D36: the builder reads the global customer filter and the caller's customers for the save scope.
vi.mock("@/composables/useGlobalCustomerFilter", () => ({ useGlobalCustomerFilter: () => ({ globalCustomerCodes: { value: [] } }) }))
vi.mock("@/composables/useCustomerOptions", () => ({
	useCustomerOptions: () => ({ options: { value: [] }, loading: { value: false }, load: () => Promise.resolve(), reload: () => Promise.resolve() })
}))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useMessage: () => ui.message,
	useDialog: () => ui.dialog
}))
vi.mock("vue-router", async () => {
	const { reactive: r } = await import("vue")
	const route = r({ query: {} as Record<string, unknown>, params: {}, path: "/response-builder", name: "ResponseBuilder", hash: "" })
	return {
		useRoute: () => route,
		useRouter: () => ({ replace: vi.fn(async () => {}), push: vi.fn(async () => {}) }),
		onBeforeRouteLeave: () => {}
	}
})

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

type Builder = ReturnType<typeof createBuilder>
interface StatusAnswer { data: PlaybookRunStatusResponse }
let wrapper: VueWrapper | null = null

async function makeBuilder(): Promise<Builder> {
	const holder: { b?: Builder } = {}
	const Host = defineComponent({
		setup() {
			holder.b = createBuilder({ bodyRef: ref(null) })
			return () => h("div")
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	if (!holder.b) throw new Error("the builder did not mount")
	return holder.b
}

/** Let every pending promise settle (no timers involved). */
async function settle() {
	for (let i = 0; i < 20; i++) await Promise.resolve()
}

function block(b: Builder, id: string, type: string, name: string, bindings: FlowNode["data"]["bindings"] = {}): FlowNode {
	const def = b.nodeTypes.value.find(t => t.type === type)
	if (!def) throw new Error(`no node type ${type} in the fixture`)
	return { id, type: "playbook", position: { x: 0, y: 0 }, data: { def, bindings, result: null, params: {}, foreach: null, name, nameCustom: true } }
}

/** The canvas: a sub-playbook block (prompt-gated containment) wired to a Format block after it. */
function loadCanvas(b: Builder, before: FlowNode[] = []) {
	b.nodes.value = [...before, block(b, "sub", "subplaybook", "enrich_ip", { playbook: "template:prompt-gated-containment" }), block(b, "tail", "format", "tail_1")]
	b.edges.value = [...before.map((n, i) => ({ id: `g${i}`, source: n.id, target: "sub" })), { id: "e1", source: "sub", target: "tail" }]
}

/** The run's expanded graph (expand.py's shape: namespaced ids, the exit join bridging to the parent's downstream). */
const GRAPH: PlaybookGraph = {
	nodes: [
		{ id: "sub/ask", type: "prompt", inputs: {} },
		{ id: "sub/dec", type: "decision", inputs: { value: { node: "sub/ask", path: "answer" } } },
		{ id: "sub/q", type: "velociraptor_quarantine", inputs: {} },
		{ id: "sub/note", type: "alert_comment", inputs: {} },
		{ id: "sub/__exit", type: "join", inputs: {} },
		{ id: "tail", type: "format", inputs: {} }
	],
	edges: [
		{ source: "sub/ask", target: "sub/dec" },
		{ source: "sub/dec", target: "sub/q", branch: "true" },
		{ source: "sub/ask", target: "sub/note" },
		{ source: "sub/q", target: "sub/__exit" },
		{ source: "sub/note", target: "sub/__exit" },
		{ source: "sub/__exit", target: "tail" }
	]
}

function nr(node_id: string, node_type: string, status: PlaybookNodeRun["status"], over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id, node_type, status, summary: "", ...over }
}
function rows(s: { ask: PlaybookNodeRun["status"]; dec: PlaybookNodeRun["status"]; q: PlaybookNodeRun["status"]; note: PlaybookNodeRun["status"]; exit: PlaybookNodeRun["status"]; tail: PlaybookNodeRun["status"] }, ask: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun[] {
	return [
		nr("sub/ask", "prompt", s.ask, ask),
		nr("sub/dec", "decision", s.dec),
		nr("sub/q", "velociraptor_quarantine", s.q),
		nr("sub/note", "alert_comment", s.note),
		nr("sub/__exit", "join", s.exit, { name: null }),
		nr("tail", "format", s.tail)
	]
}
function run(id: string, status: PlaybookRunStatusResponse["status"], nodes: PlaybookNodeRun[], over: Partial<PlaybookRunStatusResponse> = {}): PlaybookRunStatusResponse {
	return {
		success: true,
		run_id: id,
		status,
		dry_run: false,
		mode: "live",
		simulated: false,
		node_count: nodes.length,
		ok_count: nodes.filter(n => n.status === "ok").length,
		nodes,
		graph: GRAPH,
		created_at: "2026-11-23T10:00:00Z",
		...over
	}
}
const ASK_DATA = { data: { question: "Contain this host?", options: ["Quarantine", "Skip"] } }

const answers = new Map<string, (() => Promise<StatusAnswer>)[]>()
function answer(id: string, st: PlaybookRunStatusResponse) {
	const list = answers.get(id) ?? []
	list.push(() => Promise.resolve({ data: st }))
	answers.set(id, list)
}
function refusal(status: number, data: Record<string, unknown>) {
	return Object.assign(new Error("refused"), { response: { status, data, headers: {} } })
}
function canvas(b: Builder, id: string): PlaybookNodeRun | null {
	return b.nodes.value.find(n => n.id === id)?.data.result ?? null
}

beforeEach(() => {
	localStorage.clear()
	answers.clear()
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runHistory.mockImplementation(async () => ({ data: { success: true, message: "", runs: [] } }))
	api.run.mockImplementation(async () => ({ data: { success: true, message: "", run_id: "r1", status: "running", node_count: 2, dry_run: false } }))
	api.runStatus.mockImplementation((id: string) => {
		const next = answers.get(id)?.shift()
		return next ? next() : new Promise(() => {})
	})
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	vi.useRealTimers()
})

describe("an inner prompt (D24)", () => {
	it("the block awaits with k/n inner, the answer goes to the inner id, and the parent continues without a reload", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] })
		answer("r1", run("r1", "running", rows({ ask: "running", dec: "pending", q: "pending", note: "pending", exit: "pending", tail: "pending" }), { in_flight: 1 }))
		answer("r1", run("r1", "awaiting_approval", rows({ ask: "awaiting_prompt", dec: "skipped", q: "skipped", note: "skipped", exit: "skipped", tail: "skipped" }, ASK_DATA)))
		await b.launch(false)
		await settle()

		// first read: the sub-playbook is under way; the run's progress counts its expanded blocks, the exit left out
		expect(b.runProgress.value?.total).toBe(5)
		expect(canvas(b, "sub")?.status).toBe("running")

		await vi.advanceTimersByTimeAsync(800)
		const sub = canvas(b, "sub")
		expect(sub?.status).toBe("awaiting_prompt")
		expect(sub?.summary).toBe("0/5 inner")
		expect(sub?.inner_rollup).toEqual({ settled: 0, total: 5 })
		// behind the open prompt nothing is decided: not started, though the server's row says skipped for now
		expect(canvas(b, "tail")?.status).toBe("pending")
		expect(b.runStatus.value?.nodes.find(n => n.node_id === "tail")?.status).toBe("skipped")
		const inner = b.subplaybookInner("sub")
		expect(inner[0].nodeId).toBe("sub/ask")
		expect(inner[0].prompt).toEqual({ question: "Contain this host?", options: ["Quarantine", "Skip"] })
		expect(inner.some(r => r.nodeId === "sub/__exit")).toBe(false)
		// the prompt read straight from the run row, so the block's own (rolled-up) result never answers
		expect(b.promptOptions(b.nodes.value[0])).toEqual([])

		api.respondNode.mockResolvedValue({
			data: run("r1", "running", rows({ ask: "ok", dec: "running", q: "pending", note: "pending", exit: "pending", tail: "pending" }), { in_flight: 1 })
		})
		await b.respondPrompt("sub/ask", "Skip")
		expect(api.respondNode).toHaveBeenCalledWith("r1", "sub/ask", "Skip")
		expect(canvas(b, "sub")?.status).toBe("running")

		answer("r1", run("r1", "completed", rows({ ask: "ok", dec: "ok", q: "skipped", note: "error", exit: "ok", tail: "ok" })))
		await vi.advanceTimersByTimeAsync(800)
		expect(canvas(b, "sub")?.status).toBe("error")
		expect(canvas(b, "sub")?.summary).toBe("5/5 inner")
		expect(canvas(b, "tail")?.status).toBe("ok")
		expect(b.running.value).toBe(false)
		expect(api.libraryItem).not.toHaveBeenCalled()
		expect(b.nodes.value.map(n => n.id)).toEqual(["sub", "tail"])
	})

	it("a gate before the sub-playbook keeps it pending, never skipped", async () => {
		const b = await makeBuilder()
		loadCanvas(b, [block(b, "gate", "prompt", "gate_1")])
		const graph: PlaybookGraph = { nodes: [{ id: "gate", type: "prompt", inputs: {} }, ...GRAPH.nodes], edges: [{ source: "gate", target: "sub/ask" }, ...GRAPH.edges] }
		answer(
			"r1",
			run("r1", "awaiting_approval", [nr("gate", "prompt", "awaiting_prompt"), ...rows({ ask: "skipped", dec: "skipped", q: "skipped", note: "skipped", exit: "skipped", tail: "skipped" })], { graph })
		)
		await b.launch(false)
		await settle()
		expect(canvas(b, "gate")?.status).toBe("awaiting_prompt")
		expect(canvas(b, "sub")?.status).toBe("pending")
		expect(canvas(b, "sub")?.summary).toBe("0/5 inner")
	})

	it("the Debugger log shows the inner block that awaits, never a made-up row for the block", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		answer("r1", run("r1", "awaiting_approval", rows({ ask: "awaiting_prompt", dec: "skipped", q: "skipped", note: "skipped", exit: "skipped", tail: "skipped" }, ASK_DATA)))
		await b.launch(false)
		await settle()
		const ids = b.runLog.value.map(e => e.nodeId)
		expect(ids).toContain("sub/ask")
		expect(ids).not.toContain("sub")
		expect(ids).not.toContain("sub/__exit")
	})
})

describe("an inner change (D24)", () => {
	it("a critical-asset refusal on an inner change asks for its host", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		answer(
			"r1",
			run("r1", "awaiting_approval", [
				nr("sub/ask", "prompt", "ok"),
				nr("sub/dec", "decision", "ok"),
				nr("sub/q", "velociraptor_quarantine", "awaiting_approval", { can_decide: true, data: { pending_inputs: { hostname: "dc01" } } }),
				nr("sub/note", "alert_comment", "ok"),
				nr("sub/__exit", "join", "skipped"),
				nr("tail", "format", "skipped")
			])
		)
		await b.launch(false)
		await settle()
		expect(canvas(b, "sub")?.status).toBe("awaiting_approval")
		const [row] = b.subplaybookInner("sub")
		expect(row).toMatchObject({ nodeId: "sub/q", hasCard: true, risk: "change" })
		api.approveNode.mockRejectedValueOnce(refusal(409, { success: false, message: "'dc01' is a critical asset — re-type the hostname to confirm this change action before it runs." }))
		await b.approveNode("sub/q")
		await settle()
		expect(api.approveNode.mock.calls[0][1]).toBe("sub/q")
		expect(b.criticalConfirm.value?.host).toBe("dc01")
	})
})

describe("selection and settling (D24)", () => {
	it("a log click on an inner block selects its sub-playbook block and focuses that row", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		answer("r1", run("r1", "awaiting_approval", rows({ ask: "awaiting_prompt", dec: "skipped", q: "skipped", note: "skipped", exit: "skipped", tail: "skipped" }, ASK_DATA)))
		await b.launch(false)
		await settle()
		b.selectLogBlock("sub/ask")
		await settle()
		expect(b.selectedId.value).toBe("sub")
		expect(b.innerFocusId.value).toBe("sub/ask")
		b.selectLogBlock("tail")
		await settle()
		expect(b.selectedId.value).toBe("tail")
		expect(b.innerFocusId.value).toBeNull()
		// selecting another block by hand drops the focus too
		b.selectLogBlock("sub/ask")
		await settle()
		b.selectedId.value = "tail"
		await settle()
		expect(b.innerFocusId.value).toBeNull()
	})

	it("a sub-playbook that expanded to nothing settles empty, 0/0 inner", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		answer("r1", run("r1", "completed", [nr("tail", "format", "ok")], { graph: { nodes: [{ id: "tail", type: "format", inputs: {} }], edges: [] } }))
		await b.launch(false)
		await settle()
		expect(canvas(b, "sub")?.status).toBe("empty")
		expect(canvas(b, "sub")?.summary).toBe("0/0 inner")
	})

	it("the Data pane's run order places the sub-playbook block where its inner blocks ran", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		answer("r1", run("r1", "completed", rows({ ask: "ok", dec: "ok", q: "skipped", note: "ok", exit: "ok", tail: "ok" })))
		await b.launch(false)
		await settle()
		expect(b.runOrderIds.value).toEqual(["sub", "tail"])
	})
})

describe("review fixes (D24)", () => {
	it("right after an inner prompt is answered, the block is under way, never OK, until the resume runs", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		answer("r1", run("r1", "awaiting_approval", rows({ ask: "awaiting_prompt", dec: "skipped", q: "skipped", note: "skipped", exit: "skipped", tail: "skipped" }, ASK_DATA)))
		await b.launch(false)
		await settle()
		expect(canvas(b, "sub")?.status).toBe("awaiting_prompt")
		// decide_respond's real answer: the prompt saved ok, the run running, every block after it still 'skipped'
		api.respondNode.mockResolvedValue({
			data: run("r1", "running", rows({ ask: "ok", dec: "skipped", q: "skipped", note: "skipped", exit: "skipped", tail: "skipped" }, { finished_at: "2026-11-23T10:00:05Z" }), {
				in_flight: 0
			})
		})
		await b.respondPrompt("sub/ask", "Skip")
		const sub = canvas(b, "sub")
		expect(sub?.status).toBe("running")
		expect(sub?.inner_rollup).toEqual({ settled: 1, total: 5 })
		expect(sub?.summary).toBe("1/5 inner")
		expect(sub?.finished_at).toBeNull()
		// the inner rows still to run read as not started, not skipped
		expect(b.runNodes.value.filter(r => r.status === "pending").map(r => r.node_id)).toEqual(expect.arrayContaining(["sub/dec", "sub/q", "sub/note"]))
		expect(b.runNodes.value.some(r => r.status === "skipped")).toBe(false)
	})

	it("the run's rows follow its flow, whatever order the server lists them in", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		const listed = rows({ ask: "awaiting_prompt", dec: "skipped", q: "skipped", note: "skipped", exit: "skipped", tail: "skipped" }, ASK_DATA).reverse()
		answer("r1", run("r1", "awaiting_approval", listed))
		await b.launch(false)
		await settle()
		const at = b.runNodes.value.map(r => r.node_id)
		expect(at[0]).toBe("sub/ask")
		expect(at.indexOf("sub/dec")).toBeLessThan(at.indexOf("sub/q"))
		expect(at.at(-1)).toBe("tail")
		// the Data pane's stepping reads the same order
		expect(b.runOrderIds.value).toEqual(["sub", "tail"])
	})

	it("an error rollup names the inner block that failed", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		answer("r1", run("r1", "completed", rows({ ask: "ok", dec: "ok", q: "skipped", note: "error", exit: "ok", tail: "ok" })))
		await b.launch(false)
		await settle()
		const sub = canvas(b, "sub")
		expect(sub?.status).toBe("error")
		expect(sub?.error).toMatch(/^1 inner block failed: \S/)
	})

	it("a quarantine that expired inside the sub-playbook keeps it off OK and says it did not run", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		answer("r1", run("r1", "completed", rows({ ask: "ok", dec: "ok", q: "expired", note: "ok", exit: "ok", tail: "ok" })))
		await b.launch(false)
		await settle()
		expect(canvas(b, "sub")?.status).toBe("expired")
		expect(canvas(b, "sub")?.summary).toBe("5/5 inner · 1 not run")
	})

	it("a focused inner row is forgotten when another run is shown", async () => {
		const b = await makeBuilder()
		loadCanvas(b)
		answer("r1", run("r1", "awaiting_approval", rows({ ask: "awaiting_prompt", dec: "skipped", q: "skipped", note: "skipped", exit: "skipped", tail: "skipped" }, ASK_DATA)))
		await b.launch(false)
		await settle()
		b.selectLogBlock("sub/ask")
		await settle()
		expect(b.innerFocusId.value).toBe("sub/ask")
		b.runId.value = "r2"
		await settle()
		expect(b.selectedId.value).toBe("sub")
		expect(b.innerFocusId.value).toBeNull()
	})
})
