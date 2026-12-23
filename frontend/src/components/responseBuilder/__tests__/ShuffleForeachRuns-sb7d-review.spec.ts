/**
 * SB-7D review: an ok item's result is shown (and a result the server cut says where the whole one is), "Copy datapath"
 * inside it names the block's real path (<block>:runs.<index>.result.<key>), a "Not sent" item's reason reads muted
 * like its pill, a current item's execution id copies, earlier attempts read "First run" / "Re-run attempt N", the
 * Data pane mounts the panel for a Shuffle block only (one panel per selected block), and the recovery card of an
 * interrupted for-each Shuffle read warns that a Re-run counts against the run's 10 Shuffle app runs.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DataPanel from "../DataPanel.vue"
import RecoveryCard from "../RecoveryCard.vue"
import { recoveryCardView } from "../runRecovery"
import { attemptLabel, isRunCapError, RERUN_BUDGET_NOTE, RUN_CAP_REACHED, shuffleForeachView } from "../shuffleForeach"
import ShuffleForeachRuns from "../ShuffleForeachRuns.vue"
import { parseServerIssues } from "../validationIssues"

const copy = vi.fn(async (_text: string) => {})
vi.mock("@vueuse/core", async importOriginal => ({
	...(await importOriginal<typeof import("@vueuse/core")>()),
	useClipboard: () => ({ copy, copied: { value: false }, isSupported: { value: true }, text: { value: "" } })
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("../ResultViewer.vue", () => ({
	// the viewer's stand-in draws what the pane puts above the result's Summary (its `summary-top` slot), then the result
	default: defineComponent({
		name: "ResultViewer",
		props: { result: Object, nodeId: String, label: String },
		setup: (_, { slots }) => () => h("div", { class: "rv-stub" }, [slots["summary-top"]?.(), "result"])
	})
}))
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({ name: "DebuggerPanel", props: { variant: String }, setup: () => () => h("div", { class: "dbg-stub" }) })
}))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
function stubBrowser() {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
}
beforeEach(() => {
	copy.mockClear()
	stubBrowser()
})
afterEach(() => vi.unstubAllGlobals())

const STOPPED = "Not sent: the block stopped before this item"

function row(index: number, over: Record<string, unknown> = {}): Record<string, unknown> {
	return { index, item: `host-${index}`, status: "ok", execution_id: `EXEC-${index}`, result: { verdict: `v${index}` }, error: null, ...over }
}

function render(data: unknown, label = "") {
	return mount(ShuffleForeachRuns, { props: { data, label }, attachTo: document.body })
}

describe("shuffleForeachRuns: results, datapaths and copies (SB-7D review)", () => {
	it("shows an ok item's result, none on an error row, and says where a cut result is whole", () => {
		const w = render({ runs: [row(0), row(1, { result_truncated: true }), row(2, { status: "error", result: null, error: "boom" })] })
		const rows = w.findAll(".rb-sfe-row")
		expect(rows[0].find(".rb-sfe-result").text()).toContain("v0")
		expect(rows[1].find(".rb-sfe-result").text()).toContain("v1")
		expect(rows[2].find(".rb-sfe-result").exists()).toBe(false)
		expect(rows[0].text()).not.toContain("first 16 KB")
		expect(rows[1].text()).toContain("CoPilot kept the first 16 KB of this result; the whole output is in items.1")
		w.unmount()
	})

	it("copies an item result's datapath with the block's name and the row's path", async () => {
		const w = render({ runs: [row(0), row(1, { result: { verdict: { score: 7 } } })] }, "Shuffle lookup")
		const hit = w
			.findAll(".rb-sfe-row")[1]
			.findAll("[data-path]")
			.find(r => r.attributes("data-path") === JSON.stringify(["verdict"]))
		expect(hit).toBeTruthy()
		await hit?.findAll("button").find(b => b.text() === "Copy datapath")?.trigger("click")
		await flushPromises()
		expect(copy).toHaveBeenLastCalledWith("Shuffle lookup:runs.1.result.verdict")
		w.unmount()
	})

	it("reads a Not sent item's reason muted like its pill, an error's in the error tone", () => {
		const w = render({ runs: [row(0, { status: "error", result: null, error: "boom" }), row(1, { status: "not_sent", execution_id: null, result: null, error: STOPPED })] })
		const [err, notSent] = w.findAll(".rb-sfe-error")
		expect(err.classes()).toContain("tone-error")
		expect(notSent.classes()).toContain("tone-muted")
		expect(notSent.text()).toBe(STOPPED)
		w.unmount()
	})

	it("copies a current item's execution id", async () => {
		const writeText = vi.fn(async () => {})
		vi.stubGlobal("navigator", { clipboard: { writeText } })
		const w = render({ runs: [row(0), row(1)] })
		await w.findAll(".rb-sfe-row")[1].find("button.rb-sfe-copy").trigger("click")
		await flushPromises()
		expect(writeText).toHaveBeenCalledWith("EXEC-1")
		expect(w.findAll(".rb-sfe-row")[1].text()).toContain("copied")
		w.unmount()
	})

	it("labels earlier attempts as the builder does: First run, then Re-run attempt N", async () => {
		const w = render({
			runs: [row(0)],
			previous_shuffle_item_runs: [
				{ item: 0, attempt: 0, execution_id: "OLD-0" },
				{ item: 0, attempt: 2, execution_id: "OLD-2" }
			]
		})
		await w.find(".rb-sfe-toggle").trigger("click")
		const items = w.findAll(".rb-sfe-previous li")
		expect(items[0].text().replace(/\s+/g, " ")).toContain("First run · Item 1 · execution OLD-0")
		expect(items[1].text().replace(/\s+/g, " ")).toContain("Re-run attempt 2 · Item 1 · execution OLD-2")
		expect(items[0].find("button").attributes("aria-label")).toBe("Copy the execution id of First run, item 1")
		expect(w.text()).not.toContain("Attempt 0")
		w.unmount()
		expect(attemptLabel(0)).toBe("First run")
		expect(attemptLabel(3)).toBe("Re-run attempt 3")
	})

	it("reads the run cap by its prefix and wording, not only the exact sentence", () => {
		expect(isRunCapError(RUN_CAP_REACHED)).toBe(true)
		expect(isRunCapError("Not sent: a run may make at most 12 Shuffle app runs")).toBe(true)
		expect(isRunCapError(STOPPED)).toBe(false)
		expect(isRunCapError(null)).toBe(false)
		const capped = (i: number) => row(i, { status: "not_sent", execution_id: null, result: null, error: "Not sent: a run may make at most 12 Shuffle app runs" })
		expect(shuffleForeachView({ runs: [capped(0), capped(1)] })?.allRunCapped).toBe(true)
	})
})

describe("dataPanel mounts the per-item panel for a Shuffle block only (SB-7D review)", () => {
	const data: Record<string, unknown> = { count: 1, ok: 1, failed: 0, not_sent: 0, runs: [row(0)] }
	function node(id: string, type: string, label: string) {
		return { id, data: { def: { type, label }, result: { status: "ok", summary: "", data } } }
	}
	function ctx(selected: string) {
		return {
			nodes: ref([node("s1", "shuffle_action_read", "Shuffle lookup"), node("s2", "shuffle_workflow_read", "Other lookup"), node("e1", "event_search", "Event search")]),
			selectedId: ref<string | null>(selected),
			runOrderIds: ref(["s1", "s2", "e1"]),
			nodeLabels: ref({}),
			ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false) },
			dataTab: ref<"results" | "logs" | "debugger">("results"),
			dataPinnedId: ref<string | null>(null),
			// the Data pane shows a block's results in Run
			mode: ref<"build" | "run">("run"),
			setMode: vi.fn(),
			inspectorTab: ref<"block" | "playbook">("block")
		}
	}

	it("lists a Shuffle read block's item rows", async () => {
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: ctx("s1") } } })
		await flushPromises()
		expect(w.findAll(".rb-sfe-row")).toHaveLength(1)
		expect(w.find(".rb-sfe-item").text()).toBe("host-0")
		w.unmount()
	})

	it("renders no item rows for another block with the same data", async () => {
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: ctx("e1") } } })
		await flushPromises()
		expect(w.find(".rb-sfe").exists()).toBe(false)
		expect(w.find(".rv-stub").exists()).toBe(true)
		w.unmount()
	})

	it("starts the next block's panel fresh (Earlier attempts closed again)", async () => {
		const c = ctx("s1")
		const withPrev = { ...data, previous_shuffle_item_runs: [{ item: 0, attempt: 0, execution_id: "OLD-0" }] }
		for (const n of c.nodes.value) n.data.result.data = withPrev
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: c } } })
		await flushPromises()
		await w.find(".rb-sfe-toggle").trigger("click")
		expect(w.find(".rb-sfe-toggle").attributes("aria-expanded")).toBe("true")
		c.selectedId.value = "s2"
		await flushPromises()
		expect(w.find(".rb-sfe-toggle").attributes("aria-expanded")).toBe("false")
		w.unmount()
	})
})

describe("the SB-7 issue codes keep the server's text (SB-7D review)", () => {
	it("parses each one with its message, severity and block as the server sent them", () => {
		const sent = [
			{ code: "shuffle_foreach_too_many_items", message: "server says: at most 10 items", severity: "error", node_id: "s1", input: null },
			{ code: "shuffle_foreach_items_capped", message: "server says: the list may be cut", severity: "warning", node_id: "s1", input: null },
			{ code: "shuffle_foreach_run_budget", message: "server says: over the run's 10 app runs", severity: "error", node_id: "s2", input: null }
		]
		expect(parseServerIssues(sent)).toEqual(sent)
	})
})

describe("recovery card: a Re-run of an interrupted for-each Shuffle read (SB-7D review)", () => {
	function interrupted(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
		return {
			node_id: "s1",
			node_type: "shuffle_action_read",
			status: "interrupted",
			summary: "",
			data: { shuffle_item_runs: [{ item: 0, execution_id: "E-0" }], restarted: true },
			can_settle: true,
			settle_outcomes: ["rerun", "skip"],
			...over
		}
	}

	it("warns that a Re-run counts against the run's 10 Shuffle app runs whenever Re-run is offered", () => {
		const w = mount(RecoveryCard, { props: { nodeId: "s1", result: interrupted(), risk: "read" }, global: { provide: { [BuilderKey]: {} } } })
		expect(w.find("[data-test=rerun-budget]").text()).toBe(RERUN_BUDGET_NOTE)
		expect(RERUN_BUDGET_NOTE).toContain("Launch the playbook again")
		expect(w.findAll("button").some(b => b.text().includes("Re-run"))).toBe(true)
		w.unmount()
	})

	it("says nothing of it without a Re-run, or for a single Shuffle block", () => {
		expect(recoveryCardView(interrupted({ settle_outcomes: ["skip"] }), { risk: "read" }).rerunBudget).toBe("")
		expect(recoveryCardView(interrupted({ node_type: "shuffle_action_write", data: { restarted: true } }), { risk: "write" }).rerunBudget).toBe("")
	})
})
