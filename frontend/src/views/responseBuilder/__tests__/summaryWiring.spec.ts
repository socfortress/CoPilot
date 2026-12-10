/**
 * CF-5, the builder's own wiring of "Post summary" (createBuilder, not only the pure helpers): a post's answer
 * and a 409 that names who posted both switch the open run to "Summary posted by X at T" at once; a 409 that the
 * run isn't final shows its message and changes nothing; a reply that lands after another run was opened never
 * marks that run; and a reopened run whose status records a post reads as posted (as after a reload or in
 * another session). Posting always goes through the confirmation first.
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

const POSTED_AT = "2026-11-24T10:00:00.000Z"

async function openCompleted(b: Builder, id = "r1", over: Partial<PlaybookRunStatusResponse> = {}) {
	answer(id, run(id, "completed", [after("ok")], { alert_id: 17, customer_code: "00001", ...over }))
	await b.openRun(id)
	await settle()
}

describe("post summary wiring (CF-5)", () => {
	it("offers the post for a completed run with an alert, only through the confirmation", async () => {
		const b = await makeBuilder()
		await openCompleted(b)
		expect(b.summaryButton.value).toBe("ready")
		expect(b.summaryButtonLabel.value).toBe("Post summary")
		b.postSummary()
		expect(ui.dialog.warning).toHaveBeenCalledTimes(1)
		expect(api.postSummary).not.toHaveBeenCalled()
		const opts = ui.dialog.warning.mock.calls[0][0]
		expect(opts.content).toContain("alert #17")
		api.postSummary.mockResolvedValue({ data: { success: true, message: "Summary posted to alert #17", summary_posted: { by: "ana", at: POSTED_AT } } })
		opts.onPositiveClick()
		await settle()
		expect(api.postSummary).toHaveBeenCalledTimes(1)
		expect(api.postSummary).toHaveBeenCalledWith("r1")
	})

	it("a successful post switches the button to who posted it and when, at once", async () => {
		const b = await makeBuilder()
		await openCompleted(b)
		api.postSummary.mockResolvedValue({ data: { success: true, message: "Summary posted to alert #17", summary_posted: { by: "ana", at: POSTED_AT } } })
		await b.submitSummary()
		await settle()
		expect(b.summaryButton.value).toBe("posted")
		expect(b.runStatus.value?.summary_posted).toEqual({ by: "ana", at: POSTED_AT })
		expect(b.summaryButtonLabel.value).toMatch(/^Summary posted by ana at \d{4}-\d\d-\d\d \d\d:\d\d:00$/) // DE-9: no milliseconds
		expect(b.summaryPostedHint.value).toBe(`Posted to alert #17 by ana at ${POSTED_AT}`)
		expect(ui.message.success).toHaveBeenCalledWith("Summary posted to alert #17")
		expect(b.postingSummary.value).toBe(false)
		// No second post can be offered for this run.
		ui.dialog.warning.mockReset()
		b.postSummary()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
	})

	it("a 409 already-posted names who posted it, shows its message as text and marks the run posted", async () => {
		const b = await makeBuilder()
		await openCompleted(b)
		const text = "This run's summary was already posted to its alert."
		api.postSummary.mockRejectedValue(
			refusal(409, { success: false, message: text, code: "summary_already_posted", summary_posted: { by: "bob", at: POSTED_AT } })
		)
		await b.submitSummary()
		await settle()
		expect(ui.message.error).toHaveBeenCalledWith(text)
		expect(b.summaryButton.value).toBe("posted")
		expect(b.summaryButtonLabel.value).toContain("Summary posted by bob at ")
	})

	it("a 409 not-final shows its message and leaves the run as it was", async () => {
		const b = await makeBuilder()
		await openCompleted(b)
		const text = "The run hasn't finished: post its summary once every block has settled."
		api.postSummary.mockRejectedValue(refusal(409, { success: false, message: text, code: "summary_not_final" }))
		await b.submitSummary()
		await settle()
		expect(ui.message.error).toHaveBeenCalledWith(text)
		expect(b.summaryButton.value).toBe("ready")
		expect(b.runStatus.value?.summary_posted ?? null).toBeNull()
		expect(b.postingSummary.value).toBe(false)
	})

	it("a 409 whose body is not a posted record changes nothing", async () => {
		const b = await makeBuilder()
		await openCompleted(b)
		api.postSummary.mockRejectedValue(refusal(409, { success: false, message: "nope", code: "summary_already_posted", summary_posted: { by: 7 } }))
		await b.submitSummary()
		await settle()
		expect(b.summaryButton.value).toBe("ready")
		expect(ui.message.error).toHaveBeenCalledWith("nope")
	})

	it("a reply that lands after another run was opened never marks that run", async () => {
		const b = await makeBuilder()
		await openCompleted(b, "r1")
		const late = deferred<{ data: Record<string, unknown> }>()
		api.postSummary.mockReturnValue(late.promise)
		const posting = b.submitSummary()
		await settle()
		await openCompleted(b, "r2")
		expect(b.runId.value).toBe("r2")
		late.resolve({ data: { success: true, message: "Summary posted to alert #17", summary_posted: { by: "ana", at: POSTED_AT } } })
		await posting
		await settle()
		expect(b.runStatus.value?.run_id).toBe("r2")
		expect(b.runStatus.value?.summary_posted ?? null).toBeNull()
		expect(b.summaryButton.value).toBe("ready")
	})

	it("a late 409 already-posted for a run no longer open never marks the open one", async () => {
		const b = await makeBuilder()
		await openCompleted(b, "r1")
		const late = deferred<{ data: Record<string, unknown> }>()
		api.postSummary.mockReturnValue(late.promise)
		const posting = b.submitSummary()
		await settle()
		await openCompleted(b, "r2")
		late.reject(refusal(409, { success: false, message: "already", code: "summary_already_posted", summary_posted: { by: "bob", at: POSTED_AT } }))
		await posting
		await settle()
		expect(b.runStatus.value?.run_id).toBe("r2")
		expect(b.summaryButton.value).toBe("ready")
	})

	it("a reopened run whose status records a post reads as posted (a reload, another session)", async () => {
		const b = await makeBuilder()
		await openCompleted(b, "r9", { summary_posted: { by: "carol", at: POSTED_AT } })
		expect(b.summaryButton.value).toBe("posted")
		expect(b.summaryButtonLabel.value).toContain("Summary posted by carol at ")
		b.postSummary()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
	})

	it("offers nothing while a change still awaits a decision", async () => {
		const b = await makeBuilder()
		answer("r3", run("r3", "awaiting_approval", [q1("awaiting_approval", { can_decide: true })], { alert_id: 17, customer_code: "00001" }))
		await b.openRun("r3")
		await settle()
		expect(b.summaryButton.value).toBe("hidden")
		b.postSummary()
		expect(ui.dialog.warning).not.toHaveBeenCalled()
		expect(api.postSummary).not.toHaveBeenCalled()
	})
})
