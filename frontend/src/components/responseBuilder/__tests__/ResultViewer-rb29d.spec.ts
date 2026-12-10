/**
 * RB-29D: a stored result cut to its size limit (RB-29's `result_cut`) says so in the result viewer (the Data pane and
 * "Open full view"), beside D21's truncation notes: the server's fixed note, the limit in human units, how many values
 * were shortened, a for-each's `items` cut on its Summary row and in its table, and the items each cut to their own
 * limit. Nothing is cut further; a result with no `result_cut` shows nothing new. A summary or error the backend cut
 * (ending with its fixed note) is shown whole.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { RESULT_CUT_NOTE } from "../resultShape"
import ResultViewer from "../ResultViewer.vue"
import { BACKEND_RESULT_CUT_NOTE, BACKEND_TEXT_CUT_NOTE } from "./fixtures/backendTexts"
import { forEachResult, recs, velociraptorCommandResult } from "./fixtures/truncation"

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

const MB2 = 2 * 1024 * 1024
const KB64 = 64 * 1024

async function render(result: Record<string, unknown>) {
	const w = mount(ResultViewer, { props: { result: result as never, nodeId: "n1", label: "block_1" }, attachTo: document.body })
	await flushPromises()
	return w
}
type W = Awaited<ReturnType<typeof render>>
const tableTab = (w: W) => w.findAll(".n-tabs-tab").find(t => t.text().trim().startsWith("Table"))
const row = (parts: string[]) => document.body.querySelector(`.jt-summary [data-path='${JSON.stringify(parts)}']`)

/** A single result whose `events` list the backend cut for size (its `truncated` restamped, as bound_data does). */
function cutSingle() {
	return {
		host: "web-01",
		events: recs(37),
		truncated: { field: "events", kept: 37, total: 412 },
		result_cut: { note: BACKEND_RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 2 }
	}
}

/** A for-each over 250 items that ran 200, whose `items` were cut to 37 for size (`truncated` kept as it ran). */
function cutForEach() {
	const base = forEachResult(250, 200).data
	return { ...base, items: recs(37), result_cut: { note: BACKEND_RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 1, field: "items", kept: 37, of: 200 } }
}

function noClamp(w: W) {
	expect(w.html()).not.toMatch(/line-clamp|text-overflow|…/)
}

