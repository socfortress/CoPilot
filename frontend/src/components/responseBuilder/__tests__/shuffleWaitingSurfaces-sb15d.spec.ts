/**
 * SB-15D, the review's surfaces: a Shuffle block waiting for a User Input answer (or a read stopped at one) reads the
 * same on the Data pane's header as in its run summary, and the summary receives the block's status and whether Check
 * in Shuffle is offered from the Data pane; the summary's "Go to its recovery card" opens the Build pane's card; the
 * canvas card's chip and button (never "Interrupted — may have run" or "View results", which opens a pane with neither
 * Check in Shuffle nor Skip); the End card and End block of a run that only waits; the banner's icon; and the Skip
 * confirmation that says the Shuffle run can still go on.
 */
import type { PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider } from "naive-ui"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { cardAction } from "../blockView"
import BuildPane from "../BuildPane.vue"
import DataPanel from "../DataPanel.vue"
import { runOutcomeText } from "../graphView"
import PlaybookNode from "../PlaybookNode.vue"
import { interruptedBanner, settleConfirm } from "../runRecovery"
import RunRecoveryBanner from "../RunRecoveryBanner.vue"
import {
	RUN_WAITING_INPUT,
	RUN_WAITING_INPUT_READ,
	WAITING_CARD_ACTION,
	WAITING_CARD_ACTION_NO_CHECK,
	WAITING_GO_TO_CARD,
	WAITING_INPUT_HINT,
	WAITING_INPUT_HINT_NO_CHECK,
	WAITING_INPUT_SUMMARY,
	WAITING_INPUT_VIEW,
	WAITING_SKIP_CONFIRM
} from "../shuffleWaiting"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({
		name: "Handle",
		props: { type: String, position: String, id: String, style: [String, Object] },
		setup: props => () => h("span", { class: "handle-stub", "data-type": props.type, "data-position": props.position, "data-id": props.id })
	}),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({ name: "DebuggerPanel", setup: () => () => h("div", { class: "dbg-stub" }) })
}))
vi.mock("../AppsBrowser.vue", () => ({ default: defineComponent({ name: "AppsBrowser", setup: () => () => h("div", { class: "apps-stub" }) }) }))
vi.mock("../BlockConfig.vue", () => ({ default: defineComponent({ name: "BlockConfig", setup: () => () => h("div", { class: "cfg-stub" }) }) }))
vi.mock("../RunInputsPanel.vue", () => ({
	default: defineComponent({ name: "RunInputsPanel", setup: () => () => h("div", { class: "ri-stub" }, "run inputs") })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

const WAITING_DATA = { may_have_run: true, execution_id: "e-1", steps: [{ label: "Ask", status: "WAITING" }], shuffle_waiting: true }
const STOPPED_DATA = { execution_id: "e-2", steps: [], shuffle_stopped_at_input: true, abort_requested: true }

const WRITE_DEF: PlaybookNodeType = {
	type: "shuffle_workflow_write",
	label: "Run a Shuffle workflow (write)",
	category: "response",
	description: "Run a Shuffle workflow that writes",
	icon: "carbon:flow-connection",
	inputs: [],
	required_scopes: [],
	output_kind: "result",
	risk: "write"
}

function waitingRun(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "w1",
		node_type: "shuffle_workflow_write",
		status: "interrupted",
		summary: WAITING_INPUT_SUMMARY,
		error: RUN_WAITING_INPUT,
		data: WAITING_DATA,
		can_settle: true,
		settle_outcomes: ["skip"],
		can_check_shuffle: true,
		...over
	}
}
function stoppedRun(): PlaybookNodeRun {
	return { node_id: "w1", node_type: "shuffle_workflow_read", status: "error", summary: "", error: RUN_WAITING_INPUT_READ, data: STOPPED_DATA }
}

function dataPanel(result: PlaybookNodeRun, over: Record<string, unknown> = {}) {
	const type = result.node_type
	const ctx = {
		nodes: ref([{ id: "w1", data: { def: { ...WRITE_DEF, type }, bindings: {}, result, name: "shuffle_1", foreach: null } }]),
		selectedId: ref<string | null>("w1"),
		runOrderIds: ref(["w1"]),
		nodeLabels: ref({ w1: "shuffle_1" }),
		ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false), reveal: vi.fn() },
		dataTab: ref<"results" | "logs" | "debugger">("results"),
		dataPinnedId: ref<string | null>(null),
		selectRecoveryBlock: vi.fn(),
		...over
	}
	return { ctx, w: mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body }) }
}

