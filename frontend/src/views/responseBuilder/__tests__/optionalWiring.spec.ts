/**
 * CF-8, the builder's own wiring of optional bindings (createBuilder, not only the pure helpers): the writers set and
 * remove `optional` / `default` (off removes both, so the saved JSON is the old graph's); re-picking the source block
 * keeps them, a literal, entity or item binding or a block_status / block_error path drops them; the validate payload
 * and the saved graph carry them unchanged; undo, redo and paste keep them.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookNodeTypesResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { buildClipboard, setClipboard } from "@/components/responseBuilder/paste"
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
function nodeTypesCf8(): PlaybookNodeTypesResponse {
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

function savedPlaybook() {
	return {
		id: "8",
		name: "Summary with a fallback",
		description: "",
		tags: [],
		enabled: true,
		is_template: false,
		node_count: 3,
		graph: {
			nodes: [
				{ id: "a", type: "virustotal_ioc", position: { x: 0, y: 0 }, inputs: { ioc: { entity: "ip" } } },
				{ id: "o", type: "virustotal_ioc", position: { x: 0, y: 300 }, inputs: { ioc: { entity: "ip" } } },
				{
					id: "s",
					type: "format",
					position: { x: 400, y: 0 },
					inputs: { template: "{value1}", value1: { node: "a", path: "ioc", optional: true, default: "A did not run" }, value2: { node: "a", path: "ioc" } }
				}
			],
			edges: [{ source: "a", target: "s" }],
			meta: { layout: { direction: "LR" } }
		}
	}
}

async function loaded(): Promise<Builder> {
	const b = await makeBuilder()
	api.libraryItem.mockResolvedValue({ data: { success: true, playbook: savedPlaybook() } })
	await b.loadPlaybook("8")
	await settle()
	return b
}
function block(b: Builder, id: string) {
	const n = b.nodes.value.find(x => x.id === id)
	if (!n) throw new Error(`no block ${id}`)
	return n
}
const bind = (b: Builder, id: string, name: string) => block(b, id).data.bindings[name]
function key(k: string, shift = false) {
	window.dispatchEvent(new KeyboardEvent("keydown", { key: k, ctrlKey: true, shiftKey: shift, bubbles: true }))
}

beforeEach(() => {
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesCf8() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runHistory.mockImplementation(async () => ({ data: { success: true, message: "", runs: [] } }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
	vi.restoreAllMocks()
	wrapper?.unmount()
	wrapper = null
})

describe("the writers", () => {
	it("setNodeRefOptional / setNodeRefDefault write the keys; off removes both; clear removes both", async () => {
		const b = await loaded()
		const s = block(b, "s")
		b.setNodeRefOptional(s, "value2", true)
		b.setNodeRefDefault(s, "value2", " n/a ")
		expect(bind(b, "s", "value2")).toEqual({ node: "a", path: "ioc", optional: true, default: " n/a " })
		b.setNodeRefDefault(s, "value2", "")
		expect(bind(b, "s", "value2")).toEqual({ node: "a", path: "ioc", optional: true })
		b.setNodeRefDefault(s, "value2", "x")
		b.setNodeRefOptional(s, "value2", false)
		expect(JSON.stringify(bind(b, "s", "value2"))).toBe(JSON.stringify({ node: "a", path: "ioc" }))
		b.clearNodeRefOptional(s, "value1")
		expect(bind(b, "s", "value1")).toEqual({ node: "a", path: "ioc" })
		// a default is never set on a binding that isn't optional, nor on a literal
		b.setNodeRefDefault(s, "value1", "x")
		expect(bind(b, "s", "value1")).toEqual({ node: "a", path: "ioc" })
		b.setNodeRefOptional(s, "template", true)
		expect(bind(b, "s", "template")).toBe("{value1}")
	})

	it("re-picking the source block keeps the pair; a literal, entity or item binding, or a meta path, drops it", async () => {
		const b = await loaded()
		const s = block(b, "s")
		b.onBindSelect(s, "value1", "__node__:o")
		expect(bind(b, "s", "value1")).toEqual({ node: "o", path: "", optional: true, default: "A did not run" })
		b.setNodeRefPath(s, "value1", "ioc")
		expect(bind(b, "s", "value1")).toEqual({ node: "o", path: "ioc", optional: true, default: "A did not run" })
		b.setNodeRefPath(s, "value1", "block_status")
		expect(bind(b, "s", "value1")).toEqual({ node: "o", path: "block_status" })
		for (const v of ["__literal__", "ip", "__item__"]) {
			b.setNodeRefOptional(s, "value2", true)
			b.onBindSelect(s, "value2", v)
			const now = bind(b, "s", "value2")
			expect(typeof now === "object" && now !== null && ("optional" in now || "default" in now)).toBe(false)
			b.onBindSelect(s, "value2", "__node__:a")
		}
	})
})

describe("the payloads", () => {
	it("validate and save carry optional / default unchanged", async () => {
		const b = await loaded()
		api.validateGraph.mockResolvedValue({ data: { success: true, message: "ok", issues: [] } })
		await b.validateNow()
		api.updateLibrary.mockResolvedValue({ data: { success: true, playbook: null } })
		await b.saveInPlace()
		const sent = [api.validateGraph.mock.calls[0][0], api.updateLibrary.mock.calls[0][1].graph]
		for (const g of sent) {
			const s = g.nodes.find((n: { id: string }) => n.id === "s")
			expect(JSON.stringify(s.inputs.value1)).toBe(JSON.stringify({ node: "a", path: "ioc", optional: true, default: "A did not run" }))
			expect(JSON.stringify(s.inputs.value2)).toBe(JSON.stringify({ node: "a", path: "ioc" }))
		}
	})
})

describe("loading and the issues list", () => {
	it("a loaded for-each list loses optional / default (never optional on the canvas): no client row, none sent", async () => {
		const b = await makeBuilder()
		const saved = savedPlaybook()
		const nodes: Record<string, unknown>[] = [
			...saved.graph.nodes,
			{
				id: "fe",
				type: "format",
				position: { x: 800, y: 0 },
				inputs: { template: "{item}" },
				foreach: { node: "a", path: "items", optional: true, default: "none" }
			}
		]
		const pb = { ...saved, graph: { ...saved.graph, nodes } }
		api.libraryItem.mockResolvedValue({ data: { success: true, playbook: pb } })
		await b.loadPlaybook("8")
		await settle()
		expect(JSON.stringify(block(b, "fe").data.foreach)).toBe(JSON.stringify({ node: "a", path: "items" }))
		expect(b.issues.value.filter(i => i.nodeId === "fe")).toEqual([])
		api.validateGraph.mockResolvedValue({ data: { success: true, message: "ok", issues: [] } })
		await b.validateNow()
		const fe = api.validateGraph.mock.calls[0][0].nodes.find((n: { id: string }) => n.id === "fe")
		expect(fe.foreach).toEqual({ node: "a", path: "items" })
	})

	it("judges a default against the catalogue's binding_default_max", async () => {
		// the catalogue is cached across builders: start from an empty one so this answer is read
		resetCatalog()
		api.nodeTypes.mockImplementation(async () => ({ data: { ...nodeTypesCf8(), binding_default_max: 50 } }))
		const b = await loaded()
		expect(b.issues.value.filter(i => i.kind === "invalid-binding-default")).toEqual([])
		b.setNodeRefDefault(block(b, "s"), "value1", "z".repeat(51))
		await nextTick()
		expect(b.issues.value.filter(i => i.kind === "invalid-binding-default").map(i => i.input)).toEqual(["value1"])
		resetCatalog()
	})
})

describe("undo, redo and paste", () => {
	it("an undo restores the pair a later edit removed; a redo removes it again", async () => {
		let now = 1_700_000_000_000
		vi.spyOn(Date, "now").mockImplementation(() => now)
		const b = await loaded()
		await settle()
		now += 60_000
		b.setNodeRefOptional(block(b, "s"), "value1", false)
		await settle()
		expect(bind(b, "s", "value1")).toEqual({ node: "a", path: "ioc" })
		now += 60_000
		key("z")
		await settle()
		expect(bind(b, "s", "value1")).toEqual({ node: "a", path: "ioc", optional: true, default: "A did not run" })
		now += 60_000
		key("z", true)
		await settle()
		expect(bind(b, "s", "value1")).toEqual({ node: "a", path: "ioc" })
	})

	it("a paste keeps the copied optional binding, re-pointed to the pasted source", async () => {
		const b = await loaded()
		const clip = buildClipboard(
			[
				{ id: "a", type: "virustotal_ioc", position: { x: 0, y: 0 }, bindings: { ioc: { entity: "ip" } }, foreach: null, params: {}, name: null, notes: null },
				{
					id: "s",
					type: "format",
					position: { x: 400, y: 0 },
					bindings: { template: "{value1}", value1: { node: "a", path: "ioc", optional: true, default: "A did not run" } },
					foreach: null,
					params: {},
					name: null,
					notes: null
				}
			],
			[{ source: "a", target: "s", branch: null }],
			["a", "s"]
		)
		setClipboard(clip, "ana")
		const before = new Set(b.nodes.value.map(n => n.id))
		key("v")
		await settle()
		const added = b.nodes.value.filter(n => !before.has(n.id))
		expect(added).toHaveLength(2)
		const src = added.find(n => n.data.def.type === "virustotal_ioc")
		const fmt = added.find(n => n.data.def.type === "format")
		expect(fmt?.data.bindings.value1).toEqual({ node: src?.id, path: "ioc", optional: true, default: "A did not run" })
	})
})
