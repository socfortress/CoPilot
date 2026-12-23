/**
 * D22, the builder's own wiring of the validation issues (createBuilder, not only the pure helpers): Validate
 * posts the canvas and rings the block it names; a clean answer is a clean check (but not with a sub-playbook);
 * an issue row selects AND centres its block; a refused Launch / Save records its issues and leaves the run
 * view as it was; a superseded answer is dropped; a successful launch never reads as a clean Validate; a
 * refusal keeps earlier warnings; Save as keeps a refused name; Launch says when the server will refuse.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { CARD_BOX } from "@/components/responseBuilder/blockView"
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
	alertContext: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", canRespond: true, isAdmin: true, $onAction: () => () => {} }) }))
// D36: the builder reads the global customer filter and the caller's customers for the save scope.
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

const ACTION_DEF = {
	type: "copilot_action",
	label: "CoPilot Action",
	category: "response",
	risk: "change",
	inputs: [
		{ name: "hostname", label: "Host", required: true },
		{ name: "action_name", label: "CoPilot Action", required: true }
	]
}
const VT_DEF = { type: "virustotal_ioc", label: "VirusTotal", category: "enrich", risk: "read", inputs: [{ name: "ioc", label: "IOC", required: true }] }
const SP_DEF = { type: "subplaybook", label: "Sub-playbook", category: "flow", risk: "read", inputs: [{ name: "playbook", label: "Playbook", required: true }] }

function flowNode(id: string, def: Record<string, unknown>, bindings: Record<string, unknown>, x = 0, result: unknown = null): any {
	return { id, type: "playbook", position: { x, y: 40 }, data: { def, bindings, result, foreach: null, name: `${id}_1`, nameCustom: false } }
}

const SELECT_ANSWER = {
	valid: false,
	message: "The playbook has 1 issue.",
	issues: [
		{
			code: "select_must_be_literal",
			message: "This choice input must be a fixed value, not another block's output.",
			severity: "error",
			node_id: "act",
			input: "action_name"
		}
	]
}
const CLEAN_ANSWER = { valid: true, message: "No issues", issues: [] }

function refusal(status: number, body: Record<string, unknown>) {
	return Object.assign(new Error("refused"), { response: { status, data: body } })
}

type Builder = ReturnType<typeof createBuilder>
let wrapper: VueWrapper | null = null
const setCenter = vi.fn()

async function makeBuilder(): Promise<Builder> {
	let b: Builder | null = null
	const Host = defineComponent({
		setup() {
			b = createBuilder({ bodyRef: ref(null) })
			return () => h("div")
		}
	})
	wrapper = mount(Host, { attachTo: document.body })
	await flushPromises()
	const builder = b as unknown as Builder
	builder.onPaneReady({ viewport: ref({ x: 0, y: 0, zoom: 1 }), setCenter, nodes: ref([]), fitView: vi.fn(), updateNodeInternals: vi.fn(), getSelectedNodes: ref([]), removeSelectedNodes: vi.fn(), addSelectedNodes: vi.fn(), findNode: vi.fn() } as any)
	return builder
}

/** vt → act, with act's action_name bound to vt's output (the acceptance graph). */
function loadAcceptance(b: Builder) {
	b.nodes.value = [flowNode("vt", VT_DEF, { ioc: { entity: "ip" } }, 0), flowNode("act", ACTION_DEF, { hostname: { entity: "host" }, action_name: { node: "vt", path: "ioc" } }, 400)]
	b.edges.value = [{ id: "e1", source: "vt", target: "act" } as any]
}

function rebind(b: Builder, id: string, bindings: Record<string, unknown>) {
	b.nodes.value = b.nodes.value.map((n: any) => (n.id === id ? { ...n, data: { ...n.data, bindings } } : n))
}

