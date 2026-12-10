/**
 * SB-15D wiring in createBuilder, with the API mocked: a Shuffle write parked at a User Input step offers Check in
 * Shuffle; an `unchanged` answer whose message is the still-waiting text is info (never an error or a success), keeps
 * the block waiting and its button, and starts no poll; a follow-up check moments later is refused with the server's
 * `message` (read before `detail`), the button still offered; once answered in Shuffle a check settles it as SB-3D does;
 * a stale Re-run refused with RERUN_WHILE_WAITING shows the server's message.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { actionsData, artifactsData, libraryData } from "@/components/responseBuilder/__tests__/fixtures/catalogSources"
import { nodeTypesD13 } from "@/components/responseBuilder/__tests__/fixtures/d13"
import { recoveryCardView } from "@/components/responseBuilder/runRecovery"
import { FOLLOW_UP_POLL_MS } from "@/components/responseBuilder/runState"
import { OUTCOME_SETTLED_OK } from "@/components/responseBuilder/shuffle"
import {
	OUTCOME_STILL_WAITING,
	RERUN_WHILE_WAITING,
	RUN_WAITING_INPUT,
	WAITING_INPUT_SKIP,
	WAITING_INPUT_SUMMARY
} from "@/components/responseBuilder/shuffleWaiting"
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
	settleNode: vi.fn(),
	checkShuffleOutcome: vi.fn()
}))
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
		created_at: "2026-11-25T09:00:00Z",
		...over
	}
}

const answers = new Map<string, (() => Promise<StatusAnswer>)[]>()
function answer(id: string, st: PlaybookRunStatusResponse) {
	const list = answers.get(id) ?? []
	list.push(() => Promise.resolve({ data: st }))
	answers.set(id, list)
}
function statusCalls(id: string): number {
	return api.runStatus.mock.calls.filter(c => c[0] === id).length
}
function refusal(status: number, data: Record<string, unknown>) {
	return Object.assign(new Error("refused"), { response: { status, data, headers: {} } })
}
function nr(node_id: string, node_type: string, status: PlaybookNodeRun["status"], over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id, node_type, status, summary: "", ...over }
}
function rowOf(b: Builder, id: string): PlaybookNodeRun | undefined {
	return b.runNodes.value.find(r => r.node_id === id)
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

/** backend domain/shuffle.py CHECKED_MOMENTS_AGO (SB-3's cooldown), word for word. */
const CHECKED_MOMENTS_AGO = "This block was checked in Shuffle moments ago; check it again in a minute"

const WAITING_DATA = { may_have_run: true, execution_id: "E-1", steps: [{ label: "Ask", status: "WAITING" }], shuffle_waiting: true }

/** r1 interrupted: w waits at a User Input step in Shuffle, `after` was skipped behind it. */
function waitingRun(w: Partial<PlaybookNodeRun> = {}, over: Partial<PlaybookRunStatusResponse> = {}) {
	return run(
		"r1",
		"interrupted",
		[
			nr("a", "format", "ok"),
			nr("w", "shuffle_workflow_write", "interrupted", {
				summary: WAITING_INPUT_SUMMARY,
				error: RUN_WAITING_INPUT,
				data: WAITING_DATA,
				can_settle: true,
				settle_outcomes: ["skip"],
				can_check_shuffle: true,
				...w
			}),
			nr("after", "alert_comment", "skipped", { summary: WAITING_INPUT_SKIP })
		],
		{ needs_settle: ["w"], can_resume: false, interrupted_by: "timeout", ...over }
	)
}

async function openWaiting(b: Builder, w: Partial<PlaybookNodeRun> = {}) {
	answer("r1", waitingRun(w))
	await b.openRun("r1")
	await settle()
	for (const f of Object.values(ui.message)) f.mockClear()
}

