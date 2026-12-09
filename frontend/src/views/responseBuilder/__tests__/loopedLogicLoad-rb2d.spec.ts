/**
 * RB-2D in the builder: a saved playbook whose Decision loops over a list (refused by the server since RB-2) still
 * loads, keeping its for-each and its current-item input; Validate's `logic_in_foreach` issue lands on that block with
 * the server's own text, which the client mirrors character for character; and the run's edge states read every edge
 * out of the refused block as not taken.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookDetail, PlaybookNodeRun } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { LOGIC_IN_FOREACH_TEXT } from "@/components/responseBuilder/shuffleForeach"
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

/** m (Merge) -> d (a Decision looping over m's items, reading the current item) -> after (Format). */
function saved(): PlaybookDetail {
	const nodes: PlaybookDetail["graph"]["nodes"] = [
		{ id: "m", type: "merge", position: { x: 80, y: 150 }, inputs: { source1: "a" } },
		{
			id: "d",
			type: "decision",
			position: { x: 360, y: 150 },
			inputs: { value: { item: "host" }, operator: "equals", compare: "web-01" },
			foreach: { node: "m", path: "items" }
		},
		{ id: "after", type: "format", position: { x: 640, y: 150 }, inputs: { template: "done" } }
	]
	const edges: PlaybookDetail["graph"]["edges"] = [
		{ source: "m", target: "d" },
		{ source: "d", target: "after" }
	]
	return {
		id: SAVED_ID,
		name: "Looped decision",
		description: "",
		tags: [],
		customer_code: "acme",
		enabled: true,
		is_template: false,
		node_count: nodes.length,
		created_by: "ana",
		updated_at: null,
		graph: { nodes, edges }
	}
}

const SERVER_ISSUE = { code: "logic_in_foreach", message: LOGIC_IN_FOREACH_TEXT, severity: "error", node_id: "d", input: null }

beforeEach(() => {
	localStorage.clear()
	hooks.leave = null
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	ui.message.warning.mockImplementation(() => ({ destroy: () => {} }))
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.libraryItem.mockImplementation(async () => ({ data: { success: true, playbook: saved() } }))
	api.validateGraph.mockResolvedValue({ data: { valid: false, message: LOGIC_IN_FOREACH_TEXT, issues: [SERVER_ISSUE] } })
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

async function loaded(): Promise<Builder> {
	const b = await makeBuilder()
	await b.loadPlaybook(SAVED_ID)
	await flushPromises()
	await nextTick()
	return b
}

function setResult(b: Builder, id: string, status: PlaybookNodeRun["status"]) {
	b.nodes.value = b.nodes.value.map(n => (n.id === id ? { ...n, data: { ...n.data, result: { node_id: id, node_type: n.data.def.type, status, summary: "" } } } : n))
}

describe("a saved playbook with a looped Decision (RB-2D)", () => {
	it("loads with its for-each and its current-item input kept, and nothing dropped", async () => {
		const b = await loaded()
		expect(b.nodes.value.map(n => n.id).sort()).toEqual(["after", "d", "m"])
		const d = b.nodes.value.find(n => n.id === "d")
		expect(d?.data.foreach).toEqual({ node: "m", path: "items" })
		expect(d?.data.bindings.value).toEqual({ item: "host" })
		expect(ui.message.warning).not.toHaveBeenCalled()
	})

	it("validate lists the server's logic_in_foreach issue on the Decision, in the server's words", async () => {
		const b = await loaded()
		await b.validateNow()
		await flushPromises()
		const row = b.issues.value.find(i => i.code === "logic_in_foreach")
		expect(row).toBeDefined()
		expect(row?.nodeId).toBe("d")
		expect(row?.detail).toBe(LOGIC_IN_FOREACH_TEXT)
		expect(row?.severity).toBe("error")
	})

	it("edge states: the refused Decision's edge into a skipped block reads 'Not taken', not 'Next block skipped'", async () => {
		const b = await loaded()
		const id = b.edges.value.find(e => e.source === "d" && e.target === "after")?.id ?? ""
		setResult(b, "m", "ok")
		setResult(b, "d", "error")
		setResult(b, "after", "skipped")
		expect(b.edgeRunStates.value[id]).toBe("closed")
		// the same results without the loop: an ordinary error takes a plain edge, so the skip is 'held'
		b.nodes.value = b.nodes.value.map(n => (n.id === "d" ? { ...n, data: { ...n.data, foreach: null } } : n))
		expect(b.edgeRunStates.value[id]).toBe("held")
	})

	it("the binding menu offers no current item on the refused loop, and still does on a loop that runs", async () => {
		const b = await loaded()
		const values = (id: string) => b.bindingOptions(b.nodes.value.find(n => n.id === id) ?? null).map(o => ("value" in o ? o.value : null))
		expect(values("d")).not.toContain("__item__")
		b.nodes.value = b.nodes.value.map(n => (n.id === "after" ? { ...n, data: { ...n.data, foreach: { node: "m", path: "items" } } } : n))
		expect(values("after")).toContain("__item__")
	})
})