beforeEach(() => {
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	setCenter.mockReset()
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

describe("validate (D22 wiring)", () => {
	it("posts the canvas, rings the block red, lists select_must_be_literal and opens the panel", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		api.validateGraph.mockResolvedValue({ data: SELECT_ANSWER })
		await b.validateNow()
		await nextTick()
		const sent = api.validateGraph.mock.calls[0][0]
		expect(sent.nodes.map((n: any) => n.id)).toEqual(["vt", "act"])
		expect(sent.nodes[1].inputs.action_name).toEqual({ node: "vt", path: "ioc" })
		expect(b.issueMarks.value.get("act")?.severity).toBe("error")
		expect(b.issueMarks.value.has("vt")).toBe(false)
		expect(b.issues.value.find(i => i.code === "select_must_be_literal")).toMatchObject({ nodeId: "act", severity: "error" })
		expect(b.inspectorTab.value).toBe("playbook")
		expect(b.issueCheckedClean.value).toBe(false)
		// re-binding to a literal clears the mark until the next check
		rebind(b, "act", { hostname: { entity: "host" }, action_name: "SOME-ACTION" })
		expect(b.issueMarks.value.size).toBe(0)
		expect(b.issues.value.some(i => i.code === "select_must_be_literal")).toBe(false)
	})

	it("opens the panel (busy) before the server answers", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		let answer: (v: unknown) => void = () => {}
		api.validateGraph.mockImplementation(() => new Promise(r => (answer = r)))
		const pending = b.validateNow()
		await nextTick()
		expect(b.validating.value).toBe(true)
		expect(b.inspectorTab.value).toBe("playbook")
		answer({ data: CLEAN_ANSWER })
		await pending
		expect(b.validating.value).toBe(false)
	})

	it("a clean answer is a clean check with an empty list; with a sub-playbook block it is only 'partial'", async () => {
		const b = await makeBuilder()
		b.nodes.value = [flowNode("vt", VT_DEF, { ioc: { entity: "ip" } })]
		api.validateGraph.mockResolvedValue({ data: CLEAN_ANSWER })
		await b.validateNow()
		expect(b.issues.value).toEqual([])
		expect(b.issueCheckedClean.value).toBe(true)
		expect(ui.message.success).toHaveBeenCalledWith("No issues found")

		b.nodes.value = [...b.nodes.value, flowNode("sp", SP_DEF, { playbook: "pb-1" }, 400)]
		await b.validateNow()
		expect(b.issueCheckedClean.value).toBe(false)
		expect(b.issueCheckPartial.value).toBe(true)
		expect(ui.message.info).toHaveBeenCalledWith("No issues in this graph; sub-playbooks are checked at launch")
	})

	it("never toasts 'No issues found' while the merged list still has a client issue", async () => {
		const b = await makeBuilder()
		b.nodes.value = [flowNode("vt", VT_DEF, { ioc: "" })]
		api.validateGraph.mockResolvedValue({ data: CLEAN_ANSWER })
		await b.validateNow()
		expect(b.issueCount.value).toBe(1)
		expect(ui.message.success).not.toHaveBeenCalledWith("No issues found")
		expect(ui.message.warning).toHaveBeenCalledWith("The server found no structural issues; 1 issue still to fix")
		// after a server answer the client row rings its block too, and the badge matches the panel
		expect(b.issueMarks.value.get("vt")?.items).toHaveLength(1)
	})

	it("drops an answer superseded by a later launch", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		let answer: (v: unknown) => void = () => {}
		api.validateGraph.mockImplementation(() => new Promise(r => (answer = r)))
		api.run.mockResolvedValue({ data: { run_id: "r2" } })
		const pending = b.validateNow()
		await b.launch(true)
		answer({ data: SELECT_ANSWER })
		await pending
		expect(b.issueMarks.value.size).toBe(0)
		expect(b.issues.value.some(i => i.code === "select_must_be_literal")).toBe(false)
	})
})

describe("selecting an issue (D22 wiring)", () => {
	it("selects and centres the block; an unknown id selects nothing", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		b.selectIssueBlock("act")
		expect(b.selectedId.value).toBe("act")
		expect(setCenter).toHaveBeenCalledTimes(1)
		const [x, y] = setCenter.mock.calls[0]
		expect(x).toBe(400 + CARD_BOX.w / 2)
		expect(y).toBe(40 + CARD_BOX.h / 2)
		b.selectedId.value = null
		b.selectIssueBlock("ghost")
		expect(b.selectedId.value).toBeNull()
		expect(setCenter).toHaveBeenCalledTimes(1)
	})
})

