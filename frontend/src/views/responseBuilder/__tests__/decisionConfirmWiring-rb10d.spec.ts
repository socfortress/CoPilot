/**
 * RB-10D, the builder's own wiring: a decision from the run page confirms first, exactly as the approvals queue does.
 * Approve opens the queue's approve confirm (the action, target and customer from the record; a self-approval said
 * when the run's launcher is the signed-in user) and a recorded critical asset then asks for its hostname before anything
 * is sent; Deny and Withdraw name the same and take an optional reason, sent only when non-empty. The direct
 * approveNode / denyNode / withdrawNode still send at once (the confirm's own send path).
 */
import type { VueWrapper } from "@vue/test-utils"
import type { VNodeChild } from "vue"
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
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
	listApprovals: vi.fn(),
	approveNode: vi.fn(),
	denyNode: vi.fn(),
	respondNode: vi.fn(),
	withdrawNode: vi.fn(),
	updateLibrary: vi.fn(),
	saveLibrary: vi.fn(),
	alertContext: vi.fn()
}))
interface WarnOpts {
	title: string
	content: string | (() => VNodeChild)
	positiveText: string
	negativeText: string
	onPositiveClick: () => boolean | void
}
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

async function settle() {
	for (let i = 0; i < 20; i++) await Promise.resolve()
}

function q1(status: PlaybookNodeRun["status"], over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "q1", node_type: "velociraptor_quarantine", status, summary: "", data: { pending_inputs: { hostname: "dc01" } }, ...over }
}

function run(id: string, status: PlaybookRunStatusResponse["status"], nodes: PlaybookNodeRun[], over: Partial<PlaybookRunStatusResponse> = {}): PlaybookRunStatusResponse {
	return {
		success: true,
		run_id: id,
		status,
		dry_run: false,
		mode: "live",
		simulated: false,
		node_count: nodes.length,
		ok_count: 0,
		nodes,
		created_at: "2026-11-23T10:00:00Z",
		customer_code: "acme",
		created_by: "bob",
		...over
	}
}

async function openAwaiting(b: Builder, nodeOver: Partial<PlaybookNodeRun> = {}, runOver: Partial<PlaybookRunStatusResponse> = {}) {
	const st = run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true, can_withdraw: true, target_snapshot: { hostname: "dc01" }, ...nodeOver })], runOver)
	api.runStatus.mockImplementationOnce(async () => ({ data: st }))
	await b.openRun("r1")
	await settle()
}

function lastDialog(): WarnOpts {
	const call = ui.dialog.warning.mock.calls.at(-1)
	if (!call) throw new Error("no dialog")
	return call[0] as WarnOpts
}

function body(opts: WarnOpts) {
	const content = opts.content
	if (typeof content === "string") throw new TypeError("expected a render function")
	return mount(defineComponent({ setup: () => () => h("div", [content()]) }))
}

