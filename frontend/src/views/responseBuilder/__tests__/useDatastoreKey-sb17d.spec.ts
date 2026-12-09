/**
 * SB-17D, the builder's own wiring of "Use in a read block" (createBuilder.useDatastoreKey, not only datastoreKeyUse):
 * a read still waiting for its key is filled (key, category, mode key; no block added); a read the analyst already
 * configured, or any other block, gets a new datastore read beside it with those bindings, and the Editor is shown
 * again; nothing is asked of Shuffle; one Undo puts the bindings back.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { BuilderNode } from "@/components/responseBuilder/useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { datastoreDefs, datastoreReadDef } from "@/components/responseBuilder/__tests__/fixtures/shuffleDatastore"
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
	shuffleWorkflows: vi.fn(),
	shuffleDatastoreCategories: vi.fn(),
	shuffleDatastoreKeys: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
const auth = vi.hoisted(() => ({ userName: "ana", canRespond: true, isAdmin: false, $onAction: () => () => {} }))
const routeState = vi.hoisted(() => ({ replace: vi.fn(async () => {}), push: vi.fn(async () => {}) }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ globalCustomerCodes: { value: [] as string[] } })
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
		useRouter: () => ({ replace: routeState.replace, push: routeState.push }),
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

const VT_DEF: PlaybookNodeType = {
	type: "virustotal_ioc",
	label: "VirusTotal",
	category: "enrichment",
	description: "",
	inputs: [{ name: "ioc", label: "IOC", kind: "literal", required: true }],
	required_scopes: ["analyst"],
	output_kind: "json",
	risk: "read"
}

function flowNode(id: string, def: PlaybookNodeType, bindings: Record<string, PlaybookBinding>, y = 40): BuilderNode {
	return { id, type: "playbook", position: { x: 0, y }, data: { def, bindings, result: null, params: {}, foreach: null, name: `${id}_1`, nameCustom: false } }
}

type Builder = ReturnType<typeof createBuilder>
let wrapper: VueWrapper | null = null
/** A clock the undo buffer reads: each step a second apart, so no two edits are merged into one undo step. */
let clock = 1_800_000_000_000

async function makeBuilder(nodes: BuilderNode[]): Promise<Builder> {
	const holder: { b: Builder | null } = { b: null }
	const Host = defineComponent({
		setup() {
			holder.b = createBuilder({ bodyRef: ref(null) })
			return () => h("div")
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	const builder = holder.b
	if (!builder) throw new Error("no builder")
	builder.nodes.value = nodes
	await flushPromises()
	clock += 2000
	return builder
}

function bindingsOf(b: Builder, id: string): Record<string, unknown> {
	const n = b.nodes.value.find(x => x.id === id)
	if (!n) throw new Error(`no block ${id}`)
	return { ...n.data.bindings }
}

function ctrlZ() {
	window.dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true }))
}

beforeEach(() => {
	resetCatalog()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	for (const f of Object.values(ui.message)) f.mockReset()
	routeState.replace.mockClear()
	clock = 1_800_000_000_000
	vi.spyOn(Date, "now").mockImplementation(() => clock)
	api.nodeTypes.mockImplementation(async () => {
		const nt = nodeTypesD13()
		nt.node_types = [...nt.node_types, ...datastoreDefs()]
		return { data: nt }
	})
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
	vi.restoreAllMocks()
})

describe("use in a read block (SB-17D wiring)", () => {
	it("fills a selected read still waiting for its key: key, category and mode key, no block added", async () => {
		const b = await makeBuilder([flowNode("r", datastoreReadDef(), { mode: "key", key: "", category: "" })])
		b.selectedId.value = "r"
		await flushPromises()
		b.useDatastoreKey("seen:1", "ops")
		await flushPromises()
		expect(b.nodes.value).toHaveLength(1)
		expect(bindingsOf(b, "r")).toMatchObject({ mode: "key", key: "seen:1", category: "ops" })
		expect(ui.message.success).toHaveBeenCalledTimes(1)
		expect(ui.message.success.mock.calls[0][0]).toContain("now reads the key seen:1")
		// nothing is asked of Shuffle
		expect(api.shuffleDatastoreKeys).not.toHaveBeenCalled()
		expect(api.shuffleDatastoreCategories).not.toHaveBeenCalled()
	})

	it("one undo puts the read's bindings back", async () => {
		const b = await makeBuilder([flowNode("r", datastoreReadDef(), { mode: "key", key: "", category: "" })])
		b.selectedId.value = "r"
		await flushPromises()
		clock += 2000
		b.useDatastoreKey("seen:1", "ops")
		await flushPromises()
		expect(bindingsOf(b, "r")).toMatchObject({ key: "seen:1", category: "ops" })
		clock += 2000
		ctrlZ()
		await flushPromises()
		expect(bindingsOf(b, "r")).toMatchObject({ mode: "key", key: "", category: "" })
	})

	it("never rewrites a read the analyst configured: a typed key or a list-mode read gets a new read beside it", async () => {
		const b = await makeBuilder([
			flowNode("typed", datastoreReadDef(), { mode: "key", key: "foo", category: "copilot" }),
			flowNode("lister", datastoreReadDef(), { mode: "list", key: "", category: "ops" }, 240)
		])
		for (const id of ["typed", "lister"]) {
			b.selectedId.value = id
			await flushPromises()
			b.useDatastoreKey("seen:1", "ops")
			await flushPromises()
		}
		expect(bindingsOf(b, "typed")).toMatchObject({ mode: "key", key: "foo", category: "copilot" })
		expect(bindingsOf(b, "lister")).toMatchObject({ mode: "list", key: "", category: "ops" })
		const added = b.nodes.value.filter(n => n.id !== "typed" && n.id !== "lister")
		expect(added).toHaveLength(2)
		for (const n of added) {
			expect(n.data.def.type).toBe("shuffle_datastore_read")
			expect(n.data.bindings).toMatchObject({ mode: "key", key: "seen:1", category: "ops" })
		}
	})

	it("with another block selected: adds a datastore read with the key and category and shows the Editor, selected", async () => {
		const b = await makeBuilder([flowNode("vt", VT_DEF, { ioc: "1.2.3.4" })])
		b.selectedId.value = "vt"
		await flushPromises()
		routeState.replace.mockClear()
		routeState.push.mockClear()
		b.useDatastoreKey("seen:2", "copilot")
		await flushPromises()
		expect(b.nodes.value).toHaveLength(2)
		const added = b.nodes.value.find(n => n.id !== "vt")
		expect(added?.data.def.type).toBe("shuffle_datastore_read")
		expect(added?.data.bindings).toMatchObject({ mode: "key", key: "seen:2", category: "copilot" })
		expect(bindingsOf(b, "vt")).toEqual({ ioc: "1.2.3.4" })
		expect(b.selectedId.value).toBe(added?.id)
		expect(ui.message.success.mock.calls[0][0]).toContain("to read the key seen:2")
		expect(b.editorCovered.value).toBe(false)
	})

	it("says so when this deployment doesn't offer the datastore read block", async () => {
		api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
		const b = await makeBuilder([flowNode("vt", VT_DEF, { ioc: "1.2.3.4" })])
		b.useDatastoreKey("seen:2", "copilot")
		await flushPromises()
		expect(b.nodes.value).toHaveLength(1)
		expect(ui.message.warning).toHaveBeenCalledWith("The datastore read block is not offered here")
	})
})
