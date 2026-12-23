import type { GraphEdge, GraphNode, VueFlowStore } from "@vue-flow/core"
/**
 * PB-11 in the builder (a real createBuilder, a mocked API):
 * - the leave guard answers the navigation exactly once, whatever closes its dialog (Esc, the X, a mask click: Stay);
 * - the builder's own handler is the only delete path (Vue Flow's key is off): a delete key with the focus on a button
 *   outside the canvas deletes nothing, Delete never removes a connection and Backspace does, and a block removed by
 *   Backspace goes through removeNodes (the bindings that read it are cleared, with the toast); each delete is one
 *   undo step (one Ctrl+Z restores a removed connection, or a block and a connection removed together);
 * - drawing an edge that would close a data cycle (B already reads A's output) is refused, naming the circular chain.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookDetail } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { DATA_CYCLE_DRAW_TEXT } from "@/components/responseBuilder/edgeRouting"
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
	alertContext: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
const auth = vi.hoisted(() => ({ userName: "ana", canRespond: true, isAdmin: false, $onAction: () => () => {} }))
type LeaveGuard = (to: unknown, from: unknown, next: (v?: boolean) => void) => void
const hooks = vi.hoisted(() => ({ leave: null as LeaveGuard | null }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ globalCustomerCodes: { value: [] } })
}))
vi.mock("@/composables/useCustomerOptions", () => ({
	useCustomerOptions: () => ({
		options: { value: [{ label: "Acme (acme)", value: "acme" }] },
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
		useRouter: () => ({ replace: vi.fn(async () => {}), push: vi.fn(async () => {}) }),
		onBeforeRouteLeave: (fn: LeaveGuard) => {
			hooks.leave = fn
		}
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

const SAVED_ID = "12"

/** A saved playbook ana may update: `case` then `cm`, which reads case's id; one edge case -> cm. */
function saved(): PlaybookDetail {
	return {
		id: SAVED_ID,
		name: "Mine",
		description: "",
		tags: [],
		customer_code: "acme",
		enabled: true,
		is_template: false,
		node_count: 2,
		created_by: "ana",
		graph: {
			nodes: [
				{ id: "case", type: "case_from_alert", position: { x: 80, y: 150 }, inputs: {} },
				{ id: "cm", type: "alert_comment", position: { x: 640, y: 150 }, inputs: { body: { node: "case", path: "case_id" } } }
			],
			edges: [{ source: "case", target: "cm" }]
		}
	} as PlaybookDetail
}

beforeEach(() => {
	localStorage.clear()
	hooks.leave = null
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.libraryItem.mockImplementation(async () => ({ data: { success: true, playbook: saved() } }))
	api.validateGraph.mockResolvedValue({ data: { valid: true, message: "No issues", issues: [] } })
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	document.body.innerHTML = ""
})

async function loaded(): Promise<Builder> {
	const b = await makeBuilder()
	await b.loadPlaybook(SAVED_ID)
	await flushPromises()
	await nextTick()
	return b
}

interface LeaveDialog {
	onPositiveClick?: () => void
	onNegativeClick?: () => void
	onClose?: () => void
	onMaskClick?: () => void
	onEsc?: () => void
	onAfterLeave?: () => void
}

async function dirtyLeave(b: Builder): Promise<{ next: ReturnType<typeof vi.fn>; d: LeaveDialog }> {
	b.pbName.value = "changed"
	await nextTick()
	expect(b.isDirty.value).toBe(true)
	const next = vi.fn()
	ui.dialog.warning.mockClear()
	hooks.leave?.({}, {}, next)
	expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
	return { next, d: ui.dialog.warning.mock.calls[0][0] as LeaveDialog }
}

describe("the leave guard answers once, whatever closes it (PB-11)", () => {
	it("esc, the mask, the X and the close animation all stay, and answer once", async () => {
		const b = await loaded()
		for (const close of ["onEsc", "onMaskClick", "onClose", "onAfterLeave"] as const) {
			const { next, d } = await dirtyLeave(b)
			expect(next).not.toHaveBeenCalled()
			d[close]?.()
			d.onEsc?.()
			d.onMaskClick?.()
			d.onClose?.()
			d.onAfterLeave?.()
			expect(next).toHaveBeenCalledTimes(1)
			expect(next).toHaveBeenCalledWith(false)
		}
	})

	it("leave answers next() once, though the dialog's close follows it", async () => {
		const b = await loaded()
		const { next, d } = await dirtyLeave(b)
		d.onPositiveClick?.()
		d.onAfterLeave?.()
		d.onEsc?.()
		expect(next).toHaveBeenCalledTimes(1)
		expect(next).toHaveBeenCalledWith()
	})

	it("stay answers next(false) once", async () => {
		const b = await loaded()
		const { next, d } = await dirtyLeave(b)
		d.onNegativeClick?.()
		d.onAfterLeave?.()
		expect(next).toHaveBeenCalledTimes(1)
		expect(next).toHaveBeenCalledWith(false)
	})
})

/** The canvas instance onPaneReady receives, with the selection Vue Flow would hold. */
function fakeFlow(selNodes: { value: string[] }, selEdges: { value: string[] }): VueFlowStore {
	const store: Partial<VueFlowStore> = {
		viewport: ref({ x: 0, y: 0, zoom: 1 }),
		getSelectedNodes: computed(() => selNodes.value.map(id => ({ id }) as GraphNode)),
		getSelectedEdges: computed(() => selEdges.value.map(id => ({ id }) as GraphEdge))
	}
	return store as VueFlowStore
}

