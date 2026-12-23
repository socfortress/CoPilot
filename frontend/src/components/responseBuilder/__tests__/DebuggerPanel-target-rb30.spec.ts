/**
 * RB-30 in the Debugger: two lines, two targets. "Write-backs act on" names the viewed run's own alert and customer
 * (never the builder's alert for a run that had none); "Write-backs land on", beside Run, names what the NEXT run sends
 * (the builder's alert and customer, runContext()'s), an alert still loading as such, and says when there is none.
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

interface Opts {
	alertId: number | null
	customer: string
	runStatus?: Record<string, unknown> | null
	loadingId?: number | null
}

function ctx(o: Opts) {
	return {
		runId: ref(o.runStatus === undefined ? null : "r1"),
		runStatus: ref(o.runStatus ?? null),
		runNodes: ref([]),
		nodeLabels: ref({}),
		typeLabels: ref({}),
		selectedId: ref(null),
		nodes: ref([{ id: "a" }]),
		entities: reactive({}),
		customerCode: ref(o.customer),
		launchedAlertId: ref<number | null>(o.alertId),
		runLog: ref([]),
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
		alertLoading: ref(!!o.loadingId),
		alertLoadingId: ref<number | null>(o.loadingId ?? null),
		selectLogBlock: vi.fn(),
		editAsNewPlaybook: vi.fn(),
		canCancelRun: ref(false),
		cancelRun: vi.fn(),
		deciding: ref(null)
	}
}

async function lines(o: Opts): Promise<{ act: string | null; land: string }> {
	const w = mount(DebuggerPanel, { props: { variant: "run" }, global: { provide: { [BuilderKey]: ctx(o) } }, attachTo: document.body })
	await flushPromises()
	const dest = w.find(".rb-dbg-dest-t")
	const act = dest.exists() ? dest.text() : null
	// with a run open, what the next one writes to is the commands' tooltip
	const land = w.find("[data-test=run]").attributes("title") ?? w.find("[data-test=launch-help]").text()
	w.unmount()
	return { act, land }
}

const run = (alert_id: number | null, customer_code: string | null) => ({ run_id: "r1", status: "completed", alert_id, customer_code, nodes: [] })

describe("debugger write-back lines (RB-30)", () => {
	it("the viewed run's line names its own alert; the next run's line names the builder's", async () => {
		const { act, land } = await lines({ alertId: 22, customer: "beta", runStatus: run(17, "acme") })
		expect(act).toBe("Write-backs act on alert #17 · customer acme")
		expect(land).toContain("Write-backs land on alert #22 · customer beta.")
	})

	it("a run of no alert never borrows the builder's alert", async () => {
		const { act } = await lines({ alertId: 22, customer: "beta", runStatus: run(null, "acme") })
		expect(act).toBe("Write-backs act on customer acme")
		expect(act).not.toContain("alert #22")
		const none = await lines({ alertId: 22, customer: "beta", runStatus: run(null, null) })
		expect(none.act).toBe("Write-backs act on no alert")
	})

	it("before the run's status answers, both lines name the builder's alert", async () => {
		const { act, land } = await lines({ alertId: 22, customer: "beta", runStatus: null })
		expect(act).toBe("Write-backs act on alert #22 · customer beta")
		expect(land).toContain("Write-backs land on alert #22 · customer beta.")
	})

	it("an alert still loading is named as such", async () => {
		const { land } = await lines({ alertId: 9, customer: "acme", loadingId: 9 })
		expect(land).toContain("Write-backs land on alert #9 once it loads.")
	})

	it("with neither an alert nor a customer it says the next run names none", async () => {
		const { land } = await lines({ alertId: null, customer: "" })
		expect(land).toContain("Write-backs land on no alert (the next run names none).")
	})

	it("an untrusted customer code is escaped, never cut", async () => {
		const { land } = await lines({ alertId: null, customer: "ac‮me" })
		expect(land).toContain("customer ac⟨U+202E⟩me")
	})
})
