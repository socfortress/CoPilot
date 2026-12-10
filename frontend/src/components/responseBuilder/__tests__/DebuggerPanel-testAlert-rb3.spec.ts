/**
 * RB-3 in the Debugger: the "Test against alert #" field mirrors the loaded alert; Run and Dry run launch against the
 * loaded alert only, so they are disabled (with a "Load this alert first" hint) while a different number is typed, and
 * while an alert is still loading (the loading note wins over the hint, naming the alert being loaded); the note that
 * says why is a polite live region tied to both buttons by aria-describedby; "Clear alert" shows only with a loaded
 * alert and calls clearAlert.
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

describe("debuggerPanel Test against alert (RB-3)", () => {
	it("the field shows the loaded alert and Run / Dry run are offered", async () => {
		const c = ctx(5)
		const w = await render(c)
		expect((w.find(".rb-dbg-test-id input").element as HTMLInputElement).value).toBe("5")
		expect(disabled(w, "run")).toBe(false)
		expect(disabled(w, "dry-run")).toBe(false)
		expect(btn(w, "test-alert-hint").exists()).toBe(false)
		await btn(w, "run").trigger("click")
		await btn(w, "dry-run").trigger("click")
		// RB-13: Run asks through launchGuarded (never launch(false) directly); the dry run launches as before
		expect(c.launchGuarded).toHaveBeenCalledTimes(1)
		expect(c.launch).toHaveBeenCalledTimes(1)
		expect(c.launch).toHaveBeenCalledWith(true)
		w.unmount()
	})

	it("a different number typed but not loaded disables Run and Dry run and says which alert they use", async () => {
		const c = ctx(5)
		const w = await render(c)
		await typeId(w, "9")
		expect(disabled(w, "run")).toBe(true)
		expect(disabled(w, "dry-run")).toBe(true)
		const hint = btn(w, "test-alert-hint")
		expect(hint.exists()).toBe(true)
		expect(hint.text()).toContain("Load this alert first")
		expect(hint.text()).toContain("alert #5")
		// a click on the disabled button launches nothing
		;(btn(w, "run").element as HTMLButtonElement).click()
		await flushPromises()
		expect(c.launch).not.toHaveBeenCalled()
		expect(c.launchGuarded).not.toHaveBeenCalled()
		// Load asks for the typed alert
		await btn(w, "load-alert").trigger("click")
		expect(c.testAgainstAlert).toHaveBeenCalledWith(9)
		// once loaded, the field and the buttons follow it
		;(c.launchedAlertId as Ref<number | null>).value = 9
		await nextTick()
		await flushPromises()
		expect(disabled(w, "run")).toBe(false)
		expect(disabled(w, "dry-run")).toBe(false)
		expect(btn(w, "test-alert-hint").exists()).toBe(false)
		w.unmount()
	})

	it("with no alert loaded, a typed number reads 'no alert' and blocks Run", async () => {
		const c = ctx(null)
		const w = await render(c)
		expect(btn(w, "clear-alert").exists()).toBe(false)
		expect(disabled(w, "run")).toBe(false)
		await typeId(w, "9")
		expect(disabled(w, "run")).toBe(true)
		expect(disabled(w, "dry-run")).toBe(true)
		expect(btn(w, "test-alert-hint").text()).toContain("no alert")
		w.unmount()
	})

	it("while an alert is loading, Load, Run and Dry run wait", async () => {
		const c = ctx(5, { alertLoading: ref(true) })
		const w = await render(c)
		expect(disabled(w, "load-alert")).toBe(true)
		expect(disabled(w, "run")).toBe(true)
		expect(disabled(w, "dry-run")).toBe(true)
		;(c.alertLoading as Ref<boolean>).value = false
		await nextTick()
		expect(disabled(w, "run")).toBe(false)
		w.unmount()
	})

	it("clear alert shows only with a loaded alert, calls clearAlert, and the field follows", async () => {
		const c = ctx(5)
		const w = await render(c)
		expect(btn(w, "clear-alert").exists()).toBe(true)
		expect(btn(w, "clear-alert").text()).toBe("Clear alert")
		await btn(w, "clear-alert").trigger("click")
		expect(c.clearAlert).toHaveBeenCalledTimes(1)
		;(c.launchedAlertId as Ref<number | null>).value = null
		await nextTick()
		await flushPromises()
		expect(btn(w, "clear-alert").exists()).toBe(false)
		expect((w.find(".rb-dbg-test-id input").element as HTMLInputElement).value).toBe("")
		expect(disabled(w, "run")).toBe(false)
		w.unmount()
	})
})

describe("debuggerPanel while a Load is in flight (RB-3)", () => {
	it("typing B and pressing Load with A loaded shows the loading note naming B, not 'Load this alert first'", async () => {
		const c = ctx(5)
		const w = await render(c)
		await typeId(w, "9")
		expect(btn(w, "test-alert-hint").exists()).toBe(true)
		await btn(w, "load-alert").trigger("click")
		expect(c.testAgainstAlert).toHaveBeenCalledWith(9)
		// the builder marks the load in flight; A is still the loaded alert until B answers
		;(c.alertLoading as Ref<boolean>).value = true
		;(c.alertLoadingId as Ref<number | null>).value = 9
		await nextTick()
		const note = btn(w, "test-alert-loading")
		expect(note.exists()).toBe(true)
		expect(note.text()).toContain("Loading alert #9")
		expect(note.text()).toContain("Run and Dry run wait for it.")
		expect(btn(w, "test-alert-hint").exists()).toBe(false)
		expect(disabled(w, "run")).toBe(true)
		expect(disabled(w, "dry-run")).toBe(true)
		expect(disabled(w, "load-alert")).toBe(true)
		// B answers: the note goes, the field follows B and the buttons come back
		;(c.alertLoading as Ref<boolean>).value = false
		;(c.alertLoadingId as Ref<number | null>).value = null
		;(c.launchedAlertId as Ref<number | null>).value = 9
		await nextTick()
		await flushPromises()
		expect(btn(w, "test-alert-loading").exists()).toBe(false)
		expect(btn(w, "test-alert-hint").exists()).toBe(false)
		expect(disabled(w, "run")).toBe(false)
		w.unmount()
	})

	it("a load B refused leaves A loaded: the hint comes back once the load ends", async () => {
		const c = ctx(5)
		const w = await render(c)
		await typeId(w, "9")
		await btn(w, "load-alert").trigger("click")
		;(c.alertLoading as Ref<boolean>).value = true
		await nextTick()
		expect(btn(w, "test-alert-loading").text()).toContain("Loading the alert")
		;(c.alertLoading as Ref<boolean>).value = false
		await nextTick()
		expect(btn(w, "test-alert-hint").text()).toContain("alert #5")
		expect(disabled(w, "run")).toBe(true)
		w.unmount()
	})
})

describe("debuggerPanel says why Run is off to assistive tech (RB-3)", () => {
	it("the note sits in a polite status region and both buttons point at it while it shows", async () => {
		const c = ctx(5)
		const w = await render(c)
		const region = w.find(".rb-dbg-test-status")
		expect(region.attributes("role")).toBe("status")
		expect(region.attributes("aria-live")).toBe("polite")
		expect(btn(w, "run").attributes("aria-describedby")).toBeUndefined()
		await typeId(w, "9")
		const hintId = btn(w, "test-alert-hint").attributes("id")
		expect(hintId).toBeTruthy()
		expect(btn(w, "run").attributes("aria-describedby")).toBe(hintId)
		expect(btn(w, "dry-run").attributes("aria-describedby")).toBe(hintId)
		;(c.alertLoading as Ref<boolean>).value = true
		await nextTick()
		const noteId = btn(w, "test-alert-loading").attributes("id")
		expect(noteId).toBeTruthy()
		expect(noteId).not.toBe(hintId)
		expect(btn(w, "run").attributes("aria-describedby")).toBe(noteId)
		expect(document.getElementById(String(noteId))).not.toBeNull()
		w.unmount()
	})
})