describe("the Data pane (SB-15D)", () => {
	it("a waiting write: the header reads the waiting word with its icon in the warning tone, never 'interrupted'", async () => {
		const { w } = dataPanel(waitingRun())
		await flushPromises()
		const head = w.get("[data-testid=rb-data-status]")
		expect(head.text()).toBe(WAITING_INPUT_VIEW.word)
		expect(head.classes()).toContain("tone-warning")
		expect(head.classes()).not.toContain("st-interrupted")
		expect(head.find(".icon-stub").attributes("data-icon")).toBe(WAITING_INPUT_VIEW.icon)
		w.unmount()
	})

	it("passes the status and Check in Shuffle to the run summary: the hint names the check", async () => {
		const { w } = dataPanel(waitingRun())
		await flushPromises()
		const summary = w.get("[data-test=shuffle-waiting]")
		expect(summary.text()).toContain(WAITING_INPUT_HINT)
		w.unmount()
		const no = dataPanel(waitingRun({ can_check_shuffle: false })).w
		await flushPromises()
		const hint = no.get("[data-test=shuffle-waiting] .rb-shuffle-run-hint")
		expect(hint.text()).toBe(WAITING_INPUT_HINT_NO_CHECK)
		no.unmount()
	})

	it("'Go to its recovery card' selects the block and shows the Build pane (selectRecoveryBlock)", async () => {
		const { ctx, w } = dataPanel(waitingRun())
		await flushPromises()
		const go = w.get("[data-test=shuffle-go-recovery]")
		expect(go.text()).toBe(WAITING_GO_TO_CARD)
		await go.trigger("click")
		expect(ctx.selectRecoveryBlock).toHaveBeenCalledWith("w1")
		w.unmount()
	})

	it("an older context without selectRecoveryBlock still shows the Build pane", async () => {
		const { ctx, w } = dataPanel(waitingRun(), { selectRecoveryBlock: undefined })
		await flushPromises()
		await w.get("[data-test=shuffle-go-recovery]").trigger("click")
		expect(ctx.ws.reveal).toHaveBeenCalledWith("left")
		w.unmount()
	})

	it("a read stopped at User Input: the header reads 'Stopped at User Input' (warning), never a red 'Error'", async () => {
		const { w } = dataPanel(stoppedRun())
		await flushPromises()
		const head = w.get("[data-testid=rb-data-status]")
		expect(head.text()).toBe("Stopped at User Input")
		expect(head.classes()).toContain("tone-warning")
		expect(head.classes()).not.toContain("st-error")
		// the status prop reached the summary: its stopped pill shows, with no waiting hint and no recovery link
		expect(w.find("[data-test=shuffle-stopped-at-input]").exists()).toBe(true)
		expect(w.find("[data-test=shuffle-waiting]").exists()).toBe(false)
		expect(w.find("[data-test=shuffle-go-recovery]").exists()).toBe(false)
		w.unmount()
	})

	it("any other result keeps its plain header word", async () => {
		const { w } = dataPanel(waitingRun({ status: "error", data: { execution_id: "e-3", steps: [] }, error: "boom" }))
		await flushPromises()
		const head = w.get("[data-testid=rb-data-status]")
		expect(head.text()).toBe("Error")
		// DE-9: the shared status chip: the error tone, an icon beside the word (never a colour alone)
		expect(head.classes()).toContain("tone-error")
		expect(head.find(".icon-stub").exists()).toBe(true)
		w.unmount()
	})
})

function card(result: PlaybookNodeRun) {
	return mount(PlaybookNode, { props: { id: "w1", data: { def: WRITE_DEF, bindings: {}, result }, entities: {}, zoom: 1 } })
}

