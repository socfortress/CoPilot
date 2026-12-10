/**
 * RB-28D, the review's controls: once the open run can no longer be read by this analyst (its read answered 404), the
 * canvas card of a block awaiting a person offers its last result ("View results"), never "Review approval", "Answer"
 * or "Check or skip", which would open a pane whose decision card is gone; and the Data pane's Shuffle run summary
 * offers no link to a recovery card and no Check in Shuffle hint. A readable run keeps today's buttons.
 */
import type { PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { cardAction } from "../blockView"
import DataPanel from "../DataPanel.vue"
import PlaybookNode from "../PlaybookNode.vue"
import { RUN_UNAVAILABLE_TEXT } from "../runState"
import ShuffleRunSummary from "../ShuffleRunSummary.vue"
import { RUN_WAITING_INPUT, WAITING_INPUT_HINT, WAITING_INPUT_HINT_NO_CHECK, WAITING_INPUT_SUMMARY } from "../shuffleWaiting"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({
		name: "Handle",
		props: { type: String, position: String, id: String, style: [String, Object] },
		setup: props => () => h("span", { class: "handle-stub", "data-type": props.type, "data-position": props.position, "data-id": props.id })
	}),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({ name: "DebuggerPanel", setup: () => () => h("div", { class: "dbg-stub" }) })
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

const NOTICE = { runId: "r1", lines: ["Run not found", RUN_UNAVAILABLE_TEXT] }

const ACTION: PlaybookNodeType = {
	type: "copilot_action",
	label: "CoPilot Action",
	category: "response",
	description: "Run a CoPilot Action",
	icon: "carbon:play-filled-alt",
	inputs: [{ name: "hostname", label: "Host", kind: "entity", entity_type: "host", required: true }],
	required_scopes: [],
	output_kind: "result",
	risk: "change"
}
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
const WAITING_DATA = { may_have_run: true, execution_id: "e-1", steps: [{ label: "Ask", status: "WAITING" }], shuffle_waiting: true }

function run(status: PlaybookNodeRun["status"], extra: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "n1", node_type: ACTION.type, status, summary: "", ...extra }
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

describe("cardAction for a gone run (pure)", () => {
	it("a block awaiting a person offers 'View results' once the run is gone", () => {
		for (const r of [run("awaiting_approval"), run("awaiting_prompt"), waitingRun()]) {
			expect(cardAction(r)?.kind).not.toBe("results")
			expect(cardAction(r, { runGone: true })).toEqual({ kind: "results", label: "View results", icon: "carbon:arrow-right", tone: "primary", pane: "right" })
		}
	})

	it("pending and running blocks still have no button, and a finished one is unchanged", () => {
		expect(cardAction(run("pending"), { runGone: true })).toBeNull()
		expect(cardAction(run("running"), { runGone: true })).toBeNull()
		expect(cardAction(null, { runGone: true })).toBeNull()
		expect(cardAction(run("ok"), { runGone: true })).toEqual(cardAction(run("ok")))
	})
})

function card(result: PlaybookNodeRun, provide: Record<string, unknown> | null) {
	return mount(PlaybookNode, {
		props: { id: "n1", data: { def: ACTION, bindings: { hostname: { entity: "host" } }, result }, entities: { host: "ws-01" }, zoom: 1 },
		global: provide ? { provide: { [BuilderKey]: provide } } : {}
	})
}

describe("the canvas card while the run is gone", () => {
	it("awaiting approval: 'View results' (the Data pane), never 'Review approval'", async () => {
		const w = card(run("awaiting_approval"), { runUnavailableNotice: ref(NOTICE) })
		expect(w.find("[data-test=pb-act-review]").exists()).toBe(false)
		const btn = w.get("[data-test=pb-act-results]")
		expect(btn.text()).toBe("View results")
		expect(btn.classes()).not.toContain("pb-act-warning")
		await btn.trigger("click")
		expect(w.emitted("view-results")).toEqual([["n1"]])
		expect(w.emitted("open-config")).toBeUndefined()
	})

	it("awaiting an answer: 'View results', never 'Answer'", () => {
		const w = card(run("awaiting_prompt"), { runUnavailableNotice: ref(NOTICE) })
		expect(w.find("[data-test=pb-act-answer]").exists()).toBe(false)
		expect(w.find("[data-test=pb-act-results]").exists()).toBe(true)
	})

	it("a readable run, a cleared notice, or a card outside the builder keeps 'Review approval'", () => {
		expect(card(run("awaiting_approval"), { runUnavailableNotice: ref(null) }).find("[data-test=pb-act-review]").exists()).toBe(true)
		expect(card(run("awaiting_approval"), {}).find("[data-test=pb-act-review]").exists()).toBe(true)
		expect(card(run("awaiting_approval"), null).find("[data-test=pb-act-review]").exists()).toBe(true)
	})

	it("follows the notice live: set, the button changes; cleared, it comes back", async () => {
		const notice = ref<typeof NOTICE | null>(null)
		const w = card(run("awaiting_approval"), { runUnavailableNotice: notice })
		expect(w.find("[data-test=pb-act-review]").exists()).toBe(true)
		notice.value = NOTICE
		await flushPromises()
		expect(w.find("[data-test=pb-act-review]").exists()).toBe(false)
		expect(w.find("[data-test=pb-act-results]").exists()).toBe(true)
		notice.value = null
		await flushPromises()
		expect(w.find("[data-test=pb-act-review]").exists()).toBe(true)
	})
})

describe("shuffleRunSummary: the recovery link", () => {
	it("is shown by default, and not when the block cannot be recovered from here", () => {
		expect(mount(ShuffleRunSummary, { props: { data: WAITING_DATA, status: "interrupted", canCheck: true } }).find("[data-test=shuffle-go-recovery]").exists()).toBe(true)
		const w = mount(ShuffleRunSummary, { props: { data: WAITING_DATA, status: "interrupted", canCheck: true, recoverable: false } })
		expect(w.find("[data-test=shuffle-waiting]").exists()).toBe(true)
		expect(w.find("[data-test=shuffle-go-recovery]").exists()).toBe(false)
	})
})

function dataPanel(result: PlaybookNodeRun, over: Record<string, unknown> = {}) {
	const ctx = {
		nodes: ref([{ id: "w1", data: { def: WRITE_DEF, bindings: {}, result, name: "shuffle_1", foreach: null } }]),
		selectedId: ref<string | null>("w1"),
		runOrderIds: ref(["w1"]),
		nodeLabels: ref({ w1: "shuffle_1" }),
		ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false), reveal: vi.fn() },
		dataTab: ref<"results" | "logs" | "debugger">("results"),
		dataPinnedId: ref<string | null>(null),
		selectRecoveryBlock: vi.fn(),
		...over
	}
	return mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

describe("the Data pane's Shuffle run summary while the run is gone", () => {
	it("no link to the recovery card and no Check in Shuffle hint; still says it waits in Shuffle", async () => {
		const live = dataPanel(waitingRun())
		await flushPromises()
		expect(live.find("[data-test=shuffle-go-recovery]").exists()).toBe(true)
		expect(live.get("[data-test=shuffle-waiting] .rb-shuffle-run-hint").text()).toBe(WAITING_INPUT_HINT)
		live.unmount()

		const gone = dataPanel(waitingRun(), { runUnavailableNotice: ref(NOTICE) })
		await flushPromises()
		expect(gone.find("[data-test=shuffle-waiting]").exists()).toBe(true)
		expect(gone.find("[data-test=shuffle-go-recovery]").exists()).toBe(false)
		expect(gone.get("[data-test=shuffle-waiting] .rb-shuffle-run-hint").text()).toBe(WAITING_INPUT_HINT_NO_CHECK)
		gone.unmount()
	})
})
