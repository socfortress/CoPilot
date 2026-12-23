/**
 * D26-D29, the builder's own wiring of the run view and the approval decisions (createBuilder, not only the
 * pure helpers): a superseded poll or reopen never paints; a reopened run is polled only while it is live; a
 * decision's answer paints the canvas and the timeline at once and the run is polled until it settles (no
 * reload); a poll read before a decision never paints over it; one decision at a time; a critical-asset
 * self-approval asks for the hostname once; a drift is shown and approved only through its acknowledgement;
 * the approver cap is never retried; the simulated-run banner follows the run on screen.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref, watch } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { runDoneText } from "@/components/responseBuilder/runState"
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
/** A toast's words: its content is a string, or a render function (naive-ui draws either inside its card). */
function toastText(content: unknown): string {
	return typeof content === "function" ? mount(defineComponent({ render: content as () => ReturnType<typeof h> })).text() : String(content)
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

describe("polling (D27)", () => {
	it("a poll superseded by opening another run never paints the old run", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", run("r1", "running", [q1("running")]))
		const late = deferred<StatusAnswer>()
		answer("r1", late.promise)
		await b.openRun("r1")
		await settle()
		expect(b.running.value).toBe(true)
		await vi.advanceTimersByTimeAsync(800)
		expect(statusCalls("r1")).toBe(2)
		answer("r2", run("r2", "completed", [after("ok")]))
		await b.openRun("r2")
		await settle()
		late.resolve({ data: run("r1", "running", [q1("running", { summary: "stale r1" })]) })
		await settle()
		expect(b.runId.value).toBe("r2")
		expect(b.runStatus.value?.run_id).toBe("r2")
		expect(b.runNodes.value.map(n => n.node_id)).toEqual(["c1"])
		expect(b.running.value).toBe(false)
		await vi.advanceTimersByTimeAsync(10_000)
		expect(statusCalls("r1")).toBe(2)
	})

	it("a reopen that answers after a newer one never replaces it", async () => {
		const b = await makeBuilder()
		const slow = deferred<StatusAnswer>()
		answer("r2", slow.promise)
		answer("r3", run("r3", "completed", [after("ok")]))
		const first = b.openRun("r2")
		await b.openRun("r3")
		slow.resolve({ data: run("r2", "completed", [q1("ok")]) })
		await first
		await settle()
		expect(b.runId.value).toBe("r3")
		expect(b.runStatus.value?.run_id).toBe("r3")
	})

	it("a reopened run is polled only while it runs", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", run("r1", "running", [q1("running")]))
		await b.openRun("r1")
		await settle()
		expect(b.running.value).toBe(true)
		await vi.advanceTimersByTimeAsync(800)
		expect(statusCalls("r1")).toBe(2)

		answer("r2", run("r2", "completed", [after("ok")]))
		await b.openRun("r2")
		await settle()
		expect(b.running.value).toBe(false)
		await vi.advanceTimersByTimeAsync(10_000)
		expect(statusCalls("r2")).toBe(1)
	})
})