describe("launch (D22 wiring)", () => {
	it("a refused launch records its issues, opens the panel and leaves the run view as it was", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		const prior = { node_id: "vt", node_type: "virustotal_ioc", status: "ok", summary: "earlier run" }
		b.nodes.value = b.nodes.value.map((n: any) => (n.id === "vt" ? { ...n, data: { ...n.data, result: prior } } : n))
		b.runNodes.value = [prior as any]
		api.run.mockRejectedValue(refusal(400, { success: false, message: "The playbook has 1 issue.", issues: SELECT_ANSWER.issues }))
		await b.launch(true)
		await nextTick()
		expect(b.nodes.value.find((n: any) => n.id === "vt")?.data.result).toEqual(prior)
		expect(b.nodes.value.find((n: any) => n.id === "act")?.data.result).toBeNull()
		expect(b.runNodes.value).toEqual([prior])
		expect(b.running.value).toBe(false)
		expect(b.issueMarks.value.get("act")?.severity).toBe("error")
		expect(b.inspectorTab.value).toBe("playbook")
		expect(ui.message.error).toHaveBeenCalledWith("The playbook has 1 issue.")
	})

	it("a launch refused without an issues list (a 403) also leaves no block 'pending'", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		api.run.mockRejectedValue(refusal(403, { success: false, message: "Not your customer" }))
		await b.launch(true)
		expect(b.nodes.value.every((n: any) => n.data.result === null)).toBe(true)
		expect(b.runNodes.value).toEqual([])
		expect(b.inspectorTab.value).not.toBe("playbook")
	})

	it("a successful launch after an errored Validate never reads as a clean check, even back on the validated graph", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		api.validateGraph.mockResolvedValue({ data: SELECT_ANSWER })
		await b.validateNow()
		rebind(b, "act", { hostname: { entity: "host" }, action_name: "SOME-ACTION" })
		api.run.mockResolvedValue({ data: { run_id: "r1" } })
		await b.launch(true)
		// back to the graph the Validate judged (an undo)
		rebind(b, "act", { hostname: { entity: "host" }, action_name: { node: "vt", path: "ioc" } })
		expect(b.issueCheckedClean.value).toBe(false)
		expect(b.issueCheckPartial.value).toBe(false)
	})

	it("a refusal keeps a live warning from the earlier Validate", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		api.validateGraph.mockResolvedValue({
			data: { valid: true, message: "1 warning", issues: [{ code: "write_in_foreach", message: "A write block in a for-each.", severity: "warning", node_id: "vt", input: null }] }
		})
		await b.validateNow()
		api.run.mockRejectedValue(refusal(400, { success: false, message: "refused", issues: SELECT_ANSWER.issues }))
		await b.launch(true)
		expect(b.issues.value.map(i => i.code).sort()).toEqual(["select_must_be_literal", "write_in_foreach"])
		expect(b.issueMarks.value.get("vt")?.severity).toBe("warning")
	})

	it("launch with a live server error says the server will refuse it and offers Validate / Review", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		api.validateGraph.mockResolvedValue({ data: SELECT_ANSWER })
		await b.validateNow()
		b.launchGuarded()
		const opts = ui.dialog.warning.mock.calls[0][0]
		expect(opts.title).toBe("The server will refuse this launch")
		expect(opts.positiveText).toBe("Validate again")
		expect(opts.negativeText).toBe("Review")
		expect(api.run).not.toHaveBeenCalled()
	})
})

describe("save (D22 wiring)", () => {
	it("a refused Save as records its issues, closes the modal and keeps the typed name for the retry", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		b.pbName.value = "Contain host"
		b.openSaveAs()
		b.saveName.value = "My typed name"
		api.saveLibrary.mockRejectedValue(refusal(400, { success: false, message: "Can't save", issues: SELECT_ANSWER.issues }))
		await b.saveAsCopy(b.saveName.value)
		await nextTick()
		expect(b.saveAsOpen.value).toBe(false)
		expect(b.issueMarks.value.get("act")?.severity).toBe("error")
		b.openSaveAs()
		expect(b.saveName.value).toBe("My typed name")
		// a later open (no refusal in between) starts from the playbook's name again
		b.saveAsOpen.value = false
		b.openSaveAs()
		expect(b.saveName.value).toBe("Contain host copy")
	})
})

