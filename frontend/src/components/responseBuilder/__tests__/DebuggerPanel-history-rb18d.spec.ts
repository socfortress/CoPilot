/**
 * RB-18D in the Debugger's Recent runs select: a failed read says so with Retry (loadHistory) instead of an empty
 * menu; while older runs exist, Load older runs calls loadOlderHistory; a context without historyState shows neither.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { RunHistoryState } from "../runHistory"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DebuggerPanel from "../DebuggerPanel.vue"
import { emptyHistoryState } from "../runHistory"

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
		runId: ref(null),
		runStatus: ref(null),
		runNodes: ref([]),
		nodeLabels: ref({}),
		typeLabels: ref({}),
		selectedId: ref(null),
		nodes: ref([{ id: "a" }]),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref<number | null>(null),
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
		...over
	}
}
function historyState(over: Partial<RunHistoryState> = {}): RunHistoryState {
	return reactive({ ...emptyHistoryState(), loaded: true, ...over })
}

const mounted: VueWrapper[] = []
async function render(c: Record<string, unknown>) {
	const w = mount(DebuggerPanel, { props: { variant: "debugger" }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	mounted.push(w)
	await flushPromises()
	return w
}
afterEach(() => {
	for (const w of mounted.splice(0)) w.unmount()
})

describe("debuggerPanel Recent runs paging (RB-18D)", () => {
	it("a failed read shows the error and Retry calls loadHistory", async () => {
		const loadHistory = vi.fn(() => Promise.resolve())
		const w = await render(ctx({ historyState: historyState({ error: "Database unavailable" }), loadHistory, loadOlderHistory: vi.fn() }))
		expect(w.find("[data-test=\"history-error\"]").text()).toContain("Database unavailable")
		const before = loadHistory.mock.calls.length
		await w.find("[data-test=\"history-retry\"]").trigger("click")
		expect(loadHistory.mock.calls.length).toBe(before + 1)
	})

	it("load older runs calls loadOlderHistory while older runs exist", async () => {
		const loadOlderHistory = vi.fn()
		const w = await render(ctx({ historyState: historyState({ hasMore: true, cursor: "c1" }), loadOlderHistory }))
		await w.find("[data-test=\"history-load-older\"]").trigger("click")
		expect(loadOlderHistory).toHaveBeenCalledTimes(1)
	})

	it("a context without historyState shows no paging controls", async () => {
		const w = await render(ctx())
		expect(w.find("[data-test=\"history-more\"]").exists()).toBe(false)
		expect(w.find("[data-test=\"recent-runs-select\"]").exists()).toBe(true)
	})

	it("says older runs went into the Recent runs menu, since the menu is closed when they arrive", async () => {
		const w = await render(ctx({ historyState: historyState({ hasMore: true, cursor: "c2", olderAdded: 3 }), loadOlderHistory: vi.fn() }))
		const line = w.find("[data-test=\"history-older-added\"]")
		expect(line.attributes("role")).toBe("status")
		expect(line.text()).toContain("Added 3 older runs to the Recent runs menu.")
	})
})
