import type { VueWrapper } from "@vue/test-utils"
/**
 * DebuggerPanel's `run` variant (the Run pane's half: the pane's own `runs-on` and `inputs` slots, the alert to run on
 * with Load and Clear alert, Dry run, Launch, Cancel and the timeline, without the log) and `runlog` (the whole run's
 * log, without the controls: the run's id with Copy id, All / Problems, the search, Wrap, Follow, Copy log and
 * Download). Cancel sits beside Launch; the run id row is not repeated in the Run pane (the outcome carries it); the
 * past runs are the pane header's History (RunHistory.spec.ts).
 */
import type { RunHistoryItem } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DebuggerPanel from "../DebuggerPanel.vue"
import { downloadText } from "../resultExport"

vi.mock("../resultExport", async importOriginal => ({ ...(await importOriginal<typeof import("../resultExport")>()), downloadText: vi.fn() }))
vi.mock("../clipboard", () => ({ writeClipboard: vi.fn(() => Promise.resolve(true)) }))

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
		nodes: ref([{ id: "a" }]),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref<number | null>(5),
		runLog: ref([]),
		replayRunId: ref(null),
		replayFrom: ref(null),
		replayWiring: ref(true),
		history: ref<RunHistoryItem[]>([]),
		loadHistory: vi.fn(() => Promise.resolve()),
		openRun: vi.fn(),
		launch: vi.fn(),
		launchGuarded: vi.fn(),
		running: ref(false),
		testAgainstAlert: vi.fn(),
		clearAlert: vi.fn(),
		selectLogBlock: vi.fn(),
		editAsNewPlaybook: vi.fn(),
		canCancelRun: ref(false),
		cancelRun: vi.fn(),
		deciding: ref<{ nodeId: string; kind: string } | null>(null),
		...over
	}
}

