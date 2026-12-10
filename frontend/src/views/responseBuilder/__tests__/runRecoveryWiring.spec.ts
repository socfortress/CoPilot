/**
 * D33/D34 wiring in createBuilder (R17, R18), with the API mocked: Cancel run is offered only on the server's
 * can_cancel, confirms what stops, and paints the cancelled run from the cancel's own answer (no reload); Resume and
 * Re-run / Skip are offered only as the server says, a re-run of a write is confirmed with its side-effect warning, a
 * refusal shows the server's message, an inner sub-playbook id is sent as it is, and nothing is ever sent by itself.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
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
	cancelRun: vi.fn(),
	resumeRun: vi.fn(),
	settleNode: vi.fn()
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

/** Let every pending promise settle (no timers involved). */
async function settle() {
	for (let i = 0; i < 20; i++) await Promise.resolve()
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

function nr(node_id: string, node_type: string, status: PlaybookNodeRun["status"], over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id, node_type, status, summary: "", ...over }
}
/** The last confirmation the builder opened. */
function lastDialog(): { title: string; content: string; positiveText: string; onPositiveClick: () => void } {
	const call = ui.dialog.warning.mock.calls.at(-1)
	if (!call) throw new Error("no dialog was opened")
	return call[0]
}
function nothingSentByItself() {
	expect(api.cancelRun).not.toHaveBeenCalled()
	expect(api.resumeRun).not.toHaveBeenCalled()
	expect(api.settleNode).not.toHaveBeenCalled()
}

/** r1 waiting on a prompt, with two blocks pending behind it. */
function waiting(over: Partial<PlaybookRunStatusResponse> = {}) {
	return run(
		"r1",
		"awaiting_approval",
		[nr("p", "prompt", "awaiting_prompt", { data: { question: "Continue?", options: ["Yes", "No"] } }), nr("after", "format", "pending"), nr("c", "format", "pending")],
		{ can_cancel: true, ...over }
	)
}

describe("cancel run (D33)", () => {
	it("cancelling a run waiting on a prompt shows the prompt and pending blocks Cancelled, without a reload", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", waiting())
		await b.openRun("r1")
		await settle()
		expect(b.canCancelRun.value).toBe(true)
		nothingSentByItself()
		b.cancelRun()
		const d = lastDialog()
		expect(d.title).toBe("Cancel this run?")
		expect(d.content).toContain("3 blocks won't run")
		expect(d.content).toContain("1 prompt")
		expect(api.cancelRun).not.toHaveBeenCalled()
		api.cancelRun.mockResolvedValueOnce({
			data: run("r1", "cancelled", [nr("p", "prompt", "cancelled"), nr("after", "format", "cancelled"), nr("c", "format", "cancelled")], { can_cancel: false, in_flight: 0 })
		})
		const reads = statusCalls("r1")
		d.onPositiveClick()
		await settle()
		expect(api.cancelRun).toHaveBeenCalledWith("r1")
		expect(statusCalls("r1")).toBe(reads)
		for (const id of ["p", "after", "c"]) {
			expect(b.runNodes.value.find(n => n.node_id === id)?.status).toBe("cancelled")
			expect(canvasStatus(b, id)).toBe("cancelled")
		}
		expect(ui.message.success).toHaveBeenCalledWith("Run cancelled")
		expect(b.canCancelRun.value).toBe(false)
		expect(b.running.value).toBe(false)
	})

	it("says an action already running finishes, and keeps polling while in_flight > 0", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", waiting())
		await b.openRun("r1")
		await settle()
		b.cancelRun()
		api.cancelRun.mockResolvedValueOnce({ data: run("r1", "cancelled", [nr("act", "copilot_action", "running")], { in_flight: 1 }) })
		lastDialog().onPositiveClick()
		await settle()
		expect(ui.message.success).toHaveBeenCalledWith("Run cancelled — 1 block still running will finish and record its result")
		expect(b.running.value).toBe(true)
	})

	it("offers nothing when the server says this analyst can't cancel", async () => {
		const b = await makeBuilder()
		answer("r1", waiting({ can_cancel: false }))
		await b.openRun("r1")
		await settle()
		expect(b.canCancelRun.value).toBe(false)
		b.cancelRun()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		answer("r2", run("r2", "running", [nr("a", "format", "running")]))
		await b.openRun("r2")
		await settle()
		expect(b.canCancelRun.value).toBe(false)
	})

	it("a refusal shows the server's message and reads the run again", async () => {
		const b = await makeBuilder()
		answer("r1", waiting())
		await b.openRun("r1")
		await settle()
		b.cancelRun()
		api.cancelRun.mockRejectedValueOnce(refusal(409, { success: false, message: "This run was already cancelled" }))
		const reads = statusCalls("r1")
		lastDialog().onPositiveClick()
		await settle()
		expect(ui.message.error).toHaveBeenCalledWith("This run was already cancelled")
		expect(statusCalls("r1")).toBe(reads + 1)
	})

	it("a confirmation for a run that is no longer open sends nothing", async () => {
		const b = await makeBuilder()
		answer("r1", waiting())
		await b.openRun("r1")
		await settle()
		b.cancelRun()
		const d = lastDialog()
		answer("r2", run("r2", "completed", [nr("a", "format", "ok")]))
		await b.openRun("r2")
		await settle()
		d.onPositiveClick()
		await settle()
		expect(api.cancelRun).not.toHaveBeenCalled()
		expect(ui.message.warning).toHaveBeenCalledWith("Another run is open now; nothing was cancelled")
	})
})

