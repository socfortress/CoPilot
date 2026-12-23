import type { VueFlowStore } from "@vue-flow/core"
/**
 * DE-5c + DE-6 through the builder itself (createBuilder, a 1167px laptop window):
 * - DE-5c: "View results" (the Data pane, right), "Review approval" / "Answer" (openBlockDecision: the Run pane, left)
 *   and the double-click (openBlockConfig: the block's settings, the right pane in Build) first pan a card that is
 *   partly outside the canvas fully into view (setViewport, same zoom, the smallest move), before its pane opens; a card
 *   already in view, Start/End and a builder with no canvas yet don't move anything. The visible part is the canvas once
 *   the pane is open: here (overlay) the pane floats over its own side; at 1400px (docked) a folded pane's width is taken
 *   from the canvas's right edge. The canvas toolbar's foot (CANVAS_TOOLBAR_SAFE) is always kept clear.
 * - DE-6: the canvas edges start with the Start -> roots and leaves -> End spine (drawn first, so under the real edges);
 *   writing them back never puts a spine edge or a terminal into `edges`, and no validate, launch or dry run sends one.
 *   No spine edge ever gets a run state (it stays neutral).
 */
import type { VueWrapper } from "@vue/test-utils"
import type { FlowNode } from "../useBuilder"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { PANE_WIDTH, RIGHT_PANE } from "@/components/responseBuilder/prefs"
import { CANVAS_TOOLBAR_SAFE, REVEAL_MARGIN } from "@/components/responseBuilder/useBlockPlacement"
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
	updateLibrary: vi.fn(),
	saveLibrary: vi.fn(),
	deleteLibrary: vi.fn(),
	alertContext: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
