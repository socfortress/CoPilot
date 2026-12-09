import type { RunSnapshot } from "../runLog"
/**
 * SB-15D in the run timeline, the run log and the Debugger's run tag: a block parked at a User Input step in Shuffle
 * reads "Waiting for User Input in Shuffle" with the server's own text (never "may have run" or "timed out"), a read
 * stopped at one "Stopped at User Input", a block skipped behind a waiting one shows the server's skip text as given,
 * and a run that only waits says so in its final log line and in the Debugger.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DebuggerPanel from "../DebuggerPanel.vue"
import { diffRun } from "../runLog"
import RunTimeline from "../RunTimeline.vue"
import { RUN_WAITING_INPUT, RUN_WAITING_INPUT_READ, WAITING_INPUT_SKIP, WAITING_INPUT_SUMMARY } from "../shuffleWaiting"

vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", { class: "brk" }, String(p.text)) })
}))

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

const WAITING: PlaybookNodeRun = {
	node_id: "w",
	node_type: "shuffle_workflow_write",
	status: "interrupted",
	summary: WAITING_INPUT_SUMMARY,
	error: RUN_WAITING_INPUT,
	data: { may_have_run: true, execution_id: "E-1", steps: [{ label: "Ask", status: "WAITING" }], shuffle_waiting: true },
	started_at: "2026-11-30T10:00:01Z",
	finished_at: "2026-11-30T10:00:03Z"
}
const STOPPED: PlaybookNodeRun = {
	node_id: "r",
	node_type: "shuffle_workflow_read",
	status: "error",
	summary: "",
	error: RUN_WAITING_INPUT_READ,
	data: { execution_id: "E-2", shuffle_stopped_at_input: true, abort_requested: true },
	started_at: "2026-11-30T10:00:01Z",
	finished_at: "2026-11-30T10:00:02Z"
}
const SKIPPED: PlaybookNodeRun = { node_id: "after", node_type: "alert_comment", status: "skipped", summary: WAITING_INPUT_SKIP, finished_at: "2026-11-30T10:00:03Z" }
const OK: PlaybookNodeRun = { node_id: "a", node_type: "format", status: "ok", summary: "done", started_at: "2026-11-30T10:00:00Z", finished_at: "2026-11-30T10:00:01Z" }

function rowOf(w: ReturnType<typeof mount>, id: string) {
	const row = w.findAll(".rb-tl-row").find(r => r.find(".rb-tl-name").text().startsWith(id))
	if (!row) throw new Error(`no row ${id}`)
	return row
}

describe("run timeline (SB-15D)", () => {
	it("a waiting row reads the wait with the server's text, in the warning tone", () => {
		const w = mount(RunTimeline, { props: { nodes: [OK, WAITING, SKIPPED], labels: { a: "a", w: "w", after: "after" } } })
		const row = rowOf(w, "w")
		const note = row.find(".rb-tl-note").text()
		expect(note).toContain("Waiting for User Input in Shuffle")
		expect(note).toContain(RUN_WAITING_INPUT)
		expect(note).not.toContain("may have run")
		expect(note).not.toContain("timed out")
		expect(row.find(".rb-tl-dot").classes()).toContain("tone-warning")
	})

	it("a block skipped behind it shows the server's skip text as given", () => {
		const w = mount(RunTimeline, { props: { nodes: [OK, WAITING, SKIPPED], labels: { a: "a", w: "w", after: "after" } } })
		expect(rowOf(w, "after").find(".rb-tl-note").text()).toContain(WAITING_INPUT_SKIP)
	})

	it("a read stopped at a User Input step reads Stopped at User Input with its text", () => {
		const w = mount(RunTimeline, { props: { nodes: [STOPPED], labels: { r: "r" } } })
		const note = rowOf(w, "r").find(".rb-tl-note").text()
		expect(note).toContain("Stopped at User Input")
		expect(note).toContain(RUN_WAITING_INPUT_READ)
		expect(note).not.toContain("Error")
	})
})

function snap(status: string, nodes: PlaybookNodeRun[]): RunSnapshot {
	return { run_id: "r1", status, dry_run: false, created_at: "2026-11-30T10:00:00Z", completed_at: null, node_count: nodes.length, ok_count: 1, nodes, entities: {}, pollTime: 0 }
}

describe("run log (SB-15D)", () => {
	it("logs the wait with the server's text and a final line naming it", () => {
		const entries = diffRun(null, snap("interrupted", [OK, WAITING, SKIPPED]), { pollTime: 0 })
		const wait = entries.find(e => e.nodeId === "w" && e.event !== "block started")
		expect(wait).toMatchObject({ level: "warn", event: "waiting for User Input in Shuffle", text: RUN_WAITING_INPUT })
		expect(entries.find(e => e.nodeId === "after")).toMatchObject({ event: "skipped", text: WAITING_INPUT_SKIP })
		const final = entries.at(-1)
		expect(final?.nodeId).toBeNull()
		expect(final?.text.startsWith("WAITING FOR USER INPUT IN SHUFFLE")).toBe(true)
		expect(entries.map(e => e.event).join(" ")).not.toContain("may have run")
	})

	it("logs a read stopped at a User Input step as such, in the warn level", () => {
		const entries = diffRun(null, snap("failed", [STOPPED]), { pollTime: 0 })
		expect(entries.find(e => e.nodeId === "r" && e.event !== "block started")).toMatchObject({ level: "warn", event: "stopped at User Input", text: RUN_WAITING_INPUT_READ })
	})

	it("an interrupted run with another interrupted block keeps INTERRUPTED", () => {
		const timedOut: PlaybookNodeRun = { node_id: "t", node_type: "alert_comment", status: "interrupted", summary: "", data: { timed_out: true } }
		const entries = diffRun(null, snap("interrupted", [WAITING, timedOut]), { pollTime: 0 })
		expect(entries.at(-1)?.text.startsWith("INTERRUPTED")).toBe(true)
	})
})

function ctx(runStatus: Record<string, unknown>) {
	return {
		runId: ref("r1"),
		runStatus: ref(runStatus),
		runNodes: ref([]),
		nodeLabels: ref({}),
		typeLabels: ref({}),
		selectedId: ref(null),
		nodes: ref([]),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref(null),
		runLog: ref([]),
		replayRunId: ref(null),
		replayFrom: ref(null),
		replayWiring: ref(true),
		history: ref([]),
		loadHistory: vi.fn(() => Promise.resolve()),
		openRun: vi.fn(),
		launch: vi.fn(),
		testAgainstAlert: vi.fn(),
		selectLogBlock: vi.fn(),
		editAsNewPlaybook: vi.fn(),
		canCancelRun: ref(false),
		cancelRun: vi.fn(),
		deciding: ref(null)
	}
}

describe("debugger run tag (SB-15D)", () => {
	it("a run that only waits is tagged with the wait, not 'needs resume'", async () => {
		const w = mount(DebuggerPanel, {
			props: { variant: "debugger" },
			global: { provide: { [BuilderKey]: ctx({ run_id: "r1", status: "interrupted", dry_run: false, nodes: [OK, WAITING] }) } },
			attachTo: document.body
		})
		await flushPromises()
		expect(w.find(".rb-dbg-dest").text()).toContain("Waiting for User Input in Shuffle")
		expect(w.find(".rb-dbg-dest").text()).not.toContain("needs resume")
		w.unmount()
	})

	it("any other interrupted run still needs a resume", async () => {
		const timedOut: PlaybookNodeRun = { node_id: "t", node_type: "alert_comment", status: "interrupted", summary: "", data: { timed_out: true } }
		const w = mount(DebuggerPanel, {
			props: { variant: "debugger" },
			global: { provide: { [BuilderKey]: ctx({ run_id: "r1", status: "interrupted", dry_run: false, nodes: [WAITING, timedOut] }) } },
			attachTo: document.body
		})
		await flushPromises()
		expect(w.find(".rb-dbg-dest").text()).toContain("Interrupted · needs resume")
		w.unmount()
	})
})