/** r1 interrupted by a restart, its alert_comment c1 settleable. */
function interrupted(over: Partial<PlaybookRunStatusResponse> = {}, c1: Partial<PlaybookNodeRun> = {}) {
	return run(
		"r1",
		"interrupted",
		[
			nr("a", "format", "ok"),
			nr("c1", "alert_comment", "interrupted", {
				data: { may_have_run: true, restarted: true },
				can_settle: true,
				settle_outcomes: ["rerun", "skip"],
				...c1
			})
		],
		{ interrupted_by: "restart", can_resume: false, needs_settle: ["c1"], ...over }
	)
}

describe("resume and settle (D34)", () => {
	it("resume is sent only when offered, without a dialog, and the run is polled after", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", interrupted({ can_resume: true, needs_settle: [] }, { status: "pending", can_settle: false, settle_outcomes: [] }))
		await b.openRun("r1")
		await settle()
		nothingSentByItself()
		api.resumeRun.mockResolvedValueOnce({ data: run("r1", "running", [nr("a", "format", "ok"), nr("c1", "alert_comment", "running")], { message: "Run resumed" }) })
		await b.resumeRun()
		await settle()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(api.resumeRun).toHaveBeenCalledWith("r1")
		expect(ui.message.success).toHaveBeenCalledWith("Run resumed")
		expect(b.running.value).toBe(true)
		const reads = statusCalls("r1")
		answer("r1", run("r1", "completed", [nr("a", "format", "ok"), nr("c1", "alert_comment", "ok")]))
		await vi.advanceTimersByTimeAsync(800)
		expect(statusCalls("r1")).toBe(reads + 1)
	})

	it("resume is never sent when the server doesn't offer it", async () => {
		const b = await makeBuilder()
		answer("r1", interrupted())
		await b.openRun("r1")
		await settle()
		await b.resumeRun()
		expect(api.resumeRun).not.toHaveBeenCalled()
	})

	it("an interrupted alert_comment offers Re-run, confirmed with the side-effect warning, and then shows attempt 1", async () => {
		const b = await makeBuilder()
		fakeTimers()
		answer("r1", interrupted())
		await b.openRun("r1")
		await settle()
		b.settleBlock("c1", "rerun")
		const d = lastDialog()
		expect(d.content).toContain("may repeat its side effect")
		expect(d.content).toContain("Settling it resumes the rest of the run.")
		expect(api.settleNode).not.toHaveBeenCalled()
		api.settleNode.mockResolvedValueOnce({
			data: run("r1", "running", [nr("a", "format", "ok"), nr("c1", "alert_comment", "pending", { attempt: 1 })], {
				message: "Block settled; the rest of the run was resumed too"
			})
		})
		d.onPositiveClick()
		await settle()
		expect(api.settleNode).toHaveBeenCalledWith("r1", "c1", "rerun")
		expect(ui.message.success).toHaveBeenCalledWith("Block settled; the rest of the run was resumed too")
		answer("r1", run("r1", "completed", [nr("a", "format", "ok"), nr("c1", "alert_comment", "ok", { attempt: 1 })]))
		await vi.advanceTimersByTimeAsync(800)
		await settle()
		const c1 = b.nodes.value.find(n => n.id === "c1")?.data.result
		expect(c1?.status).toBe("ok")
		expect(c1?.attempt).toBe(1)
		expect(api.settleNode).toHaveBeenCalledTimes(1)
	})

	it("opens nothing for an outcome the server didn't offer, or a block it can't settle", async () => {
		const b = await makeBuilder()
		answer("r1", interrupted({}, { settle_outcomes: ["skip"] }))
		await b.openRun("r1")
		await settle()
		b.settleBlock("c1", "rerun")
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		answer("r2", { ...interrupted({}, { can_settle: false }), run_id: "r2" })
		await b.openRun("r2")
		await settle()
		b.settleBlock("c1", "skip")
		expect(ui.dialog.warning).not.toHaveBeenCalled()
	})

	it("an inner sub-playbook id is sent as it is", async () => {
		const b = await makeBuilder()
		answer(
			"r1",
			run("r1", "interrupted", [nr("sub/w", "alert_comment", "interrupted", { data: { may_have_run: true }, can_settle: true, settle_outcomes: ["skip"] })], {
				interrupted_by: "timeout",
				needs_settle: ["sub/w"]
			})
		)
		await b.openRun("r1")
		await settle()
		b.settleBlock("sub/w", "skip")
		api.settleNode.mockResolvedValueOnce({ data: run("r1", "completed", [nr("sub/w", "alert_comment", "dismissed")]) })
		lastDialog().onPositiveClick()
		await settle()
		expect(api.settleNode).toHaveBeenCalledWith("r1", "sub/w", "skip")
	})

	it("a settle refusal shows the server's message", async () => {
		const b = await makeBuilder()
		answer("r1", interrupted())
		await b.openRun("r1")
		await settle()
		b.settleBlock("c1", "skip")
		api.settleNode.mockRejectedValueOnce(refusal(409, { success: false, message: "That block isn't interrupted any more" }))
		lastDialog().onPositiveClick()
		await settle()
		expect(ui.message.error).toHaveBeenCalledWith("That block isn't interrupted any more")
	})
})

