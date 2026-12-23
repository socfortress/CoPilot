/**
 * DE-7 in the Debugger: an expanded log entry of a logic block opens on its sentence (the entry can expand for it
 * alone), the search finds its words, and the run timeline receives the same sentences.
 */
import type { LogEntry } from "../runLog"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DebuggerPanel from "../DebuggerPanel.vue"
import RunTimeline from "../RunTimeline.vue"
import { DECISION } from "./fixtures/logicBlocks"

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

const DECISION_NODE = {
	id: "d1",
	data: { def: DECISION, bindings: { value: { node: "vt", path: "malicious" }, operator: "greater_than", compare: "0" }, result: null, name: "decision_1" }
}
const VT_NODE = { id: "vt", data: { def: { ...DECISION, type: "virustotal_ip", label: "VirusTotal" }, bindings: {}, result: null, name: "vt_1" } }
const LOG: LogEntry[] = [{ ts: Date.parse("2026-11-23T10:00:01Z"), level: "info", nodeId: "d1", event: "block started", text: "" }]

function ctx() {
	return {
		runId: ref("run-1"),
		runStatus: ref<Record<string, unknown>>({ run_id: "run-1", status: "running", dry_run: false }),
		nodeTypes: ref([DECISION]),
		runNodes: ref([{ node_id: "d1", node_type: "decision", status: "running", summary: "", started_at: "2026-11-23T10:00:01Z" }]),
		nodeLabels: ref({ d1: "decision_1", vt: "vt_1" }),
		typeLabels: ref({}),
		selectedId: ref(null),
		nodes: ref([DECISION_NODE, VT_NODE]),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref(null),
		runLog: ref(LOG),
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

describe("de-7 DebuggerPanel sentence", () => {
	it("an expanded Decision entry shows its sentence, even with no inputs or output to show", async () => {
		const w = mount(DebuggerPanel, { props: { variant: "runlog" }, global: { provide: { [BuilderKey]: ctx() } }, attachTo: document.body })
		await flushPromises()
		const line = w.find(".rb-log-line")
		expect(line.classes()).toContain("expandable")
		await line.trigger("click")
		expect(w.find("[data-test=log-sentence]").text()).toBe("If vt_1 · malicious is greater than “0”")
		w.unmount()
	})

	it("the run timeline receives the sentences", async () => {
		const w = mount(DebuggerPanel, { props: { variant: "run" }, global: { provide: { [BuilderKey]: ctx() } }, attachTo: document.body })
		await flushPromises()
		const sent = w.findComponent(RunTimeline).props("sentences")
		expect(sent?.get("d1")?.text).toBe("If vt_1 · malicious is greater than “0”")
		expect(sent?.has("vt")).toBe(false)
		expect(w.find("[data-test=timeline-sentence]").exists()).toBe(true)
		w.unmount()
	})

	it("the log's search finds the sentence's words", async () => {
		const w = mount(DebuggerPanel, { props: { variant: "runlog" }, global: { provide: { [BuilderKey]: ctx() } }, attachTo: document.body })
		await flushPromises()
		await w.find(".rb-log-si").setValue("greater than")
		expect(w.findAll(".rb-log-row")).toHaveLength(1)
		await w.find(".rb-log-si").setValue("nothing like it")
		expect(w.findAll(".rb-log-row")).toHaveLength(0)
		w.unmount()
	})

	it("the timeline reads what the run evaluated (its recorded graph), not the operator edited since; inner sub-playbook blocks too", async () => {
		const c = ctx()
		c.nodes.value = [{ ...DECISION_NODE, data: { ...DECISION_NODE.data, bindings: { ...DECISION_NODE.data.bindings, operator: "less_than" } } }, VT_NODE]
		c.runStatus.value = {
			...c.runStatus.value,
			graph: {
				nodes: [
					{ id: "d1", type: "decision", inputs: { value: { node: "vt", path: "malicious" }, operator: "greater_than", compare: "0" } },
					{ id: "sp/d", type: "decision", inputs: { value: { node: "vt", path: "harmless" }, operator: "is_empty" } }
				],
				edges: []
			}
		}
		c.runNodes.value = [...c.runNodes.value, { node_id: "sp/d", node_type: "decision", status: "ok", summary: "", started_at: "2026-11-23T10:00:02Z" }]
		const w = mount(DebuggerPanel, { props: { variant: "run" }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
		await flushPromises()
		const sent = w.findComponent(RunTimeline).props("sentences")
		expect(sent?.get("d1")?.text).toBe("If vt_1 · malicious is greater than “0”")
		expect(sent?.get("sp/d")?.text).toBe("If vt_1 · harmless is empty")
		w.unmount()
	})
})