describe("resultViewer: a result cut to its size limit (RB-29D)", () => {
	it("a single cut result says the server's note, the limit and how many values were shortened, beside D21's row note", async () => {
		const w = await render({ status: "ok", summary: "Found 412 events", data: cutSingle() })
		const note = w.find("[data-test=rv-result-cut]")
		expect(note.exists()).toBe(true)
		expect(note.attributes("role")).toBe("note")
		// the note reads as its own sentence, then the details (never "…size limit Size limit")
		expect(note.find("strong").text()).toBe(`${RESULT_CUT_NOTE}.`)
		expect(note.text()).toBe(`${RESULT_CUT_NOTE}. The limit is 2 MB. 2 values or lists shortened or left out.`)
		expect(row(["events"])?.querySelector(".jt-cut")?.textContent?.trim()).toBe("Showing 37 of 412 events")
		// a single result's list cut is said by D21 (restamped), never twice
		expect(document.body.querySelector("[data-test=jt-size-cut]")).toBeNull()
		noClamp(w)
		w.unmount()
	})

	it("a for-each's items cut shows D21's note and the size note on the items row, none on results, and both in its table", async () => {
		const w = await render({ status: "ok", summary: "Ran 200 items", data: cutForEach() })
		const items = row(["items"])
		const texts = [...(items?.querySelectorAll(".jt-cut") ?? [])].map(e => e.textContent?.trim())
		expect(texts).toContain("The block kept 200 of 250 items; this list holds 37")
		expect(items?.querySelector("[data-test=jt-size-cut]")?.textContent?.trim()).toBe("37 of 200 items kept within the stored result's 2 MB size limit")
		expect(row(["results"])?.querySelector("[data-test=jt-size-cut]")).toBeNull()
		expect(w.find("[data-test=rv-result-cut]").text()).toContain("37 of 200 items kept within the stored result's 2 MB size limit")
		await tableTab(w)?.trigger("click")
		await flushPromises()
		const itemsButton = w.findAll(".rt-field").find(b => b.text().startsWith("items"))
		await itemsButton?.trigger("click")
		await flushPromises()
		expect(w.find(".rt-cut").text()).toBe("The block kept 200 of 250 items; this list holds 37")
		expect(w.find("[data-test=rt-size-cut]").text()).toBe("37 of 200 items kept within the stored result's 2 MB size limit")
		noClamp(w)
		w.unmount()
	})

	it("the full view says it too", async () => {
		const w = await render({ status: "ok", summary: "Found 412 events", data: cutSingle() })
		await w.findAll("button").find(b => b.text().includes("Open full view"))?.trigger("click")
		await flushPromises()
		expect(document.body.querySelector(".rv-modal [data-test=rv-result-cut]")?.textContent).toContain("The limit is 2 MB")
		w.unmount()
	})

	it("a for-each whose items were each cut to their own limit counts them", async () => {
		const cutItem = (i: number) => ({ row: i, result_cut: { note: BACKEND_RESULT_CUT_NOTE, limit_bytes: KB64, shortened: 1 } })
		const data = { count: 3, ok: 3, failed: 0, items: [cutItem(0), { row: 1 }, cutItem(2)], results: [{ status: "ok" }, { status: "ok" }, { status: "ok" }] }
		const w = await render({ status: "ok", summary: "Ran 3 items", data })
		const note = w.find("[data-test=rv-result-cut]")
		expect(note.text()).toContain("2 of 3 items were each cut to their 64 KB size limit")
		expect(note.find("strong").exists()).toBe(false)
		w.unmount()
	})

	it("a result with no result_cut shows nothing new", async () => {
		const w = await render({ status: "ok", summary: "Ran a command", data: velociraptorCommandResult().data })
		expect(w.find("[data-test=rv-result-cut]").exists()).toBe(false)
		expect(document.body.querySelector("[data-test=jt-size-cut]")).toBeNull()
		w.unmount()
	})

	it("a summary and an error the backend cut are shown whole, ending with its fixed note", async () => {
		const summary = `${"s".repeat(3990)}${BACKEND_TEXT_CUT_NOTE}`
		const error = `${"e".repeat(3990)}${BACKEND_TEXT_CUT_NOTE}`
		const w = await render({ status: "error", summary, error, data: null })
		expect(w.find(".rv-summary").text()).toBe(summary.trim())
		expect(w.find(".rv-err").text()).toBe(error.trim())
		expect(w.find(".rv-err").text().endsWith("[cut to its size limit]")).toBe(true)
		noClamp(w)
		w.unmount()
	})

	it("a note with a hidden character is shown with its marker, as text", async () => {
		const data = { x: 1, result_cut: { note: `Cut\u202E<b>here</b>`, limit_bytes: MB2, shortened: 0 } }
		const w = await render({ status: "ok", summary: "", data })
		const note = w.find("[data-test=rv-result-cut]")
		expect(note.text()).toContain("⟨U+202E⟩")
		expect(note.find("b").exists()).toBe(false)
		w.unmount()
	})
})

describe("resultTable: a size cut with no D21 note says it once (RB-29D review)", () => {
	it("a for-each that ran every item, its items cut for size, shows the size note and no D06 inference", async () => {
		const base = forEachResult(200, 200).data
		const data = {
			count: base.count,
			ok: base.ok,
			failed: base.failed,
			items: recs(37),
			results: base.results,
			result_cut: { note: BACKEND_RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 1, field: "items", kept: 37, of: 200 }
		}
		const w = await render({ status: "ok", summary: "Ran 200 items", data })
		await tableTab(w)?.trigger("click")
		await flushPromises()
		const itemsButton = w.findAll(".rt-field").find(b => b.text().startsWith("items"))
		await itemsButton?.trigger("click")
		await flushPromises()
		expect(w.find("[data-test=rt-size-cut]").text()).toBe("37 of 200 items kept within the stored result's 2 MB size limit")
		expect(w.find(".rt-cut:not([data-test=rt-size-cut])").exists()).toBe(false)
		expect(w.text()).not.toContain("The block reports")
		w.unmount()
	})
})
