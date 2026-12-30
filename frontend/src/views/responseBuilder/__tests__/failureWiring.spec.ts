/**
 * CF-7, the builder's own wiring of "on failure" edges (createBuilder, not only the pure helpers): a loaded failure
 * edge keeps its branch and leaves the block's "failure" handle (the default handle out of a block that can't fail);
 * the launch, validate and saved-graph payloads keep it; undo, redo and paste rebuild it; a connection from the
 * failure handle makes one only when the block can fail; the Connections menu switches an edge to it; and the run
 * canvas reads each edge's outcome from the live results, through the very slot ResponseBuilder.vue renders, so the
 * pill an approver reads says "taken" or "may have run — neither path ran".
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookNodeRun, PlaybookNodeTypesResponse, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { compile, defineComponent, h, nextTick, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { statusView } from "@/components/responseBuilder/blockView"
import { buildClipboard, setClipboard } from "@/components/responseBuilder/paste"
import PlaybookEdge from "@/components/responseBuilder/PlaybookEdge.vue"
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
	exportTemplate: vi.fn((payload: { name: string; graph: unknown }) =>
		Promise.resolve({
			data: { success: true, message: "ok", template: { schema_version: 1, slug: "x", name: payload.name, description: "", tags: [], graph: payload.graph }, changes: [] }
		})
	),
	alertContext: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", canRespond: true, isAdmin: true, $onAction: () => () => {} }) }))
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
// The edge's drawing primitives need a mounted VueFlow; the builder keeps the rest of @vue-flow/core.
vi.mock("@vue-flow/core", async importOriginal => {
	const { defineComponent: dc, h: hh } = await import("vue")
	return {
		...(await importOriginal<typeof import("@vue-flow/core")>()),
		BaseEdge: dc({ name: "BaseEdge", props: { id: String, path: String, markerEnd: String, style: Object }, setup: () => () => hh("path", { class: "base-edge" }) }),
		EdgeLabelRenderer: dc({ name: "EdgeLabelRenderer", setup: (_p, { slots }) => () => hh("div", { class: "elr" }, slots.default?.()) }),
		getSmoothStepPath: () => ["M0 0", 10, 20]
	}
})
vi.mock("@/components/common/Icon.vue", async () => {
	const { defineComponent: dc, h: hh } = await import("vue")
	return { default: dc({ name: "Icon", props: { name: String, size: Number }, setup: p => () => hh("i", { "data-icon": p.name }) }) }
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
let wrapper: VueWrapper | null = null

/** The fixture's node types with CF-7's fields: a Join can't fail, the rest can. */
function nodeTypesCf7(): PlaybookNodeTypesResponse {
	const nt = nodeTypesD13()
	for (const t of nt.node_types) t.can_fail = !["join", "prompt", "subplaybook"].includes(t.type)
	nt.block_outputs = [
		{ path: "block_status", type: "string", contains: [], description: "How the block ended.", item_fields: [], optional: false },
		{ path: "block_error", type: "string", contains: [], description: "The error text.", item_fields: [], optional: false }
	]
	nt.block_status_values = ["success", "failed", "unknown"]
	nt.block_trusted_paths = ["block_status"]
	return nt
}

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

async function settle() {
	for (let i = 0; i < 20; i++) await Promise.resolve()
	await nextTick()
}

interface SavedEdge {
	source: string
	target: string
	branch?: string | null
}

/** a (VirusTotal) → b plain and a → h on failure; j (a Join) → c, set by the caller. */
function savedPlaybook(edges: SavedEdge[]) {
	return {
		id: "7",
		name: "Lookup with a fallback",
		description: "",
		tags: [],
		enabled: true,
		is_template: false,
		node_count: 5,
		graph: {
			nodes: [
				{ id: "a", type: "virustotal_ioc", position: { x: 0, y: 0 }, inputs: { ioc: { entity: "ip" } } },
				{ id: "b", type: "alert_comment", position: { x: 400, y: 0 }, inputs: { comment: "clean" } },
				{ id: "h", type: "alert_comment", position: { x: 400, y: 300 }, inputs: { comment: "lookup failed" } },
				{ id: "j", type: "join", position: { x: 800, y: 0 }, inputs: {} },
				{ id: "c", type: "alert_comment", position: { x: 1200, y: 0 }, inputs: { comment: "after" } }
			],
			edges,
			meta: { layout: { direction: "LR" } }
		}
	}
}
const MAIN: SavedEdge[] = [
	{ source: "a", target: "b" },
	{ source: "a", target: "h", branch: "failure" },
	{ source: "b", target: "j" },
	{ source: "j", target: "c" }
]

