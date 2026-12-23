/**
 * RB-30 in the builder. (1) Reopening a run makes its alert, customer and entities the builder's, so a relaunch sends
 * exactly them: never the run's host under another alert's id. The run's alert loads (Run waits); its entities and
 * correlation pivots are only offered, the run's values stay; a failed load says Run launches with no alert. (2) A run's
 * blocks this CoPilot can't draw are left out with every edge that touched them and what read them, and named in a
 * warning that never says "no longer offers". (3) Nothing is opened (a playbook, a template, a run) before the block
 * library answers: a load waits for it, or is refused with the catalogue's error and Retry, the canvas untouched.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { AlertContext, PlaybookDetail, PlaybookGraph, PlaybookNodeRun, PlaybookRunStatusResponse, ShuffleUsecaseTemplate } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { NButton } from "naive-ui"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { compile, defineComponent, h, nextTick, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { visibleText } from "@/components/responseBuilder/untrustedText"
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
	updateLibrary: vi.fn(),
	saveLibrary: vi.fn(),
	deleteLibrary: vi.fn(),
	alertContext: vi.fn()
}))
const correlation = vi.hoisted(() => ({ incidentForAlert: vi.fn() }))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
const auth = vi.hoisted(() => ({ userName: "ana", canRespond: true, isAdmin: false, $onAction: () => () => {} }))
const route = vi.hoisted(() => ({ query: {} as Record<string, unknown>, params: {}, path: "/response-builder", name: "ResponseBuilder", hash: "" }))
const nav = vi.hoisted(() => ({
	replace: vi.fn(async (to: { query?: Record<string, unknown> }) => {
		if (to.query) route.query = to.query
	})
}))
vi.mock("@/api", () => ({ default: { playbooks: api, correlation } }))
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
vi.mock("vue-router", () => ({
	useRoute: () => route,
	useRouter: () => ({ replace: nav.replace, push: vi.fn(async () => {}) }),
	onBeforeRouteLeave: () => {}
}))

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

function deferred<T>() {
	let resolve: (v: T) => void = () => {}
	let reject: (e: unknown) => void = () => {}
	const promise = new Promise<T>((res, rej) => {
		resolve = res
		reject = rej
	})
	return { promise, resolve, reject }
}

const ALERT_17: AlertContext = {
	alert_id: 17,
	alert_name: "Alert A",
	source: "wazuh",
	customer_code: "acme",
	status: "OPEN",
	entities: [{ type: "host", value: "other-host", source: "asset" }],
	assets: []
}
const ALERT_22: AlertContext = {
	alert_id: 22,
	alert_name: "Alert B",
	source: "wazuh",
	customer_code: "beta",
	status: "OPEN",
	entities: [
		{ type: "host", value: "host-b", source: "asset" },
		{ type: "ip", value: "10.0.0.22", source: "ioc: IP" }
	],
	assets: []
}
const ALERT_5: AlertContext = { ...ALERT_22, alert_id: 5, customer_code: "gamma", entities: [{ type: "host", value: "host-5", source: "asset" }] }
const CONTEXTS: Record<number, AlertContext> = { 5: ALERT_5, 17: ALERT_17, 22: ALERT_22 }
function answer(ctx: AlertContext | null) {
	return { data: { success: true, message: "ok", context: ctx } }
}

function stamp(id: string, type: string, status: PlaybookNodeRun["status"] = "ok"): PlaybookNodeRun {
	return { node_id: id, node_type: type, status, summary: "" }
}

const BASE_GRAPH: PlaybookGraph = {
	nodes: [
		{ id: "case", type: "case_from_alert", inputs: {} },
		{ id: "cm", type: "alert_comment", inputs: { body: "Hello" } }
	],
	edges: [{ source: "case", target: "cm" }]
}

function runOf(
	id: string,
	over: Partial<PlaybookRunStatusResponse> = {},
	nodes: PlaybookNodeRun[] = [stamp("case", "case_from_alert"), stamp("cm", "alert_comment")]
): PlaybookRunStatusResponse {
	return {
		success: true,
		run_id: id,
		status: "completed",
		dry_run: false,
		mode: "live",
		simulated: false,
		node_count: nodes.length,
		ok_count: nodes.length,
		nodes,
		created_at: "2026-11-24T10:00:00Z",
		alert_id: 17,
		customer_code: "acme",
		entities: { host: "dc01" },
		graph: BASE_GRAPH,
		...over
	}
}

/** The recorded graph with a block of a type this CoPilot doesn't offer; `cm` reads it (an input and its for-each). */
function goneGraph(): PlaybookGraph {
	return {
		nodes: [
			{ id: "case", type: "case_from_alert", inputs: {} },
			{ id: "gone", type: "gone_type", name: "old‮block", inputs: {} },
			{
				id: "cm",
				type: "alert_comment",
				inputs: { body: { node: "gone", path: "text" }, note: { item: "value" }, keep: "Hello" },
				foreach: { node: "gone", path: "rows" }
			}
		],
		edges: [
			{ source: "case", target: "cm" },
			{ source: "case", target: "gone" },
			{ source: "gone", target: "cm" },
			{ source: "cm", target: "ghost" }
		]
	}
}

