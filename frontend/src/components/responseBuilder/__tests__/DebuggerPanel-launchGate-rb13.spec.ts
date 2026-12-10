/**
 * RB-13: the Debugger's Run goes through the same launch gate as the top bar's Launch (launchGuarded: it warns when the
 * server will refuse the launch and asks before launching with unresolved issues), never launch(false) directly; its
 * Dry run keeps no issue gate (it executes nothing) but, like the top bar's, waits while a launch is in flight. RB-3's
 * typed-but-not-loaded and loading blocks still come first.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { Ref } from "vue"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { nextTick, reactive, ref } from "vue"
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

function ctx(alertId: number | null, over: Record<string, unknown> = {}) {
	return {
		runId: ref(null),
		runStatus: ref(null),
		runNodes: ref([]),
		nodeLabels: ref({}),
		typeLabels: ref({}),
		selectedId: ref(null),
		// one block on the canvas, so Run and Dry run are offered
		nodes: ref([{ id: "a" }]),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref<number | null>(alertId),
		runLog: ref([]),
		replayRunId: ref(null),
		replayFrom: ref(null),
		replayWiring: ref(true),
		history: ref([]),
		loadHistory: vi.fn(() => Promise.resolve()),
		openRun: vi.fn(),
		launch: vi.fn(),
		// RB-13: Run goes through the top bar's launch gate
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
		deciding: ref(null),
		...over
	}
}

async function render(c: ReturnType<typeof ctx>) {
	const w = mount(DebuggerPanel, { props: { variant: "debugger" }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	await flushPromises()
	return w
}

function btn(w: VueWrapper, test: string) {
	return w.find(`[data-test="${test}"]`)
}
function disabled(w: VueWrapper, test: string): boolean {
	return btn(w, test).attributes("disabled") !== undefined
}
async function typeId(w: VueWrapper, value: string) {
	const input = w.find(".rb-dbg-test-id input")
	await input.setValue(value)
	await input.trigger("blur")
	await flushPromises()
}

describe("debuggerPanel Run goes through the launch gate (RB-13)", () => {
	it("run calls launchGuarded, never launch(false); Dry run calls launch(true)", async () => {
		const c = ctx(5)
		const w = await render(c)
		await btn(w, "run").trigger("click")
		expect(c.launchGuarded).toHaveBeenCalledTimes(1)
		expect(c.launch).not.toHaveBeenCalled()
		await btn(w, "dry-run").trigger("click")
		expect(c.launch).toHaveBeenCalledTimes(1)
		expect(c.launch).toHaveBeenCalledWith(true)
		expect(c.launch).not.toHaveBeenCalledWith(false)
		w.unmount()
	})

	it("a typed but not loaded alert keeps both from launching anything (RB-3 first)", async () => {
		const c = ctx(5)
		const w = await render(c)
		await typeId(w, "9")
		expect(disabled(w, "run")).toBe(true)
		expect(disabled(w, "dry-run")).toBe(true)
		;(btn(w, "run").element as HTMLButtonElement).click()
		;(btn(w, "dry-run").element as HTMLButtonElement).click()
		await flushPromises()
		expect(c.launchGuarded).not.toHaveBeenCalled()
		expect(c.launch).not.toHaveBeenCalled()
		w.unmount()
	})

	it("an alert still loading keeps both from launching anything", async () => {
		const c = ctx(5, { alertLoading: ref(true) })
		const w = await render(c)
		expect(disabled(w, "run")).toBe(true)
		expect(disabled(w, "dry-run")).toBe(true)
		;(btn(w, "run").element as HTMLButtonElement).click()
		await flushPromises()
		expect(c.launchGuarded).not.toHaveBeenCalled()
		expect(c.launch).not.toHaveBeenCalled()
		w.unmount()
	})

	it("while a launch is in flight both are disabled and launch nothing; they come back once it answers", async () => {
		const c = ctx(5, { running: ref(true) })
		const w = await render(c)
		expect(disabled(w, "run")).toBe(true)
		expect(disabled(w, "dry-run")).toBe(true)
		;(btn(w, "run").element as HTMLButtonElement).click()
		;(btn(w, "dry-run").element as HTMLButtonElement).click()
		await flushPromises()
		expect(c.launchGuarded).not.toHaveBeenCalled()
		expect(c.launch).not.toHaveBeenCalled()
		;(c.running as Ref<boolean>).value = false
		await nextTick()
		expect(disabled(w, "run")).toBe(false)
		expect(disabled(w, "dry-run")).toBe(false)
		await btn(w, "run").trigger("click")
		expect(c.launchGuarded).toHaveBeenCalledTimes(1)
		w.unmount()
	})

	it("a context without launchGuarded or running still renders, and Run never launches unguarded", async () => {
		const c = ctx(5)
		const bare: Record<string, unknown> = { ...c }
		delete bare.launchGuarded
		delete bare.running
		const w = mount(DebuggerPanel, { props: { variant: "debugger" }, global: { provide: { [BuilderKey]: bare } }, attachTo: document.body })
		await flushPromises()
		expect(disabled(w, "run")).toBe(false)
		await btn(w, "run").trigger("click")
		expect(c.launch).not.toHaveBeenCalled()
		await btn(w, "dry-run").trigger("click")
		expect(c.launch).toHaveBeenCalledWith(true)
		w.unmount()
	})
})
