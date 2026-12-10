/**
 * RB-28D, the builder's own wiring (createBuilder) of a run that becomes invisible while it is open: since RB-28 its
 * read answers 404 when the analyst may no longer view it. Only a 404 stops the poller and the 30-second wait timer,
 * drops the run's decision state (refusal notices, a critical-asset prompt, Cancel run) and sets the notice; the canvas
 * keeps its results. Nothing reads the gone run again (Refresh, an expiry, the visibility re-arm, a refused launch's
 * restore). A network error or a 5xx keeps today's retry. Another run opened, or the same run reopened and answering,
 * reads normally; a 404 that answers after another run was opened sets nothing. A refused decision answering 404 is
 * confirmed by one read of the run.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { MAX_POLL_FAILURES, RUN_UNAVAILABLE_TEXT, WAITING_POLL_MS } from "@/components/responseBuilder/runState"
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
	listApprovals: vi.fn(),
	postSummary: vi.fn()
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

type Builder = ReturnType<typeof createBuilder>
interface StatusAnswer { data: PlaybookRunStatusResponse }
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

/** Let every pending promise settle (no timers involved). */
async function settle() {
	for (let i = 0; i < 20; i++) await Promise.resolve()
}

/** The change block q1, on host dc01. */
function q1(status: PlaybookNodeRun["status"], over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "q1", node_type: "velociraptor_quarantine", status, summary: "", data: { pending_inputs: { hostname: "dc01" } }, ...over }
}
/** Its downstream block. */
function after(status: PlaybookNodeRun["status"]): PlaybookNodeRun {
	return { node_id: "c1", node_type: "alert_comment", status, summary: "" }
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
		ok_count: nodes.filter(n => n.status === "ok").length,
		nodes,
		created_at: "2026-11-23T10:00:00Z",
		...over
	}
}

// The answers runStatus gives, per run id, in order; an id with none left never answers.
const answers = new Map<string, (() => Promise<StatusAnswer>)[]>()
function answer(id: string, st: PlaybookRunStatusResponse | Promise<StatusAnswer>) {
	const list = answers.get(id) ?? []
	list.push(() => (st instanceof Promise ? st : Promise.resolve({ data: st })))
	answers.set(id, list)
}
function statusCalls(id: string): number {
	return api.runStatus.mock.calls.filter(c => c[0] === id).length
}
function refusal(status: number, data: Record<string, unknown>, headers: Record<string, string> = {}) {
	return Object.assign(new Error("refused"), { response: { status, data, headers } })
}
function canvasStatus(b: Builder, id: string): string | undefined {
	return b.nodes.value.find(n => n.id === id)?.data.result?.status
}

async function openAwaiting(b: Builder, id = "r1", over: Partial<PlaybookNodeRun> = {}) {
	answer(id, run(id, "awaiting_approval", [q1("awaiting_approval", { can_decide: true, can_withdraw: true, ...over }), after("pending")]))
	await b.openRun(id)
	await settle()
}

beforeEach(() => {
	localStorage.clear()
	answers.clear()
	for (const f of Object.values(api)) f.mockReset()
	for (const f of [...Object.values(ui.message), ...Object.values(ui.dialog)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.runHistory.mockImplementation(async () => ({ data: { success: true, message: "", runs: [] } }))
	api.listApprovals.mockImplementation(async () => ({ data: { success: true, message: "", approvals: [], prompts: [] } }))
	api.runStatus.mockImplementation((id: string) => {
		const next = answers.get(id)?.shift()
		return next ? next() : new Promise(() => {})
	})
})
afterEach(() => {
	wrapper?.unmount()
	wrapper = null
	vi.useRealTimers()
})

function fakeTimers() {
	vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] })
}

/** The next read of run `id` fails with `err`. */
function answerFail(id: string, err: unknown) {
	const list = answers.get(id) ?? []
	list.push(() => Promise.reject(err))
	answers.set(id, list)
}
const GONE = () => refusal(404, { success: false, message: "Run not found" })

/** Open r1 waiting on approval (Cancel offered), then let the 30-second read answer 404. */
async function openThenGone(b: Builder) {
	await openAwaiting(b, "r1")
	answerFail("r1", GONE())
	await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
	await settle()
}