function saved(): PlaybookDetail {
	return {
		id: "12",
		name: "Mine",
		description: "",
		tags: [],
		customer_code: "acme",
		enabled: true,
		is_template: false,
		node_count: 2,
		created_by: "ana",
		updated_at: null,
		graph: {
			nodes: [
				{ id: "case", type: "case_from_alert", position: { x: 80, y: 150 }, inputs: {} },
				{ id: "cm", type: "alert_comment", position: { x: 360, y: 150 }, inputs: { body: "Hello" } }
			],
			edges: [{ source: "case", target: "cm" }]
		}
	}
}

function usecase(): ShuffleUsecaseTemplate {
	return {
		id: "shuffle-usecase:case",
		name: "Open a case from the alert",
		description: "",
		tags: [],
		customer_code: null,
		enabled: true,
		is_template: true,
		node_count: 2,
		requires_shuffle_apps: [],
		requires_shuffle_categories: [],
		graph: saved().graph,
		source: "shuffle_usecase",
		based_on: null,
		usecases: []
	}
}

const toastDestroy = vi.fn()
const dialogDestroy = vi.fn()
let runAnswer: PlaybookRunStatusResponse = runOf("r1")

beforeEach(() => {
	resetCatalog()
	localStorage.clear()
	route.query = {}
	nav.replace.mockClear()
	toastDestroy.mockReset()
	dialogDestroy.mockReset()
	runAnswer = runOf("r1")
	for (const f of [...Object.values(api), correlation.incidentForAlert]) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	ui.message.warning.mockImplementation(() => ({ destroy: toastDestroy }))
	ui.dialog.error.mockImplementation(() => ({ destroy: dialogDestroy }))
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runHistory.mockImplementation(async () => ({ data: { success: true, message: "", runs: [] } }))
	api.runStatus.mockImplementation(async () => ({ data: runAnswer }))
	api.libraryItem.mockImplementation(async () => ({ data: { success: true, playbook: saved() } }))
	api.validateGraph.mockResolvedValue({ data: { valid: true, message: "No issues", issues: [] } })
	api.run.mockImplementation(() => new Promise(() => {}))
	api.alertContext.mockImplementation(async (id: number) => answer(CONTEXTS[id] ?? null))
	// alert 17's correlation incident names a user; the run never had one
	correlation.incidentForAlert.mockImplementation(async (_cc: string, id: number) => ({
		data: { incident: { pivots: id === 17 ? [{ type: "user", value: "bob" }] : [] } }
	}))
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	resetCatalog()
})

/** A builder opened for alert 22 (customer beta), its context settled. */
async function onAlert22(): Promise<Builder> {
	const b = await makeBuilder()
	expect(await b.testAgainstAlert(22)).toBe(true)
	await flushPromises()
	expect(b.launchedAlertId.value).toBe(22)
	expect(b.entities.host).toBe("host-b")
	ui.message.info.mockClear()
	return b
}

function lastRunBody(): { alert_id: number | null; customer_code: string | null; entities: Record<string, string> } {
	const calls = api.run.mock.calls
	return calls[calls.length - 1][0]
}

