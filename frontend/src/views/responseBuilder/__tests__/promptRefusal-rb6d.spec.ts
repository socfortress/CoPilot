/**
 * RB-5D / RB-6D wiring in createBuilder, with the API mocked: a prompt answer refused 409 mode_changed is kept on the
 * prompt's card (the server's message, no toast) while the run still says its mode changed; every other refusal (a
 * failed run's prompt or resume) is a toast that reads the server's `message` first; Cancel and Resume follow only
 * the server's can_cancel / can_resume. Nothing is ever sent by itself.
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

function nr(node_id: string, node_type: string, status: PlaybookNodeRun["status"], over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id, node_type, status, summary: "", ...over }
}

const MODE = "This run was launched with live endpoint actions, and endpoint actions are simulated now. Re-launch the playbook to act."
const REFUSED = `${MODE} Nothing ran. Cancel the run to close this prompt.`
const FAILED_PROMPT = "This run stopped because CoPilot hit an internal error, so its prompts can't be answered. Re-launch the playbook to act"
const FAILED_DECISION = "This run stopped because CoPilot hit an internal error, so its blocks can't be decided. Re-launch the playbook to act"
const FAILED_RESUME = "This run stopped because CoPilot hit an internal error, so it can't be resumed. Re-launch the playbook to act"

/** r1 waiting on a prompt p1. */
function asking(over: Partial<PlaybookRunStatusResponse> = {}): PlaybookRunStatusResponse {
	return run("r1", "awaiting_approval", [nr("p1", "prompt", "awaiting_prompt", { data: { question: "Continue?", options: ["Yes", "No"] } }), nr("after", "format", "pending")], {
		can_cancel: true,
		...over
	})
}

describe("a prompt answer refused for a changed endpoint mode (RB-6D)", () => {
	it("keeps the server's 409 message on the prompt's card, with no toast, while the run says its mode changed", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockRejectedValueOnce(refusal(409, { success: false, message: REFUSED, code: "mode_changed" }))
		answer("r1", asking({ mode_changed: MODE }))
		const reads = statusCalls("r1")
		await b.respondPrompt("p1", "Yes")
		await settle()
		expect(api.respondNode).toHaveBeenCalledWith("r1", "p1", "Yes")
		expect(ui.message.error).not.toHaveBeenCalled()
		expect(b.approvalNotice("p1")).toEqual({ kind: "closed", code: "mode_changed", message: REFUSED, rows: [] })
		// the run is read again (a 409), and the notice stays: the row still waits and the run still says its mode changed
		expect(statusCalls("r1")).toBe(reads + 1)
		expect(b.runStatus.value?.mode_changed).toBe(MODE)
		expect(b.approvalNotice("p1")).not.toBeNull()
	})

	it("drops the notice once the run no longer says its mode changed (the options come back)", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockRejectedValueOnce(refusal(409, { success: false, message: REFUSED, code: "mode_changed" }))
		answer("r1", asking({ mode_changed: null }))
		await b.respondPrompt("p1", "Yes")
		await settle()
		expect(b.approvalNotice("p1")).toBeNull()
	})

	it("drops the notice once the prompt row stops waiting, even while the run still says its mode changed", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockRejectedValueOnce(refusal(409, { success: false, message: REFUSED, code: "mode_changed" }))
		answer(
			"r1",
			run("r1", "cancelled", [nr("p1", "prompt", "cancelled", { data: { question: "Continue?", options: ["Yes", "No"] } }), nr("after", "format", "skipped")], {
				mode_changed: MODE,
				can_cancel: false
			})
		)
		await b.respondPrompt("p1", "Yes")
		await settle()
		expect(b.runStatus.value?.mode_changed).toBe(MODE)
		expect(b.approvalNotice("p1")).toBeNull()
	})
})