describe("decisions (D27)", () => {
	it("approve paints the running action at once, then settles without a reload", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.approveNode.mockResolvedValue({ data: run("r1", "running", [q1("running", { decided_by: "ana" }), after("pending")], { in_flight: 1 }) })
		await b.approveNode("q1")
		expect(b.runNodes.value.find(n => n.node_id === "q1")?.status).toBe("running")
		expect(canvasStatus(b, "q1")).toBe("running")
		expect(b.running.value).toBe(true)
		expect(ui.message.success).toHaveBeenCalledWith("Approved — the action is running")

		const done = run("r1", "completed", [q1("ok", { decided_by: "ana" }), after("ok")])
		answer("r1", done)
		const opened = statusCalls("r1")
		await vi.advanceTimersByTimeAsync(800)
		expect(statusCalls("r1")).toBe(opened + 1)
		expect(canvasStatus(b, "q1")).toBe("ok")
		expect(b.running.value).toBe(false)
		expect(ui.message.success.mock.calls.some(c => toastText(c[0]).startsWith(runDoneText(done)))).toBe(true)
	})

	it("a poll read before a decision never paints over its answer", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", run("r1", "running", [q1("awaiting_approval", { can_decide: true }), after("running")]))
		const stale = deferred<StatusAnswer>()
		answer("r1", stale.promise)
		await b.openRun("r1")
		await settle()
		await vi.advanceTimersByTimeAsync(800) // the poll is now in flight
		api.approveNode.mockResolvedValue({ data: run("r1", "running", [q1("running", { decided_by: "ana" }), after("running")]) })
		await b.approveNode("q1")
		stale.resolve({ data: run("r1", "running", [q1("awaiting_approval", { can_decide: true }), after("running")]) })
		await settle()
		expect(canvasStatus(b, "q1")).toBe("running")
	})

	it("one decision at a time: a second click while the first is in flight sends nothing", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		const pending = deferred<StatusAnswer>()
		api.approveNode.mockReturnValue(pending.promise)
		const first = b.approveNode("q1")
		void b.approveNode("q1")
		void b.denyNode("q1")
		expect(api.approveNode).toHaveBeenCalledTimes(1)
		expect(api.denyNode).not.toHaveBeenCalled()
		pending.resolve({ data: run("r1", "running", [q1("running", { decided_by: "ana" })]) })
		await first
	})

	it("a decision answered after another run was opened never paints and starts no poll for the old run", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		const pending = deferred<StatusAnswer>()
		api.approveNode.mockReturnValue(pending.promise)
		const decision = b.approveNode("q1")
		answer("r2", run("r2", "completed", [after("ok")]))
		await b.openRun("r2")
		await settle()
		pending.resolve({ data: run("r1", "running", [q1("running", { decided_by: "ana" })]) })
		await decision
		await vi.advanceTimersByTimeAsync(10_000)
		expect(b.runId.value).toBe("r2")
		expect(b.runNodes.value.map(n => n.node_id)).toEqual(["c1"])
		expect(statusCalls("r1")).toBe(1)
	})

	it("deny paints the canvas and the timeline from its answer", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		api.denyNode.mockResolvedValue({ data: run("r1", "awaiting_approval", [q1("denied", { decided_by: "ana" }), after("pending")]) })
		await b.denyNode("q1")
		expect(api.denyNode).toHaveBeenCalledWith("r1", "q1")
		expect(canvasStatus(b, "q1")).toBe("denied")
		expect(b.runNodes.value.find(n => n.node_id === "q1")?.status).toBe("denied")
	})

	it("an answered prompt paints its answer and keeps the run live", async () => {
		const b = await makeBuilder()
		answer("r1", run("r1", "awaiting_approval", [{ node_id: "p1", node_type: "prompt", status: "awaiting_prompt", summary: "" }]))
		await b.openRun("r1")
		await settle()
		api.respondNode.mockResolvedValue({ data: run("r1", "running", [{ node_id: "p1", node_type: "prompt", status: "ok", summary: "Yes" }]) })
		await b.respondPrompt("p1", "Yes")
		expect(canvasStatus(b, "p1")).toBe("ok")
		expect(b.running.value).toBe(true)
	})
})

describe("withdraw (D28)", () => {
	it("settles the change withdrawn and its downstream skipped without a reload", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.withdrawNode.mockResolvedValue({ data: run("r1", "awaiting_approval", [q1("withdrawn", { decided_by: "ana" }), after("pending")]) })
		await b.withdrawNode("q1")
		expect(api.withdrawNode).toHaveBeenCalledWith("r1", "q1")
		expect(canvasStatus(b, "q1")).toBe("withdrawn")
		expect(b.running.value).toBe(false)
		answer("r1", run("r1", "completed", [q1("withdrawn", { decided_by: "ana" }), after("skipped")]))
		await vi.advanceTimersByTimeAsync(800)
		expect(canvasStatus(b, "c1")).toBe("skipped")
		expect(b.runStatus.value?.status).toBe("completed")
		// the run was never live, so no completion toast
		expect(ui.message.success.mock.calls.some(c => toastText(c[0]).startsWith("Run completed"))).toBe(false)
	})

	it("a refused withdraw shows the server's message", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		api.withdrawNode.mockRejectedValue(refusal(404, { success: false, message: "Run not found" }))
		await b.withdrawNode("q1")
		expect(ui.message.error).toHaveBeenCalledWith("Run not found")
		expect(canvasStatus(b, "q1")).toBe("awaiting_approval")
	})
})

