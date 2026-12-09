/**
 * D33/D34 in the Debugger: Cancel run shows only when the server says this analyst may cancel (`can_cancel`, through
 * the builder's canCancelRun), calls cancelRun and waits while a decision is in flight; the run row tags an interrupted
 * or cancelled run; the Recent runs picker flags only the runs that need a resume.
 */
import type { RunHistoryItem } from "@/types/playbooks.d"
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

function hist(run_id: string, over: Partial<RunHistoryItem> = {}): RunHistoryItem {
	return { run_id, status: "completed", dry_run: false, mode: "live", simulated: false, node_count: 1, ok_count: 0, created_at: "2026-11-23T10:00:00Z", ...over }
}

function ctx(over: Record<string, unknown> = {}) {
	return {
		runId: ref("run-1"),
		runStatus: ref({ run_id: "run-1", status: "awaiting_approval", dry_run: false }),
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
		history: ref<RunHistoryItem[]>([]),
		loadHistory: vi.fn(() => Promise.resolve()),
		openRun: vi.fn(),
		launch: vi.fn(),
		testAgainstAlert: vi.fn(),
		selectLogBlock: vi.fn(),
		editAsNewPlaybook: vi.fn(),
		canCancelRun: ref(false),
		cancelRun: vi.fn(),
		deciding: ref<{ nodeId: string; kind: string } | null>(null),
		...over
	}
}

async function render(c: ReturnType<typeof ctx>) {
	const w = mount(DebuggerPanel, { props: { variant: "debugger" }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	await flushPromises()
	return w
}

function cancelButton(w: Awaited<ReturnType<typeof render>>) {
	return w.findAll("button").find(b => b.text().trim() === "Cancel run")
}

describe("debuggerPanel Cancel run (D33)", () => {
	it("shows no Cancel run when the server doesn't offer it", async () => {
		const w = await render(ctx())
		expect(cancelButton(w)).toBeUndefined()
		w.unmount()
	})

	it("with can_cancel, Cancel run calls cancelRun, and is disabled while a decision is in flight", async () => {
		const c = ctx({ canCancelRun: ref(true) })
		const w = await render(c)
		const btn = cancelButton(w)
		expect(btn).toBeDefined()
		expect(btn?.attributes("disabled")).toBeUndefined()
		await btn?.trigger("click")
		expect(c.cancelRun).toHaveBeenCalledTimes(1)
		c.deciding.value = { nodeId: "", kind: "cancel" }
		await flushPromises()
		expect(cancelButton(w)?.attributes("disabled")).toBeDefined()
		w.unmount()
	})

	it("tags an interrupted run 'needs resume' and a cancelled run 'Cancelled'", async () => {
		const c = ctx({ runStatus: ref({ run_id: "run-1", status: "interrupted", dry_run: false }) })
		const w = await render(c)
		expect(w.find(".rb-dbg-dest").text()).toContain("Interrupted · needs resume")
		c.runStatus.value = { run_id: "run-1", status: "cancelled", dry_run: false }
		await flushPromises()
		expect(w.find(".rb-dbg-dest").text()).toContain("Cancelled")
		expect(w.find(".rb-dbg-dest").text()).not.toContain("needs resume")
		w.unmount()
	})
})

describe("debuggerPanel Recent runs picker (D34)", () => {
	it("appends ' · needs resume' only to the runs whose needs_resume is true", async () => {
		const c = ctx({ history: ref([hist("run-a", { status: "interrupted", needs_resume: true }), hist("run-b", { status: "interrupted", needs_resume: false })]) })
		const w = await render(c)
		const select = w.findComponent({ name: "Select" })
		const options = select.props("options") as { label: string; value: string }[]
		expect(options.map(o => o.value)).toEqual(["run-a", "run-b"])
		expect(options[0].label.endsWith(" · needs resume")).toBe(true)
		expect(options[1].label).not.toContain("needs resume")
		w.unmount()
	})
})

// DE-9: the picker says a past run as every list of runs does: the playbook's name first, then the status word.
describe("debuggerPanel Recent runs picker (DE-9)", () => {
	it("leads with the playbook's name (else 'Unsaved playbook'), then the shared status word, the run id last but the suffixes", async () => {
		const c = ctx({
			history: ref([
				hist("run-a", { status: "awaiting_approval", playbook_name: "Isolate host", needs_resume: false }),
				hist("run-b", { status: "interrupted", playbook_name: null, needs_resume: true })
			])
		})
		const w = await render(c)
		const options = w.findComponent({ name: "Select" }).props("options") as { label: string; value: string }[]
		expect(options[0].label.startsWith("Isolate host · Awaiting approval · ")).toBe(true)
		expect(options[0].label.endsWith(" · run-a")).toBe(true)
		expect(options[1].label.startsWith("Unsaved playbook · Interrupted · ")).toBe(true)
		expect(options[1].label.endsWith("run-b · needs resume")).toBe(true)
		expect(options.every(o => !/\d{2}:\d{2}:\d{2}\.\d{3}/.test(o.label))).toBe(true)
		w.unmount()
	})

	it("its long options wrap in a wide menu (WIDE_SELECT's rb-wide-menu), never an ellipsis", async () => {
		const w = await render(ctx({ history: ref([hist("run-a", { status: "completed", playbook_name: "Isolate host" })]) }))
		const sel = w.findComponent({ name: "Select" })
		expect(sel.props("menuProps")).toEqual({ class: "rb-scope rb-wide-menu" })
		expect(sel.props("consistentMenuWidth")).toBe(false)
		expect(sel.props("virtualScroll")).toBe(false)
		w.unmount()
	})
})
