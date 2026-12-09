// D24 review fixes: a sub-playbook block's log entries carry its inner ids (`sub/q1`…), never its own, so the Logs
// tab (forced to the selected block) keeps an inner entry when its sub-playbook block is selected, and every inner
// entry is named by its own name behind its outer block, as the Run timeline names it.
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DebuggerPanel from "../DebuggerPanel.vue"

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

const TS = Date.UTC(2026, 10, 23, 10, 0, 0)

function ctx(selected: string, status = "awaiting_approval") {
	const sub = { id: "sub", data: { def: { type: "subplaybook" }, bindings: {}, result: { status: "awaiting_approval", summary: "0/3 inner", inner_rollup: { settled: 0, total: 3 } } } }
	const tail = { id: "tail", data: { def: { type: "format" }, bindings: {}, result: { status: "ok", summary: "done" } } }
	return {
		runId: ref("run-1"),
		runStatus: ref({ status, dry_run: false }),
		runNodes: ref([
			{ node_id: "sub/q1", node_type: "velociraptor_quarantine", status: "awaiting_approval", summary: "", name: "enrich_ip__isolate_web" },
			{ node_id: "sub/q2", node_type: "velociraptor_quarantine", status: "awaiting_approval", summary: "", name: "enrich_ip__isolate_db" },
			{ node_id: "sub/b/c", node_type: "format", status: "ok", summary: "" },
			{ node_id: "tail", node_type: "format", status: "ok", summary: "done" }
		]),
		nodeLabels: ref({ sub: "enrich_ip", tail: "tail_1" }),
		typeLabels: ref({ velociraptor_quarantine: "Quarantine host", format: "Format" }),
		selectedId: ref(selected),
		innerFocusId: ref<string | null>(null),
		nodes: ref([sub, tail]),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref(null),
		runLog: ref([
			{ ts: TS, level: "warn", nodeId: "sub/q1", event: "AWAITING", text: "Awaiting approval" },
			{ ts: TS + 1, level: "warn", nodeId: "sub/q2", event: "AWAITING", text: "Awaiting approval" },
			{ ts: TS + 2, level: "ok", nodeId: "sub/b/c", event: "OK", text: "formatted" },
			{ ts: TS + 3, level: "ok", nodeId: "tail", event: "OK", text: "done" }
		]),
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

async function render(variant: "logs" | "debugger", selected: string, status?: string) {
	const w = mount(DebuggerPanel, { props: { variant }, global: { provide: { [BuilderKey]: ctx(selected, status) } }, attachTo: document.body })
	await flushPromises()
	return w
}

describe("debuggerPanel with a sub-playbook block (D24)", () => {
	it("the Logs tab lists the inner entries when the sub-playbook block is selected", async () => {
		const w = await render("logs", "sub")
		const text = w.find(".rb-log").text()
		expect(text).not.toContain("No log entries match.")
		expect(w.findAll(".rb-log-row").length).toBe(3)
		expect(text).not.toContain("tail_1")
		w.unmount()
	})

	it("an inner entry of the selected block is highlighted in the Debugger", async () => {
		const w = await render("debugger", "sub")
		const sel = w.findAll(".rb-log-row.sel")
		expect(sel.length).toBe(3)
		w.unmount()
	})

	it("names each inner entry by its own name behind its outer block, so two quarantines read apart", async () => {
		const w = await render("debugger", "tail")
		const text = w.find(".rb-log").text()
		expect(text).toContain("enrich_ip › isolate_web")
		expect(text).toContain("enrich_ip › isolate_db")
		expect(text).toContain("enrich_ip › b › Format")
		w.unmount()
	})
})

// DE-P1: an empty log list says why it is empty, never a bare "No log entries match."
describe("debuggerPanel empty-list text (DE-P1)", () => {
	it("the Logs tab with no block selected asks for one", async () => {
		const w = await render("logs", "")
		const text = w.find(".rb-log-none").text()
		expect(text).toBe("Select a block to see its log entries.")
		w.unmount()
	})

	it("the Logs tab with a block that has no entries says so", async () => {
		const w = await render("logs", "nothing_here")
		expect(w.find(".rb-log-none").text()).toBe("No log entries for this block yet.")
		w.unmount()
	})

	it("a search that finds nothing says it was the search", async () => {
		const w = await render("debugger", "tail")
		await w.find(".rb-log-si").setValue("zzz-no-such-entry")
		await flushPromises()
		expect(w.find(".rb-log-none").text()).toBe("No log entries match the search.")
		w.unmount()
	})
})

// DE-P1 review: the selection is checked before the search, a settled run never says "yet", and the Problems and
// fallback lines each have their own text.
describe("debuggerPanel empty-list text, review fixes (DE-P1)", () => {
	async function renderWith(variant: "logs" | "debugger", selected: string, status: string, log: { ts: number; level: string; nodeId: string; event: string; text: string }[] | null = null) {
		const c = ctx(selected, status)
		if (log) c.runLog.value = log
		const w = mount(DebuggerPanel, { props: { variant }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
		await flushPromises()
		return w
	}

	it("the Logs tab with no block selected asks for one even with a search typed", async () => {
		const w = await render("logs", "")
		await w.find(".rb-log-si").setValue("x")
		await flushPromises()
		expect(w.find(".rb-log-none").text()).toBe("Select a block to see its log entries.")
		w.unmount()
	})

	it("a block with no entries in a settled run never says 'yet'", async () => {
		const w = await render("logs", "nothing_here", "completed")
		expect(w.find(".rb-log-none").text()).toBe("This block has no log entries in this run.")
		w.unmount()
	})

	it("the Problems filter on a run with no warning or error says the run had none", async () => {
		const w = await renderWith("debugger", "tail", "completed", [{ ts: TS, level: "ok", nodeId: "tail", event: "OK", text: "done" }])
		const problems = w.findAll(".rb-log-fbtn").find(b => b.text() === "Problems")
		if (!problems) throw new Error("no Problems filter")
		await problems.trigger("click")
		await flushPromises()
		expect(w.find(".rb-log-none").text()).toBe("No problems in this run.")
		w.unmount()
	})

	it("an empty log reads 'yet' while the run is open and not once it has settled", async () => {
		const open = await renderWith("debugger", "tail", "running", [])
		expect(open.find(".rb-log-none").text()).toBe("No log entries yet.")
		open.unmount()
		const done = await renderWith("debugger", "tail", "failed", [])
		expect(done.find(".rb-log-none").text()).toBe("No log entries in this run.")
		done.unmount()
	})
})
