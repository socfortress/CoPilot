/**
 * RB-5D / RB-6D in the Debugger (the Data pane): a failed run is tagged Failed (icon + word) and its timeline carries
 * the engine's fixed reason; Cancel run follows only the server's can_cancel, so a failed run with rows still open
 * offers none.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { ENGINE_FAILED_REASON, ENGINE_FAILED_SUMMARY, MODE_CHANGED_SKIP_SUMMARY, MODE_CHANGED_STOP_REASON } from "../blockView"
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

function ctx(runStatus: Record<string, unknown>, runNodes: PlaybookNodeRun[], over: Record<string, unknown> = {}) {
	return {
		runId: ref("run-1"),
		runStatus: ref({ run_id: "run-1", dry_run: false, ...runStatus, nodes: runNodes }),
		runNodes: ref(runNodes),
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
		deciding: ref(null),
		...over
	}
}

async function render(c: ReturnType<typeof ctx>) {
	const w = mount(DebuggerPanel, { props: { variant: "debugger" }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	await flushPromises()
	return w
}

const crashed: PlaybookNodeRun[] = [
	{ node_id: "a", node_type: "agent_info", status: "ok", summary: "host found", started_at: "2026-11-23T10:00:01Z", finished_at: "2026-11-23T10:00:02Z" },
	{ node_id: "q", node_type: "velociraptor_quarantine", status: "awaiting_approval", summary: ENGINE_FAILED_SUMMARY, can_decide: false, can_withdraw: false }
]

describe("debuggerPanel end tag (RB-5D / RB-6D)", () => {
	it("a failed run is tagged Failed and its timeline carries the engine's reason", async () => {
		const w = await render(ctx({ status: "failed" }, crashed))
		const tag = w.find("[data-test=run-end-tag]")
		expect(tag.exists()).toBe(true)
		expect(tag.text()).toBe("Failed")
		const notice = w.find("[data-test=timeline-end-notice]")
		expect(notice.text()).toContain(ENGINE_FAILED_REASON)
		w.unmount()
	})

	it("an old failed run with rows still open offers no Cancel run when the server says so", async () => {
		const w = await render(ctx({ status: "failed", can_cancel: false }, crashed))
		expect(w.findAll("button").find(b => b.text().trim() === "Cancel run")).toBeUndefined()
		w.unmount()
	})

	it("a run stopped by a changed endpoint mode is tagged so, with its reason", async () => {
		const nodes: PlaybookNodeRun[] = [
			{ node_id: "a", node_type: "agent_info", status: "ok", summary: "host found" },
			{ node_id: "q", node_type: "velociraptor_quarantine", status: "skipped", summary: MODE_CHANGED_SKIP_SUMMARY }
		]
		const w = await render(ctx({ status: "completed" }, nodes))
		expect(w.find("[data-test=run-end-tag]").text()).toBe("Stopped: endpoint mode changed")
		expect(w.find("[data-test=timeline-end-notice]").text()).toContain(MODE_CHANGED_STOP_REASON)
		w.unmount()
	})

	it("a clean or open run has no end tag", async () => {
		const w = await render(ctx({ status: "completed" }, [crashed[0]]))
		expect(w.find("[data-test=run-end-tag]").exists()).toBe(false)
		expect(w.find("[data-test=timeline-end-notice]").exists()).toBe(false)
		w.unmount()
	})
})
