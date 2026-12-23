/**
 * SB-8D: the builder's quiet re-validation after a Shuffle credential re-check (createBuilder's own revalidate, not a
 * mock). It re-runs /validate without a toast, without opening the issues panel and without leaving the Apps page, and
 * keeps the issues listed when it fails; it yields to the analyst's own actions: a Save in flight keeps its answer (a
 * refused save still shows its in-use dialog), a Validate in flight means nothing is sent, and an answer recorded
 * meanwhile is never overwritten.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { useRoute } from "vue-router"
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

/** The analyst's own customer-scoped playbook, one VirusTotal block: Save updates it in place. */
function savedPlaybook() {
	return {
		id: "12",
		name: "Loaded",
		description: "",
		tags: [],
		customer_code: "acme",
		created_by: "ana",
		enabled: true,
		is_template: false,
		node_count: 1,
		graph: { nodes: [{ id: "vt", type: "virustotal_ioc", position: { x: 0, y: 0 }, inputs: { ioc: { entity: "ip" } } }], edges: [] }
	}
}

async function loaded(): Promise<Builder> {
	const b = await makeBuilder()
	api.libraryItem.mockResolvedValue({ data: { success: true, playbook: savedPlaybook() } })
	await b.loadPlaybook("12")
	await flushPromises()
	expect(b.nodes.value).toHaveLength(1)
	// the load's own "Loaded" toast is not the check's
	for (const f of Object.values(ui.message)) f.mockClear()
	return b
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

const SELECT_ANSWER = {
	valid: false,
	message: "The playbook has 1 issue.",
	issues: [{ code: "shuffle_credential_none", message: "This customer's Shuffle has no saved credential for TheHive.", severity: "error", node_id: "vt" }]
}
const CLEAN_ANSWER = { valid: true, message: "No issues", issues: [] }

function inUse() {
	return Object.assign(new Error("x"), {
		response: {
			status: 409,
			data: { success: false, message: "in use", code: "in_use", parents: [{ id: "4", name: "Parent", created_by: "alice", can_edit: false }], hidden_parents: 0 }
		}
	})
}

function noToast() {
	for (const f of Object.values(ui.message)) expect(f).not.toHaveBeenCalled()
}

describe("revalidate (SB-8D)", () => {
	it("re-runs /validate quietly: the answer is listed, with no toast, no panel opening and the Apps page left alone", async () => {
		const b = await loaded()
		const route = useRoute()
		route.query = { view: "apps" }
		await flushPromises()
		expect(b.editorCovered.value).toBe(true)
		const showEditor = vi.spyOn(b.apps, "showEditor")
		api.validateGraph.mockResolvedValue({ data: SELECT_ANSWER })
		await b.revalidate()
		expect(api.validateGraph).toHaveBeenCalledTimes(1)
		expect(b.issues.value.some(i => i.code === "shuffle_credential_none")).toBe(true)
		expect(b.inspectorTab.value).not.toBe("playbook")
		expect(showEditor).not.toHaveBeenCalled()
		noToast()
		route.query = {}

		// the credential re-check cleared it: the next quiet check lists nothing
		api.validateGraph.mockResolvedValue({ data: CLEAN_ANSWER })
		await b.revalidate()
		expect(b.issues.value.some(i => i.code === "shuffle_credential_none")).toBe(false)
		expect(b.inspectorTab.value).not.toBe("playbook")
		noToast()
	})

	it("a failure keeps the issues listed and says nothing", async () => {
		const b = await loaded()
		api.validateGraph.mockResolvedValue({ data: SELECT_ANSWER })
		await b.revalidate()
		api.validateGraph.mockRejectedValue(new Error("down"))
		await b.revalidate()
		expect(b.issues.value.some(i => i.code === "shuffle_credential_none")).toBe(true)
		noToast()
	})

	it("an empty canvas asks nothing", async () => {
		const b = await makeBuilder()
		await b.revalidate()
		expect(api.validateGraph).not.toHaveBeenCalled()
	})

	it("a Save refused as in use while it runs still shows its dialog (the background check never takes the save's token)", async () => {
		const b = await loaded()
		let refuse: (e: unknown) => void = () => {}
		api.updateLibrary.mockImplementation(
			() =>
				new Promise((_resolve, reject) => {
					refuse = reject
				})
		)
		api.validateGraph.mockResolvedValue({ data: CLEAN_ANSWER })
		b.saveOrSaveAs()
		await flushPromises()
		await b.revalidate()
		refuse(inUse())
		await flushPromises()
		expect(ui.dialog.error).toHaveBeenCalledTimes(1)
		expect(ui.dialog.error.mock.calls[0][0].title).toBe("Playbook in use: nothing was saved")
	})

	it("a Save's issues recorded while the check runs are never overwritten by it", async () => {
		const b = await loaded()
		let answerCheck: (v: unknown) => void = () => {}
		api.validateGraph.mockImplementation(
			() =>
				new Promise(resolve => {
					answerCheck = resolve
				})
		)
		const check = b.revalidate()
		api.updateLibrary.mockRejectedValue(
			Object.assign(new Error("x"), {
				response: { status: 400, data: { success: false, message: "The playbook has 1 issue.", issues: SELECT_ANSWER.issues } }
			})
		)
		b.saveOrSaveAs()
		await flushPromises()
		expect(b.issues.value.some(i => i.code === "shuffle_credential_none")).toBe(true)
		answerCheck({ data: CLEAN_ANSWER })
		await check
		// the save's refusal is what stays listed
		expect(b.issues.value.some(i => i.code === "shuffle_credential_none")).toBe(true)
	})

	it("nothing is sent while the analyst's own Validate runs (its answer will say it)", async () => {
		const b = await loaded()
		let answer: (v: unknown) => void = () => {}
		api.validateGraph.mockImplementation(
			() =>
				new Promise(resolve => {
					answer = resolve
				})
		)
		const own = b.validateNow()
		await b.revalidate()
		expect(api.validateGraph).toHaveBeenCalledTimes(1)
		answer({ data: CLEAN_ANSWER })
		await own
		expect(ui.message.success).toHaveBeenCalledWith("No issues found")
	})
})
