/**
 * PB-10: the Debugger shows the viewed run's own entity values (its status's `entities`), never Run inputs edited since,
 * in an expanded entry and in "Download run .json"; an expanded entry is tracked by a stable key, so it stays the same
 * entry when an earlier one is added, and nothing stays expanded when another run opens.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DebuggerPanel from "../DebuggerPanel.vue"
import { downloadText } from "../resultExport"

vi.mock("../resultExport", async importOriginal => ({
	...(await importOriginal<typeof import("../resultExport")>()),
	downloadText: vi.fn()
}))

const TS = Date.UTC(2026, 11, 7, 10, 0, 0)

function nodesFixture() {
	return [
		{
			id: "n1",
			data: { def: { type: "agent_info" }, bindings: { hostname: { entity: "host" } }, result: { status: "ok", summary: "done", data: { verdict: "clean" } } }
		},
		{ id: "n2", data: { def: { type: "virustotal_ioc" }, bindings: {}, result: { status: "ok", summary: "seen", data: { verdict: "bad" } } } }
	]
}

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
beforeEach(() => vi.mocked(downloadText).mockClear())
afterAll(() => vi.unstubAllGlobals())

function ctx() {
	return {
		runId: ref("run-1"),
		runStatus: ref<Record<string, unknown> | null>({ status: "completed", dry_run: false, entities: { host: "web-01" } }),
		runNodes: ref([]),
		nodeLabels: ref({ n1: "Host info", n2: "Check IOC" }),
		typeLabels: ref({}),
		selectedId: ref(null),
		nodes: ref(nodesFixture()),
		entities: reactive<Record<string, string>>({ host: "db-02" }),
		customerCode: ref(""),
		launchedAlertId: ref<number | null>(null),
		runLog: ref([
			{ ts: TS, level: "ok", nodeId: "n1", event: "OK", text: "done" },
			{ ts: TS + 1000, level: "ok", nodeId: "n2", event: "OK", text: "seen" }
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
async function render(c: ReturnType<typeof ctx>) {
	const w = mount(DebuggerPanel, { props: { variant: "debugger" }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	mounted.push(w)
	await flushPromises()
	return w
}
afterAll(() => mounted.forEach(w => w.unmount()))

function rowFor(w: VueWrapper, label: string) {
	const row = w.findAll(".rb-log-line").find(r => r.text().includes(label))
	if (!row) throw new Error(`no log row for ${label}`)
	return row
}

describe("the Debugger reads the viewed run's own entities (PB-10)", () => {
	it("an expanded entry shows the run's entity value, not a Run input edited since", async () => {
		const c = ctx()
		const w = await render(c)
		await rowFor(w, "Host info").trigger("click")
		await flushPromises()
		const detail = w.find(".rb-log-detail")
		expect(detail.text()).toContain("web-01")
		expect(detail.text()).not.toContain("db-02")
		c.entities.host = "db-03"
		await flushPromises()
		expect(w.find(".rb-log-detail").text()).toContain("web-01")
		expect(w.find(".rb-log-detail").text()).not.toContain("db-03")
	})

	it("download run .json writes the run's entities", async () => {
		const w = await render(ctx())
		// Download's menu holds the two files: the log as text and the run as JSON
		const menu = w.findComponent({ name: "Dropdown" })
		expect((menu.props("options") as { key: string; label: string }[]).find(o => o.key === "json")?.label).toBe("Run as JSON (run .json)")
		menu.vm.$emit("select", "json")
		const [body] = vi.mocked(downloadText).mock.calls[0] as [string, ...unknown[]]
		expect(JSON.parse(body).entities).toEqual({ host: "web-01" })
	})

	it("before the run's first status, the builder's own values are read", async () => {
		const c = ctx()
		c.runStatus.value = null
		const w = await render(c)
		await rowFor(w, "Host info").trigger("click")
		await flushPromises()
		expect(w.find(".rb-log-detail").text()).toContain("db-02")
	})
})

describe("an expanded log entry keeps a stable key (PB-10)", () => {
	it("stays the same entry when an earlier one is added, and clears when another run opens", async () => {
		const c = ctx()
		const w = await render(c)
		await rowFor(w, "Host info").trigger("click")
		await flushPromises()
		c.runLog.value = [{ ts: TS - 1000, level: "info", nodeId: "n2", event: "Started", text: "running" }, ...c.runLog.value]
		await flushPromises()
		const open = w.findAll(".rb-log-line").filter(r => r.attributes("aria-expanded") === "true")
		expect(open).toHaveLength(1)
		expect(open[0].text()).toContain("Host info")
		const controls = open[0].attributes("aria-controls") ?? ""
		const detail = document.getElementById(controls)
		expect(detail?.classList.contains("rb-log-detail")).toBe(true)
		expect(detail?.textContent ?? "").toContain("web-01")
		c.runId.value = "run-2"
		await flushPromises()
		expect(w.findAll(".rb-log-line").filter(r => r.attributes("aria-expanded") === "true")).toHaveLength(0)
		expect(w.find(".rb-log-detail").exists()).toBe(false)
	})
})