// CF-D1: Validate sends the context a launch sends (customer, alert, entities), so the server runs its Shuffle checks
// and an unknown Shuffle action shows in the issues panel before Launch is ever pressed.
describe("validate with the launch's context (CF-D1)", () => {
	const SHUFFLE_DEF = { type: "shuffle_action_read", label: "Shuffle action", category: "enrich", risk: "read", inputs: [{ name: "app", label: "App", required: true }] }

	it("sends customer_code, alert_id and the filled entities, the same context a launch sends", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		b.customerCode.value = "00001"
		b.launchedAlertId.value = 42
		b.entities.ip = "  10.0.0.5 "
		b.entities.host = ""
		api.validateGraph.mockResolvedValue({ data: CLEAN_ANSWER })
		await b.validateNow()
		const [graph, context] = api.validateGraph.mock.calls[0]
		expect(graph.nodes.map((n: { id: string }) => n.id)).toEqual(["vt", "act"])
		expect(context).toEqual({ customer_code: "00001", alert_id: 42, entities: { ip: "10.0.0.5" } })
		api.run.mockResolvedValue({ data: { run_id: "r1" } })
		await b.launch()
		const launched = api.run.mock.calls[0][0]
		expect({ customer_code: launched.customer_code, alert_id: launched.alert_id, entities: launched.entities }).toEqual(context)
	})

	it("a Shuffle issue the server finds with that context is listed and opens the panel, before any launch", async () => {
		const b = await makeBuilder()
		b.nodes.value = [flowNode("sh", SHUFFLE_DEF, { app: "NoSuchApp" }, 0)]
		b.edges.value = []
		b.customerCode.value = "00001"
		api.validateGraph.mockResolvedValue({
			data: {
				valid: false,
				message: "The graph has errors",
				issues: [{ code: "shuffle_unknown_action", message: "This Shuffle app has no action named no_such_action.", severity: "error", node_id: "sh", input: "action" }]
			}
		})
		await b.validateNow()
		await nextTick()
		expect(api.validateGraph.mock.calls[0][1]).toMatchObject({ customer_code: "00001" })
		expect(b.issues.value.find(i => i.code === "shuffle_unknown_action")).toMatchObject({ nodeId: "sh", severity: "error" })
		expect(b.issueMarks.value.get("sh")?.severity).toBe("error")
		expect(b.inspectorTab.value).toBe("playbook")
		expect(api.run).not.toHaveBeenCalled()
	})

	it("with no customer, alert or entity filled the context is empty values, never left out", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		api.validateGraph.mockResolvedValue({ data: CLEAN_ANSWER })
		await b.validateNow()
		expect(api.validateGraph.mock.calls[0][1]).toEqual({ customer_code: null, alert_id: null, entities: {} })
	})

	it("a Shuffle issue judged for one customer goes stale when the customer or alert changes, and so does a clean check", async () => {
		const b = await makeBuilder()
		b.nodes.value = [flowNode("sh", SHUFFLE_DEF, { app: "NoSuchApp" }, 0)]
		b.edges.value = []
		b.customerCode.value = "00001"
		api.validateGraph.mockResolvedValueOnce({
			data: {
				valid: false,
				message: "The graph has errors",
				issues: [
					{ code: "shuffle_unknown_action", message: "This Shuffle app has no action named no_such_action.", severity: "error", node_id: "sh", input: "action" },
					{ code: "missing_required_input", message: "Required input 'x' is missing.", severity: "error", node_id: "sh", input: "x" }
				]
			}
		})
		await b.validateNow()
		await nextTick()
		expect(b.issues.value.some(i => i.code === "shuffle_unknown_action")).toBe(true)
		b.customerCode.value = "00002"
		await nextTick()
		expect(b.issues.value.some(i => i.code === "shuffle_unknown_action")).toBe(false)
		// a structural issue doesn't depend on the customer: it stays
		expect(b.issues.value.some(i => i.code === "missing_required_input")).toBe(true)
		b.customerCode.value = "00001"
		await nextTick()
		expect(b.issues.value.some(i => i.code === "shuffle_unknown_action")).toBe(true)
		b.launchedAlertId.value = 7
		await nextTick()
		expect(b.issues.value.some(i => i.code === "shuffle_unknown_action")).toBe(false)

		// a clean Validate of a Shuffle block vouches for its own customer only
		api.validateGraph.mockResolvedValueOnce({ data: CLEAN_ANSWER })
		b.nodes.value = [flowNode("sh", SHUFFLE_DEF, { app: "Known" }, 0)]
		await b.validateNow()
		await nextTick()
		expect(b.issueCheckedClean.value).toBe(true)
		b.customerCode.value = "00009"
		await nextTick()
		expect(b.issueCheckedClean.value).toBe(false)
	})

	it("an answer for the earlier customer, arriving after the customer changed, never lists as current", async () => {
		const b = await makeBuilder()
		b.nodes.value = [flowNode("sh", SHUFFLE_DEF, { app: "NoSuchApp" }, 0)]
		b.edges.value = []
		b.customerCode.value = "00001"
		let release: (v: unknown) => void = () => {}
		api.validateGraph.mockReturnValueOnce(new Promise(res => (release = res)))
		const validating = b.validateNow()
		b.customerCode.value = "00002"
		release({
			data: {
				valid: false,
				message: "The graph has errors",
				issues: [{ code: "shuffle_needs_customer", message: "Shuffle blocks need a customer.", severity: "warning", node_id: "sh" }]
			}
		})
		await validating
		await nextTick()
		expect(b.issues.value.some(i => i.code === "shuffle_needs_customer")).toBe(false)
	})
})

