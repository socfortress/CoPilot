/**
 * SB-27D: a template offered for Shuffle's use-cases goes on the canvas from its inline graph exactly as a starter
 * template does (createBuilder's own loadUsecaseTemplate, not a mock): never a /library read, unsaved (kind "template", so
 * Save opens Save as), then validated for the customer the use-cases were read for (the Run inputs' customer when set).
 * validateNow still sends the Run inputs' context.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { ShuffleUsecaseTemplate } from "@/types/playbooks.d"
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

beforeEach(() => {
	localStorage.clear()
	auth.isAdmin = false
	filter.codes = []
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

function caseTemplate(over: Partial<ShuffleUsecaseTemplate> = {}): ShuffleUsecaseTemplate {
	return {
		id: "shuffle-usecase:case",
		name: "Open a case from the alert",
		description: "Escalate the alert into a CoPilot case.",
		tags: ["shuffle", "usecase", "triage", "case"],
		customer_code: null,
		enabled: true,
		is_template: true,
		node_count: 2,
		requires_shuffle_apps: [],
		requires_shuffle_categories: [],
		graph: {
			nodes: [
				{ id: "case", type: "case_from_alert", position: { x: 80, y: 150 }, inputs: {} },
				{ id: "cm", type: "alert_comment", position: { x: 360, y: 150 }, inputs: { body: "The SOC opened a case for this alert." } }
			],
			edges: [{ source: "case", target: "cm" }]
		},
		source: "shuffle_usecase",
		based_on: null,
		usecases: [],
		...over
	}
}
const CLEAN = { data: { valid: true, message: "No issues", issues: [] } }

describe("loadUsecaseTemplate (SB-27D)", () => {
	it("puts the inline graph on the canvas as a clean template, never asks /library, and validates for the section's customer", async () => {
		const b = await makeBuilder()
		api.validateGraph.mockResolvedValue(CLEAN)
		await b.loadUsecaseTemplate(caseTemplate(), "acme")
		await flushPromises()
		expect(b.nodes.value.map(n => n.data.def.type).sort()).toEqual(["alert_comment", "case_from_alert"])
		expect(b.edges.value.filter(e => e.source === "case" && e.target === "cm")).toHaveLength(1)
		expect(b.loadedKind.value).toBe("template")
		expect(b.pbName.value).toBe("Open a case from the alert")
		expect(b.isDirty.value).toBe(false)
		expect(api.libraryItem).not.toHaveBeenCalled()
		expect(api.validateGraph).toHaveBeenCalledTimes(1)
		const [graph, context] = api.validateGraph.mock.calls[0]
		expect(context).toMatchObject({ customer_code: "acme" })
		expect(graph.nodes.map((n: { type: string }) => n.type).sort()).toEqual(["alert_comment", "case_from_alert"])
		expect(api.run).not.toHaveBeenCalled()
		expect(api.saveLibrary).not.toHaveBeenCalled()
		expect(api.updateLibrary).not.toHaveBeenCalled()
	})

	it("the Run inputs' customer wins when set", async () => {
		const b = await makeBuilder()
		api.validateGraph.mockResolvedValue(CLEAN)
		b.customerCode.value = "globex"
		await b.loadUsecaseTemplate(caseTemplate(), "acme")
		await flushPromises()
		expect(api.validateGraph.mock.calls[0][1]).toMatchObject({ customer_code: "globex" })
	})

	it("ignores anything that isn't a use-case template with a graph", async () => {
		const b = await makeBuilder()
		await b.loadUsecaseTemplate(caseTemplate({ id: "template:x" }), "acme")
		await b.loadUsecaseTemplate(caseTemplate({ id: "12" }), "acme")
		const noEdges = caseTemplate()
		Reflect.deleteProperty(noEdges.graph, "edges")
		await b.loadUsecaseTemplate(noEdges, "acme")
		await flushPromises()
		expect(b.nodes.value).toHaveLength(0)
		expect(api.validateGraph).not.toHaveBeenCalled()
		expect(api.libraryItem).not.toHaveBeenCalled()
	})

	it("validateNow still sends the Run inputs' context", async () => {
		const b = await makeBuilder()
		api.libraryItem.mockResolvedValue({ data: { success: true, playbook: caseTemplate({ id: "template:shuffle-case" }) } })
		await b.loadPlaybook("template:shuffle-case")
		await flushPromises()
		expect(b.nodes.value).toHaveLength(2)
		expect(b.loadedKind.value).toBe("template")
		api.validateGraph.mockResolvedValue(CLEAN)
		b.customerCode.value = "initech"
		await b.validateNow()
		expect(api.validateGraph.mock.calls[0][1]).toEqual({ customer_code: "initech", alert_id: null, entities: {} })
	})
})

describe("loadUsecaseTemplate while a Validate is in flight (SB-27D)", () => {
	it("still validates the new canvas for the section's customer; the older answer is dropped", async () => {
		const b = await makeBuilder()
		api.libraryItem.mockResolvedValue({ data: { success: true, playbook: caseTemplate({ id: "template:shuffle-case", name: "Old canvas" }) } })
		await b.loadPlaybook("template:shuffle-case")
		await flushPromises()
		let settleOld: (v: unknown) => void = () => {}
		api.validateGraph.mockImplementationOnce(
			() =>
				new Promise(r => {
					settleOld = r
				})
		)
		b.validateNow()
		await flushPromises()
		expect(b.validating.value).toBe(true)
		expect(api.validateGraph).toHaveBeenCalledTimes(1)
		api.validateGraph.mockResolvedValueOnce({ data: { valid: false, message: "1 issue", issues: [{ severity: "warning", message: "Pick a tool", node_id: "case" }] } })
		await b.loadUsecaseTemplate(caseTemplate(), "acme")
		await flushPromises()
		expect(api.validateGraph).toHaveBeenCalledTimes(2)
		expect(api.validateGraph.mock.calls[1][1]).toMatchObject({ customer_code: "acme" })
		// the older answer arrives last: it is dropped and the flag clears only once both answered
		expect(b.validating.value).toBe(true)
		settleOld(CLEAN)
		await flushPromises()
		expect(b.validating.value).toBe(false)
		expect(b.pbName.value).toBe("Open a case from the alert")
	})
})
