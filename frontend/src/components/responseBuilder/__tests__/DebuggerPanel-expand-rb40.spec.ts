/**
 * RB-40: a Debugger log row that expands says whether it is open (aria-expanded) and, while open, which block it opened
 * (aria-controls naming the detail's id). A row that only selects its block stays a button with no expanded state; a row
 * with neither has no role or tab stop.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DebuggerPanel from "../DebuggerPanel.vue"

const NODES = [
	{ id: "n1", data: { def: { type: "virustotal_ioc" }, bindings: {}, result: { status: "ok", summary: "done", data: { verdict: "clean" } } } },
	{ id: "n2", data: { def: { type: "virustotal_ioc" }, bindings: {}, result: null } }
]
const TS = Date.UTC(2026, 10, 23, 10, 0, 0)
const LOG = [
	{ ts: TS, level: "ok", nodeId: "n1", event: "OK", text: "done" },
	{ ts: TS + 1000, level: "info", nodeId: "n2", event: "Started", text: "running" },
	{ ts: TS + 2000, level: "info", nodeId: null, event: "Run", text: "finished" }
]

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

function ctx() {
	return {
		runId: ref("run-1"),
		runStatus: ref({ status: "completed", dry_run: false }),
		runNodes: ref([]),
		nodeLabels: ref({ n1: "Isolate host", n2: "Notify SOC" }),
		typeLabels: ref({}),
		selectedId: ref(null),
		nodes: ref(NODES),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref<number | null>(null),
		runLog: ref(LOG),
		replayRunId: ref(null),
		replayFrom: ref(null),
		replayWiring: ref(true),
		history: ref([]),
		loadHistory: vi.fn(() => Promise.resolve()),
		openRun: vi.fn(),
		launch: vi.fn(),
		launchGuarded: vi.fn(),
		running: ref(false),
		testAgainstAlert: vi.fn(),
		clearAlert: vi.fn(),
		alertLoading: ref(false),
		alertLoadingId: ref<number | null>(null),
		selectLogBlock: vi.fn(),
		editAsNewPlaybook: vi.fn(),
		canCancelRun: ref(false),
		cancelRun: vi.fn(),
		deciding: ref(null)
	}
}

const mounted: VueWrapper[] = []
async function render() {
	const w = mount(DebuggerPanel, { props: { variant: "debugger" }, global: { provide: { [BuilderKey]: ctx() } }, attachTo: document.body })
	mounted.push(w)
	await flushPromises()
	return w
}
afterAll(() => mounted.forEach(w => w.unmount()))

describe("debugger log rows say whether they are expanded (RB-40)", () => {
	it("an expandable row: aria-expanded follows it, aria-controls names the open detail", async () => {
		const w = await render()
		const rows = w.findAll(".rb-log-line")
		expect(rows).toHaveLength(3)
		const row = rows[0]
		expect(row.attributes("role")).toBe("button")
		expect(row.attributes("tabindex")).toBe("0")
		expect(row.attributes("aria-expanded")).toBe("false")
		expect(row.attributes("aria-controls")).toBeUndefined()
		await row.trigger("click")
		await flushPromises()
		expect(row.attributes("aria-expanded")).toBe("true")
		const controls = row.attributes("aria-controls")
		expect(controls).toBeTruthy()
		const detail = document.getElementById(controls ?? "")
		expect(detail?.classList.contains("rb-log-detail")).toBe(true)
		await row.trigger("keydown", { key: "Enter" })
		await flushPromises()
		expect(row.attributes("aria-expanded")).toBe("false")
		expect(row.attributes("aria-controls")).toBeUndefined()
	})

	it("a row that only selects its block stays a button, with no expanded state", async () => {
		const w = await render()
		const row = w.findAll(".rb-log-line")[1]
		expect(row.attributes("role")).toBe("button")
		expect(row.attributes("tabindex")).toBe("0")
		expect(row.attributes("aria-expanded")).toBeUndefined()
		expect(row.attributes("aria-controls")).toBeUndefined()
	})

	it("a row with nothing to do has no role and no tab stop", async () => {
		const w = await render()
		const row = w.findAll(".rb-log-line")[2]
		expect(row.attributes("role")).toBeUndefined()
		expect(row.attributes("tabindex")).toBeUndefined()
		expect(row.attributes("aria-expanded")).toBeUndefined()
	})
})
