/**
 * ResultViewer (D06): the header (status, duration, times, decided by, the summary in full), an error
 * first and in full, the hidden-characters banner, and the Summary | Table | JSON tabs.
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

		const jsonTab = [...(modal?.querySelectorAll<HTMLElement>(".n-tabs-tab") ?? [])].find(t => t.textContent?.trim() === "JSON")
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
		const outerJson = w.findAll(".n-tabs-tab").find(t => t.text().trim() === "JSON")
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
	const tableTab = (w: Awaited<ReturnType<typeof render>>) => w.findAll(".n-tabs-tab").find(t => t.text().trim().startsWith("Table"))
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
	it("lists each input above the output with its value, source chip and untrusted marker, and the duration", async () => {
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
		// above the output: the inputs come before the summary and the tabs
		const html = w.html()
		expect(html.indexOf("rv-inputs")).toBeLessThan(html.indexOf("rv-summary"))
	})

	it("an older run without the fields shows nothing new", async () => {
		const w = await render({ status: "ok", summary: "done", data: { a: 1 } })
		expect(w.find(".rv-inputs").exists()).toBe(false)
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