describe("approval refusals (D27, D29)", () => {
	it("a critical-asset change self-approved asks for the hostname once", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		let opened = 0
		watch(b.criticalConfirm, v => {
			if (v) opened++
		})
		api.approveNode
			.mockRejectedValueOnce(refusal(409, { success: false, message: "'dc01' is a critical asset — re-type the hostname to confirm this change action before it runs." }))
			.mockRejectedValueOnce(refusal(403, { success: false, message: "You launched this run, so a different admin should approve a change action you set up." }))
			.mockResolvedValueOnce({ data: run("r1", "running", [q1("running", { decided_by: "ana" })]) })
		await b.approveNode("q1")
		await settle()
		expect(b.criticalConfirm.value?.host).toBe("dc01")
		b.criticalTyped.value = "DC01"
		b.confirmCritical()
		await settle()
		expect(api.approveNode.mock.calls[1][2]).toMatchObject({ selfApprove: false, confirmHostname: "DC01" })
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		ui.dialog.warning.mock.calls[0][0].onPositiveClick()
		await settle()
		expect(api.approveNode).toHaveBeenCalledTimes(3)
		expect(api.approveNode.mock.calls[2][2]).toMatchObject({ selfApprove: true, confirmHostname: "DC01" })
		expect(opened).toBe(1)
		expect(canvasStatus(b, "q1")).toBe("running")
	})

	it("a drift is shown and approved only through 'Acknowledge and approve', with the refusal's fingerprint", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		api.approveNode.mockRejectedValueOnce(
			refusal(409, {
				success: false,
				message: "'dc01' changed since this action was queued (OS).",
				code: "drift",
				diff: { os: { queued: "Windows 10", now: "Windows 11" } },
				drift_fingerprint: "0123456789abcdef"
			})
		)
		await b.approveNode("q1", { selfApprove: true, confirmHostname: "dc01" })
		const notice = b.approvalNotice("q1")
		expect(notice?.kind).toBe("drift")
		expect(notice?.kind === "drift" && notice.rows).toEqual([{ field: "os", label: "OS", queued: "Windows 10", now: "Windows 11" }])
		expect(api.approveNode).toHaveBeenCalledTimes(1)
		api.approveNode.mockResolvedValueOnce({ data: run("r1", "running", [q1("running", { decided_by: "ana" })]) })
		b.acknowledgeDrift("q1")
		await settle()
		expect(api.approveNode).toHaveBeenCalledTimes(2)
		expect(api.approveNode.mock.calls[1][2]).toEqual({ selfApprove: true, confirmHostname: "dc01", acknowledgeDrift: true, driftFingerprint: "0123456789abcdef" })
		expect(b.approvalNotice("q1")).toBeNull()
	})

	it("the approver cap is a notice, never retried", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.approveNode.mockRejectedValue(
			refusal(429, { success: false, message: "You approved 20 actions in the last hour; try again in 10 minutes.", code: "rate_limited", retry_after_seconds: 600 }, { "retry-after": "600" })
		)
		await b.approveNode("q1")
		const notice = b.approvalNotice("q1")
		expect(notice).toMatchObject({ kind: "wait", code: "rate_limited", retryAfterSeconds: 600 })
		await vi.advanceTimersByTimeAsync(10 * 60_000)
		expect(api.approveNode).toHaveBeenCalledTimes(1)
	})
})

describe("simulated run banner (D26)", () => {
	it("follows the run on screen: a simulated run has it, a live run and a reset canvas don't", async () => {
		const b = await makeBuilder()
		answer("r1", run("r1", "completed", [q1("ok", { data: { simulated: true } })], { mode: "simulated", simulated: true }))
		await b.openRun("r1")
		await settle()
		expect(b.banners.value[0]).toEqual({ kind: "simulated-run", text: "Simulated run — no endpoint was changed" })
		answer("r2", run("r2", "completed", [after("ok")]))
		await b.openRun("r2")
		await settle()
		expect(b.banners.value.some(x => x.kind === "simulated-run")).toBe(false)
		answer("r1", run("r1", "completed", [q1("ok", { data: { simulated: true } })], { mode: "simulated", simulated: true }))
		await b.openRun("r1")
		await settle()
		expect(b.banners.value.some(x => x.kind === "simulated-run")).toBe(true)
		b.editAsNewPlaybook()
		expect(b.banners.value.some(x => x.kind === "simulated-run")).toBe(false)
	})

	it("launched simulated, but the quarantine's own result doesn't say it was faked: never 'no endpoint was changed'", async () => {
		const b = await makeBuilder()
		// the switch was turned off before the approval: the action ran live, though the run row still reads simulated
		answer("r3", run("r3", "completed", [q1("ok", { data: { hostname: "h1", action: "quarantine" }, decided_by: "ana" })], { mode: "simulated", simulated: true }))
		await b.openRun("r3")
		await settle()
		expect(b.banners.value.some(x => x.kind === "simulated-run")).toBe(false)
		expect(b.banners.value.some(x => x.text.includes("no endpoint was changed"))).toBe(false)
		expect(b.banners.value[0].kind).toBe("simulated-run-live")
	})
})

