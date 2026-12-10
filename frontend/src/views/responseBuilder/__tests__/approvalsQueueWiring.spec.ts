/**
 * D38, the approvals queue wired into the real builder (createBuilder): "Open run" from `?view=approvals` leaves the
 * queue for the Editor with that run open; and a critical-asset approval from the queue goes through the page's own
 * re-type modal and is sent for the QUEUE ITEM's run and node (the modal's `resend`), never for the run open in the
 * editor, whether the record already says critical or the server's refusal does.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookApprovalItem, PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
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
	runHistory: vi.fn(),
	approveNode: vi.fn(),
	denyNode: vi.fn(),
	respondNode: vi.fn(),
	withdrawNode: vi.fn(),
	updateLibrary: vi.fn(),
	saveLibrary: vi.fn(),
	alertContext: vi.fn(),
	listApprovals: vi.fn()
}))
const ui = vi.hoisted(() => ({
	message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
	dialog: { warning: vi.fn(), info: vi.fn(), error: vi.fn(), success: vi.fn() }
}))
const nav = vi.hoisted(() => ({ route: null as null | { query: Record<string, unknown> } }))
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
// a router whose replace and push really move the query, so the builder's view follows them
vi.mock("vue-router", async () => {
	const { reactive: r } = await import("vue")
	const route = r({ query: {} as Record<string, unknown>, params: {}, path: "/response-builder", name: "ResponseBuilder", hash: "" })
	nav.route = route
	const move = async (to: { query?: Record<string, unknown> }) => {
		if (to && to.query) route.query = { ...to.query }
	}
	return {
		useRoute: () => route,
		useRouter: () => ({
			replace: vi.fn(move),
			push: vi.fn(move),
			back: vi.fn(() => {
				route.query = {}
			})
		}),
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

function setQuery(q: Record<string, unknown>) {
	if (!nav.route) throw new Error("no route")
	nav.route.query = { ...q }
}

function q1(status: PlaybookNodeRun["status"]): PlaybookNodeRun {
	return { node_id: "q1", node_type: "velociraptor_quarantine", status, summary: "", data: { pending_inputs: { hostname: "ws9" } } }
}
function run(id: string, status: PlaybookRunStatusResponse["status"], nodes: PlaybookNodeRun[]): PlaybookRunStatusResponse {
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
		created_at: "2026-11-24T10:00:00Z"
	}
}
function queued(over: Partial<PlaybookApprovalItem> = {}): PlaybookApprovalItem {
	return {
		run_id: "r7",
		node_id: "q1",
		node_type: "velociraptor_quarantine",
		node_name: null,
		playbook_name: "Contain",
		alert_id: 3,
		customer_code: "acme",
		requested_by: "bob",
		self_requested: false,
		simulated: false,
		awaiting_since: "2026-11-24T10:00:00Z",
		expires_in_seconds: 900,
		approval_expires_at: null,
		pending_inputs: { hostname: "dc01" },
		untrusted_inputs: null,
		target_snapshot: { hostname: "dc01", critical_asset: true },
		can_decide: true,
		can_withdraw: false,
		...over
	}
}
function refusal(status: number, data: Record<string, unknown>) {
	return Object.assign(new Error("refused"), { response: { status, data, headers: {} } })
}
async function settle() {
	for (let i = 0; i < 20; i++) await Promise.resolve()
}

beforeEach(() => {
	localStorage.clear()
	setQuery({})
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runHistory.mockImplementation(async () => ({ data: { success: true, message: "", runs: [] } }))
	api.runStatus.mockImplementation(async (id: string) => ({ data: run(id, "awaiting_approval", [q1("awaiting_approval")]) }))
	api.listApprovals.mockImplementation(async () => ({ data: { success: true, message: "", approvals: [queued()], empty_reason: null } }))
	api.approveNode.mockResolvedValue({ data: run("r7", "running", [q1("running")]) })
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

describe("the approvals queue in the builder (D38)", () => {
	it("open run from ?view=approvals goes back to the Editor with that run open", async () => {
		setQuery({ view: "approvals" })
		const b = await makeBuilder()
		expect(b.approvalsView.value).toBe(true)
		expect(b.editorCovered.value).toBe(true)
		await b.openRun("r7")
		await settle()
		expect(b.approvalsView.value).toBe(false)
		expect(b.editorCovered.value).toBe(false)
		expect(nav.route?.query.view).toBeUndefined()
		expect(b.runId.value).toBe("r7")
	})

	it("a recorded critical asset is re-typed in the page's modal and approved for the queue item's run, not the open one", async () => {
		const b = await makeBuilder()
		// the editor holds another run
		await b.openRun("r1")
		await settle()
		expect(b.runId.value).toBe("r1")
		setQuery({ view: "approvals" })
		await b.approvalsQueue.refresh("decidable")
		const item = b.approvalsQueue.lists.decidable.items[0]
		expect(item.run_id).toBe("r7")
		b.approvalsQueue.approve(item)
		ui.dialog.warning.mock.calls[0][0].onPositiveClick()
		await settle()
		expect(api.approveNode).not.toHaveBeenCalled()
		expect(b.criticalConfirm.value?.host).toBe("dc01")
		b.criticalTyped.value = "dc01"
		b.confirmCritical()
		await settle()
		expect(api.approveNode).toHaveBeenCalledTimes(1)
		expect(api.approveNode).toHaveBeenCalledWith("r7", "q1", expect.objectContaining({ confirmHostname: "dc01" }))
		expect(b.criticalConfirm.value).toBeNull()
		expect(b.runId.value).toBe("r1")
	})

	it("a critical refusal the record didn't foresee uses the same modal, and resends for the item's run", async () => {
		api.listApprovals.mockImplementation(async () => ({
			data: { success: true, message: "", approvals: [queued({ target_snapshot: { hostname: "dc01", critical_asset: false } })], empty_reason: null }
		}))
		setQuery({ view: "approvals" })
		const b = await makeBuilder()
		await b.approvalsQueue.refresh("decidable")
		api.approveNode.mockRejectedValueOnce(
			refusal(409, { success: false, message: "'dc01' is a critical asset — re-type the hostname to confirm this change action before it runs." })
		)
		b.approvalsQueue.approve(b.approvalsQueue.lists.decidable.items[0])
		ui.dialog.warning.mock.calls[0][0].onPositiveClick()
		await settle()
		expect(api.approveNode).toHaveBeenCalledTimes(1)
		expect(b.criticalConfirm.value?.host).toBe("dc01")
		b.criticalTyped.value = "DC01"
		b.confirmCritical()
		await settle()
		expect(api.approveNode).toHaveBeenCalledTimes(2)
		expect(api.approveNode).toHaveBeenLastCalledWith("r7", "q1", expect.objectContaining({ confirmHostname: "DC01" }))
	})
})