// SBD-3: a successful launch's warnings (e.g. SB-4's shuffle_runs_blocked) are listed as server text, never blocking.
const RUNS_BLOCKED = "Shuffle is refusing runs: the organization's app-run limit is reached"

describe("a launch's warnings (SBD-3 wiring)", () => {
	it("lists them as server text, opens the panel and warns, and the run still polls", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		api.run.mockResolvedValue({
			data: { run_id: "r1", warnings: [{ code: "shuffle_runs_blocked", message: RUNS_BLOCKED, severity: "warning", node_id: null, input: null }] }
		})
		await b.launch(true)
		await nextTick()
		await nextTick()
		const row = b.issues.value.find(i => i.code === "shuffle_runs_blocked")
		expect(row).toMatchObject({ severity: "warning", kind: "server", detail: RUNS_BLOCKED })
		expect(b.inspectorTab.value).toBe("playbook")
		expect(ui.message.warning).toHaveBeenCalledWith(`The run started with a warning: ${RUNS_BLOCKED}`)
		expect(ui.message.error).not.toHaveBeenCalled()
		expect(b.runId.value).toBe("r1")
		expect(api.runStatus).toHaveBeenCalled()
		expect(b.issueCheckedClean.value).toBe(false)
	})

	it("a launch without warnings warns nothing and leaves no issue", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		api.run.mockResolvedValue({ data: { run_id: "r1" } })
		await b.launch(true)
		await nextTick()
		expect(b.issues.value.filter(i => i.kind === "server")).toEqual([])
		expect(ui.message.warning).not.toHaveBeenCalled()
		expect(b.runId.value).toBe("r1")
	})
})

describe("a launch's per-block warnings (SBD-3 wiring)", () => {
	it("anchors one row per block, keeps them once the run paints its results, and says the shared text once", async () => {
		const b = await makeBuilder()
		loadAcceptance(b)
		api.run.mockResolvedValue({
			data: {
				run_id: "r1",
				warnings: [
					{ code: "shuffle_runs_blocked", message: RUNS_BLOCKED, severity: "warning", node_id: "vt", input: null },
					{ code: "shuffle_runs_blocked", message: RUNS_BLOCKED, severity: "warning", node_id: "act", input: null }
				]
			}
		})
		api.runStatus.mockImplementation(async () => ({
			data: {
				success: true,
				run_id: "r1",
				status: "running",
				dry_run: false,
				mode: "live",
				simulated: false,
				node_count: 2,
				ok_count: 1,
				nodes: [
					{ node_id: "vt", node_type: "virustotal_ioc", status: "ok", summary: "looked up" },
					{ node_id: "act", node_type: "copilot_action", status: "running", summary: "" }
				],
				created_at: "2026-11-23T10:00:00Z"
			}
		}))
		await b.launch(true)
		await flushPromises()
		await nextTick()
		// the run painted its results on the blocks
		expect(b.nodes.value.find((n: any) => n.id === "vt")?.data.result).toMatchObject({ status: "ok" })
		const rows = b.issues.value.filter(i => i.code === "shuffle_runs_blocked")
		expect(rows.map(r => r.nodeId).sort()).toEqual(["act", "vt"])
		expect(b.issueMarks.value.get("vt")?.severity).toBe("warning")
		expect(b.issueMarks.value.get("act")?.severity).toBe("warning")
		expect(ui.message.warning).toHaveBeenCalledWith(`The run started with a warning: ${RUNS_BLOCKED} (2 blocks)`)
	})
})

// SBD-7: without an alert, the builder's customer (Run inputs, debounced) is what GET /library is read for.
describe("the library's customer (SBD-7 wiring)", () => {
	it("re-reads the library with the new Run inputs customer, after the debounce", async () => {
		const b = await makeBuilder()
		// the library is listed (as opening it does): no alert, no customer, the plain listing
		await b.openLibrary()
		await flushPromises()
		expect(api.library.mock.calls.at(-1)?.[0]).toBeNull()
		expect(api.library.mock.calls.at(-1)?.[2]).toBeUndefined()
		const before = api.library.mock.calls.length
		b.customerCode.value = "00002"
		await new Promise(r => setTimeout(r, 500))
		await flushPromises()
		expect(api.library.mock.calls.length).toBe(before + 1)
		expect(api.library.mock.calls.at(-1)?.[0]).toBeNull()
		expect(api.library.mock.calls.at(-1)?.[2]).toBe("00002")
	})
})
