/**
 * RB-3: an alert becomes the builder's alert only once its context answers. Switching from alert A to B clears A's
 * entities and candidates and sets B's id, summary, customer and lock together; a failed load (deleted, another
 * tenant's) keeps A untouched and shows the server's message first; an older answer never lands over a newer one or
 * after Clear alert; Clear alert drops the id, summary, lock, the customer it locked and the inputs pre-filled from it;
 * ?alert= reports its failure the same way; nothing launches while an alert (or its correlation pivots) is still
 * loading; a run launched after a switch carries the new alert's id and entities only; the catalogue filters the old
 * alert's host OS set don't outlive it; the page's ?alert= follows the builder's alert.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { AlertContext, PlaybookDetail } from "@/types/playbooks.d"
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
const correlation = vi.hoisted(() => ({ incidentForAlert: vi.fn() }))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
const auth = vi.hoisted(() => ({ userName: "ana", canRespond: true, isAdmin: false, $onAction: () => () => {} }))
// a plain route object, so a test sets ?alert= before mounting; replace writes it, as the router would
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

const ALERT_A: AlertContext = {
	alert_id: 1,
	alert_name: "Alert A",
	source: "wazuh",
	customer_code: "acme",
	status: "OPEN",
	entities: [
		{ type: "host", value: "host-a", source: "asset" },
		{ type: "ip", value: "10.0.0.1", source: "ioc: IP" }
	],
	assets: [{ hostname: "host-a", os: "Windows 10" }]
}
const ALERT_B: AlertContext = {
	alert_id: 2,
	alert_name: "Alert B",
	source: "wazuh",
	customer_code: "beta",
	status: "OPEN",
	entities: [{ type: "host", value: "host-b", source: "asset" }],
	assets: []
}
const CONTEXTS: Record<number, AlertContext> = { 1: ALERT_A, 2: ALERT_B }

function answer(ctx: AlertContext | null) {
	return { data: { success: true, message: "ok", context: ctx } }
}
function deferred<T>() {
	let resolve: (v: T) => void = () => {}
	const promise = new Promise<T>(r => {
		resolve = r
	})
	return { promise, resolve }
}

beforeEach(() => {
	localStorage.clear()
	route.query = {}
	nav.replace.mockClear()
	for (const f of [...Object.values(api), correlation.incidentForAlert]) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
	api.alertContext.mockImplementation(async (id: number) => answer(CONTEXTS[id] ?? null))
	// alert A's correlation incident adds a user; B has none
	correlation.incidentForAlert.mockImplementation(async (_cc: string, id: number) => ({
		data: { incident: { pivots: id === 1 ? [{ type: "user", value: "alice" }] : [] } }
	}))
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

async function withAlertA(): Promise<Builder> {
	const b = await makeBuilder()
	expect(await b.testAgainstAlert(1)).toBe(true)
	await flushPromises()
	expect(b.entities.host).toBe("host-a")
	// PB-12: a correlation pivot is only offered as a chip, never filled into a run input
	expect(b.entities.user).toBe("")
	expect(b.candidatesFor("user")).toEqual([{ value: "alice", source: "correlation" }])
	return b
}

function expectAlertA(b: Builder) {
	expect(b.launchedAlertId.value).toBe(1)
	expect(b.alertSummary.value?.alert_id).toBe(1)
	expect(b.customerCode.value).toBe("acme")
	expect(b.customerLocked.value).toBe(true)
	expect(b.entities.host).toBe("host-a")
	expect(b.entities.ip).toBe("10.0.0.1")
	expect(b.entities.user).toBe("")
	expect(b.candidatesFor("user").map(c => c.value)).toEqual(["alice"])
	expect(b.candidatesFor("host").map(c => c.value)).toEqual(["host-a"])
	expect(b.alertLoading.value).toBe(false)
}

describe("switching alerts (RB-3)", () => {
	it("a then B: only B's values remain, and its id, summary, customer and lock are set together", async () => {
		const b = await withAlertA()
		expect(await b.testAgainstAlert(2)).toBe(true)
		await flushPromises()
		expect(b.launchedAlertId.value).toBe(2)
		expect(b.alertSummary.value?.alert_id).toBe(2)
		expect(b.customerCode.value).toBe("beta")
		expect(b.customerLocked.value).toBe(true)
		expect(b.entities.host).toBe("host-b")
		expect(b.entities.ip).toBe("")
		expect(b.entities.user).toBe("")
		expect(b.candidatesFor("host").map(c => c.value)).toEqual(["host-b"])
		expect(b.candidatesFor("ip")).toEqual([])
		expect(b.candidatesFor("user")).toEqual([])
		expect(ui.message.error).not.toHaveBeenCalled()
	})

	it("a refused load keeps A untouched and shows the server's message first", async () => {
		const b = await withAlertA()
		api.alertContext.mockRejectedValueOnce({ response: { data: { success: false, message: "Access denied to alert 2", detail: "nope" } } })
		expect(await b.testAgainstAlert(2)).toBe(false)
		await flushPromises()
		expect(ui.message.error).toHaveBeenCalledWith("Access denied to alert 2")
		expectAlertA(b)
	})

	it("a failure without a message uses the fallback naming the alert", async () => {
		const b = await withAlertA()
		api.alertContext.mockRejectedValueOnce(new Error("Network Error"))
		await b.testAgainstAlert(2)
		await flushPromises()
		expect(ui.message.error).toHaveBeenCalledWith("Couldn't load alert #2")
		expectAlertA(b)
	})

	it("a null context keeps A untouched and says so", async () => {
		const b = await withAlertA()
		await b.testAgainstAlert(3)
		await flushPromises()
		expect(ui.message.error).toHaveBeenCalledWith("Couldn't load alert #3")
		expectAlertA(b)
	})

	it("an older answer that arrives last is dropped, with no error", async () => {
		const b = await makeBuilder()
		const slowA = deferred<ReturnType<typeof answer>>()
		api.alertContext.mockImplementationOnce(() => slowA.promise)
		const loadingA = b.testAgainstAlert(1)
		expect(b.alertLoading.value).toBe(true)
		await b.testAgainstAlert(2)
		await flushPromises()
		expect(b.launchedAlertId.value).toBe(2)
		slowA.resolve(answer(ALERT_A))
		expect(await loadingA).toBe(false)
		await flushPromises()
		expect(b.launchedAlertId.value).toBe(2)
		expect(b.customerCode.value).toBe("beta")
		expect(b.entities.host).toBe("host-b")
		expect(b.entities.ip).toBe("")
		expect(b.candidatesFor("host").map(c => c.value)).toEqual(["host-b"])
		expect(ui.message.error).not.toHaveBeenCalled()
		expect(b.alertLoading.value).toBe(false)
	})

	it("an older alert's correlation pivots never land on a newer alert", async () => {
		const b = await makeBuilder()
		const slowPivots = deferred<{ data: { incident: { pivots: { type: string; value: string }[] } } }>()
		correlation.incidentForAlert.mockImplementationOnce(() => slowPivots.promise)
		const loadingA = b.testAgainstAlert(1)
		await flushPromises()
		await b.testAgainstAlert(2)
		await flushPromises()
		slowPivots.resolve({ data: { incident: { pivots: [{ type: "user", value: "alice" }] } } })
		await loadingA
		await flushPromises()
		expect(b.launchedAlertId.value).toBe(2)
		expect(b.entities.user).toBe("")
		expect(b.candidatesFor("user")).toEqual([])
	})
})

describe("clear alert (RB-3)", () => {
	it("drops the id, summary, lock, the locked customer and the inputs pre-filled from it; typed values stay", async () => {
		const b = await withAlertA()
		b.entities.hash = "typed-by-analyst"
		b.clearAlert()
		expect(b.launchedAlertId.value).toBeNull()
		expect(b.alertSummary.value).toBeNull()
		expect(b.customerLocked.value).toBe(false)
		expect(b.customerCode.value).toBe("")
		expect(b.entities.host).toBe("")
		expect(b.entities.ip).toBe("")
		expect(b.entities.user).toBe("")
		expect(b.entities.hash).toBe("typed-by-analyst")
		expect(b.candidatesFor("host")).toEqual([])
		expect(b.candidatesFor("user")).toEqual([])
	})

	it("a value the analyst typed over the alert's is kept", async () => {
		const b = await withAlertA()
		b.entities.user = "bob"
		b.clearAlert()
		expect(b.entities.user).toBe("bob")
		expect(b.entities.host).toBe("")
	})

	it("a load still in flight when Clear is pressed never lands", async () => {
		const b = await makeBuilder()
		const slow = deferred<ReturnType<typeof answer>>()
		api.alertContext.mockImplementationOnce(() => slow.promise)
		const loading = b.testAgainstAlert(1)
		expect(b.alertLoading.value).toBe(true)
		b.clearAlert()
		expect(b.alertLoading.value).toBe(false)
		slow.resolve(answer(ALERT_A))
		expect(await loading).toBe(false)
		await flushPromises()
		expect(b.launchedAlertId.value).toBeNull()
		expect(b.alertSummary.value).toBeNull()
		expect(b.entities.host).toBe("")
		expect(b.customerLocked.value).toBe(false)
		expect(ui.message.error).not.toHaveBeenCalled()
	})
})

describe("?alert= on the URL (RB-3)", () => {
	it("a refused alert reports the server's message and leaves no alert behind", async () => {
		route.query = { alert: "7" }
		api.alertContext.mockRejectedValue({ response: { data: { success: false, message: "Alert 7 not found" } } })
		const b = await makeBuilder()
		await flushPromises()
		expect(api.alertContext).toHaveBeenCalledWith(7)
		expect(ui.message.error).toHaveBeenCalledWith("Alert 7 not found")
		expect(b.launchedAlertId.value).toBeNull()
		expect(b.alertSummary.value).toBeNull()
		expect(b.customerLocked.value).toBe(false)
	})

	it("a found alert is loaded", async () => {
		route.query = { alert: "7" }
		api.alertContext.mockResolvedValue(answer({ ...ALERT_B, alert_id: 7 }))
		const b = await makeBuilder()
		await flushPromises()
		expect(b.launchedAlertId.value).toBe(7)
		expect(b.alertSummary.value?.alert_id).toBe(7)
		expect(b.customerLocked.value).toBe(true)
		expect(ui.message.error).not.toHaveBeenCalled()
	})

	it("an id that isn't a whole positive number is refused without asking the server", async () => {
		for (const bad of ["abc", "0", "-3", "1.5"]) {
			route.query = { alert: bad }
			const b = await makeBuilder()
			await flushPromises()
			expect(b.launchedAlertId.value).toBeNull()
			wrapper?.unmount()
			wrapper = null
		}
		expect(api.alertContext).not.toHaveBeenCalled()
		expect(ui.message.error).toHaveBeenCalledTimes(4)
		expect(ui.message.error).toHaveBeenCalledWith("The link's alert id isn't a valid alert number")
	})
})

describe("launch waits for the alert (RB-3)", () => {
	it("refuses while an alert is loading, without calling the server", async () => {
		const b = await makeBuilder()
		const slow = deferred<ReturnType<typeof answer>>()
		api.alertContext.mockImplementationOnce(() => slow.promise)
		void b.testAgainstAlert(1)
		expect(b.alertLoading.value).toBe(true)
		await b.launch(false)
		await b.launch(true)
		expect(ui.message.warning).toHaveBeenCalledWith("Wait for the alert to finish loading")
		expect(api.run).not.toHaveBeenCalled()
		slow.resolve(answer(ALERT_A))
		await flushPromises()
		expect(b.alertLoading.value).toBe(false)
	})
})

describe("launch waits for the correlation pivots too (RB-3)", () => {
	it("alertLoading stays on until the best-effort correlation read settles; launch is refused meanwhile", async () => {
		const b = await makeBuilder()
		const slowPivots = deferred<{ data: { incident: { pivots: { type: string; value: string }[] } } }>()
		correlation.incidentForAlert.mockImplementationOnce(() => slowPivots.promise)
		const loading = b.testAgainstAlert(1)
		await flushPromises()
		// the context answered: A is the builder's alert, but its user pivot hasn't arrived yet
		expect(b.launchedAlertId.value).toBe(1)
		expect(b.entities.host).toBe("host-a")
		expect(b.entities.user).toBe("")
		expect(b.alertLoading.value).toBe(true)
		expect(b.alertLoadingId.value).toBe(1)
		await b.launch(false)
		expect(ui.message.warning).toHaveBeenCalledWith("Wait for the alert to finish loading")
		expect(api.run).not.toHaveBeenCalled()
		slowPivots.resolve({ data: { incident: { pivots: [{ type: "user", value: "alice" }] } } })
		expect(await loading).toBe(true)
		await flushPromises()
		// PB-12: the pivot arrives as a chip only
		expect(b.entities.user).toBe("")
		expect(b.candidatesFor("user")).toEqual([{ value: "alice", source: "correlation" }])
		expect(b.alertLoading.value).toBe(false)
		expect(b.alertLoadingId.value).toBeNull()
	})

	it("a failed correlation read still ends the load", async () => {
		const b = await makeBuilder()
		correlation.incidentForAlert.mockRejectedValueOnce(new Error("boom"))
		expect(await b.testAgainstAlert(1)).toBe(true)
		await flushPromises()
		expect(b.alertLoading.value).toBe(false)
		expect(b.entities.user).toBe("")
		expect(ui.message.error).not.toHaveBeenCalled()
	})
})

function playbook(): PlaybookDetail {
	return {
		id: "7",
		name: "Comment",
		description: "",
		tags: [],
		customer_code: null,
		enabled: true,
		is_template: false,
		node_count: 1,
		graph: { nodes: [{ id: "cm", type: "alert_comment", position: { x: 80, y: 150 }, inputs: { body: "hello" } }], edges: [] }
	}
}

async function withCanvas(b: Builder) {
	api.libraryItem.mockResolvedValue({ data: { success: true, playbook: playbook() } })
	await b.loadPlaybook("7")
	await flushPromises()
	expect(b.nodes.value.length).toBeGreaterThan(0)
}

describe("a run launched after a switch targets the new alert only (RB-3)", () => {
	it("a then B: the launch carries B's id, customer and host, and none of A's values", async () => {
		const b = await withAlertA()
		await withCanvas(b)
		await b.testAgainstAlert(2)
		await flushPromises()
		api.run.mockResolvedValue({ data: { run_id: "r1" } })
		await b.launch(false)
		await flushPromises()
		expect(api.run).toHaveBeenCalledTimes(1)
		const [payload, dry] = api.run.mock.calls[0] as [Record<string, unknown>, boolean]
		expect(dry).toBe(false)
		expect(payload.alert_id).toBe(2)
		expect(payload.customer_code).toBe("beta")
		expect(payload.entities).toEqual({ host: "host-b" })
	})

	it("a refused B: the launch still carries A, unchanged", async () => {
		const b = await withAlertA()
		await withCanvas(b)
		api.alertContext.mockRejectedValueOnce({ response: { data: { success: false, message: "Access denied to alert 2" } } })
		await b.testAgainstAlert(2)
		await flushPromises()
		api.run.mockResolvedValue({ data: { run_id: "r1" } })
		await b.launch(true)
		await flushPromises()
		const [payload, dry] = api.run.mock.calls[0] as [Record<string, unknown>, boolean]
		expect(dry).toBe(true)
		expect(payload.alert_id).toBe(1)
		expect(payload.customer_code).toBe("acme")
		// PB-12: the correlation pivot is never sent unless the analyst picks its chip
		expect(payload.entities).toEqual({ host: "host-a", ip: "10.0.0.1" })
	})

	it("a correlation pivot reaches the launch only once its chip is picked (PB-12)", async () => {
		const b = await withAlertA()
		await withCanvas(b)
		const chip = b.candidatesFor("user").find(c => c.source === "correlation")
		expect(chip?.value).toBe("alice")
		// what the Run inputs chip does on a click
		b.entities.user = chip?.value ?? ""
		api.run.mockResolvedValue({ data: { run_id: "r1" } })
		await b.launch(false)
		await flushPromises()
		const [payload] = api.run.mock.calls[0] as [Record<string, unknown>, boolean]
		expect(payload.entities).toEqual({ host: "host-a", ip: "10.0.0.1", user: "alice" })
	})
})

describe("the catalogue filters an alert's host OS set don't outlive it (RB-3)", () => {
	it("a Windows alert sets them; switching to an alert with no host OS puts them back to all platforms", async () => {
		const b = await withAlertA()
		expect(b.catalogOsFilter.value).toBe("Windows")
		expect(b.actionTechFilter.value).toBe("Windows")
		await b.testAgainstAlert(2)
		await flushPromises()
		expect(b.catalogOsFilter.value).toBeNull()
		expect(b.actionTechFilter.value).toBeNull()
	})

	it("clear alert resets the filters the alert set, and keeps one the analyst picked since", async () => {
		const b = await withAlertA()
		b.catalogOsFilter.value = "Linux"
		b.clearAlert()
		expect(b.catalogOsFilter.value).toBe("Linux")
		expect(b.actionTechFilter.value).toBeNull()
	})

	it("a refused switch keeps the filters of the alert still loaded", async () => {
		const b = await withAlertA()
		api.alertContext.mockRejectedValueOnce(new Error("Network Error"))
		await b.testAgainstAlert(2)
		await flushPromises()
		expect(b.catalogOsFilter.value).toBe("Windows")
		expect(b.actionTechFilter.value).toBe("Windows")
	})
})

describe("the page's ?alert= follows the builder's alert (RB-3)", () => {
	it("a switch writes the new id (a replace), a refused one leaves it, and Clear alert removes it", async () => {
		route.query = { view: "editor" }
		const b = await withAlertA()
		expect(route.query).toEqual({ view: "editor", alert: "1" })
		await b.testAgainstAlert(2)
		await flushPromises()
		expect(route.query).toEqual({ view: "editor", alert: "2" })
		api.alertContext.mockRejectedValueOnce(new Error("Network Error"))
		await b.testAgainstAlert(3)
		await flushPromises()
		expect(route.query).toEqual({ view: "editor", alert: "2" })
		b.clearAlert()
		expect(route.query).toEqual({ view: "editor" })
		expect(nav.replace).toHaveBeenCalled()
	})

	it("a link whose alert fails to load, or isn't a number, loses its ?alert=", async () => {
		route.query = { alert: "7", view: "editor" }
		api.alertContext.mockRejectedValueOnce({ response: { data: { success: false, message: "Alert 7 not found" } } })
		await makeBuilder()
		await flushPromises()
		expect(route.query).toEqual({ view: "editor" })
		wrapper?.unmount()
		wrapper = null
		route.query = { alert: "abc" }
		await makeBuilder()
		await flushPromises()
		expect(route.query).toEqual({})
	})

	it("a link whose alert loads keeps its ?alert= without a navigation", async () => {
		route.query = { alert: "7" }
		api.alertContext.mockResolvedValue(answer({ ...ALERT_B, alert_id: 7 }))
		await makeBuilder()
		await flushPromises()
		expect(route.query).toEqual({ alert: "7" })
		expect(nav.replace).not.toHaveBeenCalled()
	})
})
