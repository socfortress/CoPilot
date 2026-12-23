/**
 * ResultViewer (D06): the header (status, duration), one row of views (Summary | Table | JSON | Inputs, a view the
 * block has nothing for left out), the Summary (times, decided by, the summary in full, an error in full), the
 * hidden-characters banner, the full view; and in the right pane (`pane`): no header of its own, a host's extra view
 * (the Log), the footer saying who the block ran as, and Copy.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { saveAs } from "file-saver"
import { NModal } from "naive-ui"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick } from "vue"
import { pretty } from "../resultShape"
import ResultViewer from "../ResultViewer.vue"
import { bigResult, EVENT_COUNT, RLO } from "./fixtures/bigResult"
import { alertCommentResult, forEachResult, scalarFilterResult, velociraptorCommandResult } from "./fixtures/truncation"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))
const copy = vi.hoisted(() => vi.fn<(text: string) => Promise<void>>().mockResolvedValue(undefined))
vi.mock("@vueuse/core", async importOriginal => ({
	...(await importOriginal<typeof import("@vueuse/core")>()),
	useClipboard: () => ({ copy, copied: { value: false }, isSupported: { value: true }, text: { value: "" } })
}))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}

beforeAll(() => vi.stubGlobal("ResizeObserver", NoResize))
afterAll(() => vi.unstubAllGlobals())

async function render(result: Record<string, unknown> | null) {
	const w = mount(ResultViewer, { props: { result: result as never, nodeId: "es1", label: "event_search_1" }, attachTo: document.body })
	await flushPromises()
	return w
}

describe("resultViewer", () => {
	it("heads the result with its status, duration, times and the summary in full", async () => {
		const summary = `Found 1,284 events on ${"host-".repeat(80)}end`
		const w = await render({
			status: "ok",
			summary,
			data: bigResult(),
			started_at: "2026-11-13T14:02:11",
			finished_at: "2026-11-13T14:02:13",
			decided_by: "analyst1"
		})
		expect(w.text()).toContain("event_search_1")
		expect(w.text()).toContain("OK")
		// RB-19: whole-second times (MySQL DATETIME) read "2 s", never a falsely precise "2.0 s"
		expect(w.find(".rv-head").text()).toContain("2 s")
		expect(w.text()).not.toContain("2.0 s")
		expect(w.find("time").attributes("datetime")).toBe("2026-11-13T14:02:11.000Z")
		expect(w.text()).toContain("Approved by analyst1")
		expect(w.text()).toContain(summary)
		expect(w.text()).toContain("Open full view")
		for (const tab of ["Summary", "Table (3 lists)", "JSON"]) expect(w.text()).toContain(tab)
	})

	it("shows an error first and in full, and says how many values hide characters", async () => {
		const error = `Velociraptor said: ${"x".repeat(600)} END${RLO}`
		const w = await render({ status: "error", summary: "", error, data: { note: `a${RLO}b` } })
		const pre = w.find("pre.rv-err")
		expect(pre.text()).toContain("END⟨U+202E⟩")
		expect(pre.text()).toContain("x".repeat(600))
		expect(w.element.textContent).not.toContain(RLO)
		expect(w.text()).toContain("1 value contains hidden or direction-changing")
	})

	it("says when there is nothing to show", async () => {
		expect((await render({ status: "running", summary: "", started_at: "2026-11-13T14:02:11" })).text()).toContain("No result yet")
		expect((await render({ status: "empty", summary: "nothing" })).text()).toContain("This block returned no data")
	})
})

describe("resultViewer states", () => {
	it("words the empty state by status: only a block that ran 'returned no data'", async () => {
		const cases: [string, string][] = [
			["skipped", "This block didn't run"],
			["blocked", "This block didn't run"],
			["denied", "Not run: approval denied"],
			["expired", "Not run: approval expired"],
			["awaiting_approval", "Waiting for a decision"],
			["awaiting_prompt", "Waiting for a decision"],
			["withdrawn", "Not run: withdrawn by the launcher"],
			["cancelled", "Not run: the run was cancelled"],
			["dismissed", "Not run again: dismissed after an interruption"],
			["interrupted", "Interrupted: this block may have run part of the way"],
			["ok", "This block returned no data"]
		]
		for (const [status, text] of cases) {
			const w = await render({ status, summary: "" })
			expect(w.find(".rv-empty").text()).toBe(text)
			w.unmount()
		}
	})

	it("shows Finished only for a block that has finished, never a stale one while it runs or waits again", async () => {
		const stale = { summary: "", started_at: "2026-11-13T14:05:00", finished_at: "2026-11-13T14:03:00" }
		const running = await render({ status: "running", ...stale })
		expect(running.text()).not.toContain("Finished")
		expect(running.text()).toContain("running")
		running.unmount()
		const waiting = await render({ status: "awaiting_approval", summary: "", started_at: "2026-11-13T14:02:00", finished_at: "2026-11-13T14:03:00" })
		expect(waiting.text()).not.toContain("Finished")
		expect(waiting.find(".rv-head").text()).not.toContain("1m")
		waiting.unmount()
		const done = await render({ status: "ok", summary: "", started_at: "2026-11-13T14:02:00", finished_at: "2026-11-13T14:02:02" })
		expect(done.text()).toContain("Finished")
		done.unmount()
	})
})

describe("resultViewer find and full view", () => {
	it("find switches to the JSON tab and marks the value that hides a character", async () => {
		const w = await render({ status: "ok", summary: "", data: { plain: "x", note: `a${RLO}b` } })
		await w.findAll("button").find(b => b.text() === "Find")?.trigger("click")
		await flushPromises()
		await nextTick()
		await flushPromises()
		expect(w.text()).toContain("1 of 1 matches")
		const row = w.findAll(".jt-json [data-path]").find(r => r.attributes("data-path") === JSON.stringify(["note"]))
		expect(row?.classes()).toContain("jt-current")
		expect(row?.text()).toContain("\"a⟨U+202E⟩b\"")
		w.unmount()
	})

	it("opens the same result at near full screen, with no second full-view button, and downloads it whole", async () => {
		const data = bigResult()
		const summary = "Found 1,284 events"
		const w = await render({ status: "ok", summary, data })
		await w.findAll("button").find(b => b.text().includes("Open full view"))?.trigger("click")
		await flushPromises()
		const modal = document.body.querySelector<HTMLElement>(".rv-modal")
		expect(modal).toBeTruthy()
		expect(modal?.classList.contains("rb-scope")).toBe(true)
		expect(modal?.style.width).toBe("92vw")
		expect(modal?.style.height).toBe("88vh")
		expect(modal?.textContent).toContain(summary)
		expect(modal?.textContent).toContain("Table (3 lists)")
		expect([...(modal?.querySelectorAll("button") ?? [])].some(b => b.textContent?.includes("Open full view"))).toBe(false)

		const jsonTab = [...(modal?.querySelectorAll<HTMLElement>("[role=tab]") ?? [])].find(t => t.textContent?.trim() === "JSON")
		jsonTab?.click()
		await flushPromises()
		;[...(modal?.querySelectorAll<HTMLButtonElement>("button") ?? [])].find(b => b.textContent === "Download .json")?.click()
		const calls = vi.mocked(saveAs).mock.calls
		const text = await (calls[calls.length - 1][0] as Blob).text()
		expect(text).toBe(pretty(data))
		expect(JSON.parse(text).events).toHaveLength(EVENT_COUNT)
		w.unmount()
	})

	it("an Escape that clears the JSON search leaves the full view open", async () => {
		const w = await render({ status: "ok", summary: "", data: { a: "find me", b: 2 } })
		const outerJson = w.findAll("[role=tab]").find(t => t.text().trim() === "JSON")
		await outerJson?.trigger("click")
		await flushPromises()
		await w.findAll("button").find(b => b.text().includes("Open full view"))?.trigger("click")
		await flushPromises()
		const modal = () => document.body.querySelector<HTMLElement>(".rv-modal")
		const input = modal()?.querySelector<HTMLInputElement>("input[type=search]")
		expect(input).toBeTruthy()
		if (!input) return
		input.value = "find"
		input.dispatchEvent(new Event("input", { bubbles: true }))
		input.focus()
		input.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true }))
		await flushPromises()
		// naive-ui closes a modal on an Escape that reaches the window: this one must not.
		expect(w.findComponent(NModal).props("show")).toBe(true)
		expect(input.value).toBe("")

		// With nothing to clear, Escape still closes the full view as usual.
		input.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true }))
		await flushPromises()
		expect(w.findComponent(NModal).props("show")).toBe(false)
		w.unmount()
	})
})

describe("resultViewer truncation note (D21)", () => {
	const tableTab = (w: Awaited<ReturnType<typeof render>>) => w.findAll("[role=tab]").find(t => t.text().trim().startsWith("Table"))
	const summaryCut = (parts: string[]) =>
		document.body.querySelector(`.jt-summary [data-path='${JSON.stringify(parts)}'] .jt-cut`)?.textContent?.trim()

	it("says a velociraptor_command cut its results on the Summary row, the Table and the full view", async () => {
		const w = await render({ status: "ok", summary: "Ran a Windows.System.PowerShell command on web-01", data: velociraptorCommandResult().data })
		expect(summaryCut(["results"])).toBe("Showing 100 of 412 results")
		await tableTab(w)?.trigger("click")
		await flushPromises()
		expect(w.find(".rt-cut").text()).toBe("Showing 100 of 412 results")
		await w.findAll("button").find(b => b.text().includes("Open full view"))?.trigger("click")
		await flushPromises()
		expect(document.body.querySelector(".rv-modal .rt-cut")?.textContent?.trim()).toBe("Showing 100 of 412 results")
		w.unmount()
	})

	it("shows no note for an alert_comment whose comment was cut", async () => {
		const w = await render({ status: "ok", summary: "Commented on alert #7", data: alertCommentResult().data })
		expect(document.body.querySelector(".jt-cut")).toBeNull()
		expect(document.body.querySelector(".rt-cut")).toBeNull()
		expect(w.text()).not.toContain("Showing")
		expect(w.text()).not.toContain("Table (")
		w.unmount()
	})

	it("says a filter over plain values cut its items, on the Summary row (there is no table)", async () => {
		const w = await render({ status: "ok", summary: "Kept 200 of 300", data: scalarFilterResult().data })
		expect(w.text()).not.toContain("Table (")
		expect(summaryCut(["items"])).toBe("Showing 200 of 300 items")
		w.unmount()
	})

	it("says a for-each over 250 items ran 200, on the Summary row and the table it opens", async () => {
		const w = await render({ status: "ok", summary: "Ran 200 items", data: forEachResult().data })
		expect(summaryCut(["items"])).toBe("Showing 200 of 250 items")
		await tableTab(w)?.trigger("click")
		await flushPromises()
		expect(w.find(".rt-cut").text()).toBe("Showing 200 of 250 items")
		w.unmount()
	})
})

// D33/D34 review: a cancel stamps the canceller as decided_by (no approval), and an interrupted block that may have run
// reads so in the Data pane's header as it does on its card.
describe("resultViewer cancelled and interrupted headers", () => {
	it("a cancelled block names who cancelled it, never 'Decided by' or 'Approved by'", async () => {
		const w = await render({ status: "cancelled", summary: "Run cancelled", decided_by: "ana" })
		expect(w.text()).toContain("Cancelled by ana")
		expect(w.text()).not.toContain("Decided by")
		expect(w.text()).not.toContain("Approved by")
		w.unmount()
	})

	it("an interrupted block whose data says may_have_run reads 'Interrupted — may have run'", async () => {
		const w = await render({ status: "interrupted", summary: "", data: { may_have_run: true } })
		expect(w.text()).toContain("Interrupted — may have run")
		w.unmount()
		const plain = await render({ status: "interrupted", summary: "", data: { may_have_run: false } })
		expect(plain.text()).toContain("Interrupted")
		expect(plain.text()).not.toContain("may have run")
		plain.unmount()
	})
})

describe("resultViewer inputs (R21)", () => {
	it("lists each input on the Inputs view with its value, source chip and untrusted marker; the Summary has the duration", async () => {
		const w = mount(ResultViewer, {
			props: {
				result: {
					status: "ok",
					summary: "done",
					data: { a: 1 },
					resolved_inputs: { ip: "<b>203.0.113.7</b>", cmd: { truncated: true, preview: "Get-Process", bytes: 9000 } },
					input_sources: { ip: { kind: "node", node: "vt1", path: "data.ip", untrusted: true }, cmd: { kind: "literal", untrusted: false } },
					duration_ms: 1290
				} as never,
				nodeId: "es1",
				label: "event_search_1",
				blockLabels: { vt1: "VirusTotal lookup" }
			}
		})
		await flushPromises()
		const box = w.find(".rv-inputs")
		expect(box.exists()).toBe(true)
		expect(box.text()).toContain("Inputs")
		const rows = box.findAll(".rv-input")
		expect(rows.length).toBe(2)
		expect(rows[0].text()).toContain("<b>203.0.113.7</b>")
		expect(rows[0].find("b").exists()).toBe(false)
		expect(rows[0].find(".rv-input-src").text()).toBe("← VirusTotal lookup.data.ip")
		expect(rows[0].find(".rv-input-untrusted").text()).toContain("untrusted")
		expect(rows[1].find(".rv-input-cut").text()).toBe("(cut · whole value is 9,000 bytes)")
		expect(rows[1].find(".rv-input-untrusted").exists()).toBe(false)
		expect(w.find(".rv-times").text()).toContain("Took 1.3 s")
		// a view of its own, after the output's: listed in the row of views, and shown when picked
		expect(w.findAll("[role=tab]").map(t => t.text())).toEqual(["Summary", "JSON", "Inputs"])
		const shown = (el: Element) => (el as HTMLElement).style.display !== "none"
		expect(shown(box.element)).toBe(false)
		await w.get("[data-testid=data-block-tab-inputs]").trigger("click")
		expect(shown(box.element)).toBe(true)
		expect(w.get("[data-testid=data-block-tab-inputs]").attributes("aria-selected")).toBe("true")
		expect(shown(w.get(".rv-summary").element.closest("[role=tabpanel]") as Element)).toBe(false)
	})

	it("an older run without the fields shows nothing new: no Inputs view", async () => {
		const w = await render({ status: "ok", summary: "done", data: { a: 1 } })
		expect(w.find(".rv-inputs").exists()).toBe(false)
		expect(w.findAll("[role=tab]").map(t => t.text())).toEqual(["Summary", "JSON"])
		expect(w.text()).not.toContain("Took")
	})
})

// PB-10: an answered Prompt block names who answered it, never "Approved by"
describe("resultViewer names who answered a prompt (PB-10)", () => {
	it("an answered prompt reads 'Answered by', by its data", async () => {
		const w = await render({ status: "ok", data: { question: "Contain?", answer: "Yes", options: ["Yes", "No"] }, decided_by: "alice" })
		expect(w.text()).toContain("Answered by alice")
		expect(w.text()).not.toContain("Approved by")
	})

	it("an answered prompt reads 'Answered by', by its type", async () => {
		const w = await render({ status: "ok", node_type: "prompt", data: { answer: "Yes" }, decided_by: "alice" })
		expect(w.text()).toContain("Answered by alice")
		expect(w.text()).not.toContain("Approved by")
	})

	it("an approved change still reads 'Approved by'", async () => {
		const w = await render({ status: "ok", node_type: "velociraptor_quarantine", data: { flow_id: "F.1" }, decided_by: "bob" })
		expect(w.text()).toContain("Approved by bob")
		expect(w.text()).not.toContain("Answered by")
	})
})

// One row of views: a view the block has nothing for is not listed; the Table's CSV sits at the row's end.
describe("resultViewer: the row of views", () => {
	const tabs = (w: Awaited<ReturnType<typeof render>>) => w.findAll("[role=tab]").map(t => t.text())

	it("lists Summary only for a block with no data, and Table only when the output holds a list", async () => {
		const none = await render({ status: "skipped", summary: "" })
		expect(tabs(none)).toEqual(["Summary"])
		none.unmount()
		const plain = await render({ status: "ok", summary: "", data: { a: 1 } })
		expect(tabs(plain)).toEqual(["Summary", "JSON"])
		plain.unmount()
		const lists = await render({ status: "ok", summary: "", data: { rows: [{ pid: 1 }, { pid: 2 }] } })
		expect(tabs(lists)).toEqual(["Summary", "Table (2 rows)", "JSON"])
		lists.unmount()
	})

	it("the tabs are native tabs that say which is selected, and keep an opened view mounted", async () => {
		const w = await render({ status: "ok", summary: "", data: { rows: [{ pid: 1 }, { pid: 2 }] } })
		const tab = (key: string) => w.get(`[data-testid=data-block-tab-${key}]`)
		expect(tab("summary").attributes("aria-selected")).toBe("true")
		expect(tab("summary").classes()).toContain("rbc-tab")
		expect(w.get("[role=tablist]").classes()).toEqual(expect.arrayContaining(["rbc-tabs", "rbc-tabs--sm"]))
		// Table mounts when first opened
		expect(w.find(".rb-rt").exists()).toBe(false)
		await tab("table").trigger("click")
		await flushPromises()
		expect(tab("table").attributes("aria-selected")).toBe("true")
		expect(tab("summary").attributes("aria-selected")).toBe("false")
		expect(w.find(".rb-rt").exists()).toBe(true)
		// and stays (its sorting, widths and search survive a switch)
		await tab("json").trigger("click")
		await flushPromises()
		expect(w.find(".rb-rt").exists()).toBe(true)
		expect((w.get(".rb-rt").element.closest("[role=tabpanel]") as HTMLElement).style.display).toBe("none")
		w.unmount()
	})

	it("cSV is offered on the Table view only, and downloads the rows shown", async () => {
		const w = await render({ status: "ok", summary: "", data: { rows: [{ pid: 4812, name: "powershell.exe" }, { pid: 772, name: "svchost.exe" }] } })
		expect(w.find("[data-test=rv-csv]").exists()).toBe(false)
		await w.get("[data-testid=data-block-tab-table]").trigger("click")
		await flushPromises()
		vi.mocked(saveAs).mockClear()
		await w.get("[data-test=rv-csv]").trigger("click")
		const calls = vi.mocked(saveAs).mock.calls
		expect(calls).toHaveLength(1)
		const text = await (calls[0][0] as Blob).text()
		expect(text).toContain("powershell.exe")
		expect(text).toContain("svchost.exe")
		expect(String(calls[0][1])).toMatch(/\.csv$/)
		// the table's own foot keeps the other exports, and no second CSV download
		expect(w.findAll(".rt-foot-actions button").map(b => b.text())).toEqual(["Copy CSV", "Copy JSON", "Download JSON"])
		w.unmount()
	})

	it("says under the data that a fetching block's output is untrusted, and nothing for any other block", async () => {
		const plain = await render({ status: "ok", summary: "3 rows", data: { rows: [{ pid: 1 }] } })
		expect(plain.find("[data-test=rv-untrusted-note]").exists()).toBe(false)
		plain.unmount()
		const w = mount(ResultViewer, {
			props: { result: { status: "ok", summary: "3 rows", data: { rows: [{ pid: 1 }] } } as never, nodeId: "c1", label: "collect_1", untrusted: true },
			attachTo: document.body
		})
		await flushPromises()
		expect(w.get("[data-test=rv-untrusted-note]").text()).toContain("Untrusted data: shown as text only")
		w.unmount()
	})
})

// In the right pane the block's header is the pane's own: the viewer fills the pane between its views and a footer.
describe("resultViewer in the right pane (pane)", () => {
	async function pane(result: Record<string, unknown>, props: Record<string, unknown> = {}, slots: Record<string, () => unknown> = {}) {
		const w = mount(ResultViewer, {
			props: { result: result as never, nodeId: "c1", label: "collect_1", pane: true, ...props },
			slots: slots as never,
			attachTo: document.body
		})
		await flushPromises()
		return w
	}

	it("draws no header of its own, a short Table tab, and Open full view as an icon", async () => {
		const w = await pane({ status: "ok", summary: "", data: { rows: [{ pid: 1 }, { pid: 2 }] } })
		expect(w.find(".rv-head").exists()).toBe(false)
		expect(w.findAll("[role=tab]").map(t => t.text())).toEqual(["Summary", "Table", "JSON"])
		expect(w.get("[data-testid=data-block-tab-table]").attributes("title")).toBe("Table (2 rows)")
		const open = w.get("[data-test=rv-open-full]")
		expect(open.text()).toBe("")
		expect(open.attributes("aria-label")).toBe("Open full view")
		await open.trigger("click")
		await flushPromises()
		expect(document.body.querySelector(".rv-modal")).toBeTruthy()
		w.unmount()
	})

	it("the table's tools stay closed until asked; a search left on is said, with the way back", async () => {
		const w = await pane({ status: "ok", summary: "", data: { rows: [{ pid: 1 }, { pid: 22 }] } })
		expect(w.find("[data-test=rv-table-tools]").exists()).toBe(false)
		await w.get("[data-testid=data-block-tab-table]").trigger("click")
		await flushPromises()
		const tools = w.get("[data-test=rv-table-tools]")
		expect(tools.attributes("aria-expanded")).toBe("false")
		// the rows start right under the views: no list name, no toolbar; the counts stay
		expect(w.find(".rt-bar").exists()).toBe(false)
		expect(w.find(".rt-foot").text()).toContain("2 rows · 1 column")
		await tools.trigger("click")
		expect(tools.attributes("aria-expanded")).toBe("true")
		expect(w.find(".rt-field").text()).toContain("rows")
		for (const command of ["Columns", "Wrap", "Compact rows", "Copy CSV", "Copy JSON", "Download JSON"]) expect(w.text()).toContain(command)
		expect(w.find("[data-test=rt-show-all]").exists()).toBe(false)
		await w.get(".rt-search input").setValue("22")
		await tools.trigger("click")
		expect(w.find(".rt-search").exists()).toBe(false)
		// the search applies after its debounce
		await vi.waitFor(() => expect(w.find(".rt-foot").text()).toContain("1 of 2 rows"))
		await w.get("[data-test=rt-show-all]").trigger("click")
		await vi.waitFor(() => expect(w.find(".rt-foot").text()).not.toContain("of 2 rows"))
		expect(w.find("[data-test=rt-show-all]").exists()).toBe(false)
		w.unmount()
	})

	it("a choice of lists and a cut result's note show with the tools closed", async () => {
		const w = await pane({ status: "ok", summary: "", data: { a: [{ x: 1 }], b: [{ y: 1 }], truncated: { field: "a", kept: 1, total: 9 } } })
		await w.get("[data-testid=data-block-tab-table]").trigger("click")
		await flushPromises()
		expect(w.findAll(".rt-field")).toHaveLength(2)
		expect(w.find(".rt-cut").text()).toBe("Showing 1 of 9 a")
		expect(w.find(".rt-toolbar").exists()).toBe(false)
		w.unmount()
	})

	it("adds the host's views after its own and draws them in the host's slot", async () => {
		const w = await pane(
			{ status: "ok", summary: "", data: { a: 1 } },
			{ extraTabs: [{ key: "log", label: "Log" }] },
			{ log: () => h("div", { class: "log-slot" }, "the block's log") }
		)
		expect(w.findAll("[role=tab]").map(t => t.text())).toEqual(["Summary", "JSON", "Log"])
		expect(w.find(".log-slot").exists()).toBe(false)
		await w.get("[data-testid=data-block-tab-log]").trigger("click")
		expect(w.find(".log-slot").exists()).toBe(true)
		expect(w.emitted("update:tab")?.at(-1)).toEqual(["log"])
		// the host moves the view too (v-model:tab)
		await w.setProps({ tab: "json" })
		await flushPromises()
		expect(w.get("[data-testid=data-block-tab-json]").attributes("aria-selected")).toBe("true")
		expect(w.find(".log-slot").exists()).toBe(false)
		w.unmount()
	})

	it("a view the block has nothing for falls back to the Summary", async () => {
		const w = await pane({ status: "ok", summary: "", data: { a: 1 } }, { tab: "table" })
		expect(w.get("[data-testid=data-block-tab-summary]").attributes("aria-selected")).toBe("true")
		w.unmount()
	})

	it("the footer says who the block ran as and for how long; a dry run says nothing ran; a block that didn't run says nothing", async () => {
		const ran = await pane({ status: "ok", summary: "", data: { a: 1 }, duration_ms: 12000, duration_precision: "s" }, { ranAs: "demo_admin" })
		expect(ran.get("[data-test=rv-ran]").text()).toBe("Ran as demo_admin · 12 s")
		ran.unmount()
		const anon = await pane({ status: "ok", summary: "", data: { a: 1 }, duration_ms: 1290 })
		expect(anon.get("[data-test=rv-ran]").text()).toBe("Took 1.3 s")
		anon.unmount()
		const dry = await pane({ status: "ok", summary: "Dry run — would execute", data: { dry_run: true } }, { ranAs: "demo_admin" })
		expect(dry.get("[data-test=rv-ran]").text()).toBe("Dry run: nothing ran")
		dry.unmount()
		const skipped = await pane({ status: "skipped", summary: "" }, { ranAs: "demo_admin" })
		expect(skipped.get("[data-test=rv-ran]").text()).toBe("")
		skipped.unmount()
	})

	it("copy copies the whole result as JSON and says so; it is disabled without data, and the JSON view leaves its own 'Copy all' out", async () => {
		const data = { a: 1, rows: [{ pid: 1 }] }
		const w = await pane({ status: "ok", summary: "", data })
		copy.mockClear()
		await w.get("[data-test=rv-copy]").trigger("click")
		await flushPromises()
		expect(copy).toHaveBeenCalledWith(pretty(data))
		expect(w.get(".rv-copied").text()).toBe("Copied the whole result")
		await w.get("[data-testid=data-block-tab-json]").trigger("click")
		await flushPromises()
		const tools = w.findAll(".jt-json .jt-tool").map(b => b.text())
		expect(tools).toContain("Download .json")
		expect(tools).not.toContain("Copy all")
		w.unmount()
		const none = await pane({ status: "skipped", summary: "" })
		expect(none.get("[data-test=rv-copy]").attributes("disabled")).toBeDefined()
		none.unmount()
		// on its own (the expanded run, the full view) the JSON view keeps "Copy all": there is no footer there
		const card = await render({ status: "ok", summary: "", data })
		expect(card.find("[data-test=rv-copy]").exists()).toBe(false)
		await card.get("[data-testid=data-block-tab-json]").trigger("click")
		await flushPromises()
		expect(card.findAll(".jt-json .jt-tool").map(b => b.text())).toContain("Copy all")
		card.unmount()
	})
})
