// D21: the Data pane's Logs and Debugger tabs show a block's output with the same note as Block results
// when the block cut a list (R46's `truncated`), and none for the write-backs' boolean `truncated`.
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DebuggerPanel from "../DebuggerPanel.vue"
import { alertCommentResult, forEachResult, velociraptorCommandResult } from "./fixtures/truncation"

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

function ctxFor(type: string, data: unknown) {
	const node = { id: "n1", data: { def: { type }, bindings: {}, result: { status: "ok", summary: "done", data } } }
	return {
		runId: ref("run-1"),
		runStatus: ref({ status: "completed", dry_run: false }),
		runNodes: ref([]),
		nodeLabels: ref({ n1: type }),
		typeLabels: ref({}),
		selectedId: ref("n1"),
		nodes: ref([node]),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref(null),
		runLog: ref([{ ts: Date.UTC(2026, 10, 23, 10, 0, 0), level: "ok", nodeId: "n1", event: "OK", text: "done" }]),
		replayRunId: ref(null),
		replayFrom: ref(null),
		replayWiring: ref(true),
		history: ref([]),
		loadHistory: vi.fn(() => Promise.resolve()),
		openRun: vi.fn(),
		launch: vi.fn(),
		testAgainstAlert: vi.fn(),
		selectLogBlock: vi.fn(),
		editAsNewPlaybook: vi.fn()
	}
}

async function expandOutput(type: string, data: unknown, variant: "logs" | "debugger") {
	const w = mount(DebuggerPanel, { props: { variant }, global: { provide: { [BuilderKey]: ctxFor(type, data) } }, attachTo: document.body })
	await flushPromises()
	await w.find(".rb-log-line").trigger("click")
	await flushPromises()
	return w
}

describe("debuggerPanel truncation note (D21)", () => {
	for (const variant of ["logs", "debugger"] as const) {
		it(`says a velociraptor_command cut its results in the ${variant} output`, async () => {
			const w = await expandOutput("velociraptor_command", velociraptorCommandResult().data, variant)
			const cuts = w.findAll(".rb-log-output .jt-cut")
			expect(cuts.map(c => c.text())).toEqual(["Showing 100 of 412 results"])
			w.unmount()
		})
	}

	it("says a for-each over 250 items ran 200, on items and results", async () => {
		const w = await expandOutput("for_each", forEachResult().data, "logs")
		expect(w.findAll(".rb-log-output .jt-cut").map(c => c.text())).toEqual(["Showing 200 of 250 items", "Showing 200 of 250 items"])
		w.unmount()
	})

	it("shows no note for an alert_comment whose comment was cut", async () => {
		const w = await expandOutput("alert_comment", alertCommentResult().data, "logs")
		expect(w.find(".rb-log-output").exists()).toBe(true)
		expect(w.find(".jt-cut").exists()).toBe(false)
		w.unmount()
	})
})
