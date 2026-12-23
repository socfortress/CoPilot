/**
 * D33/D34 in the Run pane's commands: Cancel run shows only when the server says this analyst may cancel (`can_cancel`, through
 * the builder's canCancelRun), calls cancelRun and waits while a decision is in flight; an interrupted or cancelled run
 * is tagged above them.
 */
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
		history: ref([]),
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
	const w = mount(DebuggerPanel, { props: { variant: "run" }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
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