describe("check in Shuffle on a block waiting at a User Input step (SB-15D)", () => {
	it("the still-waiting answer is info: the block keeps waiting, its button stays, no poll starts", async () => {
		const b = await makeBuilder()
		await openWaiting(b)
		fakeTimers()
		const reads = statusCalls("r1")
		api.checkShuffleOutcome.mockResolvedValueOnce({ data: { ...waitingRun(), shuffle_outcome: "unchanged", message: OUTCOME_STILL_WAITING } })
		await b.checkShuffle("w")
		await settle()
		expect(api.checkShuffleOutcome).toHaveBeenCalledWith("r1", "w")
		expect(ui.message.info).toHaveBeenCalledWith(OUTCOME_STILL_WAITING)
		expect(ui.message.error).not.toHaveBeenCalled()
		expect(ui.message.success).not.toHaveBeenCalled()
		expect(b.shuffleCheckNote("w")).toMatchObject({ text: OUTCOME_STILL_WAITING, tone: "info" })
		const row = rowOf(b, "w")
		expect(row?.status).toBe("interrupted")
		expect(row?.data).toMatchObject({ shuffle_waiting: true })
		const card = recoveryCardView(row ?? nr("w", "x", "pending"), { risk: "write", runStatus: "interrupted", hasCheckNote: true })
		expect(card.waiting).toBe(true)
		expect(card.checkShuffle).toBe(true)
		expect(card.rerun).toBe(false)
		expect(rowOf(b, "after")?.summary).toBe(WAITING_INPUT_SKIP)
		await vi.advanceTimersByTimeAsync(FOLLOW_UP_POLL_MS * 4)
		expect(statusCalls("r1")).toBe(reads)
	})

	it("a check moments later is refused with the server's message, read before detail; the button stays offered", async () => {
		const b = await makeBuilder()
		await openWaiting(b)
		answer("r1", waitingRun())
		api.checkShuffleOutcome.mockRejectedValueOnce(refusal(409, { success: false, message: CHECKED_MOMENTS_AGO, detail: "not this one" }))
		await b.checkShuffle("w")
		await settle()
		expect(ui.message.warning).toHaveBeenCalledWith(CHECKED_MOMENTS_AGO)
		expect(b.shuffleCheckNote("w")).toMatchObject({ text: CHECKED_MOMENTS_AGO, tone: "warning" })
		expect(rowOf(b, "w")?.can_check_shuffle).toBe(true)
	})

	it("once answered in Shuffle, a check settles it as SB-3D does (success, then a poll)", async () => {
		const b = await makeBuilder()
		await openWaiting(b)
		fakeTimers()
		const settledRow = nr("w", "shuffle_workflow_write", "ok", {
			data: { ...WAITING_DATA, shuffle_outcome: { checked_by: "ana", checked_at: "2026-11-30T09:40:00+00:00", shuffle_status: "FINISHED" } }
		})
		api.checkShuffleOutcome.mockResolvedValueOnce({
			data: { ...run("r1", "running", [nr("a", "format", "ok"), settledRow, nr("after", "alert_comment", "pending")]), shuffle_outcome: "ok", message: OUTCOME_SETTLED_OK }
		})
		const reads = statusCalls("r1")
		await b.checkShuffle("w")
		await settle()
		expect(ui.message.success).toHaveBeenCalledWith(OUTCOME_SETTLED_OK)
		expect(rowOf(b, "w")?.status).toBe("ok")
		answer("r1", run("r1", "completed", [nr("a", "format", "ok"), settledRow, nr("after", "alert_comment", "ok")]))
		await vi.advanceTimersByTimeAsync(FOLLOW_UP_POLL_MS)
		await settle()
		expect(statusCalls("r1")).toBe(reads + 1)
	})

	it("a stale Re-run refused with RERUN_WHILE_WAITING shows the server's message", async () => {
		const b = await makeBuilder()
		await openWaiting(b, { settle_outcomes: ["rerun", "skip"] })
		answer("r1", waitingRun())
		api.settleNode.mockRejectedValueOnce(refusal(409, { success: false, message: RERUN_WHILE_WAITING, detail: "not this one" }))
		b.settleBlock("w", "rerun")
		const call = ui.dialog.warning.mock.calls.at(-1)
		if (!call) throw new Error("no dialog")
		call[0].onPositiveClick()
		await settle()
		expect(api.settleNode).toHaveBeenCalledWith("r1", "w", "rerun")
		const shown = [...ui.message.warning.mock.calls, ...ui.message.error.mock.calls].map(c => c[0])
		expect(shown).toContain(RERUN_WHILE_WAITING)
		expect(shown).not.toContain("not this one")
	})
})
