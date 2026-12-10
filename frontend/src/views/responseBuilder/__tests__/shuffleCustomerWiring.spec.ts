/**
 * SH2, the builder's own wiring of the Shuffle customer (createBuilder, not only resolveShuffleScope): the catalogue
 * lists the Shuffle of the customer the next launch sends; with only the global filter's customer it lists that one
 * with a note saying a launch needs it as the run's customer; a typed customer is debounced (Shuffle isn't asked per
 * keystroke) and, once settled, is both the catalogue's and the launch's.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { BuilderNode } from "@/components/responseBuilder/useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { SHUFFLE_CUSTOMER_DEBOUNCE_MS } from "@/components/responseBuilder/shuffle"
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
const filter = vi.hoisted(() => ({ codes: [] as string[] }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({
		globalCustomerCodes: {
			get value() {
				return filter.codes
			}
		}
	})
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

function flowNode(id: string, def: PlaybookNodeType, bindings: Record<string, PlaybookBinding>): BuilderNode {
	return { id, type: "playbook", position: { x: 0, y: 40 }, data: { def, bindings, result: null, params: {}, foreach: null, name: `${id}_1`, nameCustom: false } }
}

type Builder = ReturnType<typeof createBuilder>
let wrapper: VueWrapper | null = null

async function makeBuilder(): Promise<Builder> {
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
	builder.nodes.value = [flowNode("vt", VT_DEF, { ioc: "1.2.3.4" })]
	return builder
}

const settleTyping = () => new Promise(r => setTimeout(r, SHUFFLE_CUSTOMER_DEBOUNCE_MS + 50))

beforeEach(() => {
	resetCatalog()
	localStorage.clear()
	filter.codes = []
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

describe("the Shuffle customer (SH2 wiring)", () => {
	it("lists the global filter's customer with a note, and the launch's once one is typed", async () => {
		filter.codes = ["acme"]
		const b = await makeBuilder()
		expect(b.cat.shuffleCustomer.value).toBe("acme")
		expect(b.cat.sources.value.shuffle?.note).toBe(
			"Listing acme's Shuffle from the customer filter: a launch uses it only once acme is the run's customer in Run inputs"
		)
		b.customerCode.value = "beta"
		// not yet: the typed field settles first
		expect(b.cat.shuffleCustomer.value).toBe("acme")
		await settleTyping()
		expect(b.cat.shuffleCustomer.value).toBe("beta")
		expect(b.cat.sources.value.shuffle?.note).toBeNull()
		api.run.mockResolvedValue({ data: { run_id: "r1" } })
		await b.launch(true)
		await flushPromises()
		expect(api.run).toHaveBeenCalled()
		expect(api.run.mock.calls[0][0].customer_code).toBe(b.cat.shuffleCustomer.value)
	})

	it("asks Shuffle once for a typed customer, not per keystroke", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: { success: true, message: "ok", available: false, reason: "No org", apps_count: 0 } }))
		const b = await makeBuilder()
		for (const partial of ["a", "ac", "acm", "acme"]) {
			b.customerCode.value = partial
			await b.cat.load("shuffle")
		}
		expect(api.shuffleStatus).not.toHaveBeenCalled()
		await settleTyping()
		await b.cat.load("shuffle")
		expect(api.shuffleStatus).toHaveBeenCalledTimes(1)
		expect(api.shuffleStatus.mock.calls[0][0]).toBe("acme")
	})

	it("keeps the customer a run was launched for while it is open and nothing is typed", async () => {
		const b = await makeBuilder()
		b.customerCode.value = "acme"
		await settleTyping()
		api.run.mockResolvedValue({ data: { run_id: "r1" } })
		await b.launch(true)
		await flushPromises()
		b.customerCode.value = ""
		await settleTyping()
		expect(b.cat.shuffleCustomer.value).toBe("acme")
		expect(b.cat.sources.value.shuffle?.note).toContain("from the open run")
	})
})