describe("a reopened run's context becomes the builder's (RB-30)", () => {
	it("a builder for alert 22 reopening a run of alert 17 launches for 17, acme and the run's values only", async () => {
		const b = await onAlert22()
		await b.openRun("r1")
		await flushPromises()
		expect(b.launchedAlertId.value).toBe(17)
		expect(b.alertSummary.value?.alert_id).toBe(17)
		expect(b.customerCode.value).toBe("acme")
		expect(b.customerLocked.value).toBe(true)
		expect(b.alertLoading.value).toBe(false)
		// the run's value stays; the alert's own entity and its correlation pivot are only offered
		expect(b.entities.host).toBe("dc01")
		expect(b.entities.ip).toBe("")
		expect(b.entities.user).toBe("")
		expect(b.candidatesFor("host").map(c => c.value)).toContain("other-host")
		expect(b.candidatesFor("user").map(c => c.value)).toEqual(["bob"])
		expect(b.candidatesFor("ip")).toEqual([])
		expect(route.query.alert).toBe("17")
		expect(ui.message.info).toHaveBeenCalledTimes(1)
		expect(ui.message.info.mock.calls[0][0]).toBe("The builder now launches for alert #17 · customer acme, the alert this run was launched for")
		expect(ui.message.error).not.toHaveBeenCalled()
		expect(ui.message.warning).not.toHaveBeenCalled()
		void b.launch()
		await flushPromises()
		expect(api.run).toHaveBeenCalledTimes(1)
		const body = lastRunBody()
		expect(body.alert_id).toBe(17)
		expect(body.customer_code).toBe("acme")
		expect(body.entities).toEqual({ host: "dc01" })
	})

	it("nothing launches while the run's alert is still loading, and the target already is the run's", async () => {
		const b = await onAlert22()
		const slow = deferred<ReturnType<typeof answer>>()
		api.alertContext.mockImplementationOnce(() => slow.promise)
		await b.openRun("r1")
		await nextTick()
		expect(b.launchedAlertId.value).toBe(17)
		expect(b.customerCode.value).toBe("acme")
		expect(b.alertLoading.value).toBe(true)
		await b.launch()
		expect(ui.message.warning).toHaveBeenCalledWith("Wait for the alert to finish loading")
		expect(api.run).not.toHaveBeenCalled()
		slow.resolve(answer(ALERT_17))
		await flushPromises()
		expect(b.alertLoading.value).toBe(false)
		expect(b.entities.host).toBe("dc01")
	})

	it("a failed load of the run's alert says Run launches with no alert, as a warning, and mixes nothing of alert 22", async () => {
		const b = await onAlert22()
		api.alertContext.mockRejectedValueOnce({ response: { data: { success: false, message: "gone" } } })
		await b.openRun("r1")
		await flushPromises()
		expect(b.launchedAlertId.value).toBeNull()
		expect(b.alertSummary.value).toBeNull()
		expect(b.customerCode.value).toBe("acme")
		expect(b.customerLocked.value).toBe(false)
		expect(b.entities.host).toBe("dc01")
		expect(b.entities.ip).toBe("")
		expect(b.candidatesFor("host")).toEqual([])
		expect(ui.message.error).not.toHaveBeenCalled()
		expect(ui.message.warning).toHaveBeenCalledTimes(1)
		const text = ui.message.warning.mock.calls[0][0] as string
		expect(text.startsWith("gone")).toBe(true)
		expect(text).toContain("Run launches with no alert, for customer acme")
		// never "now launches for alert #17" beside that warning
		expect(ui.message.info).not.toHaveBeenCalled()
		expect(route.query.alert).toBeUndefined()
		void b.launch()
		await flushPromises()
		const body = lastRunBody()
		expect(body.alert_id).toBeNull()
		expect(body.customer_code).toBe("acme")
		expect(body.entities).toEqual({ host: "dc01" })
	})

	it("a run of no alert clears the builder's alert at once and takes the run's customer, asking no alert", async () => {
		const b = await onAlert22()
		api.alertContext.mockClear()
		runAnswer = runOf("r1", { alert_id: null, customer_code: "acme" })
		await b.openRun("r1")
		await flushPromises()
		expect(api.alertContext).not.toHaveBeenCalled()
		expect(b.launchedAlertId.value).toBeNull()
		expect(b.alertSummary.value).toBeNull()
		expect(b.customerCode.value).toBe("acme")
		expect(b.customerLocked.value).toBe(false)
		expect(b.entities.host).toBe("dc01")
		expect(b.entities.ip).toBe("")
		expect(route.query.alert).toBeUndefined()
		expect(ui.message.info).toHaveBeenCalledTimes(1)
		expect(ui.message.info.mock.calls[0][0]).toBe("The builder now launches for customer acme with no alert, as this run was launched")
	})

	it("a run of the builder's own settled alert only restores its entities: no alert read, no notice", async () => {
		const b = await onAlert22()
		api.alertContext.mockClear()
		runAnswer = runOf("r1", { alert_id: 22, customer_code: "beta", entities: { host: "srv9" } })
		await b.openRun("r1")
		await flushPromises()
		expect(api.alertContext).not.toHaveBeenCalled()
		expect(ui.message.info).not.toHaveBeenCalled()
		expect(b.launchedAlertId.value).toBe(22)
		expect(b.customerLocked.value).toBe(true)
		expect(b.entities.host).toBe("srv9")
		expect(b.entities.ip).toBe("")
	})

	it("a newer Test against alert during the run's alert load wins", async () => {
		const b = await onAlert22()
		const slow = deferred<ReturnType<typeof answer>>()
		api.alertContext.mockImplementationOnce(() => slow.promise)
		await b.openRun("r1")
		await nextTick()
		expect(await b.testAgainstAlert(5)).toBe(true)
		await flushPromises()
		slow.resolve(answer(ALERT_17))
		await flushPromises()
		expect(b.launchedAlertId.value).toBe(5)
		expect(b.customerCode.value).toBe("gamma")
		expect(b.entities.host).toBe("host-5")
	})

	it("clear alert during the run's alert load wins", async () => {
		const b = await onAlert22()
		const slow = deferred<ReturnType<typeof answer>>()
		api.alertContext.mockImplementationOnce(() => slow.promise)
		await b.openRun("r1")
		await nextTick()
		b.clearAlert()
		slow.resolve(answer(ALERT_17))
		await flushPromises()
		expect(b.launchedAlertId.value).toBeNull()
		expect(b.alertSummary.value).toBeNull()
	})

	it("a newer reopen during the first run's alert load wins", async () => {
		const b = await onAlert22()
		const slow = deferred<ReturnType<typeof answer>>()
		api.alertContext.mockImplementationOnce(() => slow.promise)
		await b.openRun("r1")
		await nextTick()
		runAnswer = runOf("r2", { alert_id: 22, customer_code: "beta", entities: { host: "srv22" } })
		await b.openRun("r2")
		await flushPromises()
		slow.resolve(answer(ALERT_17))
		await flushPromises()
		expect(b.runId.value).toBe("r2")
		expect(b.launchedAlertId.value).toBe(22)
		expect(b.customerCode.value).toBe("beta")
		expect(b.entities.host).toBe("srv22")
	})

	it("edit as new playbook keeps the run's context, and a launch sends it", async () => {
		const b = await onAlert22()
		await b.openRun("r1")
		await flushPromises()
		// the reopened run is read in Run, on a read-only canvas
		expect(b.mode.value).toBe("run")
		b.editAsNewPlaybook()
		await flushPromises()
		// a new playbook is edited: Build, the canvas editable again
		expect(b.mode.value).toBe("build")
		expect(b.canvasReadOnly.value).toBe(false)
		expect(b.launchedAlertId.value).toBe(17)
		expect(b.customerCode.value).toBe("acme")
		expect(b.entities.host).toBe("dc01")
		void b.launch()
		await flushPromises()
		const body = lastRunBody()
		expect(body.alert_id).toBe(17)
		expect(body.customer_code).toBe("acme")
		expect(body.entities).toEqual({ host: "dc01" })
	})

	it("the launch gate's issues dialog names the target the launch sends", async () => {
		const b = await onAlert22()
		await b.openRun("r1")
		await flushPromises()
		b.editAsNewPlaybook()
		await flushPromises()
		// an issue: the comment's required body emptied
		const cm = b.nodes.value.find(n => n.id === "cm")
		if (!cm) throw new Error("no comment block")
		cm.data.bindings = {}
		await nextTick()
		expect(b.issueCount.value).toBeGreaterThan(0)
		b.launchGuarded()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		expect(ui.dialog.warning.mock.calls[0][0].content).toContain("It launches for alert #17 · customer acme.")
	})
})

