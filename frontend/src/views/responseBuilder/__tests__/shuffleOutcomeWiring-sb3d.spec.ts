/**
 * SB-3D wiring in createBuilder, with the API mocked: "Check in Shuffle" is sent only for a block the server offers it
 * on (`can_check_shuffle`) and never while another decision is in flight; "Shuffle can't tell yet" paints the run and
 * leaves the block, its button and a note as they were (no success toast, no new poll); a settled answer (`ok` or
 * `failed`) toasts the server's text, paints the run and is followed by a poll; 409 and 404 refusals show the server's
 * message (read before `detail`) and read the run again; a shared Shuffle organization is told calmly (info, SB-1's text).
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
import {
	CANT_TELL_YET,
	NO_EXECUTION_RECORDED,
	NOT_A_SHUFFLE_BLOCK,
	ORG_FAMILY_UNKNOWN,
	OUTCOME_ALREADY_SETTLED,
	OUTCOME_BUSY,
	OUTCOME_ORG_CHANGED,
	OUTCOME_SETTLED_FAILED,
	OUTCOME_SETTLED_OK,
	SHARED_ORG_CODE,
	SHARED_ORG_TEXT,
	SHUFFLE_CHECK_UNAVAILABLE,
	shuffleCheckedRecord
} from "@/components/responseBuilder/shuffle"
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

/** A finished run whose Shuffle block s1 timed out and may have run, offered for a check. */
function offered(c1: Partial<PlaybookNodeRun> = {}, over: Partial<PlaybookRunStatusResponse> = {}) {
	return run(
		"r1",
		"completed",
		[
			nr("a", "format", "ok"),
			nr("s1", "shuffle_action_write", "error", { data: { may_have_run: true, timed_out: true }, can_check_shuffle: true, ...c1 })
		],
		over
	)
}

async function openOffered(b: Builder, c1: Partial<PlaybookNodeRun> = {}) {
	answer("r1", offered(c1))
	await b.openRun("r1")
	await settle()
	// opening the run toasts "Opened run r1": only the check's own toasts are asserted on
	for (const f of Object.values(ui.message)) f.mockClear()
}

