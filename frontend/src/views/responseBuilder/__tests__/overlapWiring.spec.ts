import type { GraphNode, NodeChange, NodeDragEvent, ViewportTransform, VueFlowStore } from "@vue-flow/core"
/**
 * DE-2, the builder's own wiring of the measured overlap resolver (createBuilder, not only overlap.ts): once the
 * cards are measured (Vue Flow's @nodes-change dimensions), a run view, a template load and a saved playbook whose
 * stored layout overlaps today's cards are pushed apart (no two blocks within 24px, Start / End clear of every
 * block); a run view and a template are never an edit (not dirty, no undo step, no toast); a saved playbook that
 * overlaps is moved once with a toast and left dirty; one that doesn't is never moved; plain editing never moves a
 * block. Passes are coalesced per animation frame, wait for every block's size and for a drag to end, are capped
 * per burst (a pass the cap refused runs when the burst ends), and a saved playbook first measured in overview is
 * judged at its full-zoom size by the settle measurement. The fake canvas keeps each node's last `dimensions` by id
 * across nodes writes (as Vue Flow's parseNode does), so a previous canvas's sizes never decide a load.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { Mock } from "vitest"
import type { Ref } from "vue"
import type { PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref, shallowRef, watch } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { boundsOf, FIT_DEADLINE_MS, READABLE_FIT_ZOOM } from "@/components/responseBuilder/canvasFit"
import { END_ID, START_ID } from "@/components/responseBuilder/graphView"
import { COMPACT_ZOOM, MAX_RESOLVE_PASSES, OVERLAP_MARGIN } from "@/components/responseBuilder/overlap"
import { resetCatalog } from "@/components/responseBuilder/useCatalog"
import { RAIL_WIDTH } from "@/components/responseBuilder/workspace"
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

// A manual animation-frame queue: a pass runs only when the test flushes it.
const frames: FrameRequestCallback[] = []
let rafCalls = 0
class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
	vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
		rafCalls++
		frames.push(cb)
		return frames.length
	})
	vi.stubGlobal("cancelAnimationFrame", () => {})
})
afterAll(() => vi.unstubAllGlobals())

type Builder = ReturnType<typeof createBuilder>
let wrapper: VueWrapper | null = null

interface FakeFlow {
	viewport: Ref<ViewportTransform>
	nodes: Ref<GraphNode[]>
	fitView: Mock<() => Promise<boolean>>
	updateNodeInternals: Mock<(ids?: string[]) => void>
	dragStop: (() => void) | null
	/** Each fit's view of the store: the positions Vue Flow held when fitView ran. */
	fits: Record<string, { x: number; y: number }>[]
	/** PB-4: the viewports set by a fit into the visible canvas (only on a canvas with a size, see makeBuilder). */
	setViewport: Mock<(vp: ViewportTransform) => Promise<boolean>>
}

/** A canvas node as Vue Flow would report it (only the fields the builder reads). */
function graphNode(id: string, dragging: boolean, dims: [number, number] = [0, 0]): GraphNode {
	const partial: Partial<GraphNode> = { id, dragging, dimensions: { width: dims[0], height: dims[1] } }
	return partial as GraphNode
}

// What each card paints, as the DOM would answer a forced re-measure (updateNodeInternals): at full layout, and
// in overview where a test says so. Empty unless a test sets it, so a forced re-measure reports nothing.
const dom = new Map<string, [number, number]>()
// The painted size of each card (the largest reported), for the overlap checks.
const sizes = new Map<string, { w: number; h: number }>()
const domOverview = new Map<string, [number, number]>()
let currentFlow: FakeFlow | null = null
/** Vue Flow stores a measured size on the node and keeps it for that id across nodes writes (parseNode). */
function storeDims(id: string, w: number, hh: number) {
	const f = currentFlow
	if (!f) return
	const list = f.nodes.value
	const i = list.findIndex(n => n.id === id)
	if (i < 0) {
		f.nodes.value = [...list, graphNode(id, false, [w, hh])]
	} else {
		const next = [...list]
		const partial: Partial<GraphNode> = { ...list[i], dimensions: { width: w, height: hh } }
		next[i] = partial as GraphNode
		f.nodes.value = next
	}
}

/** The canvas instance onPaneReady receives, built from the parts the builder uses. */
function asFlow(store: Partial<VueFlowStore>): VueFlowStore {
	return store as VueFlowStore
}

/**
 * The builder on a fake canvas. With `canvas` (PB-4) the canvas has a size, a viewport setter and zoom limits, and its
 * nodes carry the positions the builder shows, so a fit goes through the visible-area fit rather than fitView.
 */