describe("a reopened run's blocks this CoPilot can't draw (RB-30)", () => {
	it("leaves the block out with every edge that touched it and what read it, and warns without 'no longer offers'", async () => {
		const b = await makeBuilder()
		runAnswer = runOf("r1", { graph: goneGraph() }, [stamp("case", "case_from_alert"), stamp("gone", "gone_type"), stamp("cm", "alert_comment")])
		await b.openRun("r1")
		await flushPromises()
		await nextTick()
		expect(b.nodes.value.map(n => n.id)).toEqual(["case", "cm"])
		expect(b.edges.value.map(e => `${e.source}>${e.target}`)).toEqual(["case>cm"])
		const cm = b.nodes.value.find(n => n.id === "cm")
		expect(cm?.data.bindings).toEqual({ keep: "Hello" })
		expect(cm?.data.foreach).toBeNull()
		expect(ui.message.success).not.toHaveBeenCalledWith("Opened run r1")
		const warned = ui.message.warning.mock.calls.find(c => String(c[0]).startsWith("Opened run r1"))
		if (!warned) throw new Error("no warning")
		const [text, opts] = warned as [string, { duration: number; closable: boolean }]
		expect(text).toContain("can't draw")
		expect(text).toContain("old⟨U+202E⟩block (gone_type)")
		expect(text).not.toContain("‮")
		expect(text).not.toContain("no longer offers")
		expect(text).toContain("What read it was cleared: cm: body, note, its for-each list.")
		expect(opts.duration).toBe(0)
		expect(opts.closable).toBe(true)
		expect(b.isDirty.value).toBe(false)
		expect(b.replayWiring.value).toBe(true)
	})

	it("a left-out block waiting on a decision points at the Approvals queue", async () => {
		const b = await makeBuilder()
		runAnswer = runOf("r1", { graph: goneGraph(), status: "awaiting_approval" }, [
			stamp("case", "case_from_alert"),
			stamp("gone", "gone_type", "awaiting_approval"),
			stamp("cm", "alert_comment", "pending")
		])
		await b.openRun("r1")
		await flushPromises()
		const warned = ui.message.warning.mock.calls.find(c => String(c[0]).startsWith("Opened run r1"))
		expect(String(warned?.[0])).toContain("is waiting for a decision: decide it from the Approvals queue.")
	})

	it("a recorded graph whose blocks all can't be drawn shows an empty canvas and lists them (no grid fallback)", async () => {
		const b = await makeBuilder()
		const graph: PlaybookGraph = {
			nodes: [
				{ id: "g1", type: "gone_a", inputs: {} },
				{ id: "g2", type: "gone_b", inputs: {} }
			],
			edges: [{ source: "g1", target: "g2" }]
		}
		runAnswer = runOf("r1", { graph }, [stamp("g1", "gone_a"), stamp("g2", "gone_b")])
		await b.openRun("r1")
		await flushPromises()
		expect(b.nodes.value).toEqual([])
		expect(b.edges.value).toEqual([])
		expect(b.replayWiring.value).toBe(true)
		const warned = ui.message.warning.mock.calls.find(c => String(c[0]).startsWith("Opened run r1"))
		expect(String(warned?.[0])).toContain("This CoPilot can't draw 2 of this run's blocks: g1 (gone_a), g2 (gone_b).")
	})

	it("a pre-D08 run (no graph) drops an unknown row from its grid and lists it", async () => {
		const b = await makeBuilder()
		runAnswer = runOf("r1", { graph: null }, [stamp("case", "case_from_alert"), stamp("old", "retired_type")])
		await b.openRun("r1")
		await flushPromises()
		expect(b.nodes.value.map(n => n.id)).toEqual(["case"])
		expect(b.replayWiring.value).toBe(false)
		const warned = ui.message.warning.mock.calls.find(c => String(c[0]).startsWith("Opened run r1"))
		expect(String(warned?.[0])).toContain("This CoPilot can't draw this run's block old (retired_type).")
	})

	it("edit as new playbook keeps the list and its warning; its Save opens Save as, never an overwrite question", async () => {
		const b = await makeBuilder()
		runAnswer = runOf("r1", { graph: goneGraph() }, [stamp("case", "case_from_alert"), stamp("gone", "gone_type"), stamp("cm", "alert_comment")])
		await b.openRun("r1")
		await flushPromises()
		b.editAsNewPlaybook()
		await flushPromises()
		await nextTick()
		expect(toastDestroy).not.toHaveBeenCalled()
		ui.dialog.warning.mockClear()
		b.saveOrSaveAs()
		await flushPromises()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(b.saveAsOpen.value).toBe(true)
	})

	it("a clean reopen afterwards says Opened run and closes the older warning", async () => {
		const b = await makeBuilder()
		runAnswer = runOf("r1", { graph: goneGraph() }, [stamp("case", "case_from_alert"), stamp("gone", "gone_type"), stamp("cm", "alert_comment")])
		await b.openRun("r1")
		await flushPromises()
		runAnswer = runOf("r2")
		await b.openRun("r2")
		await flushPromises()
		await nextTick()
		expect(toastDestroy).toHaveBeenCalled()
		expect(ui.message.success).toHaveBeenCalledWith("Opened run r2")
	})

	it("a reopened run lands in Run (the graph read-only), on its run log, whichever mode the editor was in", async () => {
		const b = await makeBuilder()
		b.setMode("build")
		b.dataTab.value = "results"
		expect(b.canvasReadOnly.value).toBe(false)
		runAnswer = runOf("r2")
		await b.openRun("r2")
		await flushPromises()
		expect(b.mode.value).toBe("run")
		expect(b.canvasReadOnly.value).toBe(true)
		expect(b.dataTab.value).toBe("debugger")
	})
})