async function render(c: ReturnType<typeof ctx>, variant: "run" | "runlog", props: Record<string, unknown> = {}) {
	const w = mount(DebuggerPanel, { props: { variant, ...props }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	await flushPromises()
	return w
}
/** Whether an element is shown: neither it nor an ancestor up to the panel is `display: none` (v-show). */
function shown(w: VueWrapper, selector: string): boolean {
	for (let el: HTMLElement | null = w.find(selector).element as HTMLElement; el && el !== w.element; el = el.parentElement) {
		if (el.style.display === "none") return false
	}
	return true
}

describe("debuggerPanel: the Run pane's half (variant run)", () => {
	it("shows the launch controls and no log; the launch button reads Launch", async () => {
		const w = await render(ctx(), "run")
		expect(w.find('[data-test="dry-run"]').exists()).toBe(true)
		expect(w.find('[data-test="run"]').text()).toBe("Launch")
		expect(w.find(".rb-log-wrap").exists()).toBe(false)
		expect(w.find("input.rb-log-si").exists()).toBe(false)
		w.unmount()
	})

	it("doesn't repeat the run id row (the outcome carries it), and holds no History of its own (the pane's header does)", async () => {
		const w = await render(ctx(), "run")
		expect(w.find(".rb-dbg-run").exists()).toBe(false)
		expect(w.find('[data-test="run-history"]').exists()).toBe(false)
		// the Recent runs select is the all-in-one debugger's, never the Run pane's
		expect(w.find('[data-test="recent-runs-select"]').exists()).toBe(false)
		w.unmount()
	})

	it("the alert number, Load and Clear alert sit in one row; Clear alert shows with a loaded alert and calls clearAlert (RB-3)", async () => {
		const c = ctx()
		const w = await render(c, "run")
		const clear = w.find('[data-test="clear-alert"]')
		expect(clear.text()).toBe("Clear alert")
		expect(clear.attributes("type")).toBe("button")
		expect(clear.element.parentElement).toBe(w.find('[data-test="load-alert"]').element.parentElement)
		expect(clear.element.parentElement).toBe(w.find(".rb-dbg-test-id").element.parentElement)
		await clear.trigger("click")
		expect(c.clearAlert).toHaveBeenCalledTimes(1)
		c.launchedAlertId.value = null
		await flushPromises()
		expect(w.find('[data-test="clear-alert"]').exists()).toBe(false)
		w.unmount()
	})

	it("the alert number belongs to the pane's inputs editor: hidden while it is closed, unless a typed number waits to be loaded", async () => {
		// on its own (no editor around it) the field is always there
		const alone = await render(ctx(), "run")
		expect(shown(alone, ".rb-dbg-test-id")).toBe(true)
		alone.unmount()
		const w = await render(ctx(), "run", { editInputs: false })
		expect(shown(w, ".rb-dbg-test-id")).toBe(false)
		await w.setProps({ editInputs: true })
		expect(shown(w, ".rb-dbg-test-id")).toBe(true)
		// a number typed but not loaded holds Launch: the field stays in view with the note saying why
		w.findComponent({ name: "InputNumber" }).vm.$emit("update:value", 9)
		await flushPromises()
		await w.setProps({ editInputs: false })
		expect(shown(w, ".rb-dbg-test-id")).toBe(true)
		expect(w.find('[data-test="test-alert-hint"]').text()).toContain("Load this alert first")
		expect(w.find('[data-test="run"]').attributes("disabled")).toBeDefined()
		w.unmount()
	})

	it("renders the pane's `runs-on` slot first and its `inputs` slot before the commands", async () => {
		const w = mount(DebuggerPanel, {
			props: { variant: "run" },
			slots: { "runs-on": "<div class=\"slot-on\" />", "inputs": "<div class=\"slot-inputs\" />" },
			global: { provide: { [BuilderKey]: ctx() } },
			attachTo: document.body
		})
		await flushPromises()
		const top = w.find(".rb-dbg-top").element
		const order = Array.from(top.children).map(e => e.className)
		expect(order[0]).toBe("slot-on")
		expect(order.indexOf("slot-inputs")).toBeGreaterThan(order.findIndex(c => c.includes("rb-dbg-test")))
		expect(order.indexOf("slot-inputs")).toBeLessThan(order.findIndex(c => c.includes("rb-dbg-cmds")))
		w.unmount()
	})

	it("before a run, says what Dry run and Launch do and where the next run writes; with a run open that is each command's tooltip", async () => {
		const c = ctx({ runId: ref<string | null>(null), runStatus: ref(null) })
		const w = await render(c, "run")
		const help = "Dry run executes nothing. Launch keeps every gate (approval, scope, customer, host). Write-backs land on alert #5."
		expect(w.find('[data-test="launch-help"]').text()).toBe(help)
		expect(w.find('[data-test="run"]').attributes("title")).toBeUndefined()
		// nothing has run: the timeline says so
		expect(w.find('[data-test="timeline-empty"]').text()).toContain("Nothing has run yet.")
		w.unmount()
		const open = await render(ctx(), "run")
		expect(open.find('[data-test="launch-help"]').exists()).toBe(false)
		expect(open.find('[data-test="run"]').attributes("title")).toBe(help)
		expect(open.find('[data-test="dry-run"]').attributes("title")).toBe(help)
		// what the open run writes to stays said, above the commands
		expect(open.find(".rb-dbg-dest-t").text()).toBe("Write-backs act on no alert")
		open.unmount()
	})

	it("cancel run sits beside Launch, only when the server offers it, and waits while a decision is in flight", async () => {
		const c = ctx()
		const w = await render(c, "run")
		expect(w.find('[data-test="cancel-run"]').exists()).toBe(false)
		c.canCancelRun.value = true
		await flushPromises()
		const btn = w.find('[data-test="cancel-run"]')
		expect(btn.element.parentElement).toBe(w.find('[data-test="run"]').element.parentElement)
		await btn.trigger("click")
		expect(c.cancelRun).toHaveBeenCalledTimes(1)
		c.deciding.value = { nodeId: "", kind: "cancel" }
		await flushPromises()
		expect(w.find('[data-test="cancel-run"]').attributes("disabled")).toBeDefined()
		w.unmount()
	})

	it("forwards each timeline row's slot, so the Run pane can put a block's decision under its row", async () => {
		const c = ctx({
			runNodes: ref([{ node_id: "a", node_type: "quarantine_host", status: "awaiting_approval", summary: "" }]),
			nodes: ref([{ id: "a", data: { def: { type: "quarantine_host", label: "Quarantine host" }, bindings: {}, result: null } }])
		})
		const w = mount(DebuggerPanel, {
			props: { variant: "run" },
			slots: { "row-after": `<template #row-after="{ nodeId }"><span class="after-slot">{{ nodeId }}</span></template>` },
			global: { provide: { [BuilderKey]: c } },
			attachTo: document.body
		})
		await flushPromises()
		expect(w.findAll(".after-slot").map(x => x.text())).toEqual(["a"])
		w.unmount()
	})
})

describe("debuggerPanel: a simulated run in the Run pane", () => {
	it("says Simulated once, above the commands: the timeline's head doesn't repeat it", async () => {
		const c = ctx({
			runStatus: ref({ run_id: "run-1", status: "awaiting_approval", dry_run: false, simulated: true, nodes: [] }),
			runNodes: ref([{ node_id: "a", node_type: "quarantine_host", status: "awaiting_approval", summary: "" }]),
			nodes: ref([{ id: "a", data: { def: { type: "quarantine_host", label: "Quarantine host" }, bindings: {}, result: null } }])
		})
		const w = await render(c, "run")
		expect(w.find(".rb-dbg-dest").text()).toContain("Simulated")
		expect(w.find(".rb-timeline-head").text()).not.toContain("Simulated")
		w.unmount()
	})
})

describe("debuggerPanel: the whole run's log (variant runlog)", () => {
	const LOG = [
		{ ts: Date.parse("2026-11-23T10:00:00.100Z"), level: "info", nodeId: null, event: "run started", text: "Run run-1 started · 2 blocks" },
		{ ts: Date.parse("2026-11-23T10:00:01.200Z"), level: "ok", nodeId: "a", event: "OK", text: "1.1 s · done" },
		{ ts: Date.parse("2026-11-23T10:00:02.300Z"), level: "error", nodeId: "b", event: "error", text: "0.3 s · Wazuh Indexer is not configured" }
	]
	const logCtx = (over: Record<string, unknown> = {}) =>
		ctx({
			runLog: ref(LOG),
			nodes: ref([
				{ id: "a", data: { def: { type: "format", label: "Format" }, bindings: {}, result: null } },
				{ id: "b", data: { def: { type: "event_search", label: "Search" }, bindings: {}, result: null } }
			]),
			nodeLabels: ref({ a: "Collect process list", b: "Search related events" }),
			...over
		})

	it("shows the log with its filters and none of the run controls", async () => {
		const w = await render(ctx(), "runlog")
		expect(w.find(".rb-log-wrap").exists()).toBe(true)
		expect(w.find(".rb-log-filters").exists()).toBe(true)
		expect(w.find('[data-test="run"]').exists()).toBe(false)
		expect(w.find('[data-test="dry-run"]').exists()).toBe(false)
		expect(w.find('[data-test="run-history"]').exists()).toBe(false)
		w.unmount()
	})

	it("names the run by its whole id, with Copy id, and says how it was launched", async () => {
		const w = await render(logCtx({ runStatus: ref({ run_id: "run-1", status: "completed", dry_run: true }) }), "runlog")
		const run = w.find('[data-test="log-run"]')
		expect(run.find(".rb-log-run-id").text()).toBe("run-1")
		const copy = run.find('[data-test="log-copy-id"]')
		expect(copy.text()).toBe("Copy id")
		const { writeClipboard } = await import("../clipboard")
		await copy.trigger("click")
		expect(writeClipboard).toHaveBeenCalledWith("run-1")
		expect(w.find('[data-test="log-run-mode"]').text()).toBe("Dry run")
		w.unmount()
		// a real, unsimulated run carries no mode tag; with no run there is no id row
		const real = await render(logCtx(), "runlog")
		expect(real.find('[data-test="log-run-mode"]').exists()).toBe(false)
		real.unmount()
		const none = await render(ctx({ runId: ref<string | null>(null), runStatus: ref(null) }), "runlog")
		expect(none.find('[data-test="log-run"]').exists()).toBe(false)
		none.unmount()
	})

	it("filters by All or Problems (with their count); the selected block's entries are its own Log tab", async () => {
		const w = await render(logCtx(), "runlog")
		const filters = w.findAll(".rb-log-fbtn")
		expect(filters.map(f => f.text())).toEqual(["All", "Problems · 1"])
		expect(filters.map(f => f.attributes("aria-pressed"))).toEqual(["true", "false"])
		expect(w.findAll(".rb-log-row")).toHaveLength(3)
		await filters[1].trigger("click")
		expect(filters.map(f => f.attributes("aria-pressed"))).toEqual(["false", "true"])
		expect(w.findAll(".rb-log-row")).toHaveLength(1)
		w.unmount()
	})

	it("an entry reads its time of day, its event word, the block's name and its detail; its dot follows its level; a click selects its block", async () => {
		const c = logCtx()
		const w = await render(c, "runlog")
		const lines = w.findAll(".rb-log-line")
		const first = lines[1]
		// the time of day (the whole stamp is the title), the event, then the block
		expect(first.find(".rb-log-time").text()).toMatch(/^\d{2}:\d{2}:\d{2}\.\d{3}$/)
		expect(first.find(".rb-log-time").attributes("title")).toMatch(/^2026-11-23 \d{2}:\d{2}:\d{2}\.\d{3}$/)
		expect(first.find(".rb-log-ev").text()).toBe("OK")
		expect(first.find(".rb-log-who").text()).toBe("Collect process list")
		expect(first.find(".rb-log-txt").text()).toBe("1.1 s · done")
		expect(lines.map(l => l.find(".rb-log-dot").classes().filter(k => k.startsWith("rbc-dot--"))[0])).toEqual(["rbc-dot--off", "rbc-dot--ok", "rbc-dot--err"])
		await first.trigger("click")
		expect(c.selectLogBlock).toHaveBeenCalledWith("a")
		// a run-level line names no block, selects nothing and is no button
		expect(lines[0].find(".rb-log-ev").text()).toBe("run started")
		expect(lines[0].find(".rb-log-who").exists()).toBe(false)
		expect(lines[0].attributes("role")).toBeUndefined()
		expect(w.find(".rb-log-foot").text()).toContain("An entry selects its block")
		w.unmount()
	})

	it("download offers the log as text and the run as JSON", async () => {
		vi.mocked(downloadText).mockClear()
		const w = await render(logCtx(), "runlog")
		expect(w.find('[data-test="log-download"]').text()).toBe("Download")
		const menu = w.findComponent({ name: "Dropdown" })
		expect((menu.props("options") as { key: string; label: string }[]).map(o => o.key)).toEqual(["log", "json"])
		menu.vm.$emit("select", "log")
		menu.vm.$emit("select", "json")
		const calls = vi.mocked(downloadText).mock.calls
		expect(calls).toHaveLength(2)
		expect(calls[0][0]).toContain("Wazuh Indexer is not configured")
		expect(String(calls[0][1])).toMatch(/\.log$/)
		expect(JSON.parse(calls[1][0] as string).run_id).toBe("run-1")
		expect(String(calls[1][1])).toMatch(/\.json$/)
		w.unmount()
	})
})