async function makeBuilder(canvas?: { width: number; height: number }): Promise<{ b: Builder; flow: FakeFlow }> {
	const holder: { b?: Builder } = {}
	// Vue Flow's store, synced from the builder's nodes on the next flush (as its v-model watcher is).
	let store: Record<string, { x: number; y: number }> = {}
	const Host = defineComponent({
		setup() {
			const built = createBuilder({ bodyRef: ref(null) })
			holder.b = built
			watch(
				() => built.nodes.value,
				ns => (store = Object.fromEntries(ns.map(n => [n.id, { x: n.position.x, y: n.position.y }]))),
				{ flush: "pre", immediate: true }
			)
			return () => h("div")
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	const b = holder.b
	if (!b) throw new Error("the builder did not mount")
	const viewport = ref<ViewportTransform>({ x: 0, y: 0, zoom: 1 })
	const nodes = shallowRef<GraphNode[]>([])
	const fits: Record<string, { x: number; y: number }>[] = []
	const fitView = vi.fn(async () => {
		fits.push({ ...store })
		return true
	})
	// A forced re-measure: every listed card reports what it paints now (full layout, or overview at overview zoom).
	const updateNodeInternals = vi.fn((ids?: string[]) => {
		// below the Detail zoom (Compact and Overview alike) a card does not paint its real size
		const overview = b.cardZoom.value < COMPACT_ZOOM
		const changes: NodeChange[] = []
		for (const id of ids ?? []) {
			const s = (overview ? domOverview.get(id) : undefined) ?? (overview ? undefined : dom.get(id))
			if (!s) continue
			if (!overview) {
				const prev = sizes.get(id)
				sizes.set(id, { w: Math.max(s[0], prev?.w ?? 0), h: Math.max(s[1], prev?.h ?? 0) })
			}
			storeDims(id, s[0], s[1])
			changes.push({ id, type: "dimensions", dimensions: { width: s[0], height: s[1] } })
		}
		if (changes.length) b.onNodesChange(changes)
	})
	const setViewport = vi.fn(async (vp: ViewportTransform) => {
		viewport.value = { ...vp }
		return true
	})
	const flow: FakeFlow = { viewport, nodes, fitView, updateNodeInternals, dragStop: null, fits, setViewport }
	currentFlow = flow
	// The positions Vue Flow would hold for each card (the builder's, terminals included), for a sized canvas's fit.
	const placed = computed<GraphNode[]>({
		get: () =>
			nodes.value.map(n => {
				const shown = b.flowNodes.value.find(f => f.id === n.id)
				const partial: Partial<GraphNode> = { ...n, position: shown ? { ...shown.position } : { x: 0, y: 0 } }
				return partial as GraphNode
			}),
		set: next => (nodes.value = next)
	})
	const sized: Partial<VueFlowStore> = canvas
		? {
				setViewport,
				dimensions: ref({ width: canvas.width, height: canvas.height }),
				minZoom: ref(0.1),
				maxZoom: ref(2)
			}
		: {}
	b.onPaneReady(
		asFlow({
			...sized,
			viewport,
			nodes: canvas ? placed : nodes,
			fitView,
			setCenter: vi.fn(async () => true),
			updateNodeInternals,
			getSelectedNodes: computed(() => []),
			removeSelectedNodes: vi.fn(),
			addSelectedNodes: vi.fn(),
			findNode: vi.fn(),
			onNodeDragStop: (fn: (e: NodeDragEvent) => void) => {
				flow.dragStop = () => fn({ event: new MouseEvent("mouseup"), node: graphNode("x", false), nodes: [] })
				return { off: () => {} }
			}
		})
	)
	vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
	return { b, flow }
}

async function settle() {
	for (let i = 0; i < 20; i++) await Promise.resolve()
	await nextTick()
}
/** Run every queued frame (and the frames they queue), letting promises and ticks settle in between. */
async function flushFrames() {
	for (let round = 0; round < 20; round++) {
		await settle()
		const queued = frames.splice(0)
		if (!queued.length) break
		for (const cb of queued) cb(0)
	}
	await settle()
}

type Sizes = Record<string, [number, number]>
/** Report painted sizes, as Vue Flow's @nodes-change does after it measures. */
function measure(b: Builder, s: Sizes) {
	const changes: NodeChange[] = []
	for (const [id, [w, hh]] of Object.entries(s)) {
		const prev = sizes.get(id)
		sizes.set(id, { w: Math.max(w, prev?.w ?? 0), h: Math.max(hh, prev?.h ?? 0) })
		storeDims(id, w, hh)
		changes.push({ id, type: "dimensions", dimensions: { width: w, height: hh } })
	}
	b.onNodesChange(changes)
}

interface R {
	id: string
	x: number
	y: number
	w: number
	h: number
}
function blockRects(b: Builder): R[] {
	return b.nodes.value.map(n => {
		const s = sizes.get(n.id) ?? { w: 0, h: 0 }
		return { id: n.id, x: n.position.x, y: n.position.y, w: s.w, h: s.h }
	})
}
function terminalRects(b: Builder): R[] {
	return b.flowNodes.value
		.filter(n => n.id === START_ID || n.id === END_ID)
		.map(n => {
			const s = sizes.get(n.id) ?? { w: 0, h: 0 }
			return { id: n.id, x: n.position.x, y: n.position.y, w: s.w, h: s.h }
		})
}
function touch(a: R, c: R, m = OVERLAP_MARGIN): boolean {
	return a.x < c.x + c.w + m && c.x < a.x + a.w + m && a.y < c.y + c.h + m && c.y < a.y + a.h + m
}
function overlaps(b: Builder): string[] {
	const blocks = blockRects(b)
	const out: string[] = []
	for (let i = 0; i < blocks.length; i++) {
		for (let j = i + 1; j < blocks.length; j++) {
			if (touch(blocks[i], blocks[j])) out.push(`${blocks[i].id}~${blocks[j].id}`)
		}
	}
	for (const t of terminalRects(b)) {
		for (const blk of blocks) {
			if (touch(t, blk)) out.push(`${t.id}~${blk.id}`)
		}
	}
	return out
}
function positions(b: Builder): Record<string, { x: number; y: number }> {
	return Object.fromEntries(b.nodes.value.map(n => [n.id, { x: n.position.x, y: n.position.y }]))
}
function pos(b: Builder, id: string): { x: number; y: number } {
	const n = b.nodes.value.find(x => x.id === id)
	if (!n) throw new Error(`no block ${id}`)
	return n.position
}
function key(k: string) {
	window.dispatchEvent(new KeyboardEvent("keydown", { key: k, ctrlKey: true, bubbles: true }))
}
function overlapToasts(): string[] {
	return ui.message.info.mock.calls.map(c => String(c[0])).filter(t => t.includes("overlap"))
}

const FOUR = ["decision_1", "extract_indicator_1", "format_1", "post_search_observations_1"]
/** A completed 4-block run whose launch positions overlap once the cards grow with their results. */
function fourBlockRun(direction: "TB" | "LR"): PlaybookRunStatusResponse {
	const types: Record<string, string> = { decision_1: "virustotal_ioc", extract_indicator_1: "virustotal_ioc", format_1: "format", post_search_observations_1: "format" }
	const layout =
		direction === "TB"
			? { decision_1: { x: 0, y: 0 }, extract_indicator_1: { x: 0, y: 300 }, format_1: { x: 400, y: 300 }, post_search_observations_1: { x: 400, y: 600 } }
			: { decision_1: { x: 0, y: 0 }, extract_indicator_1: { x: 250, y: 0 }, format_1: { x: 250, y: 520 }, post_search_observations_1: { x: 600, y: 520 } }
	return {
		success: true,
		run_id: "r1",
		status: "completed",
		dry_run: false,
		mode: "live",
		simulated: false,
		node_count: 4,
		ok_count: 4,
		nodes: FOUR.map(id => ({ node_id: id, node_type: types[id], status: "ok", summary: "Dry run — would execute" })),
		created_at: "2026-11-23T10:00:00Z",
		graph: {
			nodes: FOUR.map(id => ({ id, type: types[id], inputs: {} })),
			edges: [
				{ source: "decision_1", target: "extract_indicator_1" },
				{ source: "decision_1", target: "format_1" },
				{ source: "format_1", target: "post_search_observations_1" }
			],
			meta: { layout: { direction } }
		},
		layout
	}
}
const FOUR_SIZES: Sizes = {
	decision_1: [300, 340],
	extract_indicator_1: [360, 480],
	format_1: [360, 480],
	post_search_observations_1: [320, 300],
	[START_ID]: [300, 220],
	[END_ID]: [280, 140]
}

function playbook(id: string, isTemplate: boolean, nodes: { id: string; type: string; position?: { x: number; y: number } }[]) {
	return {
		id,
		name: `Playbook ${id}`,
		description: "",
		tags: [],
		enabled: true,
		is_template: isTemplate,
		node_count: nodes.length,
		graph: {
			nodes: nodes.map(n => ({ id: n.id, type: n.type, position: n.position, inputs: {} })),
			edges: nodes.length > 1 ? nodes.slice(1).map((n, i) => ({ source: nodes[i].id, target: n.id })) : [],
			meta: { layout: { direction: "TB" } }
		}
	}
}
async function load(b: Builder, pb: ReturnType<typeof playbook>) {
	api.libraryItem.mockResolvedValue({ data: { success: true, playbook: pb } })
	await b.loadPlaybook(pb.id)
	await settle()
}
/** Three cards one above the other, 300px apart: they overlap once they paint 500px tall. */
const STACK = [
	{ id: "a", type: "virustotal_ioc", position: { x: 0, y: 0 } },
	{ id: "b", type: "virustotal_ioc", position: { x: 0, y: 300 } },
	{ id: "c", type: "format", position: { x: 0, y: 600 } }
]

beforeEach(() => {
	localStorage.clear()
	resetCatalog()
	frames.length = 0
	rafCalls = 0
	sizes.clear()
	dom.clear()
	domOverview.clear()
	currentFlow = null
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runHistory.mockImplementation(async () => ({ data: { success: true, message: "", runs: [] } }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	vi.useRealTimers()
})

async function openFourBlockRun(direction: "TB" | "LR") {
	const made = await makeBuilder()
	api.runStatus.mockResolvedValue({ data: fourBlockRun(direction) })
	await made.b.openRun("r1")
	await settle()
	return made
}

describe("a run view", () => {
	it("pushes the grown cards apart, keeps Start / End clear, and is never an edit", async () => {
		const { b, flow } = await openFourBlockRun("TB")
		const launched = positions(b)
		expect(launched.extract_indicator_1).toEqual({ x: 0, y: 300 })
		measure(b, FOUR_SIZES)
		expect(overlaps(b).length).toBeGreaterThan(0)
		await flushFrames()
		expect(overlaps(b)).toEqual([])
		// push-only, down the flow: extract_indicator_1 and format_1 keep their shared rank
		for (const id of FOUR) {
			expect(pos(b, id).x).toBeGreaterThanOrEqual(launched[id].x)
			expect(pos(b, id).y).toBeGreaterThanOrEqual(launched[id].y)
		}
		expect(pos(b, "extract_indicator_1").y).toBe(pos(b, "format_1").y)
		expect(b.isDirty.value).toBe(false)
		expect(overlapToasts()).toEqual([])
		expect(flow.fitView).toHaveBeenCalledTimes(1)
		// no undo step: Ctrl+Z leaves the resolved layout
		const resolved = positions(b)
		// no undo step: read before any frame runs, so a resolver pass can't put the layout back after an undo
		key("z")
		await settle()
		expect(positions(b)).toEqual(resolved)
		await flushFrames()
		expect(positions(b)).toEqual(resolved)
		expect(b.isDirty.value).toBe(false)
	})

	it("left-to-right: the next column is pushed right", async () => {
		const { b } = await openFourBlockRun("LR")
		expect(b.layoutDirection.value).toBe("LR")
		measure(b, FOUR_SIZES)
		await flushFrames()
		expect(overlaps(b)).toEqual([])
		// the column at x 250 ran into decision_1 (300 wide): it moves right as one, never down
		expect(pos(b, "extract_indicator_1")).toEqual({ x: 300 + OVERLAP_MARGIN, y: 0 })
		expect(pos(b, "format_1").x).toBe(300 + OVERLAP_MARGIN)
		expect(pos(b, "format_1").y).toBe(520)
		expect(pos(b, "post_search_observations_1").x).toBeGreaterThan(600)
		expect(b.isDirty.value).toBe(false)
	})

	it("a card that grows later pushes its neighbour; it refits only while the view is where the last fit left it", async () => {
		const { b, flow } = await openFourBlockRun("TB")
		measure(b, FOUR_SIZES)
		await flushFrames()
		expect(flow.fitView).toHaveBeenCalledTimes(1)
		const before = pos(b, "post_search_observations_1").y
		measure(b, { format_1: [360, 900] })
		await flushFrames()
		expect(overlaps(b)).toEqual([])
		expect(pos(b, "post_search_observations_1").y).toBeGreaterThan(before)
		expect(b.isDirty.value).toBe(false)
		expect(flow.fitView).toHaveBeenCalledTimes(2)
		// the analyst pans: a later growth moves the card but never the view
		flow.viewport.value = { x: 300, y: -120, zoom: 1 }
		await settle()
		measure(b, { format_1: [360, 1400] })
		await flushFrames()
		expect(overlaps(b)).toEqual([])
		expect(flow.fitView).toHaveBeenCalledTimes(2)
		// still no undo step
		const resolved = positions(b)
		// no undo step: read before any frame runs, so a resolver pass can't put the layout back after an undo
		key("z")
		await settle()
		expect(positions(b)).toEqual(resolved)
		await flushFrames()
		expect(positions(b)).toEqual(resolved)
	})

	it("waits until every block has a size", async () => {
		const { b } = await openFourBlockRun("TB")
		const launched = positions(b)
		measure(b, { decision_1: [300, 340], extract_indicator_1: [360, 480] })
		await flushFrames()
		expect(positions(b)).toEqual(launched)
		measure(b, { format_1: [360, 480], post_search_observations_1: [320, 300] })
		await flushFrames()
		expect(overlaps(b)).toEqual([])
	})

	it("defers while a card is dragged and runs once the drag ends", async () => {
		const { b, flow } = await openFourBlockRun("TB")
		const launched = positions(b)
		flow.nodes.value = [graphNode("format_1", true)]
		measure(b, FOUR_SIZES)
		await flushFrames()
		expect(positions(b)).toEqual(launched)
		flow.nodes.value = [graphNode("format_1", false)]
		expect(flow.dragStop).not.toBeNull()
		flow.dragStop?.()
		await flushFrames()
		expect(overlaps(b)).toEqual([])
	})

	it("coalesces a burst of size events into one frame, and a repeat burst moves nothing", async () => {
		const { b } = await openFourBlockRun("TB")
		await flushFrames()
		rafCalls = 0
		for (const [id, s] of Object.entries(FOUR_SIZES)) measure(b, { [id]: s })
		expect(rafCalls).toBe(1)
		await flushFrames()
		const resolved = positions(b)
		for (const [id, s] of Object.entries(FOUR_SIZES)) measure(b, { [id]: s })
		await flushFrames()
		expect(positions(b)).toEqual(resolved)
	})

	it(`stops after ${MAX_RESOLVE_PASSES} moving passes when the sizes keep growing`, async () => {
		const { b } = await openFourBlockRun("TB")
		measure(b, FOUR_SIZES)
		await flushFrames()
		let moves = 1
		let h0 = 480
		for (let i = 0; i < 8; i++) {
			const before = JSON.stringify(positions(b))
			h0 += 600
			measure(b, { format_1: [360, h0] })
			await flushFrames()
			if (JSON.stringify(positions(b)) !== before) moves++
		}
		expect(moves).toBe(MAX_RESOLVE_PASSES)
	})
})

describe("a template load", () => {
	it("resolves cards taller than the nominal box without dirtying, an undo step or a toast", async () => {
		const { b } = await makeBuilder()
		await load(
			b,
			playbook(
				"t1",
				true,
				STACK.map(n => ({ id: n.id, type: n.type }))
			)
		)
		measure(b, { a: [360, 700], b: [360, 700], c: [360, 700], [START_ID]: [300, 120], [END_ID]: [280, 120] })
		expect(overlaps(b).length).toBeGreaterThan(0)
		await flushFrames()
		expect(overlaps(b)).toEqual([])
		expect(b.isDirty.value).toBe(false)
		expect(overlapToasts()).toEqual([])
		const resolved = positions(b)
		// no undo step: read before any frame runs, so a resolver pass can't put the layout back after an undo
		key("z")
		await settle()
		expect(positions(b)).toEqual(resolved)
		await flushFrames()
		expect(positions(b)).toEqual(resolved)
	})
})

describe("a saved playbook", () => {
	it("whose stored layout overlaps today's cards: moved once, with a toast, left dirty, no undo step", async () => {
		const { b } = await makeBuilder()
		await load(b, playbook("s1", false, STACK))
		expect(positions(b)).toEqual({ a: { x: 0, y: 0 }, b: { x: 0, y: 300 }, c: { x: 0, y: 600 } })
		measure(b, { a: [300, 500], b: [300, 500], c: [300, 500], [START_ID]: [300, 120], [END_ID]: [280, 120] })
		await flushFrames()
		expect(overlaps(b)).toEqual([])
		expect(overlapToasts()).toEqual(["Moved 2 blocks so none overlap; save to keep the new layout"])
		expect(b.isDirty.value).toBe(true)
		const resolved = positions(b)
		// no undo step: read before any frame runs, so a resolver pass can't put the layout back after an undo
		key("z")
		await settle()
		expect(positions(b)).toEqual(resolved)
		await flushFrames()
		expect(positions(b)).toEqual(resolved)
		// a second burst never toasts again, and plain editing never moves a block
		measure(b, { a: [300, 900] })
		await flushFrames()
		expect(overlapToasts()).toHaveLength(1)
		expect(positions(b)).toEqual(resolved)
	})

	it("whose cards don't overlap is never moved (even where the old nominal box said they did)", async () => {
		const { b } = await makeBuilder()
		const laid = [
			{ id: "a", type: "virustotal_ioc", position: { x: 0, y: 0 } },
			{ id: "b", type: "virustotal_ioc", position: { x: 330, y: 0 } }
		]
		await load(b, playbook("s2", false, laid))
		expect(positions(b)).toEqual({ a: { x: 0, y: 0 }, b: { x: 330, y: 0 } })
		measure(b, { a: [300, 200], b: [300, 200], [START_ID]: [300, 120], [END_ID]: [280, 120] })
		await flushFrames()
		expect(positions(b)).toEqual({ a: { x: 0, y: 0 }, b: { x: 330, y: 0 } })
		expect(ui.message.info).not.toHaveBeenCalled()
		expect(b.isDirty.value).toBe(false)
		expect(overlaps(b)).toEqual([])
	})

	it("plain editing never moves a block, but a Start that grows is placed above the first one", async () => {
		const { b } = await makeBuilder()
		const laid = [
			{ id: "a", type: "virustotal_ioc", position: { x: 0, y: 0 } },
			{ id: "b", type: "virustotal_ioc", position: { x: 0, y: 400 } }
		]
		await load(b, playbook("s3", false, laid))
		measure(b, { a: [300, 200], b: [300, 200], [START_ID]: [300, 120], [END_ID]: [280, 120] })
		await flushFrames()
		// an edit: move b a little (still clear of a)
		b.nodes.value = b.nodes.value.map(n => (n.id === "b" ? { ...n, position: { x: 0, y: 420 } } : n))
		await settle()
		expect(b.isDirty.value).toBe(true)
		measure(b, { a: [300, 800], [START_ID]: [300, 400] })
		await flushFrames()
		expect(positions(b)).toEqual({ a: { x: 0, y: 0 }, b: { x: 0, y: 420 } })
		const start = terminalRects(b).find(t => t.id === START_ID)
		expect(start).toBeDefined()
		if (start) expect(start.y + start.h).toBeLessThanOrEqual(0 - OVERLAP_MARGIN)
	})

	it("first measured in overview is judged at its full-zoom size, at load, and never jumps later", async () => {
		const { b, flow } = await makeBuilder()
		flow.viewport.value = { x: 0, y: 0, zoom: 0.5 }
		await settle()
		expect(b.canvasZoom.value).toBe(0.5)
		// in overview the cards paint small; at full layout they overlap the stored positions
		for (const id of ["a", "b", "c"]) {
			domOverview.set(id, [200, 120])
			dom.set(id, [300, 500])
		}
		await load(b, playbook("s4", false, STACK))
		measure(b, { a: [200, 120], b: [200, 120], c: [200, 120] })
		await flushFrames()
		// the settle measurement laid the cards out at full size for one synchronous measure, then put the overview back
		expect(b.cardZoom.value).toBe(0.5)
		expect(overlapToasts()).toEqual(["Moved 2 blocks so none overlap; save to keep the new layout"])
		expect(overlaps(b)).toEqual([])
		const moved = positions(b)
		flow.viewport.value = { x: 0, y: 0, zoom: 0.9 }
		await settle()
		measure(b, { a: [300, 500], b: [300, 500], c: [300, 500] })
		await flushFrames()
		expect(overlapToasts()).toHaveLength(1)
		expect(positions(b)).toEqual(moved)
	})

	it("measured at full size, the handles are read again at the size the cards paint, so the connections meet them", async () => {
		const { b, flow } = await makeBuilder()
		// the zoom a card layout lands on: under the full cards' threshold, over the overview's
		flow.viewport.value = { x: 0, y: 0, zoom: 0.67 }
		await settle()
		for (const id of ["a", "b", "c"]) {
			dom.set(id, [300, 200])
			domOverview.set(id, [300, 90])
		}
		const reread = flow.updateNodeInternals.getMockImplementation()
		const zooms: number[] = []
		flow.updateNodeInternals.mockImplementation(ids => {
			zooms.push(b.cardZoom.value)
			reread?.(ids)
		})
		await load(b, playbook("s7", false, STACK))
		await flushFrames()
		expect(zooms).toEqual([1, 0.67])
		// what Vue Flow holds in the end is what is painted
		expect(flow.nodes.value.find(n => n.id === "a")?.dimensions).toEqual({ width: 300, height: 90 })
	})

	it("a user edit before the load's measurement disarms the check", async () => {
		const { b } = await makeBuilder()
		for (const id of ["a", "b", "c"]) dom.set(id, [300, 500])
		await load(b, playbook("s5", false, STACK))
		b.nodes.value = b.nodes.value.map(n => (n.id === "a" ? { ...n, position: { x: 10, y: 0 } } : n))
		await settle()
		await flushFrames()
		expect(overlapToasts()).toEqual([])
		expect(positions(b)).toEqual({ a: { x: 10, y: 0 }, b: { x: 0, y: 300 }, c: { x: 0, y: 600 } })
	})
})

describe("zooming in while editing", () => {
	const SMALL: Sizes = { a: [304, 80], b: [304, 80], c: [304, 80] }
	const BIG: Sizes = { a: [304, 275], b: [304, 160], c: [304, 160] }
	async function zoom(b: Builder, flow: FakeFlow, z: number, paint: Sizes) {
		flow.viewport.value = { ...flow.viewport.value, zoom: z }
		await settle()
		measure(b, paint)
		await flushFrames()
	}
	/** A saved playbook read zoomed out, whose block b the analyst then drags to `y`. */
	async function dragged(y: number) {
		const { b, flow } = await makeBuilder()
		await load(b, playbook("z1", false, [
			{ id: "a", type: "virustotal_ioc", position: { x: 0, y: 0 } },
			{ id: "b", type: "virustotal_ioc", position: { x: 0, y: 600 } },
			{ id: "c", type: "format", position: { x: 900, y: 0 } }
		]))
		measure(b, BIG)
		await flushFrames()
		await zoom(b, flow, 0.67, SMALL)
		b.nodes.value = b.nodes.value.map(n => (n.id === "b" ? { ...n, position: { x: 100, y } } : n))
		await settle()
		return { b, flow }
	}

	it("a card that grows over the one below it pushes that one down, once, with no undo step and no toast", async () => {
		const { b, flow } = await dragged(120)
		await zoom(b, flow, 1.08, BIG)
		const clear = { a: { x: 0, y: 0 }, b: { x: 100, y: 275 + OVERLAP_MARGIN }, c: { x: 900, y: 0 } }
		expect(positions(b)).toEqual(clear)
		expect(b.isDirty.value).toBe(true)
		expect(overlapToasts()).toEqual([])
		await zoom(b, flow, 0.67, SMALL)
		await zoom(b, flow, 1.08, BIG)
		expect(positions(b)).toEqual(clear)
		// Undo is the drag's, not the correction's
		key("z")
		await flushFrames()
		expect(pos(b, "b")).toEqual({ x: 0, y: 600 })
	})

	it("an overlap the analyst made stays as deep as they left it", async () => {
		const { b, flow } = await dragged(40)
		await zoom(b, flow, 1.08, BIG)
		// 40px of the zoomed-out card were covered: still 40, not the 160 the grown card would cover
		expect(pos(b, "b")).toEqual({ x: 100, y: 275 - 40 })
		await zoom(b, flow, 0.67, SMALL)
		await zoom(b, flow, 1.08, BIG)
		expect(pos(b, "b")).toEqual({ x: 100, y: 275 - 40 })
	})

	it("a block dropped over another at a close zoom is not moved, then or at the next zoom", async () => {
		const { b, flow } = await dragged(600)
		await zoom(b, flow, 1, BIG)
		b.nodes.value = b.nodes.value.map(n => (n.id === "b" ? { ...n, position: { x: 100, y: 200 } } : n))
		await settle()
		measure(b, BIG)
		await flushFrames()
		await zoom(b, flow, 1.2, BIG)
		expect(pos(b, "b")).toEqual({ x: 100, y: 200 })
	})
})

describe("sizes left on reused node ids by another canvas", () => {
	/** Two cards side by side, clear of each other at 300px wide; they would overlap at the run's 360px. */
	const SIDE = [
		{ id: "extract_indicator_1", type: "virustotal_ioc", position: { x: 0, y: 0 } },
		{ id: "decision_1", type: "virustotal_ioc", position: { x: 330, y: 0 } }
	]

	it("a direction change re-measures the handles once they are rendered on their new sides, not before", async () => {
		const { b, flow } = await openFourBlockRun("TB")
		measure(b, FOUR_SIZES)
		await flushFrames()
		flow.updateNodeInternals.mockClear()
		b.setDirection("LR")
		// read now, the terminals' handles (whose box doesn't change with the direction) would keep their old side
		expect(flow.updateNodeInternals).not.toHaveBeenCalled()
		await nextTick()
		expect(flow.updateNodeInternals).toHaveBeenCalledWith()
	})

	it("a run opened, then the saved playbook with the same ids loaded: not moved, no toast, not dirty", async () => {
		const { b, flow } = await openFourBlockRun("TB")
		measure(b, FOUR_SIZES)
		await flushFrames()
		// Vue Flow still holds the run's (result-grown) sizes for these ids
		expect(flow.nodes.value.find(n => n.id === "extract_indicator_1")?.dimensions.width).toBe(360)
		// what the saved playbook's cards really paint; extract_indicator_1 answers the forced re-measure late, so
		// only the 360px Vue Flow still holds for it could be read meanwhile, and must not be
		dom.set("decision_1", [300, 200])
		dom.set(START_ID, [300, 120])
		dom.set(END_ID, [280, 120])
		sizes.clear()
		ui.message.info.mockReset()
		await load(b, playbook("s6", false, SIDE))
		await flushFrames()
		expect(flow.updateNodeInternals).toHaveBeenCalled()
		expect(positions(b)).toEqual({ extract_indicator_1: { x: 0, y: 0 }, decision_1: { x: 330, y: 0 } })
		measure(b, { extract_indicator_1: [300, 200] })
		await flushFrames()
		expect(positions(b)).toEqual({ extract_indicator_1: { x: 0, y: 0 }, decision_1: { x: 330, y: 0 } })
		expect(overlapToasts()).toEqual([])
		expect(b.isDirty.value).toBe(false)
		expect(overlaps(b)).toEqual([])
	})

	it("a run's sizes never spread a reopened run whose cards paint smaller", async () => {
		const { b } = await openFourBlockRun("TB")
		measure(b, FOUR_SIZES)
		await flushFrames()
		measure(b, { format_1: [360, 2000] })
		await flushFrames()
		// the same run reopened: its cards paint the run's own sizes, never the 2000px left on format_1
		for (const [id, [w, hh]] of Object.entries(FOUR_SIZES)) dom.set(id, [w, hh])
		sizes.clear()
		api.runStatus.mockResolvedValue({ data: fourBlockRun("TB") })
		await b.openRun("r1")
		await settle()
		await flushFrames()
		const after = positions(b)
		// post_search_observations_1 sits below format_1's real 480px (plus the margin), not below 2000px
		expect(after.post_search_observations_1.y).toBeLessThan(after.format_1.y + 1000)
		expect(overlaps(b)).toEqual([])
		expect(b.isDirty.value).toBe(false)
	})
})

describe("a launch takes the canvas from an armed saved check", () => {
	it("result growth after a launch is a view correction: no toast, not dirty", async () => {
		const { b } = await makeBuilder()
		const laid = [
			{ id: "a", type: "virustotal_ioc", position: { x: 0, y: 0 } },
			{ id: "b", type: "virustotal_ioc", position: { x: 0, y: 300 } }
		]
		// nothing measured at load: the saved check stays armed, waiting for sizes
		await load(b, playbook("s7", false, laid))
		await flushFrames()
		api.run.mockResolvedValue({ data: { run_id: "r9" } })
		await b.launch()
		await settle()
		// the results grow the cards into each other
		measure(b, { a: [300, 500], b: [300, 500], [START_ID]: [300, 120], [END_ID]: [280, 120] })
		await flushFrames()
		expect(overlaps(b)).toEqual([])
		expect(overlapToasts()).toEqual([])
		expect(b.isDirty.value).toBe(false)
	})
})

describe("the fit after a move", () => {
	it("runs once Vue Flow's store holds the moved positions", async () => {
		const { b, flow } = await openFourBlockRun("TB")
		measure(b, FOUR_SIZES)
		await flushFrames()
		expect(flow.fits).toHaveLength(1)
		expect(flow.fits[0]).toEqual(positions(b))
	})
})

describe("the burst cap", () => {
	it("a pass the cap refused runs when the burst ends", async () => {
		const { b } = await openFourBlockRun("TB")
		measure(b, FOUR_SIZES)
		await flushFrames()
		let h0 = 480
		for (let i = 0; i < MAX_RESOLVE_PASSES + 2; i++) {
			h0 += 600
			measure(b, { format_1: [360, h0] })
			await flushFrames()
		}
		// the last growth was refused by the cap: still overlapping
		expect(overlaps(b).length).toBeGreaterThan(0)
		vi.advanceTimersByTime(1000)
		await flushFrames()
		expect(overlaps(b)).toEqual([])
	})
})

describe("pB-4: a load's fit waits for measurement", () => {
	it("never fits before the cards are measured, then fits exactly once", async () => {
		const { b, flow } = await openFourBlockRun("TB")
		// the old 400ms timer fitted here, before Vue Flow had the cards' sizes
		vi.advanceTimersByTime(400)
		await settle()
		await flushFrames()
		expect(flow.fitView).not.toHaveBeenCalled()
		measure(b, FOUR_SIZES)
		await flushFrames()
		// the fake canvas has no setViewport or size, so the fit falls back to Vue Flow's own fitView
		expect(flow.fitView).toHaveBeenCalledTimes(1)
		// the deadline finds the fit done and does nothing
		vi.advanceTimersByTime(FIT_DEADLINE_MS)
		await flushFrames()
		expect(flow.fitView).toHaveBeenCalledTimes(1)
	})

	it("fits anyway once the deadline passes without a measurement", async () => {
		const { flow } = await openFourBlockRun("TB")
		await flushFrames()
		expect(flow.fitView).not.toHaveBeenCalled()
		vi.advanceTimersByTime(FIT_DEADLINE_MS)
		await settle()
		expect(flow.fitView).toHaveBeenCalledTimes(1)
		await flushFrames()
		expect(flow.fitView).toHaveBeenCalledTimes(1)
	})

	it("a second load replaces the first load's deadline", async () => {
		const { b, flow } = await openFourBlockRun("TB")
		vi.advanceTimersByTime(1000)
		api.runStatus.mockResolvedValue({ data: { ...fourBlockRun("TB"), run_id: "r2" } })
		await b.openRun("r2")
		await settle()
		// the first load's deadline passes: it belongs to a load that was replaced
		vi.advanceTimersByTime(FIT_DEADLINE_MS - 1000)
		await settle()
		expect(flow.fitView).not.toHaveBeenCalled()
		// the second load's deadline fits once
		vi.advanceTimersByTime(1000)
		await settle()
		expect(flow.fitView).toHaveBeenCalledTimes(1)
	})
})

describe("pB-4: the fit into the visible canvas", () => {
	const CANVAS = { width: 1000, height: 700 }
	/** The four-block run on a sized canvas, with the Build pane open over it (a 1024px window: overlay mode). */
	async function sizedRun() {
		const made = await makeBuilder(CANVAS)
		api.runStatus.mockResolvedValue({ data: fourBlockRun("TB") })
		await made.b.openRun("r1")
		await settle()
		made.b.ws.expand("left")
		await settle()
		expect(made.b.ws.leftState.value).toBe("overlay")
		return made
	}
	function lastViewport(flow: FakeFlow): ViewportTransform {
		const calls = flow.setViewport.mock.calls
		expect(calls.length).toBeGreaterThan(0)
		return calls[calls.length - 1][0]
	}

	it("fits a load beside the open Build pane, at a readable zoom", async () => {
		const { b, flow } = await sizedRun()
		measure(b, FOUR_SIZES)
		await flushFrames()
		expect(flow.fitView).not.toHaveBeenCalled()
		expect(flow.setViewport).toHaveBeenCalledTimes(1)
		const vp = lastViewport(flow)
		expect(vp.zoom).toBeGreaterThanOrEqual(READABLE_FIT_ZOOM)
		const paneRight = RAIL_WIDTH + b.ws.left.effectiveWidth.value
		expect(paneRight).toBeGreaterThan(RAIL_WIDTH)
		const bounds = boundsOf([...blockRects(b), ...terminalRects(b)])
		if (!bounds) throw new Error("nothing measured")
		// the graph's left edge on screen is right of the pane: no block sits under it
		expect(bounds.x * vp.zoom + vp.x).toBeGreaterThanOrEqual(paneRight)
	})

	it("the toolbar's Fit and Shift+1 show every block, and a later layout correction keeps that fit", async () => {
		const { b, flow } = await sizedRun()
		measure(b, FOUR_SIZES)
		await flushFrames()
		b.fitCanvas()
		await settle()
		const fitted = lastViewport(flow)
		expect(fitted.zoom).toBeLessThan(READABLE_FIT_ZOOM)
		// a card grows into its neighbour: the resolver moves it and refits the view the Fit left, still with no floor
		const before = flow.setViewport.mock.calls.length
		measure(b, { format_1: [360, 1400] })
		await flushFrames()
		expect(flow.setViewport.mock.calls.length).toBeGreaterThan(before)
		expect(lastViewport(flow).zoom).toBeLessThan(READABLE_FIT_ZOOM)
		// Shift+1 is the same Fit
		flow.setViewport.mockClear()
		window.dispatchEvent(new KeyboardEvent("keydown", { key: "!", code: "Digit1", shiftKey: true, bubbles: true }))
		await settle()
		expect(flow.setViewport).toHaveBeenCalledTimes(1)
		expect(lastViewport(flow).zoom).toBeLessThan(READABLE_FIT_ZOOM)
	})
})