describe("a run the analyst may no longer view (RB-28D)", () => {
	afterEach(() => {
		Reflect.deleteProperty(document, "visibilityState")
	})

	it("a 404 stops every read, keeps the canvas, drops Cancel, and shows the server's text before the fixed sentence", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")], { can_cancel: true }))
		await b.openRun("r1")
		await settle()
		expect(b.canCancelRun.value).toBe(true)
		expect(b.runUnavailableNotice.value).toBeNull()
		answerFail("r1", GONE())
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
		await settle()
		expect(statusCalls("r1")).toBe(2)
		expect(b.runUnavailableNotice.value).toEqual({ runId: "r1", lines: ["Run not found", RUN_UNAVAILABLE_TEXT] })
		expect(b.running.value).toBe(false)
		expect(b.canCancelRun.value).toBe(false)
		expect(b.pollLost.value).toBe(false)
		expect(b.waitReadFailed.value).toBe(false)
		// the canvas is left as it is
		expect(canvasStatus(b, "q1")).toBe("awaiting_approval")
		expect(b.runId.value).toBe("r1")
		expect(b.runStatus.value?.run_id).toBe("r1")
		// no toast: the run view carries the notice
		expect(ui.message.error).not.toHaveBeenCalled()
		// nothing reads it again: not the wait timer, not a return to the tab
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS * 3)
		document.dispatchEvent(new Event("visibilitychange"))
		await settle()
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS * 3)
		expect(statusCalls("r1")).toBe(2)
		expect(api.approveNode).not.toHaveBeenCalled()
		expect(api.denyNode).not.toHaveBeenCalled()
	})

	it("refresh and an approval's expiry send no read of a gone run (and Refresh is never left spinning)", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openThenGone(b)
		b.refreshRun()
		b.onApprovalExpired("q1", Date.now())
		await settle()
		await vi.advanceTimersByTimeAsync(5_000)
		expect(statusCalls("r1")).toBe(2)
		expect(b.waitRefreshing.value).toBe(false)
	})

	it("a 404 drops the run's refusal notices and critical-asset prompt", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.approveNode.mockRejectedValueOnce(refusal(409, { success: false, message: "Another run holds dc01", code: "host_locked" }))
		await b.approveNode("q1")
		await settle()
		expect(b.approvalNotice("q1")).toMatchObject({ kind: "wait", code: "host_locked" })
		api.approveNode.mockRejectedValueOnce(refusal(409, { success: false, message: "'dc01' is a critical asset — re-type the hostname to confirm this change action before it runs." }))
		await b.approveNode("q1")
		await settle()
		expect(b.criticalConfirm.value?.host).toBe("dc01")
		answerFail("r1", GONE())
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
		await settle()
		expect(b.runUnavailableNotice.value?.runId).toBe("r1")
		expect(b.approvalNotice("q1")).toBeNull()
		expect(b.criticalConfirm.value).toBeNull()
	})

	for (const [what, err] of [
		["a 500", () => refusal(500, { success: false, message: "Internal error" })],
		["a 502", () => refusal(502, { success: false, message: "Bad gateway" })],
		["a network error (no response)", () => new Error("Network Error")]
	] as const) {
		it(`${what} keeps today's retry: no notice, retried with back-off, then the waiting banner says the read failed`, async () => {
			const b = await makeBuilder()
			fakeTimers()
			await openAwaiting(b)
			for (let i = 0; i < MAX_POLL_FAILURES; i++) answerFail("r1", err())
			await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
			await settle()
			expect(statusCalls("r1")).toBe(2)
			expect(b.runUnavailableNotice.value).toBeNull()
			await vi.advanceTimersByTimeAsync(20_000)
			await settle()
			expect(statusCalls("r1")).toBe(1 + MAX_POLL_FAILURES)
			expect(b.waitReadFailed.value).toBe(true)
			expect(b.runUnavailableNotice.value).toBeNull()
			// still read again at the slow pace
			answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
			await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
			await settle()
			expect(statusCalls("r1")).toBe(2 + MAX_POLL_FAILURES)
			expect(b.waitReadFailed.value).toBe(false)
		})
	}

	it("opening another run afterwards clears the notice and reads that run normally", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openThenGone(b)
		await openAwaiting(b, "r2")
		expect(b.runId.value).toBe("r2")
		expect(b.runUnavailableNotice.value).toBeNull()
		answer("r2", run("r2", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
		await settle()
		expect(statusCalls("r2")).toBe(2)
		expect(statusCalls("r1")).toBe(2)
	})

	it("reopening the same run, visible again, clears the notice and polls it", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openThenGone(b)
		await openAwaiting(b, "r1")
		expect(b.runUnavailableNotice.value).toBeNull()
		expect(statusCalls("r1")).toBe(3)
		answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
		await settle()
		expect(statusCalls("r1")).toBe(4)
	})

	it("a 404 that answers after another run was opened sets nothing", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		const late = deferred<StatusAnswer>()
		answer("r1", late.promise)
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
		expect(statusCalls("r1")).toBe(2)
		answer("r2", run("r2", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		await b.openRun("r2")
		await settle()
		late.reject(GONE())
		await settle()
		expect(b.runId.value).toBe("r2")
		expect(b.runUnavailableNotice.value).toBeNull()
		// r2 is still read normally
		answer("r2", run("r2", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
		await settle()
		expect(statusCalls("r2")).toBe(2)
	})

	it("a launch hides the notice while it is sent; refused, it restores the notice and never reads the gone run", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openThenGone(b)
		const launched = deferred<{ data: { run_id: string } }>()
		api.run.mockReturnValueOnce(launched.promise)
		const launching = b.launch()
		expect(b.runUnavailableNotice.value).toBeNull()
		launched.reject(refusal(400, { success: false, message: "refused" }))
		await launching
		await settle()
		expect(b.runUnavailableNotice.value).toEqual({ runId: "r1", lines: ["Run not found", RUN_UNAVAILABLE_TEXT] })
		expect(canvasStatus(b, "q1")).toBe("awaiting_approval")
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS * 3)
		expect(statusCalls("r1")).toBe(2)
	})

	it("a launch that starts clears the notice and polls the new run", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openThenGone(b)
		api.run.mockResolvedValueOnce({ data: { run_id: "r5" } })
		answer("r5", run("r5", "completed", [q1("ok"), after("ok")]))
		await b.launch()
		await settle()
		expect(b.runId.value).toBe("r5")
		expect(b.runUnavailableNotice.value).toBeNull()
		expect(statusCalls("r5")).toBe(1)
	})

	it("a deny refused with 404 is confirmed by one read, whose 404 shows the notice", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.denyNode.mockRejectedValueOnce(refusal(404, { success: false, message: "Run not found" }))
		answerFail("r1", GONE())
		await b.denyNode("q1")
		await settle()
		expect(statusCalls("r1")).toBe(2)
		expect(b.runUnavailableNotice.value?.lines).toEqual(["Run not found", RUN_UNAVAILABLE_TEXT])
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS * 3)
		expect(statusCalls("r1")).toBe(2)
	})

	it("an approve refused with 404 is confirmed by one read too", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.approveNode.mockRejectedValueOnce(refusal(404, { success: false, message: "Run not found" }))
		answerFail("r1", GONE())
		await b.approveNode("q1")
		await settle()
		expect(statusCalls("r1")).toBe(2)
		expect(b.runUnavailableNotice.value?.runId).toBe("r1")
	})

	it("a decision's 404 alone hides nothing: the confirming read answers, so the cards stay", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.denyNode.mockRejectedValueOnce(refusal(404, { success: false, message: "Node not found" }))
		answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		await b.denyNode("q1")
		await settle()
		expect(statusCalls("r1")).toBe(2)
		expect(b.runUnavailableNotice.value).toBeNull()
		expect(canvasStatus(b, "q1")).toBe("awaiting_approval")
	})

	it("a 404 leaves a critical-asset prompt the approvals queue opened for another run (and sends nothing)", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		const resend = vi.fn()
		b.criticalConfirm.value = { attempt: { runId: "r9", nodeId: "q9", selfApprove: false }, host: "web01", resend }
		b.criticalTyped.value = "web0"
		answerFail("r1", GONE())
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
		await settle()
		expect(b.runUnavailableNotice.value?.runId).toBe("r1")
		expect(b.criticalConfirm.value?.attempt.runId).toBe("r9")
		expect(b.criticalConfirm.value?.host).toBe("web01")
		expect(b.criticalTyped.value).toBe("web0")
		expect(resend).not.toHaveBeenCalled()
		expect(api.approveNode).not.toHaveBeenCalled()
	})

	it("a 404 reads the approvals queue's list again at once (a GET), so the run's decisions leave it", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		await settle()
		const decidable = () => api.listApprovals.mock.calls.filter(c => c[0] === "decidable").length
		const mine = () => api.listApprovals.mock.calls.filter(c => c[0] === "mine").length
		const before = decidable()
		expect(before).toBeGreaterThan(0)
		answerFail("r1", GONE())
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
		await settle()
		expect(b.runUnavailableNotice.value?.runId).toBe("r1")
		expect(decidable()).toBe(before + 1)
		// a list never read (the "Mine" tab) is not read now either
		expect(mine()).toBe(0)
		expect(api.approveNode).not.toHaveBeenCalled()
		expect(api.denyNode).not.toHaveBeenCalled()
	})

	it("a read that fails with a 5xx does not read the approvals queue again", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		await settle()
		const before = api.listApprovals.mock.calls.length
		answerFail("r1", refusal(500, { success: false, message: "Internal error" }))
		await vi.advanceTimersByTimeAsync(WAITING_POLL_MS)
		await settle()
		expect(api.listApprovals.mock.calls.length).toBe(before)
	})

	it("a final run that goes offers no Post summary; a summary already posted is still said", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", run("r1", "completed", [q1("ok"), after("ok")], { alert_id: 7, customer_code: "acme" }))
		await b.openRun("r1")
		await settle()
		expect(b.summaryButton.value).toBe("ready")
		answerFail("r1", GONE())
		b.refreshRun()
		await settle()
		expect(b.runUnavailableNotice.value?.runId).toBe("r1")
		expect(b.summaryButton.value).toBe("hidden")
		b.postSummary()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(api.postSummary).not.toHaveBeenCalled()

		answer("r2", run("r2", "completed", [q1("ok"), after("ok")], { alert_id: 7, customer_code: "acme", summary_posted: { by: "ana", at: "2026-11-23T10:05:00Z" } }))
		await b.openRun("r2")
		await settle()
		expect(b.summaryButton.value).toBe("posted")
		answerFail("r2", GONE())
		b.refreshRun()
		await settle()
		expect(b.runUnavailableNotice.value?.runId).toBe("r2")
		expect(b.summaryButton.value).toBe("posted")
	})

	it("clearing the canvas forgets the notice", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openThenGone(b)
		b.clearAll()
		await settle()
		expect(b.runUnavailableNotice.value).toBeNull()
	})
})