const auth = vi.hoisted(() => ({ userName: "ana", canRespond: true, isAdmin: false, $onAction: () => () => {} }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ globalCustomerCodes: { value: [] as string[] } })
}))
vi.mock("@/composables/useCustomerOptions", () => ({
	useCustomerOptions: () => ({
		options: { value: [] },
		loading: { value: false },
		load: () => Promise.resolve(),
		reload: () => Promise.resolve()
	})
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
		useRouter: () => ({ replace: vi.fn(async () => {}), push: vi.fn(async () => {}), back: vi.fn() }),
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
	// a laptop: below the 1280px dock width, so both panes are rails that open over the canvas
	vi.stubGlobal("innerWidth", 1167)
})
afterAll(() => vi.unstubAllGlobals())

type Builder = ReturnType<typeof createBuilder>
let wrapper: VueWrapper | null = null

async function makeBuilder(): Promise<Builder> {
	const holder: { b: Builder | null } = { b: null }
	const Host = defineComponent({
		setup() {
			holder.b = createBuilder({ bodyRef: ref(null) })
			return () => h("div", { class: "rb-body" })
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	if (!holder.b) throw new Error("no builder")
	return holder.b
}

function block(id: string, x: number, y = 40): FlowNode {
	const def = nodeTypesD13().node_types.find(t => t.type === "virustotal_ioc")
	if (!def) throw new Error("no virustotal_ioc type in the fixture")
	return {
		id,
		type: "playbook",
		position: { x, y },
		data: { def, bindings: { ioc: { entity: "ip" } }, result: { node_id: id, node_type: def.type, status: "ok", summary: "Looked up" }, params: {}, foreach: null, name: `${id}_1`, nameCustom: false }
	}
}

beforeEach(() => {
	resetCatalog()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.validateGraph.mockResolvedValue({ data: { success: true, message: "ok", issues: [] } })
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	resetCatalog()
})

/** The canvas instance onPaneReady receives, built from the parts the builder uses. */
function asFlow(store: Partial<VueFlowStore>): VueFlowStore {
	return store as VueFlowStore
}

interface PanCall {
	vp: { x: number; y: number; zoom: number }
	duration: number | undefined
	overlayAtCall: string | null
}

function attachFlow(b: Builder, opts: { width?: number; height?: number; zoom?: number; size?: { width: number; height: number } | null } = {}) {
	const viewport = ref({ x: 0, y: 0, zoom: opts.zoom ?? 1 })
	const dimensions = ref({ width: opts.width ?? 800, height: opts.height ?? 600 })
	const calls: PanCall[] = []
	const size = opts.size === undefined ? { width: 280, height: 220 } : opts.size
	const setViewport = vi.fn(async (vp: { x: number; y: number; zoom: number }, o?: { duration?: number }) => {
		calls.push({ vp, duration: o?.duration, overlayAtCall: b.ws.overlayOpen.value })
		viewport.value = vp
		return true
	})
	const findNode = vi.fn(() => (size ? { dimensions: size } : undefined))
	b.onPaneReady(
		asFlow({
			viewport,
			dimensions,
			setViewport,
			setCenter: vi.fn(async () => true),
			getSelectedNodes: computed(() => []),
			removeSelectedNodes: vi.fn(),
			addSelectedNodes: vi.fn(),
			findNode: findNode as VueFlowStore["findNode"]
		})
	)
	return { viewport, dimensions, calls, setViewport }
}

// The fake canvas: 800×600. Its foot keeps the canvas toolbar clear; the right pane (a block's settings in Build, the
// Data pane in Run) floats over its right 440px and the left pane (the catalogue in Build, the Run pane in Run) over its
// left 380px (their default widths) on this overlay-mode window.
const FOOT = 600 - CANVAS_TOOLBAR_SAFE - REVEAL_MARGIN
const DATA_LEFT_EDGE = 800 - RIGHT_PANE.def
const BUILD_RIGHT_EDGE = PANE_WIDTH.def

describe("a card is panned fully into view before its pane opens (DE-5c)", () => {
	it("view results on a card past the canvas foot and under the Data pane: one pan, then the Data pane opens", async () => {
		const b = await makeBuilder()
		b.nodes.value = [block("n1", 0, 40), block("low", 300, 500)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockResults("low")
		expect(f.setViewport).toHaveBeenCalledTimes(1)
		// up above the toolbar's foot, and left of where the Data pane will float
		expect(f.calls[0].vp).toEqual({ x: DATA_LEFT_EDGE - REVEAL_MARGIN - (300 + 280), y: FOOT - (500 + 220), zoom: 1 })
		// the pan ran before the pane opened
		expect(f.calls[0].overlayAtCall).toBeNull()
		expect(f.calls[0].duration).toBe(200)
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.dataTab.value).toBe("results")
		expect(b.selectedId.value).toBe("low")
	})

	it("review approval / Answer (openBlockDecision) pans the same way before the Run pane opens", async () => {
		const b = await makeBuilder()
		b.nodes.value = [block("low", 300, 500)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockDecision("low")
		expect(f.setViewport).toHaveBeenCalledTimes(1)
		expect(f.calls[0].overlayAtCall).toBeNull()
		// out from under the Run pane, which floats over the canvas's left side
		expect(f.calls[0].vp).toEqual({ x: BUILD_RIGHT_EDGE + REVEAL_MARGIN - 300, y: FOOT - 720, zoom: 1 })
		expect(b.ws.overlayOpen.value).toBe("left")
		expect(b.mode.value).toBe("run")
		expect(b.selectedId.value).toBe("low")
	})

	it("openBlockConfig and a double-click (Build) pan the same way before the block's settings open in the right pane", async () => {
		const b = await makeBuilder()
		b.nodes.value = [block("low", 300, 500)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockConfig("low")
		expect(f.setViewport).toHaveBeenCalledTimes(1)
		expect(f.calls[0].overlayAtCall).toBeNull()
		// up above the toolbar's foot, and left of where the settings pane will float (the canvas's right side)
		expect(f.calls[0].vp).toEqual({ x: DATA_LEFT_EDGE - REVEAL_MARGIN - (300 + 280), y: FOOT - 720, zoom: 1 })
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.mode.value).toBe("build")
		expect(b.inspectorTab.value).toBe("block")
		// back where it was, then a double-click
		f.viewport.value = { x: 0, y: 0, zoom: 1 }
		b.onNodeDoubleClick({ node: { id: "low" } })
		expect(f.setViewport).toHaveBeenCalledTimes(2)
		expect(f.calls[1].vp).toEqual(f.calls[0].vp)
		expect(b.ws.overlayOpen.value).toBe("right")
	})

	it("a double-click in Run pans for the Data pane, where the block's results open", async () => {
		const b = await makeBuilder()
		b.nodes.value = [block("low", 300, 500)]
		await flushPromises()
		const f = attachFlow(b)
		b.setMode("run")
		b.onNodeDoubleClick({ node: { id: "low" } })
		expect(f.setViewport).toHaveBeenCalledTimes(1)
		expect(f.calls[0].overlayAtCall).toBeNull()
		expect(f.calls[0].vp).toEqual({ x: DATA_LEFT_EDGE - REVEAL_MARGIN - (300 + 280), y: FOOT - 720, zoom: 1 })
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.dataTab.value).toBe("results")
	})

	it("uses the card's painted size: a taller card moves further", async () => {
		const b = await makeBuilder()
		b.nodes.value = [block("low", 300, 300)]
		await flushPromises()
		const f = attachFlow(b, { size: { width: 300, height: 400 } })
		b.openBlockResults("low")
		expect(f.calls[0].vp.y).toBe(FOOT - (300 + 400))
		expect(f.calls[0].vp.x).toBe(DATA_LEFT_EDGE - REVEAL_MARGIN - (300 + 300))
	})

	it("an unmeasured card falls back to the card box", async () => {
		const b = await makeBuilder()
		b.nodes.value = [block("low", 300, 500)]
		await flushPromises()
		const f = attachFlow(b, { size: null })
		b.openBlockResults("low")
		expect(f.setViewport).toHaveBeenCalledTimes(1)
		expect(f.calls[0].vp.y).toBeLessThan(0)
	})

	it("a card already fully in view of what the pane leaves doesn't move the canvas", async () => {
		const b = await makeBuilder()
		// n1 left of where the right pane floats (results, settings), n2 right of where the Run pane floats
		b.nodes.value = [block("n1", 40, 40), block("n2", 450, 40)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockResults("n1")
		b.openBlockConfig("n1")
		expect(b.ws.overlayOpen.value).toBe("right")
		b.openBlockDecision("n2")
		expect(f.setViewport).not.toHaveBeenCalled()
		expect(b.ws.overlayOpen.value).toBe("left")
	})

	it("a card on the canvas's left is moved out from under the Run pane that opens over it (a decision)", async () => {
		const b = await makeBuilder()
		b.nodes.value = [block("n1", 40, 40)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockDecision("n1")
		expect(f.calls).toHaveLength(1)
		expect(f.calls[0].vp).toEqual({ x: BUILD_RIGHT_EDGE + REVEAL_MARGIN - 40, y: 0, zoom: 1 })
		const left = 40 + f.calls[0].vp.x
		expect(left).toBeGreaterThanOrEqual(BUILD_RIGHT_EDGE)
		expect(left + 280).toBeLessThanOrEqual(800)
	})

	it("a card on the canvas's right is moved out from under its settings pane, which opens over it (Build)", async () => {
		const b = await makeBuilder()
		b.nodes.value = [block("n2", 450, 40)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockConfig("n2")
		expect(f.calls).toHaveLength(1)
		expect(f.calls[0].vp).toEqual({ x: DATA_LEFT_EDGE - REVEAL_MARGIN - (450 + 280), y: 0, zoom: 1 })
		const left = 450 + f.calls[0].vp.x
		expect(left + 280).toBeLessThanOrEqual(DATA_LEFT_EDGE)
		expect(b.ws.overlayOpen.value).toBe("right")
	})

	it("start and End move nothing: their Run pane just opens", async () => {
		const b = await makeBuilder()
		b.nodes.value = [block("low", 300, 500)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockConfig(b.START_ID)
		b.onNodeDoubleClick({ node: { id: b.END_ID } })
		expect(f.setViewport).not.toHaveBeenCalled()
		expect(b.ws.overlayOpen.value).toBe("left")
		expect(b.mode.value).toBe("run")
	})

	it("a card at the bottom-left lands above the canvas toolbar, its action row clear of it", async () => {
		const b = await makeBuilder()
		b.nodes.value = [block("low", 20, 360)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockResults("low")
		expect(f.calls).toHaveLength(1)
		const foot = 360 + 220 + f.calls[0].vp.y
		expect(foot).toBe(600 - CANVAS_TOOLBAR_SAFE - REVEAL_MARGIN)
		expect(f.calls[0].vp.x).toBe(0)
	})
})

describe("at a docked width the card is revealed in the canvas the opening pane leaves (DE-5c)", () => {
	// 1400px: docked panes; the Data pane starts folded to its rail (1280-1439px, no run loaded), the Build pane open
	beforeEach(() => vi.stubGlobal("innerWidth", 1400))
	afterEach(() => vi.stubGlobal("innerWidth", 1167))

	it("view results with the Data pane folded: the pan leaves room for the pane's width, so the card stays whole once it docks", async () => {
		const b = await makeBuilder()
		expect(b.ws.docked.value).toBe(true)
		expect(b.ws.rightState.value).toBe("rail")
		b.nodes.value = [block("edge", 300, 40)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockResults("edge")
		expect(f.calls).toHaveLength(1)
		const narrowed = 800 - (RIGHT_PANE.def - RAIL_WIDTH)
		expect(f.calls[0].vp).toEqual({ x: narrowed - REVEAL_MARGIN - (300 + 280), y: 0, zoom: 1 })
		expect(b.ws.rightState.value).toBe("docked")
		// the pane docks and the canvas narrows: the card is still fully inside it
		f.dimensions.value = { width: narrowed, height: 600 }
		const left = 300 + f.viewport.value.x
		expect(left).toBeGreaterThanOrEqual(0)
		expect(left + 280).toBeLessThanOrEqual(narrowed)
	})

	it("a pane already docked open changes nothing: a card in view stays put", async () => {
		const b = await makeBuilder()
		b.ws.right.setCollapsed(false)
		b.nodes.value = [block("edge", 300, 40)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockResults("edge")
		expect(b.ws.leftState.value).toBe("docked")
		b.openBlockConfig("edge")
		b.openBlockDecision("edge")
		expect(f.setViewport).not.toHaveBeenCalled()
		expect(b.ws.rightState.value).toBe("docked")
		expect(b.ws.leftState.value).toBe("docked")
	})

	it("the maximized Data pane covers the canvas: nothing to reveal", async () => {
		const b = await makeBuilder()
		b.ws.right.setCollapsed(false)
		b.ws.toggleMaximize()
		expect(b.ws.rightState.value).toBe("maximized")
		b.nodes.value = [block("low", 300, 500)]
		await flushPromises()
		const f = attachFlow(b)
		b.openBlockResults("low")
		expect(f.setViewport).not.toHaveBeenCalled()
	})
})

describe("the Start → roots and leaves → End spine on the canvas (DE-6)", () => {
	function chain(b: Builder) {
		b.nodes.value = [block("a", 0, 40), block("b", 0, 300), block("c", 400, 40)]
		b.edges.value = [{ id: "e-ab", source: "a", target: "b" }]
	}

	it("the canvas edges start with the spine, before the real edges", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		const ids = b.flowEdges.value.map(e => e.id)
		expect(ids.slice(0, 4)).toEqual([`spine:${b.START_ID}->a`, `spine:${b.START_ID}->c`, `spine:b->${b.END_ID}`, `spine:c->${b.END_ID}`])
		expect(ids).toContain("e-ab")
		expect(ids.indexOf("e-ab")).toBeGreaterThan(3)
	})

	it("follows the blocks and edges as they change, and is gone on an empty canvas", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		b.edges.value = [...b.edges.value, { id: "e-bc", source: "b", target: "c" }]
		const spine = () => b.flowEdges.value.filter(e => e.id.startsWith("spine:")).map(e => e.id)
		expect(spine()).toEqual([`spine:${b.START_ID}->a`, `spine:c->${b.END_ID}`])
		b.nodes.value = []
		b.edges.value = []
		expect(spine()).toEqual([])
	})

	it("writing the canvas edges back (a drag, a connect) never puts a spine edge or a terminal into edges", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		b.flowEdges.value = [...b.flowEdges.value]
		expect(b.edges.value.map(e => e.id)).toEqual(["e-ab"])
		for (const e of b.edges.value) {
			expect(e.id.startsWith("spine:")).toBe(false)
			expect([e.source, e.target]).not.toContain(b.START_ID)
			expect([e.source, e.target]).not.toContain(b.END_ID)
		}
	})

	it("validate, a launch and a dry run send no spine edge and no Start/End", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		await b.validateNow()
		api.run.mockResolvedValue({ data: { run_id: "r1" } })
		await b.launch(true)
		await b.launch()
		const sent = [api.validateGraph.mock.calls.at(-1)?.[0], ...api.run.mock.calls.map(c => c[0].graph)]
		expect(api.validateGraph).toHaveBeenCalled()
		expect(api.run).toHaveBeenCalledTimes(2)
		for (const g of sent) {
			const text = JSON.stringify(g)
			expect(text).not.toContain("spine:")
			expect(text).not.toContain(b.START_ID)
			expect(text).not.toContain(b.END_ID)
			expect(g.edges).toEqual([{ source: "a", target: "b", branch: null }])
		}
	})

	it("save as and export JSON, run by the builder with the spine drawn, carry no spine edge and no Start/End", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		b.flowEdges.value = [...b.flowEdges.value]
		api.saveLibrary.mockResolvedValue({ data: { success: true, message: "ok", playbook: null } })
		b.saveAsScope.value = "acme"
		await b.saveAsCopy("Spine check")
		expect(api.saveLibrary).toHaveBeenCalledTimes(1)
		const saved = api.saveLibrary.mock.calls[0][0].graph
		// the export is the same saved graph, written into a file
		const parts: string[] = []
		const realBlob = globalThis.Blob
		const realUrl = globalThis.URL
		vi.stubGlobal(
			"Blob",
			class {
				constructor(chunks: string[]) {
					parts.push(chunks.join(""))
				}
			}
		)
		vi.stubGlobal("URL", { createObjectURL: () => "blob:x", revokeObjectURL: () => {} })
		const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
		try {
			b.exportJson()
		} finally {
			click.mockRestore()
			vi.stubGlobal("Blob", realBlob)
			vi.stubGlobal("URL", realUrl)
		}
		expect(parts).toHaveLength(1)
		for (const g of [saved, JSON.parse(parts[0])]) {
			const text = JSON.stringify(g)
			expect(text).not.toContain("spine:")
			expect(text).not.toContain(b.START_ID)
			expect(text).not.toContain(b.END_ID)
			expect(g.edges).toEqual([{ source: "a", target: "b", branch: null }])
		}
	})

	it("no spine edge is one of the run's own edge states, nor drawn as a playbook's connection", async () => {
		const b = await makeBuilder()
		chain(b)
		await flushPromises()
		b.runNodes.value = b.nodes.value.map(n => ({ node_id: n.id, node_type: n.data.def.type, status: "ok", summary: "done" }))
		const states = b.edgeRunStates.value
		const spine = b.flowEdges.value.filter(e => e.id.startsWith("spine:"))
		expect(spine.length).toBeGreaterThan(0)
		for (const s of spine) {
			expect(s.id in states).toBe(false)
			expect("type" in s && s.type).toBe("spine")
		}
		for (const id of Object.keys(states)) expect(id.startsWith("spine:")).toBe(false)
	})
})