async function loaded(edges: SavedEdge[] = MAIN): Promise<Builder> {
	const b = await makeBuilder()
	api.libraryItem.mockResolvedValue({ data: { success: true, playbook: savedPlaybook(edges) } })
	await b.loadPlaybook("7")
	await settle()
	return b
}

function edgeOf(b: Builder, source: string, target: string) {
	const e = b.edges.value.find(x => x.source === source && x.target === target)
	if (!e) throw new Error(`no edge ${source} → ${target}`)
	return e
}
const triples = (edges: readonly SavedEdge[]) => edges.map(e => `${e.source}>${e.target}:${e.branch ?? ""}`).sort()

function key(k: string, shift = false) {
	window.dispatchEvent(new KeyboardEvent("keydown", { key: k, ctrlKey: true, shiftKey: shift, bubbles: true }))
}

beforeEach(() => {
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesCf7() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runHistory.mockImplementation(async () => ({ data: { success: true, message: "", runs: [] } }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

describe("a loaded failure edge (brandEdge)", () => {
	it("keeps its branch and leaves the block's failure handle; a plain edge stays on the default handle", async () => {
		const b = await loaded()
		const fail = edgeOf(b, "a", "h")
		expect(fail.branch).toBe("failure")
		expect(fail.sourceHandle).toBe("failure")
		expect(fail.data).toEqual({ branch: "failure" })
		expect(fail.type).toBe("playbook")
		const plain = edgeOf(b, "a", "b")
		expect(plain.branch).toBeUndefined()
		expect(plain.sourceHandle).toBeUndefined()
	})

	it("out of a block that can't fail (a Join), it stays a failure edge on the default handle", async () => {
		const b = await loaded([{ source: "j", target: "c", branch: "failure" }])
		const stray = edgeOf(b, "j", "c")
		expect(stray.branch).toBe("failure")
		expect(stray.sourceHandle).toBeUndefined()
		expect(stray.data).toEqual({ branch: "failure" })
	})
})

describe("the payloads keep the failure edge", () => {
	it("launch, dry run, validate and save all send branch 'failure'", async () => {
		const b = await loaded()
		api.run.mockResolvedValue({ data: { run_id: "r9" } })
		await b.launch()
		await b.launch(true)
		api.validateGraph.mockResolvedValue({ data: { success: true, message: "ok", issues: [] } })
		await b.validateNow()
		api.updateLibrary.mockResolvedValue({ data: { success: true, playbook: null } })
		await b.saveInPlace()
		expect(api.updateLibrary).toHaveBeenCalledTimes(1)
		const sent = [...api.run.mock.calls.map(c => c[0].graph), api.validateGraph.mock.calls[0][0], api.updateLibrary.mock.calls[0][1].graph]
		expect(sent).toHaveLength(4)
		for (const g of sent) {
			expect(g.edges).toContainEqual(expect.objectContaining({ source: "a", target: "h", branch: "failure" }))
			expect(triples(g.edges)).toEqual(triples(MAIN))
			// nothing of the canvas's own (handle, type, marker) leaves it
			for (const e of g.edges) expect(Object.keys(e).every(k => k === "source" || k === "target" || k === "branch")).toBe(true)
		}
	})
})

describe("undo, redo and paste rebuild the failure edge", () => {
	it("an undo of a branch change restores the failure edge on its handle; a redo brings the change back", async () => {
		const b = await loaded()
		await settle()
		const id = edgeOf(b, "a", "h").id
		b.setEdgeBranch(id, "__none__")
		await settle()
		expect(edgeOf(b, "a", "h").branch).toBeUndefined()
		key("z")
		await settle()
		expect(edgeOf(b, "a", "h")).toMatchObject({ branch: "failure", sourceHandle: "failure", data: { branch: "failure" } })
		key("z", true)
		await settle()
		expect(edgeOf(b, "a", "h").branch).toBeUndefined()
	})

	it("a paste keeps a copied failure edge, on the pasted block's failure handle", async () => {
		const b = await loaded()
		const clip = buildClipboard(
			[
				{ id: "a", type: "virustotal_ioc", position: { x: 0, y: 0 }, bindings: { ioc: { entity: "ip" } }, foreach: null, params: {}, name: null, notes: null },
				{ id: "h", type: "alert_comment", position: { x: 400, y: 300 }, bindings: { comment: "x" }, foreach: null, params: {}, name: null, notes: null }
			],
			[{ source: "a", target: "h", branch: "failure" }],
			["a", "h"]
		)
		setClipboard(clip, "ana")
		const before = new Set(b.nodes.value.map(n => n.id))
		key("v")
		await settle()
		const added = b.nodes.value.filter(n => !before.has(n.id))
		expect(added).toHaveLength(2)
		const ids = new Set(added.map(n => n.id))
		const pasted = b.edges.value.filter(e => ids.has(e.source) && ids.has(e.target))
		expect(pasted).toHaveLength(1)
		expect(pasted[0]).toMatchObject({ branch: "failure", sourceHandle: "failure", data: { branch: "failure" } })
		expect(added.find(n => n.id === pasted[0].source)?.data.def.type).toBe("virustotal_ioc")
	})
})

describe("connecting and the Connections menu", () => {
	it("a drag from the failure handle makes a failure edge only out of a block that can fail", async () => {
		const b = await loaded([])
		b.onConnect({ source: "b", target: "c", sourceHandle: "failure", targetHandle: null })
		expect(edgeOf(b, "b", "c")).toMatchObject({ branch: "failure", sourceHandle: "failure" })
		b.onConnect({ source: "j", target: "h", sourceHandle: "failure", targetHandle: null })
		const fromJoin = edgeOf(b, "j", "h")
		expect(fromJoin.branch).toBeUndefined()
		expect(fromJoin.sourceHandle).toBeUndefined()
	})

	it("setEdgeBranch(id, 'failure') moves an edge onto the failure handle, and back to plain", async () => {
		const b = await loaded()
		const id = edgeOf(b, "a", "b").id
		b.setEdgeBranch(id, "failure")
		expect(b.edges.value.find(e => e.id === id)).toMatchObject({ branch: "failure", sourceHandle: "failure", data: { branch: "failure" } })
		b.setEdgeBranch(id, "__none__")
		const back = b.edges.value.find(e => e.id === id)
		expect(back?.branch).toBeUndefined()
		expect(back?.sourceHandle).toBeUndefined()
	})
})

// --- the run canvas: edgeRunStates, through ResponseBuilder.vue's own edge slot ------------------------------------
const VIEW = readFileSync(join(__dirname, "..", "ResponseBuilder.vue"), "utf-8")
const EDGE_SLOT = /<template #edge-playbook="edgeProps">([\s\S]*?)<\/template>/.exec(VIEW)?.[1]?.trim() ?? ""

function setResult(b: Builder, id: string, status: PlaybookNodeRun["status"], data?: Record<string, unknown>) {
	b.nodes.value = b.nodes.value.map(n =>
		n.id === id ? { ...n, data: { ...n.data, result: { node_id: id, node_type: n.data.def.type, status, summary: "", ...(data ? { data } : {}) } } } : n
	)
}

/** Render ResponseBuilder.vue's `#edge-playbook` slot, as written there, for one edge of the builder. */
function renderEdgeSlot(b: Builder, edgeId: string) {
	const e = b.edges.value.find(x => x.id === edgeId)
	if (!e) throw new Error("no such edge")
	const edgeProps = { id: e.id, source: e.source, target: e.target, sourceX: 0, sourceY: 0, targetX: 10, targetY: 40, data: e.data, type: "playbook" }
	const Slot = defineComponent({
		components: { PlaybookEdge },
		setup: () => ({ edgeProps, edgeRunStates: b.edgeRunStates, removeEdgeById: b.removeEdgeById, openEdgeMenu: b.openEdgeMenu }),
		render: compile(EDGE_SLOT)
	})
	return mount(Slot)
}

describe("the run canvas reads each edge's outcome from the live results (edgeRunStates)", () => {
	it("responseBuilder.vue passes edgeRunStates[edgeProps.id] to PlaybookEdge as run-state", () => {
		expect(EDGE_SLOT).toContain("<PlaybookEdge")
		expect(EDGE_SLOT).toContain(':run-state="edgeRunStates[edgeProps.id] ?? null"')
		expect(VIEW).toMatch(/^\s*edgeRunStates,$/m)
	})

	it("a source that errored: the failure edge reads 'taken', the plain edge 'Not taken: the failure path ran'", async () => {
		const b = await loaded()
		const fail = edgeOf(b, "a", "h").id
		const plain = edgeOf(b, "a", "b").id
		expect(b.edgeRunStates.value[fail]).toBeNull()
		expect(renderEdgeSlot(b, fail).find(".pe-pill").text()).toBe("On failure")
		setResult(b, "a", "error")
		expect(b.edgeRunStates.value[fail]).toBe("taken")
		expect(b.edgeRunStates.value[plain]).toBe("not-taken")
		expect(renderEdgeSlot(b, fail).find(".pe-pill").text()).toBe("On failure · taken")
		expect(renderEdgeSlot(b, plain).find(".pe-pill").text()).toBe("Not taken: the failure path ran")
	})

	it("an error after which the block may have run: neither path ran, said in words on both edges", async () => {
		const b = await loaded()
		const fail = edgeOf(b, "a", "h").id
		const plain = edgeOf(b, "a", "b").id
		setResult(b, "a", "error", { may_have_run: true })
		expect(b.edgeRunStates.value[fail]).toBe("unknown")
		expect(renderEdgeSlot(b, fail).find(".pe-pill").text()).toBe("On failure · may have run — neither path ran")
		expect(renderEdgeSlot(b, plain).find(".pe-pill").text()).toBe("May have run — neither path ran")
	})

	it("a source that ran: the failure edge reads 'not taken'; a dry run decides nothing", async () => {
		const b = await loaded()
		const fail = edgeOf(b, "a", "h").id
		setResult(b, "a", "ok")
		expect(renderEdgeSlot(b, fail).find(".pe-pill").text()).toBe("On failure · not taken")
		setResult(b, "a", "ok", { dry_run: true })
		expect(b.edgeRunStates.value[fail]).toBeNull()
	})
})

// --- DE-4: the run's path on the edges, through the builder and ResponseBuilder.vue's edge slot ---------------------
/** a (VirusTotal) -> d (a Decision); d -> t on true, d -> f on false: the run a reopen rebuilds. */
function decisionRun(over: Partial<PlaybookRunStatusResponse> = {}, statuses: Record<string, PlaybookNodeRun["status"]> = {}): PlaybookRunStatusResponse {
	const types: Record<string, string> = { a: "virustotal_ioc", d: "decision", t: "alert_comment", f: "alert_comment" }
	const st = { a: "ok", d: "blocked", t: "skipped", f: "ok", ...statuses } as Record<string, PlaybookNodeRun["status"]>
	const nodes: PlaybookNodeRun[] = Object.keys(types).map(id => ({ node_id: id, node_type: types[id], status: st[id], summary: "" }))
	return {
		success: true,
		run_id: "r1",
		status: "completed",
		dry_run: false,
		mode: "live",
		simulated: false,
		node_count: nodes.length,
		ok_count: nodes.filter(x => x.status === "ok").length,
		nodes,
		created_at: "2026-11-23T10:00:00Z",
		graph: {
			nodes: [
				{ id: "a", type: "virustotal_ioc", inputs: { ioc: { entity: "ip" } } },
				{ id: "d", type: "decision", inputs: {} },
				{ id: "t", type: "alert_comment", inputs: { comment: "bad" } },
				{ id: "f", type: "alert_comment", inputs: { comment: "fine" } }
			],
			edges: [
				{ source: "a", target: "d" },
				{ source: "d", target: "t", branch: "true" },
				{ source: "d", target: "f", branch: "false" }
			]
		},
		...over
	}
}

async function reopened(st: PlaybookRunStatusResponse): Promise<Builder> {
	const b = await makeBuilder()
	await settle()
	api.runStatus.mockImplementation(async () => ({ data: st }))
	await b.openRun("r1")
	await settle()
	return b
}
const pillTexts = (w: ReturnType<typeof renderEdgeSlot>) => w.findAll(".pe-pill").map(p => p.text())
const baseStyle = (w: ReturnType<typeof renderEdgeSlot>) => (w.findComponent({ name: "BaseEdge" }).props("style") ?? {}) as Record<string, string>
const TAKEN_STROKE = "color-mix(in srgb, var(--success-color) 70%, var(--rb-fg-3))"

describe("dE-4: the run's path on the edges (edgeRunStates)", () => {
	it("a reopened live run with a Decision: the branch it took is solid, the other faded and 'Not taken'", async () => {
		const b = await reopened(decisionRun())
		const dt = edgeOf(b, "d", "t").id
		const df = edgeOf(b, "d", "f").id
		const ad = edgeOf(b, "a", "d").id
		expect(b.edgeRunStates.value[dt]).toBe("not-taken")
		expect(b.edgeRunStates.value[df]).toBe("taken")
		expect(b.edgeRunStates.value[ad]).toBe("taken")
		const notTaken = renderEdgeSlot(b, dt)
		expect(pillTexts(notTaken)).toEqual(["True", "Not taken"])
		expect(baseStyle(notTaken).opacity).toBe("0.35")
		const taken = renderEdgeSlot(b, df)
		expect(pillTexts(taken)).toEqual(["False"])
		expect(baseStyle(taken)).toMatchObject({ stroke: TAKEN_STROKE, strokeWidth: "2" })
		expect(baseStyle(taken).strokeDasharray).toBeUndefined()
	})

	it("a reopened dry run leaves every edge neutral (a dry run decides nothing)", async () => {
		const b = await reopened(decisionRun({ dry_run: true }, { d: "ok", t: "ok", f: "ok" }))
		expect(b.edges.value.length).toBe(3)
		for (const e of b.edges.value) expect(b.edgeRunStates.value[e.id]).toBeNull()
		expect(pillTexts(renderEdgeSlot(b, edgeOf(b, "d", "t").id))).toEqual(["True"])
	})

	it("an edge drawn after the run says nothing about it", async () => {
		const b = await reopened(decisionRun())
		b.onConnect({ source: "a", target: "f", sourceHandle: null, targetHandle: null })
		await settle()
		expect(b.edgeRunStates.value[edgeOf(b, "a", "f").id]).toBeNull()
		expect(b.edgeRunStates.value[edgeOf(b, "a", "d").id]).toBe("taken")
	})

	it("a live run: the edge into a block running now is active; CF-7's wording stays on the plain edge a failure routed", async () => {
		const b = await loaded()
		const ab = edgeOf(b, "a", "b").id
		setResult(b, "a", "ok")
		setResult(b, "b", "running")
		expect(b.edgeRunStates.value[ab]).toBe("active")
		expect(b.edgeRunStates.value[edgeOf(b, "a", "h").id]).toBe("not-taken")
		const w = renderEdgeSlot(b, ab)
		expect(w.find(".pe-line").classes()).toContain("is-active")
		expect(baseStyle(w).strokeDasharray).toBe("6 4")
		setResult(b, "a", "error")
		setResult(b, "b", "skipped")
		expect(b.edgeRunStates.value[ab]).toBe("not-taken")
		expect(renderEdgeSlot(b, ab).find(".pe-pill").text()).toBe("Not taken: the failure path ran")
	})

	it("the validated, saved, exported and launched graphs are byte-identical with and without the run's path", async () => {
		const b = await loaded()
		api.validateGraph.mockResolvedValue({ data: { success: true, message: "ok", issues: [] } })
		api.updateLibrary.mockResolvedValue({ data: { success: true, playbook: null } })
		api.run.mockResolvedValue({ data: { run_id: "r9" } })
		const blobs: Blob[] = []
		Object.defineProperty(URL, "createObjectURL", {
			configurable: true,
			writable: true,
			value: (blob: Blob) => {
				blobs.push(blob)
				return "blob:x"
			}
		})
		Object.defineProperty(URL, "revokeObjectURL", { configurable: true, writable: true, value: () => {} })
		try {
			const capture = async () => {
				api.validateGraph.mockClear()
				api.updateLibrary.mockClear()
				api.run.mockClear()
				blobs.length = 0
				await b.validateNow()
				await b.saveInPlace()
				await b.exportJson()
				const edgesJson = JSON.stringify(b.edges.value)
				const exported = await blobs[0].text()
				return {
					validate: JSON.stringify(api.validateGraph.mock.calls[0][0]),
					save: JSON.stringify(api.updateLibrary.mock.calls[0][1]),
					exported,
					edgesJson
				}
			}
			const before = await capture()
			// a live run's results: a errored (its failure path ran), h running, b skipped
			setResult(b, "a", "error")
			setResult(b, "h", "running")
			setResult(b, "b", "skipped")
			const states = Object.values(b.edgeRunStates.value)
			expect(states).toContain("active")
			expect(states).toContain("not-taken")
			const after = await capture()
			expect(after).toEqual(before)
			for (const e of b.edges.value) expect(Object.keys(e)).not.toContain("runState")
			// the launch sends the same graph as a launch with no results
			await b.launch()
			const launchedWithResults = JSON.stringify(api.run.mock.calls[0][0].graph)
			wrapper?.unmount()
			const fresh = await loaded()
			api.run.mockClear()
			await fresh.launch()
			expect(JSON.stringify(api.run.mock.calls[0][0].graph)).toBe(launchedWithResults)
		} finally {
			Reflect.deleteProperty(URL, "createObjectURL")
			Reflect.deleteProperty(URL, "revokeObjectURL")
		}
	})
})

// --- DE-4 review: a sub-playbook block on the canvas is inlined in the run's graph (`x/<inner id>`) -----------------
/** a (VirusTotal) -> x (a sub-playbook) -> c; a -> b. x expands to q (a change action) and m, joined by x/__exit. */
async function subplaybookCanvas(): Promise<Builder> {
	const b = await makeBuilder()
	api.libraryItem.mockResolvedValue({
		data: {
			success: true,
			playbook: {
				...savedPlaybook([]),
				graph: {
					nodes: [
						{ id: "a", type: "virustotal_ioc", position: { x: 0, y: 0 }, inputs: { ioc: { entity: "ip" } } },
						{ id: "x", type: "subplaybook", position: { x: 400, y: 0 }, inputs: { playbook: "9" } },
						{ id: "c", type: "alert_comment", position: { x: 800, y: 0 }, inputs: { comment: "after" } },
						{ id: "b", type: "alert_comment", position: { x: 400, y: 300 }, inputs: { comment: "side" } }
					],
					edges: [
						{ source: "a", target: "x" },
						{ source: "x", target: "c" },
						{ source: "a", target: "b" }
					],
					meta: { layout: { direction: "LR" } }
				}
			}
		}
	})
	await b.loadPlaybook("7")
	await settle()
	return b
}

/** The live run the canvas above launched: its graph expanded, with the rows given (the rest as below). */
function subplaybookRun(statuses: Record<string, PlaybookNodeRun["status"]> = {}): { st: PlaybookRunStatusResponse; rows: PlaybookNodeRun[] } {
	const types: Record<string, string> = {
		"a": "virustotal_ioc",
		"x/q": "velociraptor_quarantine",
		"x/m": "alert_comment",
		"x/__exit": "join",
		"c": "alert_comment",
		"b": "alert_comment"
	}
	const st0: Record<string, PlaybookNodeRun["status"]> = { "a": "ok", "x/q": "denied", "x/m": "ok", "x/__exit": "ok", "c": "running", "b": "ok", ...statuses }
	const rows: PlaybookNodeRun[] = Object.keys(types).map(id => ({ node_id: id, node_type: types[id], status: st0[id], summary: "" }))
	const st: PlaybookRunStatusResponse = {
		success: true,
		run_id: "r2",
		status: "running",
		dry_run: false,
		mode: "live",
		simulated: false,
		node_count: rows.length,
		ok_count: rows.filter(r => r.status === "ok").length,
		nodes: rows,
		created_at: "2026-11-23T10:00:00Z",
		graph: {
			nodes: Object.keys(types).map(id => ({ id, type: types[id], inputs: {} })),
			edges: [
				{ source: "a", target: "x/q" },
				{ source: "a", target: "x/m" },
				{ source: "x/q", target: "x/__exit" },
				{ source: "x/m", target: "x/__exit" },
				{ source: "x/__exit", target: "c" },
				{ source: "a", target: "b" }
			]
		}
	}
	return { st, rows }
}

function showRun(b: Builder, run: { st: PlaybookRunStatusResponse; rows: PlaybookNodeRun[] }, rollup: PlaybookNodeRun["status"]) {
	b.runStatus.value = run.st
	b.runNodes.value = run.rows
	for (const r of run.rows) {
		if (!r.node_id.includes("/")) setResult(b, r.node_id, r.status)
	}
	// the canvas's sub-playbook block shows the rollup of its inner rows (an inner denial ranks above ok)
	setResult(b, "x", rollup)
}

describe("dE-4 review: edges touching a sub-playbook block are judged from the run's own graph", () => {
	it("an edge out of a sub-playbook block whose rollup reads denied, but whose exit Join ran, is active into a running block", async () => {
		const b = await subplaybookCanvas()
		expect(b.nodes.value.find(n => n.id === "x")?.data.def.type).toBe("subplaybook")
		showRun(b, subplaybookRun(), "denied")
		const xc = edgeOf(b, "x", "c").id
		expect(b.edgeRunStates.value[xc]).toBe("active")
		expect(b.edgeRunStates.value[edgeOf(b, "a", "x").id]).toBe("taken")
		expect(b.edgeRunStates.value[edgeOf(b, "a", "b").id]).toBe("taken")
		const w = renderEdgeSlot(b, xc)
		expect(w.find(".pe-line").classes()).toContain("is-active")
		expect(pillTexts(w)).toEqual([])
	})

	it("once the block after it ran, that edge is taken", async () => {
		const b = await subplaybookCanvas()
		showRun(b, subplaybookRun({ c: "ok" }), "denied")
		expect(b.edgeRunStates.value[edgeOf(b, "x", "c").id]).toBe("taken")
	})

	it("while the exit Join inside has not settled, the edge out of the sub-playbook block says nothing", async () => {
		const b = await subplaybookCanvas()
		showRun(b, subplaybookRun({ "x/__exit": "running", "c": "pending" }), "running")
		expect(b.edgeRunStates.value[edgeOf(b, "x", "c").id]).toBeNull()
	})

	it("an edge drawn out of a sub-playbook block after the run says nothing about it", async () => {
		const b = await subplaybookCanvas()
		showRun(b, subplaybookRun(), "denied")
		b.onConnect({ source: "x", target: "b", sourceHandle: null, targetHandle: null })
		await settle()
		expect(b.edgeRunStates.value[edgeOf(b, "x", "b").id]).toBeNull()
		// the run's own edges keep their state
		expect(b.edgeRunStates.value[edgeOf(b, "x", "c").id]).toBe("active")
	})

	it("an edge drawn into a sub-playbook block after the run says nothing about it (both ends have results)", async () => {
		const b = await subplaybookCanvas()
		showRun(b, subplaybookRun(), "denied")
		b.onConnect({ source: "b", target: "x", sourceHandle: null, targetHandle: null })
		await settle()
		expect(b.edgeRunStates.value[edgeOf(b, "b", "x").id]).toBeNull()
		expect(b.edgeRunStates.value[edgeOf(b, "a", "x").id]).toBe("taken")
	})
})

describe("dE-4 review: a Decision's card and the branch it rejected never share a word", () => {
	it("a reopened run whose condition was false: the card reads 'Took False', only the rejected True edge reads 'Not taken'", async () => {
		const b = await reopened(decisionRun())
		const d = b.nodes.value.find(n => n.id === "d")
		expect(d?.data.result?.status).toBe("blocked")
		expect(statusView("blocked").word).toBe("Took False")
		const dt = renderEdgeSlot(b, edgeOf(b, "d", "t").id)
		const df = renderEdgeSlot(b, edgeOf(b, "d", "f").id)
		expect(pillTexts(dt)).toEqual(["True", "Not taken"])
		expect(pillTexts(df)).toEqual(["False"])
		expect(pillTexts(df)).not.toContain(statusView("blocked").word)
		expect(statusView("blocked").word).not.toBe("Not taken")
	})
})