function press(key: string, ctrlKey = false) {
	const target = document.activeElement ?? document.body
	target.dispatchEvent(new KeyboardEvent("keydown", { key, ctrlKey, bubbles: true, cancelable: true }))
}

/** The canvas's edges by their ends (an undo gives a restored edge a new id). */
function ends(b: Builder): string[] {
	return b.edges.value.map(e => `${e.source}>${e.target}`).sort()
}

describe("the builder's own delete path is the only one (PB-11)", () => {
	it("a delete key with the focus on a button outside the canvas deletes nothing", async () => {
		const b = await loaded()
		const selNodes = ref<string[]>(["case"])
		const selEdges = ref<string[]>([])
		b.onPaneReady(fakeFlow(selNodes, selEdges))
		b.selectedId.value = "case"
		const button = document.createElement("button")
		button.textContent = "Block output"
		document.body.appendChild(button)
		button.focus()
		press("Backspace")
		press("Delete")
		await flushPromises()
		expect(b.nodes.value.map(n => n.id).sort()).toEqual(["case", "cm"])
		expect(b.nodes.value.find(n => n.id === "cm")?.data.bindings.body).toEqual({ node: "case", path: "case_id" })
	})

	it("delete keeps a selected connection, Backspace removes it (one undo step)", async () => {
		const b = await loaded()
		const edgeId = b.edges.value[0].id
		const selNodes = ref<string[]>([])
		const selEdges = ref<string[]>([edgeId, "spine-not-real"])
		b.onPaneReady(fakeFlow(selNodes, selEdges))
		b.selectedId.value = null
		;(document.activeElement as HTMLElement | null)?.blur?.()
		press("Delete")
		await flushPromises()
		expect(b.edges.value.map(e => e.id)).toEqual([edgeId])
		press("Backspace")
		await flushPromises()
		expect(b.edges.value).toEqual([])
		expect(b.nodes.value.map(n => n.id).sort()).toEqual(["case", "cm"])
		// one Ctrl+Z brings the connection back
		press("z", true)
		await flushPromises()
		expect(ends(b)).toEqual(["case>cm"])
	})

	it("backspace with a block and an unrelated connection selected removes both, and one Ctrl+Z restores both", async () => {
		const three = saved()
		three.graph.nodes.push({ id: "cm2", type: "alert_comment", position: { x: 1200, y: 150 }, inputs: { body: "two" } })
		three.graph.edges.push({ source: "cm", target: "cm2" })
		api.libraryItem.mockImplementation(async () => ({ data: { success: true, playbook: three } }))
		const b = await loaded()
		expect(ends(b)).toEqual(["case>cm", "cm>cm2"])
		const unrelated = b.edges.value.find(e => e.source === "cm" && e.target === "cm2")?.id ?? ""
		const selNodes = ref<string[]>(["case"])
		const selEdges = ref<string[]>([unrelated])
		b.onPaneReady(fakeFlow(selNodes, selEdges))
		b.selectedId.value = "case"
		;(document.activeElement as HTMLElement | null)?.blur?.()
		press("Backspace")
		await flushPromises()
		expect(b.nodes.value.map(n => n.id).sort()).toEqual(["cm", "cm2"])
		expect(b.edges.value).toEqual([])
		expect(b.nodes.value.find(n => n.id === "cm")?.data.bindings.body).toBe("")
		press("z", true)
		await flushPromises()
		expect(b.nodes.value.map(n => n.id).sort()).toEqual(["case", "cm", "cm2"])
		expect(ends(b)).toEqual(["case>cm", "cm>cm2"])
		expect(b.nodes.value.find(n => n.id === "cm")?.data.bindings.body).toEqual({ node: "case", path: "case_id" })
	})

	it("backspace on a selected block removes it through removeNodes: what read it is cleared and named", async () => {
		const b = await loaded()
		const selNodes = ref<string[]>(["case"])
		const selEdges = ref<string[]>([])
		b.onPaneReady(fakeFlow(selNodes, selEdges))
		b.selectedId.value = "case"
		;(document.activeElement as HTMLElement | null)?.blur?.()
		ui.message.info.mockClear()
		press("Backspace")
		await flushPromises()
		expect(b.nodes.value.map(n => n.id)).toEqual(["cm"])
		expect(b.edges.value).toEqual([])
		expect(b.nodes.value[0].data.bindings.body).toBe("")
		expect(ui.message.info).toHaveBeenCalledTimes(1)
	})
})

describe("an edge that would close a data cycle is refused (PB-11)", () => {
	it("cm reads case's output: an edge cm -> case is refused, naming the circular chain", async () => {
		const b = await loaded()
		b.edges.value = []
		await nextTick()
		ui.message.warning.mockClear()
		expect(b.isValidConnection({ source: "cm", target: "case" })).toBe(false)
		b.onConnect({ source: "cm", target: "case" })
		expect(b.edges.value).toEqual([])
		expect(ui.message.warning).toHaveBeenCalledWith(DATA_CYCLE_DRAW_TEXT)
		// the other way is the binding's own direction: allowed
		expect(b.isValidConnection({ source: "case", target: "cm" })).toBe(true)
		b.onConnect({ source: "case", target: "cm" })
		expect(b.edges.value.map(e => `${e.source}>${e.target}`)).toEqual(["case>cm"])
	})

	// Vue Flow drops every edge this refuses: a playbook opened with the library's Run lost all its connections
	it("being in Run is no reason to refuse a connection the playbook already has", async () => {
		const b = await loaded()
		b.edges.value = []
		b.setMode("run")
		await nextTick()
		expect(b.canvasReadOnly.value).toBe(true)
		expect(b.isValidConnection({ source: "case", target: "cm" })).toBe(true)
	})
})