beforeEach(() => {
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: { ...nodeTypesD13(), decision_reason_max: 500 } }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runHistory.mockImplementation(async () => ({ data: { success: true, message: "", runs: [] } }))
	api.listApprovals.mockImplementation(() => new Promise(() => {}))
	api.runStatus.mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

describe("the run page's decisions confirm first (RB-10D)", () => {
	it("deny names the run's customer and the host, and sends the typed reason", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		api.denyNode.mockResolvedValue({ data: run("r1", "completed", [q1("denied", { decided_by: "ana", error: "why" })]) })
		b.confirmDecision("q1", "deny")
		expect(api.denyNode).not.toHaveBeenCalled()
		const opts = lastDialog()
		expect(opts.title).toBe("Deny this change?")
		const view = body(opts)
		expect(view.text()).toContain("Target: dc01")
		expect(view.text()).toContain("Customer: acme")
		await view.find("textarea").setValue("why")
		opts.onPositiveClick()
		await settle()
		expect(api.denyNode).toHaveBeenCalledWith("r1", "q1", "why")
		view.unmount()
	})

	it("withdraw with no reason sends none", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		api.withdrawNode.mockResolvedValue({ data: run("r1", "completed", [q1("withdrawn", { decided_by: "ana" })]) })
		b.confirmDecision("q1", "withdraw")
		expect(lastDialog().title).toBe("Withdraw your change?")
		lastDialog().onPositiveClick()
		await settle()
		expect(api.withdrawNode.mock.calls[0]).toEqual(["r1", "q1"])
	})

	it("approve opens the approve confirm first, and says a self-approval when the run is the signed-in user's", async () => {
		const b = await makeBuilder()
		await openAwaiting(b, {}, { created_by: "ana" })
		api.approveNode.mockResolvedValue({ data: run("r1", "running", [q1("running", { decided_by: "ana" })], { in_flight: 1 }) })
		b.confirmDecision("q1", "approve")
		expect(api.approveNode).not.toHaveBeenCalled()
		const opts = lastDialog()
		expect(opts.title).toBe("Approve your own change?")
		expect(opts.positiveText).toBe("Self-approve & run")
		opts.onPositiveClick()
		await settle()
		expect(api.approveNode).toHaveBeenCalledWith("r1", "q1", expect.objectContaining({ selfApprove: true }))
	})

	it("approve of another's run is not a self-approval", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		api.approveNode.mockResolvedValue({ data: run("r1", "running", [q1("running", { decided_by: "ana" })], { in_flight: 1 }) })
		b.confirmDecision("q1", "approve")
		expect(lastDialog().title).toBe("Approve and run this change?")
		lastDialog().onPositiveClick()
		await settle()
		expect(api.approveNode).toHaveBeenCalledWith("r1", "q1", expect.objectContaining({ selfApprove: false }))
	})

	it("a recorded critical asset asks for its hostname before anything is sent", async () => {
		const b = await makeBuilder()
		await openAwaiting(b, { target_snapshot: { hostname: "dc01", critical_asset: true } })
		b.confirmDecision("q1", "approve")
		lastDialog().onPositiveClick()
		await settle()
		expect(api.approveNode).not.toHaveBeenCalled()
		expect(b.criticalConfirm.value?.host).toBe("dc01")
		api.approveNode.mockResolvedValue({ data: run("r1", "running", [q1("running", { decided_by: "ana" })], { in_flight: 1 }) })
		b.criticalTyped.value = "dc01"
		b.confirmCritical()
		await settle()
		expect(api.approveNode).toHaveBeenCalledWith("r1", "q1", expect.objectContaining({ confirmHostname: "dc01", selfApprove: false }))
	})

	it("a block no longer in the run sends nothing and says so", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		b.confirmDecision("zz", "deny")
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(ui.message.error).toHaveBeenCalledWith("This action is no longer in the run; refresh it")
	})

	it("the direct denyNode still sends at once, without a reason", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		api.denyNode.mockResolvedValue({ data: run("r1", "completed", [q1("denied", { decided_by: "ana" })]) })
		await b.denyNode("q1")
		expect(api.denyNode.mock.calls[0]).toEqual(["r1", "q1"])
		expect(ui.dialog.warning).not.toHaveBeenCalled()
	})
})

describe("the run page's decisions: the server's limit and refusals (RB-10D)", () => {
	it("a refused deny shows the server's message first, not its detail", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		api.denyNode.mockRejectedValue({ response: { status: 422, data: { success: false, message: "A reason is at most 500 characters", detail: "x" } } })
		b.confirmDecision("q1", "deny")
		const opts = lastDialog()
		opts.onPositiveClick()
		await settle()
		expect(api.denyNode).toHaveBeenCalled()
		expect(ui.message.error).toHaveBeenCalledWith("A reason is at most 500 characters")
	})

	it("the reason is bounded by /node-types decision_reason_max: the count shows it and one more is refused locally", async () => {
		// the catalogue is one per session: forget the earlier tests' answer so this one reads /node-types afresh
		resetCatalog()
		api.nodeTypes.mockImplementation(async () => ({ data: { ...nodeTypesD13(), decision_reason_max: 20 } }))
		const b = await makeBuilder()
		expect(b.cat.decisionReasonMax.value).toBe(20)
		await openAwaiting(b)
		b.confirmDecision("q1", "deny")
		const opts = lastDialog()
		const view = body(opts)
		expect(view.find('[data-test="decision-reason-count"]').text()).toBe("0 / 20")
		await view.find("textarea").setValue("x".repeat(21))
		expect(view.find('[data-test="decision-reason-error"]').text()).toBe("A reason is at most 20 characters")
		expect(opts.onPositiveClick()).toBe(false)
		await settle()
		expect(api.denyNode).not.toHaveBeenCalled()
		view.unmount()
		resetCatalog()
	})

	it("a missing, zero, negative or fractional decision_reason_max falls back to 500", async () => {
		for (const max of [undefined, 0, -1, 2.5]) {
			resetCatalog()
			api.nodeTypes.mockImplementation(async () => ({ data: { ...nodeTypesD13(), decision_reason_max: max } }))
			const b = await makeBuilder()
			expect(b.cat.decisionReasonMax.value).toBe(500)
			wrapper?.unmount()
			wrapper = null
		}
		resetCatalog()
	})
})
