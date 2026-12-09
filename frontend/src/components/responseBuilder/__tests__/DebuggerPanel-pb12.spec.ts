/**
 * PB-12: an expanded Debugger entry shows what the run recorded (the run row's `resolved_inputs` and `data`), never the
 * canvas binding edited since the run; an inner sub-playbook block, which has no canvas block, lists its recorded inputs
 * and its output from its own row.
 */
import type { VueWrapper } from "@vue/test-utils"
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

const TS = Date.UTC(2026, 11, 9, 10, 0, 0)

function ctx() {
	// the canvas block's binding was edited to db-02 after the run; the run recorded web-01
	const info = { id: "info", data: { def: { type: "agent_info" }, bindings: { hostname: "db-02" }, result: { status: "ok", summary: "read", data: { os: "canvas-os" } } } }
	const sub = { id: "sp", data: { def: { type: "subplaybook" }, bindings: {}, result: { status: "ok", summary: "1/1 inner" } } }
	return {
		runId: ref("run-1"),
		runStatus: ref({ status: "completed", dry_run: false, entities: { host: "web-01" } }),
		runNodes: ref([
			{ node_id: "info", node_type: "agent_info", status: "ok", summary: "read", resolved_inputs: { hostname: "web-01" }, data: { os: "Windows 11" } },
			{
				node_id: "sp/x",
				node_type: "virustotal_ioc",
				status: "ok",
				summary: "looked up",
				name: "vt_inner",
				resolved_inputs: { ioc: "198.51.100.7" },
				input_sources: { ioc: { kind: "entity", entity_type: "ip" } },
				data: { reputation: -12 }
			}
		]),
		nodeLabels: ref({ info: "host_info", sp: "enrich" }),
		typeLabels: ref({ agent_info: "Agent info", virustotal_ioc: "VirusTotal reputation" }),
		selectedId: ref(null),
		innerFocusId: ref<string | null>(null),
		nodes: ref([info, sub]),
		entities: reactive({ host: "db-02" }),
		customerCode: ref(""),
		launchedAlertId: ref<number | null>(null),
		runLog: ref([
			{ ts: TS, level: "ok", nodeId: "info", event: "OK", text: "read" },
			{ ts: TS + 1, level: "ok", nodeId: "sp/x", event: "OK", text: "looked up" }
		]),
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

async function expand(w: VueWrapper, index: number): Promise<string> {
	const row = w.findAll(".rb-log-line")[index]
	expect(row.attributes("aria-expanded")).toBe("false")
	await row.trigger("click")
	await flushPromises()
	const detail = document.getElementById(row.attributes("aria-controls") ?? "")
	expect(detail).not.toBeNull()
	return detail?.textContent ?? ""
}

describe("debugger entries read the run's recorded row (PB-12)", () => {
	it("shows the recorded input and output, not the canvas binding edited since", async () => {
		const w = await render()
		const text = await expand(w, 0)
		expect(text).toContain("web-01")
		expect(text).not.toContain("db-02")
		expect(text).toContain("Windows 11")
		expect(text).not.toContain("canvas-os")
	})

	it("an inner sub-playbook block lists its recorded inputs and its output", async () => {
		const w = await render()
		const text = await expand(w, 1)
		expect(text).toContain("198.51.100.7")
		expect(text).toContain("-12")
	})
})