describe("nothing opens before the block library answers (RB-30)", () => {
	it("a playbook and a run wait for node types still loading, then open normally", async () => {
		const nt = deferred<{ data: ReturnType<typeof nodeTypesD13> }>()
		api.nodeTypes.mockImplementation(() => nt.promise)
		const b = await makeBuilder()
		const pb = b.loadPlaybook("12")
		await flushPromises()
		expect(api.libraryItem).not.toHaveBeenCalled()
		nt.resolve({ data: nodeTypesD13() })
		await pb
		await flushPromises()
		expect(api.libraryItem).toHaveBeenCalledTimes(1)
		expect(b.nodes.value.map(n => n.id).sort()).toEqual(["case", "cm"])
		expect(ui.message.success).toHaveBeenCalledWith("Loaded “Mine”")
		expect(ui.message.warning).not.toHaveBeenCalled()
	})

	it("a run waits for node types still loading, then opens with no dropped warning", async () => {
		const nt = deferred<{ data: ReturnType<typeof nodeTypesD13> }>()
		api.nodeTypes.mockImplementation(() => nt.promise)
		const b = await makeBuilder()
		const opening = b.openRun("r1")
		await flushPromises()
		expect(api.runStatus).not.toHaveBeenCalled()
		nt.resolve({ data: nodeTypesD13() })
		await opening
		await flushPromises()
		expect(api.runStatus).toHaveBeenCalledWith("r1")
		expect(b.nodes.value.map(n => n.id)).toEqual(["case", "cm"])
		expect(ui.message.success).toHaveBeenCalledWith("Opened run r1")
		expect(ui.message.warning.mock.calls.some(c => String(c[0]).includes("can't draw"))).toBe(false)
	})

	describe("after node types failed", () => {
		beforeEach(() => {
			api.nodeTypes.mockRejectedValue({ response: { data: { success: false, message: "node types down" } } })
		})

		function expectUntouched(b: Builder) {
			expect(b.nodes.value).toEqual([])
			expect(b.edges.value).toEqual([])
			expect(b.loadedId.value).toBeNull()
			expect(b.runId.value).toBeNull()
			expect(b.isDirty.value).toBe(false)
			expect(api.libraryItem).not.toHaveBeenCalled()
			expect(api.runStatus).not.toHaveBeenCalled()
			expect(api.validateGraph).not.toHaveBeenCalled()
			expect(ui.message.warning).not.toHaveBeenCalled()
			expect(ui.message.success).not.toHaveBeenCalled()
			expect(ui.message.info).not.toHaveBeenCalled()
		}

		function lastRefusal(): { title: string; content: string; positiveText: string; onPositiveClick: () => void } {
			const calls = ui.dialog.error.mock.calls
			return calls[calls.length - 1][0]
		}

		it("loadPlaybook is refused with the catalogue's error and Retry; the canvas is untouched", async () => {
			const b = await makeBuilder()
			await b.loadPlaybook("12")
			await flushPromises()
			expect(ui.dialog.error).toHaveBeenCalledTimes(1)
			const d = lastRefusal()
			expect(d.content.startsWith("node types down")).toBe(true)
			expect(d.positiveText).toBe("Retry")
			expectUntouched(b)
		})

		it("openRun is refused the same way", async () => {
			const b = await makeBuilder()
			await b.openRun("r1")
			await flushPromises()
			expect(ui.dialog.error).toHaveBeenCalledTimes(1)
			expect(lastRefusal().title).toBe("Couldn't open run r1")
			expect(lastRefusal().content.startsWith("node types down")).toBe(true)
			expectUntouched(b)
		})

		it("loadUsecaseTemplate is refused the same way (nothing validated)", async () => {
			const b = await makeBuilder()
			await b.loadUsecaseTemplate(usecase(), "acme")
			await flushPromises()
			expect(ui.dialog.error).toHaveBeenCalledTimes(1)
			expect(lastRefusal().content.startsWith("node types down")).toBe(true)
			expectUntouched(b)
		})

		it("a second refusal replaces the first; Retry once the library answers completes the load", async () => {
			const b = await makeBuilder()
			await b.loadPlaybook("12")
			await b.openRun("r1")
			await flushPromises()
			expect(ui.dialog.error).toHaveBeenCalledTimes(2)
			expect(dialogDestroy).toHaveBeenCalledTimes(1)
			api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
			lastRefusal().onPositiveClick()
			await flushPromises()
			expect(api.runStatus).toHaveBeenCalledWith("r1")
			expect(b.runId.value).toBe("r1")
			expect(ui.message.success).toHaveBeenCalledWith("Opened run r1")
		})
	})

	it("a slow open that answers after a newer one is dropped", async () => {
		const b = await makeBuilder()
		const slow = deferred<{ data: { success: boolean; playbook: PlaybookDetail } }>()
		api.libraryItem.mockImplementationOnce(() => slow.promise)
		const first = b.loadPlaybook("12")
		await flushPromises()
		await b.openRun("r1")
		await flushPromises()
		slow.resolve({ data: { success: true, playbook: { ...saved(), name: "Late" } } })
		await first
		await flushPromises()
		expect(b.runId.value).toBe("r1")
		expect(ui.message.success).not.toHaveBeenCalledWith("Loaded “Late”")
	})
})