// Review fixes: a run's toast is typed by how it ended; a failed read is retried before the poller gives up (and the
// card is told); a refused launch keeps each result's own receive time; a launch taken over by a reopen that fails
// puts its view back; a click during another decision is told so; a drift with nothing to acknowledge is an error.
function failNext(id: string, times = 1) {
	const list = answers.get(id) ?? []
	for (let i = 0; i < times; i++) list.push(() => Promise.reject(refusal(503, { message: "down" })))
	answers.set(id, list)
}

describe("review fixes (D26-D29)", () => {
	it("an approved change that fails ends with an error toast, never a green success", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.approveNode.mockResolvedValue({ data: run("r1", "running", [q1("running", { decided_by: "ana" }), after("pending")], { in_flight: 1 }) })
		await b.approveNode("q1")
		answer("r1", run("r1", "failed", [q1("error", { decided_by: "ana" }), after("skipped")]))
		await vi.advanceTimersByTimeAsync(800)
		expect(ui.message.error.mock.calls.some(c => toastText(c[0]).startsWith("Run failed"))).toBe(true)
		expect(ui.message.success.mock.calls.some(c => toastText(c[0]).startsWith("Run failed"))).toBe(false)
	})

	it("a failed read is retried with a back-off; giving up tells the analyst and the card, and Refresh reads again", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", run("r1", "running", [q1("running", { decided_by: "ana" })], { in_flight: 1 }))
		failNext("r1", 4)
		await b.openRun("r1")
		await settle()
		expect(b.running.value).toBe(true)
		await vi.advanceTimersByTimeAsync(800 + 1000 + 2000)
		// three failures so far: still trying, nothing said
		expect(statusCalls("r1")).toBe(4)
		expect(b.pollLost.value).toBe(false)
		expect(ui.message.error).not.toHaveBeenCalled()
		await vi.advanceTimersByTimeAsync(4000)
		expect(statusCalls("r1")).toBe(5)
		expect(b.pollLost.value).toBe(true)
		expect(b.running.value).toBe(false)
		expect(ui.message.error.mock.calls.some(c => String(c[0]).startsWith("Lost contact with the run"))).toBe(true)
		answer("r1", run("r1", "completed", [q1("ok", { decided_by: "ana" })]))
		b.refreshRun()
		await settle()
		expect(b.pollLost.value).toBe(false)
		expect(canvasStatus(b, "q1")).toBe("ok")
	})

	it("one failed read in the middle of a run is not the end of the live view", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", run("r1", "running", [q1("running", { decided_by: "ana" })], { in_flight: 1 }))
		failNext("r1", 1)
		answer("r1", run("r1", "completed", [q1("ok", { decided_by: "ana" })]))
		await b.openRun("r1")
		await settle()
		await vi.advanceTimersByTimeAsync(800 + 1000)
		expect(canvasStatus(b, "q1")).toBe("ok")
		expect(b.pollLost.value).toBe(false)
		expect(ui.message.error).not.toHaveBeenCalled()
	})

	it("a refused launch restores each result with the time it was read, so its countdown never restarts", async () => {
		const b = await makeBuilder()
		fakeTimers()
		vi.setSystemTime(Date.parse("2026-11-23T12:00:00Z"))
		await openAwaiting(b, "r1", { approval_expires_in_seconds: 300 })
		const readAt = b.lastPollAt.value
		expect(b.nodes.value.find(n => n.id === "q1")?.data.result?.received_at).toBe(readAt)
		vi.setSystemTime(Date.parse("2026-11-23T12:20:00Z"))
		api.run.mockRejectedValue(refusal(400, { message: "refused" }))
		await b.launch()
		await settle()
		const restored = b.nodes.value.find(n => n.id === "q1")?.data.result
		expect(restored?.status).toBe("awaiting_approval")
		expect(restored?.received_at).toBe(readAt)
		expect(b.lastPollAt.value).toBe(readAt)
	})

	it("a launch taken over by a reopen that then fails puts the earlier view back, not 'running' with nothing polling", async () => {
		const b = await makeBuilder()
		const launched = deferred<{ data: { run_id: string } }>()
		api.run.mockReturnValue(launched.promise)
		const launching = b.launch()
		expect(b.running.value).toBe(true)
		answers.set("rx", [() => Promise.reject(refusal(404, { message: "Run not found" }))])
		await b.openRun("rx")
		await settle()
		expect(b.running.value).toBe(false)
		expect(b.nodes.value.some(n => n.data.result?.status === "pending")).toBe(false)
		expect(ui.message.error).toHaveBeenCalledWith("Run not found")
		launched.resolve({ data: { run_id: "r9" } })
		await launching
		await settle()
		expect(b.running.value).toBe(false)
		expect(ui.message.info).toHaveBeenCalledWith("Run r9 started; open it from Recent runs")
	})

	it("a click while another decision is being sent is told so, never dropped silently", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		const pending = deferred<StatusAnswer>()
		api.approveNode.mockReturnValue(pending.promise)
		const first = b.approveNode("q1")
		void b.respondPrompt("p1", "yes")
		expect(api.respondNode).not.toHaveBeenCalled()
		expect(ui.message.info).toHaveBeenCalledWith("Another decision is still being sent; try again when it finishes")
		pending.resolve({ data: run("r1", "running", [q1("running", { decided_by: "ana" })]) })
		await first
	})

	it("a prompt answer marks only the option chosen as in flight", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		const pending = deferred<StatusAnswer>()
		api.respondNode.mockReturnValue(pending.promise)
		const answering = b.respondPrompt("q1", "contain")
		expect(b.deciding.value).toEqual({ nodeId: "q1", kind: "respond", option: "contain" })
		pending.resolve({ data: run("r1", "running", [q1("ok"), after("running")]) })
		await answering
		expect(b.deciding.value).toBeNull()
	})

	it("a drift refusal with nothing to acknowledge leaves Approve available and says why", async () => {
		const b = await makeBuilder()
		await openAwaiting(b)
		api.approveNode.mockRejectedValue(refusal(409, { message: "The host has changed again (nothing now); approve again", code: "drift" }))
		await b.approveNode("q1")
		expect(b.approvalNotice("q1")).toBeNull()
		expect(ui.message.error).toHaveBeenCalledWith("The host has changed again (nothing now); approve again")
	})
})