describe("the canvas card (SB-15D)", () => {
	it("the chip reads the waiting word with its icon, never 'Interrupted — may have run'", () => {
		const w = card(waitingRun())
		expect(w.text()).toContain(WAITING_INPUT_VIEW.word)
		expect(w.text()).not.toContain("Interrupted — may have run")
		expect(w.findAll(".icon-stub").some(i => i.attributes("data-icon") === WAITING_INPUT_VIEW.icon)).toBe(true)
	})

	it("the button is 'Check or skip' and opens the Build pane, never 'View results'", async () => {
		const w = card(waitingRun())
		const btn = w.get("[data-test=pb-act-recover]")
		expect(btn.text()).toBe(WAITING_CARD_ACTION)
		expect(btn.classes()).toContain("pb-act-warning")
		expect(w.find("[data-test=pb-act-results]").exists()).toBe(false)
		await btn.trigger("click")
		expect(w.emitted("open-config")).toEqual([["w1"]])
		expect(w.emitted("view-results")).toBeUndefined()
	})

	it("a read stopped at User Input reads 'Stopped at User Input' on the chip", () => {
		const w = card({ ...stoppedRun(), node_type: "shuffle_workflow_write" })
		expect(w.text()).toContain("Stopped at User Input")
		expect(w.text()).not.toContain("Failed")
	})
})

describe("cardAction (SB-15D)", () => {
	it("a waiting block: 'Check or skip', or 'What to do' without the check, both on the Build pane", () => {
		expect(cardAction(waitingRun())).toEqual({ kind: "recover", label: WAITING_CARD_ACTION, icon: WAITING_INPUT_VIEW.icon, tone: "warning", pane: "left" })
		expect(cardAction(waitingRun({ can_check_shuffle: false }))?.label).toBe(WAITING_CARD_ACTION_NO_CHECK)
	})

	it("an interrupted block that doesn't wait keeps 'View results'", () => {
		expect(cardAction(waitingRun({ data: { may_have_run: true } }))?.kind).toBe("results")
		expect(cardAction(stoppedRun())?.kind).toBe("results")
	})
})

describe("the run's outcome when it only waits (SB-15D)", () => {
	const only = [waitingRun(), { node_id: "a", node_type: "x", status: "ok", summary: "" }]
	const mixed = [...only, { node_id: "b", node_type: "x", status: "interrupted", summary: "", data: { may_have_run: true } }]

	it("runOutcomeText: the End block reads 'Run waiting for a User Input answer in Shuffle' (warning, help icon)", () => {
		expect(runOutcomeText("interrupted", false, 1, 2, only)).toEqual({
			icon: WAITING_INPUT_VIEW.icon,
			tone: "warning",
			text: "Run waiting for a User Input answer in Shuffle"
		})
	})

	it("runOutcomeText: a run with another interrupted block, or a dry run, keeps 'interrupted'", () => {
		expect(runOutcomeText("interrupted", false, 1, 3, mixed).text).toBe("Run interrupted")
		expect(runOutcomeText("interrupted", true, 1, 2, only).text).toBe("Dry run interrupted")
	})

	function buildPane(st: Record<string, unknown>) {
		const c = {
			leftView: ref("end"),
			selectedNode: ref(null),
			selectedId: ref<string | null>("__end__"),
			cat: {},
			addAfterLabel: ref(null),
			addEntry: vi.fn(),
			running: ref(false),
			runProgress: ref<{ done: number; total: number } | null>(null),
			runStatus: ref<Record<string, unknown> | null>(st),
			runId: ref<string | null>("r1"),
			runAlertId: ref<number | null>(null),
			summaryButton: ref("idle"),
			summaryButtonLabel: ref("Post summary"),
			summaryPostedHint: ref(""),
			postingSummary: ref(false),
			postSummary: vi.fn(),
			chips: ref<{ key: string; icon: string; text: string }[]>([]),
			openDebugger: vi.fn()
		}
		// BuildPane asks for naive-ui's message API: give it its provider
		const host = defineComponent({ setup: () => () => h(NMessageProvider, null, { default: () => h(BuildPane) }) })
		return mount(host, { global: { provide: { [BuilderKey]: c } } })
	}

	it("the End card reads the waiting word with its icon, never 'Interrupted'", () => {
		const w = buildPane({ run_id: "r1", status: "interrupted", dry_run: false, ok_count: 1, node_count: 2, nodes: only })
		const st = w.get("[data-testid=rb-end-waiting]")
		expect(st.text()).toBe(`${WAITING_INPUT_VIEW.word} · 1 of 2 succeeded`)
		expect(st.classes()).toContain("st-interrupted")
		expect(st.find(".icon-stub").attributes("data-icon")).toBe(WAITING_INPUT_VIEW.icon)
		expect(w.text()).not.toContain("Interrupted ·")
	})

	it("the End card of a run with another interrupted block still reads 'Interrupted'", () => {
		const w = buildPane({ run_id: "r1", status: "interrupted", dry_run: false, ok_count: 1, node_count: 3, nodes: mixed })
		expect(w.find("[data-testid=rb-end-waiting]").exists()).toBe(false)
		expect(w.text()).toContain("Interrupted · 1 of 3 succeeded")
	})
})

