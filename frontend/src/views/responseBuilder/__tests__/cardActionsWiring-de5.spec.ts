/**
 * DE-5 through the builder itself (createBuilder): on a laptop (a 1167px window, where both panes are rails) a
 * double-click on a block opens its settings over the canvas (Build: the right pane's Block tab; in Run, its results),
 * a card's "View results" opens the Data pane on that block's results, never a block pinned there earlier, and its
 * "Review approval" / "Answer" (openBlockDecision) opens the Run pane (left), where the decision is taken. Start and
 * End belong to the run: a double-click opens the Run pane. A plain click still only selects.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { FlowNode } from "../useBuilder"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { resetCatalog } from "@/components/responseBuilder/useCatalog"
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

function block(id: string, x: number): FlowNode {
	const def = nodeTypesD13().node_types.find(t => t.type === "virustotal_ioc")
	if (!def) throw new Error("no virustotal_ioc type in the fixture")
	return {
		id,
		type: "playbook",
		position: { x, y: 40 },
		data: { def, bindings: { ioc: { entity: "ip" } }, result: { node_id: id, node_type: def.type, status: "ok", summary: "Looked up" }, params: {}, foreach: null, name: `${id}_1`, nameCustom: false }
	}
}

async function withBlocks(): Promise<Builder> {
	const b = await makeBuilder()
	b.nodes.value = [block("n1", 0), block("n2", 400)]
	await flushPromises()
	return b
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

describe("card actions and the double-click (DE-5)", () => {
	it("runs in overlay mode at 1167px: both panes start as rails", async () => {
		const b = await withBlocks()
		expect(b.ws.mode.value).toBe("overlay")
		expect(b.ws.leftState.value).toBe("rail")
		expect(b.ws.rightState.value).toBe("rail")
	})

	it("view results: selects the block and opens the Data pane over the canvas on its results, dropping an earlier pin", async () => {
		const b = await withBlocks()
		b.dataPinnedId.value = "n2"
		b.dataTab.value = "logs"
		b.openBlockResults("n1")
		expect(b.mode.value).toBe("run")
		expect(b.selectedId.value).toBe("n1")
		expect(b.dataTab.value).toBe("results")
		expect(b.dataPinnedId.value).toBeNull()
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.ws.rightState.value).toBe("overlay")
	})

	it("a double-click on a block (Build) opens its settings over the canvas: the right pane, on its Block tab", async () => {
		const b = await withBlocks()
		expect(b.mode.value).toBe("build")
		b.inspectorTab.value = "playbook"
		const before = b.configureRequest.value
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.selectedId.value).toBe("n1")
		expect(b.mode.value).toBe("build")
		expect(b.inspectorTab.value).toBe("block")
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.ws.rightState.value).toBe("overlay")
		expect(b.ws.leftState.value).toBe("rail")
		expect(b.configureRequest.value).toBe(before + 1)
	})

	it("openBlockConfig goes back to Build from Run: the block's settings, in the right pane", async () => {
		const b = await withBlocks()
		b.openBlockResults("n2")
		expect(b.mode.value).toBe("run")
		b.inspectorTab.value = "playbook"
		const before = b.configureRequest.value
		b.openBlockConfig("n1")
		expect(b.selectedId.value).toBe("n1")
		expect(b.mode.value).toBe("build")
		expect(b.inspectorTab.value).toBe("block")
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.configureRequest.value).toBe(before + 1)
	})

	it("a double-click on a block in Run opens its results, not its settings", async () => {
		const b = await withBlocks()
		b.setMode("run")
		b.dataPinnedId.value = "n2"
		b.dataTab.value = "logs"
		const before = b.configureRequest.value
		b.onNodeDoubleClick({ node: { id: "n1" } })
		expect(b.selectedId.value).toBe("n1")
		expect(b.mode.value).toBe("run")
		expect(b.dataTab.value).toBe("results")
		expect(b.dataPinnedId.value).toBeNull()
		expect(b.ws.overlayOpen.value).toBe("right")
		expect(b.configureRequest.value).toBe(before)
	})

	for (const [name, id] of [
		["Start", "START_ID"],
		["End", "END_ID"]
	] as const) {
		it(`a double-click on ${name} opens the Run pane (left), in Run, from either mode`, async () => {
			const b = await withBlocks()
			for (const from of ["build", "run"] as const) {
				b.setMode(from)
				b.ws.collapse("left")
				b.onNodeDoubleClick({ node: { id: b[id] } })
				expect(b.selectedId.value, from).toBe(b[id])
				expect(b.mode.value, from).toBe("run")
				expect(b.ws.overlayOpen.value, from).toBe("left")
				expect(b.ws.leftState.value, from).toBe("overlay")
			}
		})
	}

	it("review approval / Answer (openBlockDecision) moves the overlay from the Data pane to the Run pane, in Run", async () => {
		const b = await withBlocks()
		b.openBlockResults("n2")
		expect(b.ws.overlayOpen.value).toBe("right")
		const before = b.configureRequest.value
		b.openBlockDecision("n1")
		expect(b.selectedId.value).toBe("n1")
		expect(b.mode.value).toBe("run")
		expect(b.ws.overlayOpen.value).toBe("left")
		expect(b.ws.leftState.value).toBe("overlay")
		expect(b.ws.rightState.value).toBe("rail")
		expect(b.configureRequest.value).toBe(before)
	})

	it("review approval / Answer from Build (a block's settings open) switches to Run and opens the Run pane", async () => {
		const b = await withBlocks()
		b.onNodeDoubleClick({ node: { id: "n2" } })
		expect(b.mode.value).toBe("build")
		expect(b.ws.overlayOpen.value).toBe("right")
		b.openBlockDecision("n1")
		expect(b.selectedId.value).toBe("n1")
		expect(b.mode.value).toBe("run")
		expect(b.ws.overlayOpen.value).toBe("left")
		expect(b.ws.rightState.value).toBe("rail")
	})

	it("an unknown block changes nothing", async () => {
		const b = await withBlocks()
		b.dataTab.value = "logs"
		const before = b.configureRequest.value
		b.openBlockResults("ghost")
		b.openBlockConfig("ghost")
		b.openBlockDecision("ghost")
		expect(b.selectedId.value).toBeNull()
		expect(b.mode.value).toBe("build")
		expect(b.dataTab.value).toBe("logs")
		expect(b.ws.overlayOpen.value).toBeNull()
		expect(b.configureRequest.value).toBe(before)
	})

	it("a plain click still only selects: nothing opens", async () => {
		const b = await withBlocks()
		b.onNodeClick({ node: { id: "n1" } })
		expect(b.selectedId.value).toBe("n1")
		expect(b.ws.overlayOpen.value).toBeNull()
		expect(b.ws.leftState.value).toBe("rail")
		expect(b.ws.rightState.value).toBe("rail")
		expect(b.mode.value).toBe("build")
	})
	it("a double-click on a block stops there, so it never reaches the zoom pane (Start and End have no nopan class)", async () => {
		const b = await withBlocks()
		const event = new MouseEvent("dblclick", { bubbles: true })
		const stop = vi.spyOn(event, "stopPropagation")
		b.onNodeDoubleClick({ event, node: { id: b.START_ID } })
		expect(stop).toHaveBeenCalledTimes(1)
		expect(b.selectedId.value).toBe(b.START_ID)
		expect(b.mode.value).toBe("run")
	})

	it("through the DOM: a dblclick handled on a node wrapper never reaches the pane above it", async () => {
		const b = await withBlocks()
		const pane = document.createElement("div")
		const wrapper = document.createElement("div")
		pane.appendChild(wrapper)
		document.body.appendChild(pane)
		const onPane = vi.fn()
		pane.addEventListener("dblclick", onPane)
		wrapper.addEventListener("dblclick", event => b.onNodeDoubleClick({ event, node: { id: "n1" } }))
		wrapper.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }))
		expect(onPane).not.toHaveBeenCalled()
		expect(b.selectedId.value).toBe("n1")
		pane.remove()
	})
})