// CF-D1: a run waiting on a person is read again every 30 seconds while the tab is visible, so a decision someone
// makes from their own session shows here; nothing is ever decided by it.
function setVisibility(state: "visible" | "hidden") {
	Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state })
	document.dispatchEvent(new Event("visibilitychange"))
}
function noDecisionSent() {
	expect(api.approveNode).not.toHaveBeenCalled()
	expect(api.denyNode).not.toHaveBeenCalled()
	expect(api.respondNode).not.toHaveBeenCalled()
	expect(api.withdrawNode).not.toHaveBeenCalled()
}

describe("the waiting run's slow poll (CF-D1)", () => {
	afterEach(() => {
		Reflect.deleteProperty(document, "visibilityState")
	})

	it("an awaiting run is read again after 30 s and shows a decision made elsewhere; it never decides", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		expect(statusCalls("r1")).toBe(1)
		await vi.advanceTimersByTimeAsync(29_000)
		expect(statusCalls("r1")).toBe(1)
		// someone else approved it from their own session; the action ran
		answer("r1", run("r1", "completed", [q1("ok", { decided_by: "bob" }), after("ok")]))
		await vi.advanceTimersByTimeAsync(1_000)
		expect(statusCalls("r1")).toBe(2)
		expect(canvasStatus(b, "q1")).toBe("ok")
		expect(b.runStatus.value?.status).toBe("completed")
		// a finished run arms nothing more
		await vi.advanceTimersByTimeAsync(120_000)
		expect(statusCalls("r1")).toBe(2)
		noDecisionSent()
	})

	it("keeps reading every 30 s while the run still waits", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		await vi.advanceTimersByTimeAsync(30_000)
		expect(statusCalls("r1")).toBe(2)
		await vi.advanceTimersByTimeAsync(30_000)
		expect(statusCalls("r1")).toBe(3)
		noDecisionSent()
	})

	it("a prompt waiting for an answer is read again too", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", run("r1", "awaiting_approval", [{ node_id: "p1", node_type: "prompt", status: "awaiting_prompt", summary: "" }]))
		await b.openRun("r1")
		await settle()
		await vi.advanceTimersByTimeAsync(30_000)
		expect(statusCalls("r1")).toBe(2)
		noDecisionSent()
	})

	it("a hidden tab reads nothing; back in view it reads the run at once", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		setVisibility("hidden")
		await vi.advanceTimersByTimeAsync(120_000)
		expect(statusCalls("r1")).toBe(1)
		answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		setVisibility("visible")
		await settle()
		expect(statusCalls("r1")).toBe(2)
		await vi.advanceTimersByTimeAsync(30_000)
		expect(statusCalls("r1")).toBe(3)
		noDecisionSent()
	})

	it("a run opened while the tab is hidden arms nothing until it is shown", async () => {
		const b = await makeBuilder()
		fakeTimers()
		Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" })
		await openAwaiting(b)
		await vi.advanceTimersByTimeAsync(120_000)
		expect(statusCalls("r1")).toBe(1)
	})

	it("a completed or failed run arms no slow poll", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", run("r1", "completed", [q1("ok")]))
		await b.openRun("r1")
		await settle()
		answer("r2", run("r2", "failed", [q1("error")]))
		await b.openRun("r2")
		await settle()
		await vi.advanceTimersByTimeAsync(120_000)
		expect(statusCalls("r1")).toBe(1)
		expect(statusCalls("r2")).toBe(1)
	})

	it("opening another run or clearing the canvas stops it", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		answer("r2", run("r2", "completed", [after("ok")]))
		await b.openRun("r2")
		await settle()
		await vi.advanceTimersByTimeAsync(120_000)
		expect(statusCalls("r1")).toBe(1)
		await openAwaiting(b, "r3")
		b.clearAll()
		await vi.advanceTimersByTimeAsync(120_000)
		expect(statusCalls("r3")).toBe(1)
	})

	it("refresh reads a waiting run at once, and the expiry read still comes after 1 s", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		b.refreshRun()
		await settle()
		expect(statusCalls("r1")).toBe(2)
		answer("r1", run("r1", "awaiting_approval", [q1("expired"), after("skipped")]))
		b.onApprovalExpired("q1", Date.now())
		await vi.advanceTimersByTimeAsync(1_000)
		expect(statusCalls("r1")).toBe(3)
		noDecisionSent()
	})
})