// Review fixes: every refusal of a cancel reads the server's message; a held change lock is read again once it expires
// (once, never a loop); the banner's block buttons reveal the pane the block's card is in; a dry run's change re-runs
// as a dry run, never "for approval".
describe("review fixes (D33/D34)", () => {
	for (const [status, text] of [
		[403, "You can't cancel this run"],
		[404, "Run not found"]
	] as const) {
		it(`a ${status} cancel refusal shows the server's message`, async () => {
			const b = await makeBuilder()
			answer("r1", waiting())
			await b.openRun("r1")
			await settle()
			b.cancelRun()
			api.cancelRun.mockRejectedValueOnce(refusal(status, { success: false, message: text }))
			lastDialog().onPositiveClick()
			await settle()
			expect(ui.message.error).toHaveBeenCalledWith(text)
			expect(api.cancelRun).toHaveBeenCalledTimes(1)
		})
	}

	it("a run waiting for a host's change lock is read once more just after the lock expires, and only once", async () => {
		const b = await makeBuilder()
		fakeTimers()
		const until = new Date(Date.now() + 60_000).toISOString()
		const held = () =>
			run("r1", "interrupted", [nr("q1", "velociraptor_quarantine", "interrupted", { can_settle: true, settle_outcomes: ["skip"], lock_held_until: until })], {
				interrupted_by: "restart",
				can_resume: false,
				waiting_for_lock: { q1: until }
			})
		answer("r1", held())
		await b.openRun("r1")
		await settle()
		const reads = statusCalls("r1")
		await vi.advanceTimersByTimeAsync(30_000)
		expect(statusCalls("r1")).toBe(reads)
		answer("r1", held())
		await vi.advanceTimersByTimeAsync(32_000)
		await settle()
		expect(statusCalls("r1")).toBe(reads + 1)
		// the same expiry read back is not read again
		await vi.advanceTimersByTimeAsync(120_000)
		expect(statusCalls("r1")).toBe(reads + 1)
		nothingSentByItself()
	})

	it("in overlay mode, a banner block button shows the Build pane its Re-run / Skip card is in", async () => {
		const b = await makeBuilder()
		answer("r1", interrupted())
		await b.openRun("r1")
		await settle()
		expect(b.ws.mode.value).toBe("overlay")
		b.ws.collapse("left")
		expect(b.ws.overlayOpen.value).not.toBe("left")
		b.selectRecoveryBlock("c1")
		expect(b.selectedId.value).toBe("c1")
		expect(b.ws.overlayOpen.value).toBe("left")
	})

	it("a dry run's interrupted change is confirmed as a dry re-run, never as a re-queue for approval", async () => {
		const b = await makeBuilder()
		answer(
			"r1",
			run("r1", "interrupted", [nr("q1", "velociraptor_quarantine", "interrupted", { can_settle: true, settle_outcomes: ["rerun", "skip"] })], {
				dry_run: true,
				interrupted_by: "restart",
				can_resume: true
			})
		)
		await b.openRun("r1")
		await settle()
		b.settleBlock("q1", "rerun")
		const d = lastDialog()
		expect(d.positiveText).toBe("Re-run (dry run)")
		expect(d.content).toContain("It re-runs as a dry run; nothing changes on the endpoint.")
		expect(d.content).not.toContain("approv")
		expect(api.settleNode).not.toHaveBeenCalled()
	})
})