describe("refusals on a frozen run read the server's message first (RB-5D)", () => {
	it("a prompt answer on a failed run shows the 409's message and reads the run again", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockRejectedValueOnce(refusal(409, { success: false, message: FAILED_PROMPT, detail: "not this" }))
		const reads = statusCalls("r1")
		await b.respondPrompt("p1", "Yes")
		await settle()
		expect(ui.message.error).toHaveBeenCalledWith(FAILED_PROMPT)
		expect(b.approvalNotice("p1")).toBeNull()
		expect(statusCalls("r1")).toBe(reads + 1)
	})

	it("a resume refused on a failed run shows the 409's message", async () => {
		const b = await makeBuilder()
		answer("r1", run("r1", "interrupted", [nr("a", "format", "ok"), nr("c", "format", "pending")], { can_resume: true, interrupted_by: "restart" }))
		await b.openRun("r1")
		await settle()
		api.resumeRun.mockRejectedValueOnce(refusal(409, { success: false, message: FAILED_RESUME }))
		await b.resumeRun()
		await settle()
		expect(api.resumeRun).toHaveBeenCalledWith("r1")
		expect(ui.message.error).toHaveBeenCalledWith(FAILED_RESUME)
	})

	for (const [verb, call] of [
		["deny", "denyNode"],
		["withdraw", "withdrawNode"]
	] as const) {
		it(`a ${verb} refused on a failed run shows the 409's message first and reads the run again`, async () => {
			const b = await makeBuilder()
			// a stale read still offers the decision; the server refuses it now that the run failed
			answer(
				"r1",
				run("r1", "awaiting_approval", [nr("q", "velociraptor_quarantine", "awaiting_approval", { can_decide: true, can_withdraw: true })], { can_cancel: true })
			)
			await b.openRun("r1")
			await settle()
			api[call].mockRejectedValueOnce(refusal(409, { success: false, message: FAILED_DECISION, detail: "not this" }))
			answer("r1", run("r1", "failed", [nr("q", "velociraptor_quarantine", "awaiting_approval", { can_decide: false, can_withdraw: false })], { can_cancel: false }))
			const reads = statusCalls("r1")
			await b[call]("q")
			await settle()
			expect(api[call]).toHaveBeenCalledWith("r1", "q")
			expect(ui.message.error).toHaveBeenCalledWith(FAILED_DECISION)
			expect(statusCalls("r1")).toBe(reads + 1)
			expect(b.runStatus.value?.status).toBe("failed")
		})
	}

	it("a failed run offers no Cancel and no Resume, whatever rows are still open", async () => {
		const b = await makeBuilder()
		answer(
			"r1",
			run("r1", "failed", [nr("p1", "prompt", "awaiting_prompt"), nr("q", "velociraptor_quarantine", "awaiting_approval", { can_decide: false, can_withdraw: false })], {
				can_cancel: false,
				can_resume: false
			})
		)
		await b.openRun("r1")
		await settle()
		expect(b.canCancelRun.value).toBe(false)
		await b.resumeRun()
		expect(api.resumeRun).not.toHaveBeenCalled()
	})
})

// RB-29D: an answer the server couldn't save (503) is kept on the prompt's card as an error notice with the server's
// message, the options left enabled; the toast still reads the server's message first. It stays while the prompt still
// waits and goes once the row moves on (PROMPT_MAYBE_NOT_SAVED leaves it `running`).
const NOT_SAVED = "The answer wasn't saved. The prompt is still waiting: answer it again"
const MAYBE_NOT_SAVED = "The answer may not have been saved. If the prompt stays stuck, Resume the run to be asked again"

describe("a prompt answer the server couldn't save (RB-29D)", () => {
	it("keeps the 503's message on the card, toasts it message-first, and clears deciding", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockRejectedValueOnce(refusal(503, { success: false, message: MAYBE_NOT_SAVED, detail: "not this" }))
		await b.respondPrompt("p1", "Yes")
		await settle()
		expect(b.approvalNotice("p1")).toEqual({ kind: "unsaved", message: MAYBE_NOT_SAVED, rows: [] })
		expect(ui.message.error).toHaveBeenCalledWith(MAYBE_NOT_SAVED)
		expect(b.deciding.value).toBeNull()
	})

	it("stays while the prompt still waits, and goes once its row is running", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockRejectedValueOnce(refusal(503, { success: false, message: NOT_SAVED }))
		await b.respondPrompt("p1", "Yes")
		await settle()
		answer("r1", asking())
		b.refreshRun()
		await settle()
		expect(b.approvalNotice("p1")?.kind).toBe("unsaved")
		answer(
			"r1",
			run("r1", "running", [nr("p1", "prompt", "running", { data: { question: "Continue?", options: ["Yes", "No"] } }), nr("after", "format", "pending")])
		)
		b.refreshRun()
		await settle()
		expect(b.approvalNotice("p1")).toBeNull()
	})

	it("answering again clears the notice before sending", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockRejectedValueOnce(refusal(503, { success: false, message: NOT_SAVED }))
		await b.respondPrompt("p1", "Yes")
		await settle()
		let seen: unknown = "unset"
		api.respondNode.mockImplementationOnce(() => {
			seen = b.approvalNotice("p1")
			return new Promise(() => {})
		})
		void b.respondPrompt("p1", "No")
		await settle()
		expect(api.respondNode).toHaveBeenLastCalledWith("r1", "p1", "No")
		expect(seen).toBeNull()
	})
})