// CF-D1: every launch (and dry run) names the playbook and carries the canvas as launched; a reopened run is laid
// out exactly as it was launched (R19), else auto-arranged.
function savedPlaybook(name = "Contain host") {
	return {
		id: "7",
		name,
		description: "",
		tags: [],
		enabled: true,
		is_template: false,
		node_count: 2,
		graph: {
			nodes: [
				{ id: "a", type: "virustotal_ioc", position: { x: 0.4, y: 10.6 }, inputs: { ioc: { entity: "ip" } } },
				{ id: "b", type: "alert_comment", position: { x: 900.5, y: 10 }, inputs: { comment: "seen" } }
			],
			edges: [{ source: "a", target: "b" }],
			meta: { layout: { direction: "LR" } }
		}
	}
}

describe("the playbook's identity and layout with each launch (CF-D1)", () => {
	it("a launch and a dry run send the playbook's id and name, the rounded positions without Start/End, and the direction", async () => {
		const b = await makeBuilder()
		api.libraryItem.mockResolvedValue({ data: { success: true, playbook: savedPlaybook() } })
		await b.loadPlaybook("7")
		await settle()
		expect(b.loadedId.value).toBe("7")
		api.run.mockResolvedValue({ data: { run_id: "r5" } })
		await b.launch()
		await b.launch(true)
		const expected = Object.fromEntries(b.nodes.value.map(n => [n.id, { x: Math.round(n.position.x), y: Math.round(n.position.y) }]))
		for (const [payload] of api.run.mock.calls) {
			expect(payload.playbook_id).toBe("7")
			expect(payload.playbook_name).toBe("Contain host")
			expect(Object.keys(payload.positions).sort()).toEqual(["a", "b"])
			expect(payload.positions).toEqual(expected)
			for (const p of Object.values(payload.positions) as { x: number; y: number }[]) {
				expect(Number.isInteger(p.x) && Number.isInteger(p.y)).toBe(true)
			}
			expect(payload.graph.meta).toEqual({ layout: { direction: b.layoutDirection.value } })
			expect(payload.graph.nodes.map((n: { id: string }) => n.id)).toEqual(["a", "b"])
		}
		expect(api.run.mock.calls.map(c => c[1])).toEqual([false, true])
		expect(b.layoutDirection.value).toBe("LR")
	})

	it("a name over 255 characters is left out, never cut short", async () => {
		const b = await makeBuilder()
		api.libraryItem.mockResolvedValue({ data: { success: true, playbook: savedPlaybook() } })
		await b.loadPlaybook("7")
		await settle()
		b.pbName.value = "x".repeat(256)
		api.run.mockResolvedValue({ data: { run_id: "r5" } })
		await b.launch(true)
		const payload = api.run.mock.calls[0][0]
		expect("playbook_name" in payload).toBe(false)
		expect(payload.playbook_id).toBe("7")
	})

	it("an unsaved canvas sends no playbook id or name", async () => {
		const b = await makeBuilder()
		api.libraryItem.mockResolvedValue({ data: { success: true, playbook: savedPlaybook() } })
		await b.loadPlaybook("7")
		await settle()
		b.editAsNewPlaybook()
		api.run.mockResolvedValue({ data: { run_id: "r5" } })
		await b.launch(true)
		const payload = api.run.mock.calls[0][0]
		expect("playbook_id" in payload).toBe(false)
		expect("playbook_name" in payload).toBe(false)
		expect(Object.keys(payload.positions).sort()).toEqual(["a", "b"])
	})

	function launchedRun(layout: Record<string, { x: number; y: number }>) {
		return run("r7", "completed", [{ node_id: "a", node_type: "virustotal_ioc", status: "ok", summary: "" }, after("ok")], {
			graph: {
				nodes: [
					{ id: "a", type: "virustotal_ioc", inputs: { ioc: { entity: "ip" } } },
					{ id: "c1", type: "alert_comment", inputs: { comment: "seen" } }
				],
				edges: [{ source: "a", target: "c1" }],
				meta: { layout: { direction: "LR" } }
			},
			layout
		})
	}

	it("a reopened run places every block where it was launched and takes its direction, without storing it as the viewer's", async () => {
		const b = await makeBuilder()
		expect(b.layoutDirection.value).toBe("TB")
		answer("r7", launchedRun({ a: { x: 11, y: 22 }, c1: { x: 333, y: 444 } }))
		await b.openRun("r7")
		await settle()
		expect(b.nodes.value.find(n => n.id === "a")?.position).toEqual({ x: 11, y: 22 })
		expect(b.nodes.value.find(n => n.id === "c1")?.position).toEqual({ x: 333, y: 444 })
		expect(b.layoutDirection.value).toBe("LR")
		expect(localStorage.getItem("rb.layout.v1") ?? "").not.toContain("LR")
	})

	it("a run without a position for every block is auto-arranged, as before", async () => {
		const b = await makeBuilder()
		answer("r7", launchedRun({ a: { x: 11, y: 22 } }))
		await b.openRun("r7")
		await settle()
		expect(b.nodes.value.find(n => n.id === "a")?.position).not.toEqual({ x: 11, y: 22 })
		answer("r8", { ...launchedRun({}), run_id: "r8" })
		await b.openRun("r8")
		await settle()
		expect(b.nodes.value.map(n => n.id).sort()).toEqual(["a", "c1"])
		expect(b.nodes.value.find(n => n.id === "a")?.position).not.toEqual({ x: 11, y: 22 })
	})
})