describe("the banner and the Skip confirmation (SB-15D)", () => {
	const label = (id: string) => id

	it("interruptedBanner says when the run only waits", () => {
		const base = {
			status: "interrupted" as const,
			can_resume: false,
			interrupted_by: "timeout",
			needs_settle: ["w1"],
			waiting_for_lock: {},
			still_finishing: [] as string[],
			dry_run: false
		}
		expect(interruptedBanner({ ...base, nodes: [waitingRun()] }, label)?.waiting).toBe(true)
		const mixed = [waitingRun(), { node_id: "b", node_type: "x", status: "interrupted", summary: "" } as PlaybookNodeRun]
		expect(interruptedBanner({ ...base, nodes: mixed }, label)?.waiting).toBe(false)
		expect(interruptedBanner({ ...base, nodes: [] }, label)?.waiting).toBe(false)
	})

	function banner(nodes: PlaybookNodeRun[]) {
		const c = {
			runId: ref("r1"),
			runStatus: ref({ run_id: "r1", status: "interrupted", can_resume: false, needs_settle: ["w1"], nodes }),
			deciding: ref(null),
			resumeRun: vi.fn(),
			refreshRun: vi.fn(),
			selectLogBlock: vi.fn(),
			runBlockLabel: (id: string) => id
		}
		return mount(RunRecoveryBanner, { global: { provide: { [BuilderKey]: c } } })
	}

	it("the banner carries the waiting icon when the run only waits, else the warning icon", () => {
		const w = banner([waitingRun()])
		const head = w.get(".rb-recover-head")
		expect(head.attributes("data-waiting")).toBe("true")
		expect(head.find(".icon-stub").attributes("data-icon")).toBe(WAITING_INPUT_VIEW.icon)
		const other = banner([{ ...waitingRun(), data: { may_have_run: true } }])
		expect(other.get(".rb-recover-head").attributes("data-waiting")).toBeUndefined()
		expect(other.get(".rb-recover-head .icon-stub").attributes("data-icon")).toBe("carbon:warning-alt")
	})

	it("skipping a waiting block says its Shuffle run stays parked and can still go on there", () => {
		const c = settleConfirm({ outcome: "skip", kind: "write", label: "<b>Ask</b>", waiting: true, runInterrupted: true })
		expect(c.title).toBe("Skip “<b>Ask</b>”?")
		expect(c.content).toContain(WAITING_SKIP_CONFIRM)
		expect(c.content).toContain("the rest of that workflow still runs there")
		expect(c.content).not.toContain("It won't run again")
		expect(c.positiveText).toBe("Skip")
		// a block that doesn't wait keeps the plain Skip text
		expect(settleConfirm({ outcome: "skip", kind: "write", label: "x" }).content).toContain("It won't run again")
	})
})