describe("rB-30 review fixes", () => {
	it("a run's inherited entity names (constructor, toString) never reach the run inputs or a launch", async () => {
		const b = await onAlert22()
		runAnswer = runOf("r1", { entities: { host: "dc01", constructor: "evil", toString: "evil2", hasOwnProperty: "x" } })
		await b.openRun("r1")
		await flushPromises()
		expect(Object.keys(b.entities).sort()).toEqual(["cve", "domain", "hash", "host", "ip", "url", "user"])
		expect(Object.hasOwn(b.entities, "constructor")).toBe(false)
		expect(Object.hasOwn(b.entities, "toString")).toBe(false)
		void b.launch()
		await flushPromises()
		expect(lastRunBody().entities).toEqual({ host: "dc01" })
		// a later launch against another alert still carries nothing hidden
		expect(await b.testAgainstAlert(5)).toBe(true)
		await flushPromises()
		b.editAsNewPlaybook()
		void b.launch()
		await flushPromises()
		expect(Object.keys(lastRunBody().entities)).toEqual(["host"])
	})

	it("the run's alert, now another customer's, is not loaded: Run launches with no alert for the run's customer", async () => {
		const b = await onAlert22()
		api.alertContext.mockImplementation(async (id: number) => answer(id === 17 ? { ...ALERT_17, customer_code: "zeta" } : (CONTEXTS[id] ?? null)))
		await b.openRun("r1")
		await flushPromises()
		expect(b.launchedAlertId.value).toBeNull()
		expect(b.alertSummary.value).toBeNull()
		expect(b.customerCode.value).toBe("acme")
		expect(b.customerLocked.value).toBe(false)
		expect(b.entities.host).toBe("dc01")
		expect(b.candidatesFor("host")).toEqual([])
		expect(route.query.alert).toBeUndefined()
		expect(ui.message.info).not.toHaveBeenCalled()
		expect(ui.message.error).not.toHaveBeenCalled()
		expect(ui.message.warning).toHaveBeenCalledTimes(1)
		expect(ui.message.warning.mock.calls[0][0]).toBe(
			"This run's alert #17 now belongs to another customer than the run's and isn't loaded, so Run launches with no alert, for customer acme, with this run's inputs."
		)
		void b.launch()
		await flushPromises()
		const body = lastRunBody()
		expect(body.alert_id).toBeNull()
		expect(body.customer_code).toBe("acme")
		expect(body.entities).toEqual({ host: "dc01" })
	})

	it("a value typed into the run inputs while the run's alert loads stays when it answers", async () => {
		const b = await onAlert22()
		const slow = deferred<ReturnType<typeof answer>>()
		api.alertContext.mockImplementationOnce(() => slow.promise)
		await b.openRun("r1")
		await nextTick()
		b.entities.host = "edited-host"
		b.entities.ip = "10.9.9.9"
		slow.resolve(answer(ALERT_17))
		await flushPromises()
		expect(b.launchedAlertId.value).toBe(17)
		expect(b.entities.host).toBe("edited-host")
		expect(b.entities.ip).toBe("10.9.9.9")
		expect(b.candidatesFor("host").map(c => c.value)).toContain("other-host")
	})

	it("the no-alert, no-customer run is worded as such", async () => {
		const b = await onAlert22()
		runAnswer = runOf("r1", { alert_id: null, customer_code: null })
		await b.openRun("r1")
		await flushPromises()
		expect(ui.message.info.mock.calls.map(c => c[0])).toEqual(["The builder now launches with no alert and no customer, as this run was launched"])
	})

	it("a Clear while a reopen waits for node types drops the reopen", async () => {
		const nt = deferred<{ data: ReturnType<typeof nodeTypesD13> }>()
		api.nodeTypes.mockImplementation(() => nt.promise)
		const b = await makeBuilder()
		const opening = b.openRun("r1")
		await flushPromises()
		b.clearAll()
		nt.resolve({ data: nodeTypesD13() })
		await opening
		await flushPromises()
		expect(b.nodes.value).toEqual([])
		expect(b.runId.value).toBeNull()
		expect(api.runStatus).not.toHaveBeenCalled()
		expect(route.query.alert).toBeUndefined()
	})

	it("a Clear while a playbook open waits for node types drops the playbook", async () => {
		const nt = deferred<{ data: ReturnType<typeof nodeTypesD13> }>()
		api.nodeTypes.mockImplementation(() => nt.promise)
		const b = await makeBuilder()
		const opening = b.loadPlaybook("12")
		await flushPromises()
		b.clearAll()
		nt.resolve({ data: nodeTypesD13() })
		await opening
		await flushPromises()
		expect(b.nodes.value).toEqual([])
		expect(b.loadedId.value).toBeNull()
		expect(api.libraryItem).not.toHaveBeenCalled()
	})

	it("the canvas says the block library is loading while an open waits for it", async () => {
		const nt = deferred<{ data: ReturnType<typeof nodeTypesD13> }>()
		api.nodeTypes.mockImplementation(() => nt.promise)
		const b = await makeBuilder()
		expect(b.blockLibraryLoading.value).toBe(false)
		const opening = b.openRun("r1")
		await flushPromises()
		expect(b.blockLibraryLoading.value).toBe(true)
		nt.resolve({ data: nodeTypesD13() })
		await opening
		await flushPromises()
		expect(b.blockLibraryLoading.value).toBe(false)
	})

	it("the loading state also ends on a refusal", async () => {
		api.nodeTypes.mockRejectedValue({ response: { data: { success: false, message: "node types down" } } })
		const b = await makeBuilder()
		await b.openRun("r1")
		await flushPromises()
		expect(ui.dialog.error).toHaveBeenCalledTimes(1)
		expect(b.blockLibraryLoading.value).toBe(false)
	})

	it("a logout during the wait shows no refusal dialog", async () => {
		const nt = deferred<{ data: ReturnType<typeof nodeTypesD13> }>()
		api.nodeTypes.mockImplementation(() => nt.promise)
		const b = await makeBuilder()
		const opening = b.openRun("r1")
		await flushPromises()
		resetCatalog()
		await opening
		await flushPromises()
		expect(ui.dialog.error).not.toHaveBeenCalled()
		expect(api.runStatus).not.toHaveBeenCalled()
		nt.resolve({ data: nodeTypesD13() })
	})

	it("a builder unmounted during the wait shows no refusal dialog once node types fail", async () => {
		const nt = deferred<{ data: ReturnType<typeof nodeTypesD13> }>()
		api.nodeTypes.mockImplementation(() => nt.promise)
		const b = await makeBuilder()
		const opening = b.openRun("r1")
		await flushPromises()
		wrapper?.unmount()
		wrapper = null
		nt.reject({ response: { data: { success: false, message: "node types down" } } })
		await opening
		await flushPromises()
		expect(ui.dialog.error).not.toHaveBeenCalled()
		expect(api.runStatus).not.toHaveBeenCalled()
	})
})