describe("check in Shuffle (SB-3D)", () => {
	it("is never sent by itself, nor for a block the server doesn't offer it on", async () => {
		const b = await makeBuilder()
		await openOffered(b, { can_check_shuffle: false })
		expect(api.checkShuffleOutcome).not.toHaveBeenCalled()
		await b.checkShuffle("s1")
		await b.checkShuffle("a")
		await b.checkShuffle("missing")
		expect(api.checkShuffleOutcome).not.toHaveBeenCalled()
	})

	it("is not sent while another decision is in flight", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		b.deciding.value = { nodeId: "", kind: "cancel" }
		await b.checkShuffle("s1")
		expect(api.checkShuffleOutcome).not.toHaveBeenCalled()
		expect(ui.message.info).toHaveBeenCalledWith("Another decision is still being sent; try again when it finishes")
	})

	it("holds the one-decision lock while it is sent", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		let release: (v: { data: PlaybookRunStatusResponse }) => void = () => {}
		api.checkShuffleOutcome.mockReturnValueOnce(
			new Promise(r => {
				release = r
			})
		)
		const sent = b.checkShuffle("s1")
		await settle()
		expect(b.deciding.value).toEqual({ nodeId: "s1", kind: "shuffle_check" })
		release({ data: { ...offered(), shuffle_outcome: "unchanged", message: CANT_TELL_YET } })
		await sent
		expect(b.deciding.value).toBeNull()
	})

	it("shuffle can't tell yet: paints the run, keeps the button and a note, no success toast and no new poll", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		fakeTimers()
		const reads = statusCalls("r1")
		api.checkShuffleOutcome.mockResolvedValueOnce({ data: { ...offered({ summary: "read again" }), shuffle_outcome: "unchanged", message: CANT_TELL_YET } })
		await b.checkShuffle("s1")
		await settle()
		expect(api.checkShuffleOutcome).toHaveBeenCalledWith("r1", "s1")
		expect(ui.message.info).toHaveBeenCalledWith(CANT_TELL_YET)
		expect(ui.message.success).not.toHaveBeenCalled()
		expect(rowOf(b, "s1")?.summary).toBe("read again")
		expect(rowOf(b, "s1")?.can_check_shuffle).toBe(true)
		expect(b.shuffleCheckNote("s1")?.text).toBe(CANT_TELL_YET)
		expect(b.shuffleCheckNote("s1")?.tone).toBe("info")
		await vi.advanceTimersByTimeAsync(FOLLOW_UP_POLL_MS * 4)
		expect(statusCalls("r1")).toBe(reads)
	})

	it("an empty message on an unchanged answer falls back to \"Shuffle can't tell yet\"", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		api.checkShuffleOutcome.mockResolvedValueOnce({ data: { ...offered(), shuffle_outcome: "unchanged", message: "" } })
		await b.checkShuffle("s1")
		await settle()
		expect(ui.message.info).toHaveBeenCalledWith(CANT_TELL_YET)
	})

	for (const [decision, text, status] of [
		["ok", OUTCOME_SETTLED_OK, "ok"],
		["failed", OUTCOME_SETTLED_FAILED, "error"]
	] as const) {
		it(`a settled answer (${decision}) toasts the server's text in its tone, paints the run and is followed by a poll`, async () => {
			const b = await makeBuilder()
			await openOffered(b)
			fakeTimers()
			const settledRow = nr("s1", "shuffle_action_write", status, {
				data: { shuffle_outcome: { checked_by: "ana", checked_at: "2026-11-25T09:40:00+00:00", shuffle_status: "FINISHED" } }
			})
			api.checkShuffleOutcome.mockResolvedValueOnce({
				data: { ...run("r1", "running", [nr("a", "format", "ok"), settledRow, nr("after", "format", "pending")]), shuffle_outcome: decision, message: text }
			})
			const reads = statusCalls("r1")
			await b.checkShuffle("s1")
			await settle()
			// a failure is never a green success: its failure path runs
			if (decision === "ok") {
				expect(ui.message.success).toHaveBeenCalledWith(text)
				expect(ui.message.warning).not.toHaveBeenCalled()
			} else {
				expect(ui.message.warning).toHaveBeenCalledWith(text)
				expect(ui.message.success).not.toHaveBeenCalled()
			}
			expect(b.shuffleCheckNote("s1")).toBeNull()
			expect(rowOf(b, "s1")?.status).toBe(status)
			expect(rowOf(b, "s1")?.can_check_shuffle).toBeUndefined()
			answer("r1", run("r1", "completed", [nr("a", "format", "ok"), settledRow, nr("after", "format", "ok")]))
			await vi.advanceTimersByTimeAsync(FOLLOW_UP_POLL_MS)
			await settle()
			expect(statusCalls("r1")).toBe(reads + 1)
			expect(rowOf(b, "after")?.status).toBe("ok")
			expect(api.checkShuffleOutcome).toHaveBeenCalledTimes(1)
		})
	}

	for (const text of [NOT_A_SHUFFLE_BLOCK, NO_EXECUTION_RECORDED, OUTCOME_ALREADY_SETTLED, OUTCOME_BUSY, OUTCOME_ORG_CHANGED]) {
		it(`a 409 refusal shows the server's message and reads the run again: ${text}`, async () => {
			const b = await makeBuilder()
			await openOffered(b)
			fakeTimers()
			const reads = statusCalls("r1")
			answer("r1", offered())
			api.checkShuffleOutcome.mockRejectedValueOnce(refusal(409, { success: false, message: text, detail: "not this one" }))
			await b.checkShuffle("s1")
			await settle()
			expect(ui.message.warning).toHaveBeenCalledWith(text)
			expect(ui.message.error).not.toHaveBeenCalled()
			expect(b.shuffleCheckNote("s1")).toMatchObject({ text, tone: "warning" })
			expect(statusCalls("r1")).toBe(reads + 1)
		})
	}

	it("a 404 shows the server's message and reads the run again", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		const reads = statusCalls("r1")
		api.checkShuffleOutcome.mockRejectedValueOnce(refusal(404, { success: false, message: "Run not found" }))
		await b.checkShuffle("s1")
		await settle()
		expect(ui.message.error).toHaveBeenCalledWith("Run not found")
		expect(b.shuffleCheckNote("s1")).toMatchObject({ text: "Run not found", tone: "error" })
		expect(statusCalls("r1")).toBe(reads + 1)
	})

	it("a shared Shuffle organization is told calmly with SB-1's text, never as an error", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		api.checkShuffleOutcome.mockRejectedValueOnce(refusal(409, { success: false, message: SHARED_ORG_TEXT, code: SHARED_ORG_CODE }))
		await b.checkShuffle("s1")
		await settle()
		expect(ui.message.info).toHaveBeenCalledWith(SHARED_ORG_TEXT)
		expect(ui.message.error).not.toHaveBeenCalled()
		expect(ui.message.warning).not.toHaveBeenCalled()
		expect(b.shuffleCheckNote("s1")).toMatchObject({ text: SHARED_ORG_TEXT, tone: "info" })
	})

	it("a failure with no body says so with a fixed text", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		api.checkShuffleOutcome.mockRejectedValueOnce(new Error("Network Error"))
		await b.checkShuffle("s1")
		await settle()
		expect(ui.message.error).toHaveBeenCalledWith("Couldn't check this block in Shuffle")
	})

	it("a note disappears once the block moves on, and with another run", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		api.checkShuffleOutcome.mockResolvedValueOnce({ data: { ...offered(), shuffle_outcome: "unchanged", message: CANT_TELL_YET } })
		await b.checkShuffle("s1")
		await settle()
		expect(b.shuffleCheckNote("s1")?.text).toBe(CANT_TELL_YET)
		answer("r1", offered({ attempt: 1 }))
		b.refreshRun()
		await settle()
		expect(b.shuffleCheckNote("s1")).toBeNull()
	})

	it("a 409 'already settled' whose re-read shows the block settled to a failure leaves no note (and no card)", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		// someone else settled it as failed: same status, same attempt, but Shuffle's outcome recorded and a new error
		answer(
			"r1",
			offered({
				can_check_shuffle: false,
				error: "Shuffle's record shows the run failed",
				data: { may_have_run: true, shuffle_outcome: { checked_by: "bo", checked_at: "2026-11-25T09:40:00+00:00", shuffle_status: "FAILURE" } }
			})
		)
		api.checkShuffleOutcome.mockRejectedValueOnce(refusal(409, { success: false, message: OUTCOME_ALREADY_SETTLED }))
		await b.checkShuffle("s1")
		await settle()
		expect(ui.message.warning).toHaveBeenCalledWith(OUTCOME_ALREADY_SETTLED)
		expect(rowOf(b, "s1")?.status).toBe("error")
		expect(b.shuffleCheckNote("s1")).toBeNull()
		const row = rowOf(b, "s1")
		if (!row) throw new Error("s1 missing")
		expect(recoveryCardView(row, { risk: "write", runStatus: "completed", hasCheckNote: b.shuffleCheckNote("s1") !== null }).show).toBe(false)
	})

	it("a note also disappears when the block's error text changes at the same attempt", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		api.checkShuffleOutcome.mockRejectedValueOnce(refusal(409, { success: false, message: OUTCOME_BUSY }))
		answer("r1", offered())
		await b.checkShuffle("s1")
		await settle()
		expect(b.shuffleCheckNote("s1")?.text).toBe(OUTCOME_BUSY)
		answer("r1", offered({ error: "something else" }))
		b.refreshRun()
		await settle()
		expect(b.shuffleCheckNote("s1")).toBeNull()
	})

	it("an unchanged answer that drops the flag (record final, partly done) keeps its note and the card without the button", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		const text = "Shuffle's run ended with only some of it done; check in Shuffle what it did"
		api.checkShuffleOutcome.mockResolvedValueOnce({
			data: {
				...offered({
					can_check_shuffle: false,
					data: {
						may_have_run: true,
						timed_out: true,
						shuffle_checked: { final: true, shuffle_status: "FAILURE", checked_by: "ana", checked_at: "2026-11-25T09:41:00+00:00" }
					}
				}),
				shuffle_outcome: "unchanged",
				message: text
			}
		})
		await b.checkShuffle("s1")
		await settle()
		expect(ui.message.info).toHaveBeenCalledWith(text)
		expect(b.shuffleCheckNote("s1")).toMatchObject({ text, tone: "info" })
		const row = rowOf(b, "s1")
		if (!row) throw new Error("s1 missing")
		expect(row.can_check_shuffle).toBe(false)
		const v = recoveryCardView(row, { risk: "write", runStatus: "completed", hasCheckNote: true })
		expect(v.show).toBe(true)
		expect(v.checkShuffle).toBe(false)
		expect(v.detail).toBe(SHUFFLE_CHECK_UNAVAILABLE)
		expect(shuffleCheckedRecord(row.data)?.shuffleStatus).toBe("FAILURE")
	})

	it("an inner sub-playbook id is sent as it is", async () => {
		const b = await makeBuilder()
		answer("r1", run("r1", "completed", [nr("sp/x", "shuffle_workflow_write", "error", { data: { may_have_run: true }, can_check_shuffle: true })]))
		await b.openRun("r1")
		await settle()
		api.checkShuffleOutcome.mockResolvedValueOnce({
			data: { ...run("r1", "completed", [nr("sp/x", "shuffle_workflow_write", "error", { can_check_shuffle: true })]), shuffle_outcome: "unchanged", message: CANT_TELL_YET }
		})
		await b.checkShuffle("sp/x")
		expect(api.checkShuffleOutcome).toHaveBeenCalledWith("r1", "sp/x")
	})
})

describe("check in Shuffle: Shuffle couldn't confirm the org's sub-organizations (SB-14D)", () => {
	it("a 502 carrying ORG_FAMILY_UNKNOWN is a warning in the server's words, never an error", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		api.checkShuffleOutcome.mockRejectedValueOnce(refusal(502, { success: false, message: ORG_FAMILY_UNKNOWN }))
		await b.checkShuffle("s1")
		await settle()
		expect(ui.message.warning).toHaveBeenCalledWith(ORG_FAMILY_UNKNOWN)
		expect(ui.message.error).not.toHaveBeenCalled()
		expect(b.shuffleCheckNote("s1")).toMatchObject({ text: ORG_FAMILY_UNKNOWN, tone: "warning" })
	})

	it("any other 502 stays an error", async () => {
		const b = await makeBuilder()
		await openOffered(b)
		api.checkShuffleOutcome.mockRejectedValueOnce(refusal(502, { success: false, message: "Shuffle request failed" }))
		await b.checkShuffle("s1")
		await settle()
		expect(ui.message.error).toHaveBeenCalledWith("Shuffle request failed")
		expect(ui.message.warning).not.toHaveBeenCalled()
	})
})
