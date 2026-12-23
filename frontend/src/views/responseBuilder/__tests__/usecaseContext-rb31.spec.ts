/**
 * RB-31: a use-case template with a Shuffle block, loaded for its section's customer while the Run inputs name none,
 * is validated for that customer, and the answer is recorded for that customer, never for the context a launch sends:
 * no "No issues found", nothing reads clean, and Launch asks to validate for its own context (or to open Run inputs)
 * rather than launching into a refusal. Once the Run inputs name that customer, the answer holds again (clean, and its
 * Shuffle issues listed). The sub-playbook picker's names are marked text.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { ShuffleUsecaseTemplate } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { shuffleDefs } from "@/components/responseBuilder/__tests__/fixtures/shuffle"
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
	api.nodeTypes.mockImplementation(async () => {
		const nt = nodeTypesD13()
		nt.node_types = [...nt.node_types, ...shuffleDefs()]
		return { data: nt }
	})
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

const SHUFFLE_TEMPLATE: ShuffleUsecaseTemplate = {
	id: "shuffle-usecase:hosts",
	name: "Look the host up in Wazuh",
	description: "Search the alert's host in Wazuh through Shuffle.",
	tags: ["shuffle", "usecase"],
	customer_code: null,
	enabled: true,
	is_template: true,
	node_count: 1,
	requires_shuffle_apps: ["Wazuh"],
	requires_shuffle_categories: [],
	graph: {
		nodes: [{ id: "sh", type: "shuffle_action_read", position: { x: 80, y: 150 }, inputs: { app_id: "name:Wazuh", action: "search_hosts" } }],
		edges: []
	},
	source: "shuffle_usecase",
	based_on: null,
	usecases: []
}
const CLEAN = { data: { valid: true, message: "No issues", issues: [] } }
const SHUFFLE_ISSUE = {
	data: {
		valid: false,
		message: "1 issue",
		issues: [{ code: "shuffle_unknown_action", message: "This Shuffle app has no action named search_hosts.", severity: "error", node_id: "sh", input: "action" }]
	}
}

describe("a use-case template validated for another customer than a launch sends (RB-31)", () => {
	it("never says 'No issues found' nor reads clean; it warns, naming the customer checked", async () => {
		const b = await makeBuilder()
		api.validateGraph.mockResolvedValue(CLEAN)
		await b.loadUsecaseTemplate(SHUFFLE_TEMPLATE, "acme")
		await flushPromises()
		expect(b.nodes.value.map(n => n.data.def.type)).toEqual(["shuffle_action_read"])
		expect(api.validateGraph.mock.calls[0][1]).toMatchObject({ customer_code: "acme" })
		expect(ui.message.success).not.toHaveBeenCalledWith("No issues found")
		expect(ui.message.warning).toHaveBeenCalledTimes(1)
		expect(String(ui.message.warning.mock.calls[0][0])).toContain("Checked for customer acme (no alert), but a launch sends no alert or customer.")
		expect(b.issueCheckedClean.value).toBe(false)
		expect(typeof b.issueCheckedElsewhere.value).toBe("string")
	})

	it("launch asks to validate for this launch instead of launching; Validate sends the launch's own context", async () => {
		const b = await makeBuilder()
		api.validateGraph.mockResolvedValue(CLEAN)
		await b.loadUsecaseTemplate(SHUFFLE_TEMPLATE, "acme")
		await flushPromises()
		b.launchGuarded()
		expect(api.run).not.toHaveBeenCalled()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		const opts = ui.dialog.warning.mock.calls[0][0]
		expect(opts.title).toBe("Checked for another customer or alert")
		expect(opts.content).toBe(b.issueCheckedElsewhere.value)
		expect(opts.positiveText).toBe("Validate for this launch")
		expect(opts.negativeText).toBe("Open run inputs")
		expect(typeof opts.onNegativeClick).toBe("function")
		opts.onPositiveClick()
		await flushPromises()
		expect(api.validateGraph).toHaveBeenCalledTimes(2)
		expect(api.validateGraph.mock.calls[1][1]).toEqual({ customer_code: null, alert_id: null, entities: {} })
		// checked for the launch's own context now: nothing is said elsewhere any more
		expect(b.issueCheckedElsewhere.value).toBeNull()
		expect(api.run).not.toHaveBeenCalled()
	})

	it("the dialog's other button opens the Run inputs (Run, the inputs unfolded in its pane), still without launching", async () => {
		const b = await makeBuilder()
		api.validateGraph.mockResolvedValue(CLEAN)
		await b.loadUsecaseTemplate(SHUFFLE_TEMPLATE, "acme")
		await flushPromises()
		b.selectedId.value = null
		b.setMode("build")
		b.runInputsOpen.value = false
		const reveal = vi.spyOn(b.ws, "reveal")
		b.launchGuarded()
		const opts = ui.dialog.warning.mock.calls[0][0]
		opts.onNegativeClick()
		await flushPromises()
		expect(b.mode.value).toBe("run")
		expect(b.runInputsOpen.value).toBe(true)
		expect(reveal).toHaveBeenCalledWith("left")
		// the inputs sit in the Run pane: Start is no longer selected to show them
		expect(b.selectedId.value).toBeNull()
		reveal.mockRestore()
		expect(api.run).not.toHaveBeenCalled()
		expect(api.validateGraph).toHaveBeenCalledTimes(1)
	})

	it("a plain Validate for one customer, then Run inputs naming another, asks before launching", async () => {
		const b = await makeBuilder()
		api.validateGraph.mockResolvedValue(CLEAN)
		await b.loadUsecaseTemplate(SHUFFLE_TEMPLATE, "acme")
		await flushPromises()
		b.customerCode.value = "acme"
		await nextTick()
		await b.validateNow()
		await flushPromises()
		expect(api.validateGraph.mock.calls.at(-1)?.[1]).toMatchObject({ customer_code: "acme" })
		expect(b.issueCheckedClean.value).toBe(true)
		// the Run inputs now name another customer: the clean answer no longer holds for this launch
		b.customerCode.value = "beta"
		await nextTick()
		expect(b.issueCheckedClean.value).toBe(false)
		expect(b.issueCheckedElsewhere.value).toContain("Checked for customer acme (no alert)")
		b.launchGuarded()
		expect(api.run).not.toHaveBeenCalled()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		expect(ui.dialog.warning.mock.calls[0][0].title).toBe("Checked for another customer or alert")
	})

	it("holds again once the Run inputs name the customer it was checked for", async () => {
		const b = await makeBuilder()
		api.validateGraph.mockResolvedValue(CLEAN)
		await b.loadUsecaseTemplate(SHUFFLE_TEMPLATE, "acme")
		await flushPromises()
		b.customerCode.value = "acme"
		await nextTick()
		expect(b.issueCheckedElsewhere.value).toBeNull()
		expect(b.issueCheckedClean.value).toBe(true)
	})

	it("its Shuffle issues are held back until the Run inputs match, and counted meanwhile", async () => {
		const b = await makeBuilder()
		api.validateGraph.mockResolvedValue(SHUFFLE_ISSUE)
		await b.loadUsecaseTemplate(SHUFFLE_TEMPLATE, "acme")
		await flushPromises()
		expect(b.issues.value.some(i => i.code === "shuffle_unknown_action")).toBe(false)
		expect(b.issueCheckedElsewhere.value).toContain("1 Shuffle issue found then shows again once Run inputs match.")
		b.customerCode.value = "acme"
		await nextTick()
		expect(b.issues.value.some(i => i.code === "shuffle_unknown_action")).toBe(true)
		expect(b.issueCheckedElsewhere.value).toBeNull()
	})

	it("a template without a Shuffle block validated for its customer still reads clean", async () => {
		const b = await makeBuilder()
		api.validateGraph.mockResolvedValue(CLEAN)
		const plain: ShuffleUsecaseTemplate = {
			...SHUFFLE_TEMPLATE,
			id: "shuffle-usecase:case",
			graph: { nodes: [{ id: "c", type: "case_from_alert", position: { x: 80, y: 150 }, inputs: {} }], edges: [] }
		}
		await b.loadUsecaseTemplate(plain, "acme")
		await flushPromises()
		expect(b.issueCheckedElsewhere.value).toBeNull()
		expect(ui.message.success).toHaveBeenCalledWith("No issues found")
	})
})

describe("the sub-playbook picker's names (RB-31)", () => {
	it("marks hidden characters in a saved playbook's name", async () => {
		const lib = libraryData()
		lib.playbooks = [{ ...lib.playbooks[0], id: "99", name: "Contain\u202Ehost" }]
		api.library.mockImplementation(async () => ({ data: lib }))
		const b = await makeBuilder()
		await b.cat.load("library", true)
		await flushPromises()
		const saved = b.subplaybookOptions.value.find(g => g.key === "__saved")
		expect(saved?.children.find(c => c.value === "99")?.label).toBe("Contain⟨U+202E⟩host")
	})
})