// RB-29D review: a "may not have been saved" 503 left the row running; the run is read again at once, so the card's
// options go with the notice instead of inviting an answer the server would refuse. A bare 503 (no CoPilot body)
// confirms nothing: a toast only, never the "wasn't saved" notice.
describe("a 503 on a prompt answer is read again at once (RB-29D review)", () => {
	it("a 'may not have been saved' answer reads the run at once, and the prompt's card goes once its row is running", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockRejectedValueOnce(refusal(503, { success: false, message: MAYBE_NOT_SAVED }))
		answer(
			"r1",
			run("r1", "running", [nr("p1", "prompt", "running", { data: { question: "Continue?", options: ["Yes", "No"] } }), nr("after", "format", "pending")])
		)
		const reads = statusCalls("r1")
		await b.respondPrompt("p1", "Yes")
		await settle()
		expect(statusCalls("r1")).toBe(reads + 1)
		expect(ui.message.error).toHaveBeenCalledWith(MAYBE_NOT_SAVED)
		expect(b.approvalNotice("p1")).toBeNull()
		expect(b.runNodes.value.find(r => r.node_id === "p1")?.status).toBe("running")
	})

	it("a 'wasn't saved' answer reads the run at once and keeps its notice while the prompt still waits", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockRejectedValueOnce(refusal(503, { success: false, message: NOT_SAVED }))
		answer("r1", asking())
		const reads = statusCalls("r1")
		await b.respondPrompt("p1", "Yes")
		await settle()
		expect(statusCalls("r1")).toBe(reads + 1)
		expect(b.approvalNotice("p1")).toEqual({ kind: "unsaved", message: NOT_SAVED, rows: [] })
	})

	it("a bare 503 with no message is a plain toast: no notice claiming the prompt still waits", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockRejectedValueOnce(Object.assign(new Error("Service Unavailable"), { response: { status: 503, data: "<html>gateway</html>", headers: {} } }))
		await b.respondPrompt("p1", "Yes")
		await settle()
		expect(b.approvalNotice("p1")).toBeNull()
		expect(ui.message.error).toHaveBeenCalledTimes(1)
		expect(String(ui.message.error.mock.calls[0][0])).not.toContain("wasn't saved")
	})
})

describe("the run page answer toast (RB-39D)", () => {
	it("shows a hidden character in the option as its marker, and sends the option raw", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockResolvedValueOnce({ data: run("r1", "running", [nr("p1", "prompt", "ok"), nr("after", "format", "pending")]) })
		await b.respondPrompt("p1", "Y‮es")
		await settle()
		expect(api.respondNode).toHaveBeenCalledWith("r1", "p1", "Y‮es")
		expect(ui.message.success).toHaveBeenCalledWith("Answered: Y⟨U+202E⟩es")
		expect(ui.message.success).not.toHaveBeenCalledWith("Answered: Y‮es")
	})

	it("a plain option toasts as it is", async () => {
		const b = await makeBuilder()
		answer("r1", asking())
		await b.openRun("r1")
		await settle()
		api.respondNode.mockResolvedValueOnce({ data: run("r1", "running", [nr("p1", "prompt", "ok"), nr("after", "format", "pending")]) })
		await b.respondPrompt("p1", "Yes")
		await settle()
		expect(ui.message.success).toHaveBeenCalledWith("Answered: Yes")
	})
})