const VIEW = readFileSync(join(__dirname, "..", "ResponseBuilder.vue"), "utf-8")
const CANVAS_OVERLAYS = /(<!-- RB-30: a playbook, template or run being opened[\s\S]*?)<\/section>/.exec(VIEW)?.[1]?.trim() ?? ""
const IconStub = defineComponent({ props: { name: String, size: Number }, setup: p => () => h("i", { "data-icon": p.name }) })

/** Render ResponseBuilder.vue's canvas overlays (loading line, the run and authoring empty states), as written there. */
function renderOverlays(b: Builder) {
	const Overlays = defineComponent({
		components: { NButton, Icon: IconStub },
		setup: () => ({
			nodes: b.nodes,
			replayRunId: b.replayRunId,
			blockLibraryLoading: b.blockLibraryLoading,
			openDebugger: b.openDebugger,
			editAsNewPlaybook: b.editAsNewPlaybook,
			addFirstBlock: b.addFirstBlock,
			openLibrary: b.openLibrary,
			visibleText
		}),
		render: compile(`<div>${CANVAS_OVERLAYS}</div>`)
	})
	return mount(Overlays)
}

describe("the canvas of a run none of whose blocks can be drawn (RB-30)", () => {
	it("keeps the owner's .rb-canvas--empty rule (three times) and the overlays in the canvas", () => {
		expect(VIEW.split("rb-canvas--empty").length - 1).toBe(3)
		expect(CANVAS_OVERLAYS).toContain('data-testid="rb-run-undrawable"')
		expect(CANVAS_OVERLAYS).not.toContain("v-html")
	})

	it("says the run's blocks can't be drawn and offers the run log and Edit as new, never 'add your first block'", async () => {
		const b = await makeBuilder()
		runAnswer = runOf("r‮9", { graph: { nodes: [{ id: "g1", type: "gone_a", inputs: {} }], edges: [] } }, [stamp("g1", "gone_a")])
		await b.openRun("r‮9")
		await flushPromises()
		const w = renderOverlays(b)
		await nextTick()
		const run = w.find('[data-testid="rb-run-undrawable"]')
		expect(run.exists()).toBe(true)
		expect(run.text()).toContain("This CoPilot can't draw any of run r⟨U+202E⟩9's blocks. Its run log lists every one.")
		expect(w.text()).not.toContain("add your first block")
		expect(w.html()).not.toContain("‮")
		const buttons = run.findAll("button")
		expect(buttons.map(x => x.text())).toEqual(["Open the run log", "Edit as new playbook"])
		// the run log is Run's (the right pane's Run log tab), whichever mode the editor was left in
		b.setMode("build")
		b.dataTab.value = "results"
		await buttons[0].trigger("click")
		expect(b.mode.value).toBe("run")
		expect(b.dataTab.value).toBe("debugger")
		await buttons[1].trigger("click")
		await nextTick()
		expect(b.replayRunId.value).toBeNull()
		expect(w.find('[data-testid="rb-run-undrawable"]').exists()).toBe(false)
		expect(w.text()).toContain("Build a response: add your first block, or start from a template.")
		w.unmount()
	})

	it("an empty fresh canvas keeps the authoring empty state; the loading line shows only while waiting", async () => {
		const nt = deferred<{ data: ReturnType<typeof nodeTypesD13> }>()
		api.nodeTypes.mockImplementation(() => nt.promise)
		const b = await makeBuilder()
		const w = renderOverlays(b)
		expect(w.find('[data-testid="rb-run-undrawable"]').exists()).toBe(false)
		expect(w.text()).toContain("Build a response: add your first block")
		expect(w.find('[data-testid="rb-block-library-loading"]').exists()).toBe(false)
		const opening = b.openRun("r1")
		await flushPromises()
		expect(w.find('[data-testid="rb-block-library-loading"]').text()).toBe("Waiting for the block library to load")
		nt.resolve({ data: nodeTypesD13() })
		await opening
		await flushPromises()
		expect(w.find('[data-testid="rb-block-library-loading"]').exists()).toBe(false)
		w.unmount()
	})
})