// CF-D1 review: the slow poll survives a refused or abandoned decision and a launch that stops waiting; a Refresh that
// can't read the run says so; a launch from a reopened run keeps the name it was launched under.
describe("the waiting run's slow poll, review cases (CF-D1)", () => {
	afterEach(() => {
		Reflect.deleteProperty(document, "visibilityState")
	})

	it("a refused approval (a notice) leaves the run read again in 30 s", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.approveNode.mockRejectedValueOnce(
			refusal(429, { success: false, message: "You approved 20 actions in the last hour; try again in 10 minutes.", code: "rate_limited", retry_after_seconds: 600 })
		)
		await b.approveNode("q1")
		await settle()
		expect(statusCalls("r1")).toBe(1)
		answer("r1", run("r1", "completed", [q1("ok", { decided_by: "bob" }), after("ok")]))
		await vi.advanceTimersByTimeAsync(30_000)
		expect(statusCalls("r1")).toBe(2)
		expect(canvasStatus(b, "q1")).toBe("ok")
		expect(api.approveNode).toHaveBeenCalledTimes(1)
	})

	it("a self-approval prompt dismissed leaves the run read again in 30 s, and never approves", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.approveNode.mockRejectedValueOnce(refusal(403, { success: false, message: "You launched this run, so a different admin should approve a change action you set up." }))
		await b.approveNode("q1")
		await settle()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		// the dialog is never confirmed
		answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		await vi.advanceTimersByTimeAsync(30_000)
		expect(statusCalls("r1")).toBe(2)
		expect(api.approveNode).toHaveBeenCalledTimes(1)
	})

	it("a refused deny leaves the run read again in 30 s", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		api.denyNode.mockRejectedValueOnce(refusal(403, { success: false, message: "Not allowed" }))
		await b.denyNode("q1")
		await settle()
		answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		await vi.advanceTimersByTimeAsync(30_000)
		expect(statusCalls("r1")).toBe(2)
	})

	it("a launch whose run stops at an approval is read again in 30 s", async () => {
		const b = await makeBuilder()
		fakeTimers()
		api.libraryItem.mockResolvedValue({ data: { success: true, playbook: savedPlaybook() } })
		await b.loadPlaybook("7")
		await settle()
		api.run.mockResolvedValue({ data: { run_id: "r5" } })
		answer("r5", run("r5", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		await b.launch()
		await settle()
		expect(statusCalls("r5")).toBe(1)
		expect(b.running.value).toBe(false)
		answer("r5", run("r5", "completed", [q1("ok", { decided_by: "bob" }), after("ok")]))
		await vi.advanceTimersByTimeAsync(30_000)
		expect(statusCalls("r5")).toBe(2)
		expect(b.runStatus.value?.status).toBe("completed")
		noDecisionSent()
	})

	it("a Refresh that can't read the run spins, then says so, and the slow read carries on", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		failNext("r1", 4)
		b.refreshRun()
		expect(b.waitRefreshing.value).toBe(true)
		await vi.advanceTimersByTimeAsync(1000 + 2000 + 4000)
		expect(statusCalls("r1")).toBe(5)
		expect(b.waitRefreshing.value).toBe(false)
		expect(b.waitReadFailed.value).toBe(true)
		answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true }), after("pending")]))
		await vi.advanceTimersByTimeAsync(30_000)
		expect(statusCalls("r1")).toBe(6)
		expect(b.waitReadFailed.value).toBe(false)
		noDecisionSent()
	})

	it("a launch from a reopened run sends the name it was launched under, never an id", async () => {
		const b = await makeBuilder()
		answer("r7", run("r7", "completed", [after("ok")], {
			playbook_name: "Contain host",
			graph: { nodes: [{ id: "c1", type: "alert_comment", inputs: { comment: "seen" } }], edges: [] }
		}))
		await b.openRun("r7")
		await settle()
		api.run.mockResolvedValue({ data: { run_id: "r8" } })
		await b.launch(true)
		const payload = api.run.mock.calls[0][0]
		expect(payload.playbook_name).toBe("Contain host")
		expect("playbook_id" in payload).toBe(false)
		// "Edit as new playbook" drops it
		b.editAsNewPlaybook()
		await b.launch(true)
		expect("playbook_name" in api.run.mock.calls[1][0]).toBe(false)
	})
})

// SBD-1: on the run page a Shuffle refusal keeps the block awaiting approval: a wait notice, one re-read, no retry.
describe("shuffle approval refusals on the run page (SBD-1)", () => {
	for (const code of ["shuffle_check_failed", "shuffle_org_shared", "shuffle_runs_blocked"] as const) {
		it(`${code} is the block's wait notice; the block stays awaiting and is never retried`, async () => {
			const b = await makeBuilder()
			fakeTimers()
			await openAwaiting(b)
			const before = statusCalls("r1")
			answer("r1", run("r1", "awaiting_approval", [q1("awaiting_approval", { can_decide: true, can_withdraw: true }), after("pending")]))
			api.approveNode.mockRejectedValue(refusal(409, { success: false, message: "Shuffle refused for now", detail: "not this", code }))
			await b.approveNode("q1")
			await settle()
			expect(b.approvalNotice("q1")).toMatchObject({ kind: "wait", code, message: "Shuffle refused for now" })
			expect(statusCalls("r1")).toBe(before + 1)
			await settle()
			expect(canvasStatus(b, "q1")).toBe("awaiting_approval")
			expect(b.approvalNotice("q1")).toMatchObject({ kind: "wait", code })
			await vi.advanceTimersByTimeAsync(10 * 60_000)
			expect(api.approveNode).toHaveBeenCalledTimes(1)
			expect(ui.message.error).not.toHaveBeenCalled()
			expect(canvasStatus(b, "q1")).not.toBe("failed")
		})
	}

	it("a host lock on an idle run is still a wait notice without the Shuffle re-read (as before SBD-1)", async () => {
		const b = await makeBuilder()
		fakeTimers()
		await openAwaiting(b)
		const before = statusCalls("r1")
		api.approveNode.mockRejectedValue(refusal(409, { success: false, message: "Another run holds dc01", detail: "not this", code: "host_locked" }))
		await b.approveNode("q1")
		await settle()
		expect(b.approvalNotice("q1")).toMatchObject({ kind: "wait", code: "host_locked", message: "Another run holds dc01" })
		expect(statusCalls("r1")).toBe(before)
		expect(ui.message.error).not.toHaveBeenCalled()
	})
})
