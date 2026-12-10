/**
 * ResultTable (D06): a list of records reads as a full table with its caption and column chooser;
 * nested cells are chips (never "{...}"), a record's own `children` key never turns into tree rows,
 * and Copy CSV carries every row.
 */
import type { TableRow } from "../resultShape"
import { flushPromises, mount } from "@vue/test-utils"
import { NDataTable } from "naive-ui"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { nextTick } from "vue"
import { listFields, pathKey } from "../resultShape"
import ResultTable from "../ResultTable.vue"
import { EVENT_COUNT, flatResult } from "./fixtures/bigResult"
import { filterRecordsCut, forEachResult, recs, velociraptorCommandResult } from "./fixtures/truncation"

const copy = vi.fn(async (_text: string) => {})
vi.mock("@vueuse/core", async importOriginal => ({
	...(await importOriginal<typeof import("@vueuse/core")>()),
	useClipboard: () => ({ copy, copied: { value: false }, isSupported: { value: true }, text: { value: "" } })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}

beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	// The virtual list (above 200 rows) asks for media queries, which jsdom lacks.
	vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

function fixture() {
	const rows = Array.from({ length: 30 }, (_, i) => ({
		id: i,
		host: `host-${i}`,
		user: `user${i}`,
		severity: i % 4,
		meta: { site: `s${i}`, tags: ["a", "b"] },
		list: [i, i + 1]
	}))
	;(rows[3] as Record<string, unknown>).children = [{ id: 99 }]
	return { events: rows }
}

async function render() {
	const data = fixture()
	const fields = listFields(data)
	const w = mount(ResultTable, {
		props: { data, fields, label: "Event search", nodeId: "n1", frameHeight: "60vh", field: fields[0].key },
		attachTo: document.body
	})
	await flushPromises()
	return w
}

describe("resultTable", () => {
	it("captions every row and column and offers every column", async () => {
		const w = await render()
		expect(w.text()).toContain("30 rows · 7 columns")
		expect(w.findAll("button").some(b => b.text() === "Columns (7)")).toBe(true)
		expect(w.text()).toContain("events")
		expect(w.text()).toContain("(30)")
	})

	it("renders all 30 rows, with no tree expander for a record's own children key", async () => {
		const w = await render()
		expect(w.findAll("tbody tr")).toHaveLength(30)
		expect(w.find(".n-data-table-expand-trigger").exists()).toBe(false)
		expect(w.text()).toContain("host-29")
	})

	it("shows nested cells as count chips, never a stand-in", async () => {
		const w = await render()
		const chips = w.findAll(".rt-chip").map(c => c.text())
		expect(chips).toContain("{2 keys}")
		expect(chips).toContain("[2 items]")
		expect(chips).toContain("[1 item]")
		expect(w.text()).not.toMatch(/\{…\}|\{\.\.\.\}|\[object Object\]/)
	})

	it("copies the table as CSV: the header and all 30 rows", async () => {
		const w = await render()
		await w.findAll("button").find(b => b.text() === "Copy CSV")?.trigger("click")
		await flushPromises()
		const csv = copy.mock.calls[copy.mock.calls.length - 1][0] as string
		const lines = csv.split("\r\n")
		expect(lines).toHaveLength(31)
		expect(lines[0]).toBe("id,host,user,severity,meta,list,children")
		expect(lines[30].startsWith("29,host-29,user29,1,")).toBe(true)
		expect(w.text()).toContain("Copied 30 rows as CSV")
	})
})

describe("resultTable at size (D06 acceptance)", () => {
	it("reads '1,284 rows · 23 columns', virtual-scrolls every row and reaches the last one", async () => {
		const data = flatResult()
		const fields = listFields(data)
		const w = mount(ResultTable, {
			props: { data, fields, label: "Event search", nodeId: "n1", frameHeight: "60vh", field: fields[0].key },
			attachTo: document.body
		})
		await flushPromises()
		expect(w.text()).toContain("1,284 rows · 23 columns")
		expect(w.findAll("button").some(b => b.text() === "Columns (23)")).toBe(true)
		const table = w.findComponent(NDataTable)
		expect(table.props("virtualScroll")).toBe(true)
		const rows = table.props("data") as TableRow[]
		expect(rows).toHaveLength(EVENT_COUNT)
		expect(rows[EVENT_COUNT - 1].i).toBe(EVENT_COUNT - 1)

		// Sorting by Index, descending, puts the last row first.
		table.vm.$emit("update:sorter", { columnKey: "__index", order: "descend", sorter: true })
		await flushPromises()
		expect((w.findComponent(NDataTable).props("data") as TableRow[])[0].i).toBe(EVENT_COUNT - 1)

		// Searching the last row's own value leaves it alone on screen.
		await w.find(".rt-search input").setValue("e1283-f1")
		await new Promise(resolve => setTimeout(resolve, 260))
		await flushPromises()
		expect(w.text()).toContain("1 of 1,284 rows · 23 columns")
		expect(w.find("tbody").text()).toContain("1283")
		expect(w.find("tbody").text()).toContain("e1283-f1")
		w.unmount()
	})

	it("offers every column in the chooser and hides one on untick", async () => {
		const data = flatResult()
		const fields = listFields(data)
		const w = mount(ResultTable, {
			props: { data, fields, label: "Event search", nodeId: "n1", frameHeight: "60vh", field: fields[0].key },
			attachTo: document.body
		})
		await flushPromises()
		await w.findAll("button").find(b => b.text() === "Columns (23)")?.trigger("click")
		await flushPromises()
		const boxes = document.body.querySelectorAll<HTMLElement>(".rt-cols .n-checkbox")
		expect(boxes).toHaveLength(23)
		expect([...document.body.querySelectorAll(".rt-cols .rt-col-name")].map(n => n.textContent)).toContain("process")
		boxes[3].click()
		await flushPromises()
		expect(w.text()).toContain("1,284 rows · 22 of 23 columns")
		expect(w.findAll("button").some(b => b.text() === "Columns (22 of 23)")).toBe(true)
		w.unmount()
	})
})

describe("resultTable nested cells", () => {
	it("opens a nested cell on click: the full value in a dialog, focus inside, its datapath", async () => {
		const w = await render()
		const chip = w.findAll("tbody tr")[3].findAll(".rt-chip").find(c => c.text() === "{2 keys}")
		expect(chip).toBeTruthy()
		await chip?.trigger("click")
		await flushPromises()
		await nextTick()
		const pop = document.body.querySelector<HTMLElement>(".rt-pop-body")
		expect(pop?.getAttribute("role")).toBe("dialog")
		expect(pop?.getAttribute("aria-label")).toBe("events 3 · meta")
		expect(pop?.textContent).toContain("site: \"s3\"")
		expect(pop?.textContent).toContain("0: \"a\"")
		expect(pop?.textContent).toContain("1: \"b\"")
		expect(chip?.attributes("aria-expanded")).toBe("true")
		expect(pop?.contains(document.activeElement)).toBe(true)

		const site = [...(pop?.querySelectorAll<HTMLElement>("[data-path]") ?? [])].find(r => r.dataset.path === JSON.stringify(["site"]))
		;[...(site?.querySelectorAll<HTMLButtonElement>("button") ?? [])].find(b => b.textContent === "Copy datapath")?.click()
		await flushPromises()
		expect(copy).toHaveBeenLastCalledWith("Event search:events.3.meta.site")
		w.unmount()
	})

	it("closes on Escape, returns focus to the chip, and lets the Escape go no further", async () => {
		const w = await render()
		const chip = w.findAll("tbody tr")[3].findAll(".rt-chip").find(c => c.text() === "{2 keys}")
		await chip?.trigger("click")
		await flushPromises()
		await nextTick()
		const reachedWindow = vi.fn()
		window.addEventListener("keydown", reachedWindow)
		try {
			;(document.activeElement as HTMLElement).dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true }))
			await flushPromises()
			expect(reachedWindow).not.toHaveBeenCalled()
			expect(document.body.querySelector(".rt-pop-body [data-path]")).toBeNull()
			expect(document.activeElement).toBe(chip?.element)
		} finally {
			window.removeEventListener("keydown", reachedWindow)
			w.unmount()
		}
	})
})

describe("resultTable truncation note (D21)", () => {
	async function mountTable(data: unknown, field: string | null) {
		const w = mount(ResultTable, {
			props: { data, fields: listFields(data), label: "block_1", nodeId: "n1", frameHeight: "60vh", field },
			attachTo: document.body
		})
		await flushPromises()
		return w
	}

	it("says a velociraptor_command result cut its results, above the table", async () => {
		const w = await mountTable(velociraptorCommandResult().data, pathKey(["results"]))
		const note = w.find(".rt-cut")
		expect(note.text()).toBe("Showing 100 of 412 results")
		expect(note.attributes("role")).toBe("note")
		expect(note.element.compareDocumentPosition(w.find(".rt-table").element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
		expect(w.find(".rt-note").exists()).toBe(false)
		expect(w.text()).toContain("100 rows · 3 columns")
		w.unmount()
	})

	it("opens a for-each on the same list cut or not, and says so on both items and results", async () => {
		const pressed = (w: Awaited<ReturnType<typeof mountTable>>) => w.findAll(".rt-field").find(b => b.attributes("aria-pressed") === "true")?.text() ?? ""
		const uncut = { count: 150, ok: 150, failed: 0, items: recs(150), results: Array.from({ length: 150 }, () => ({ status: "ok", summary: "s", error: null })) }
		const u = await mountTable(uncut, null)
		const uncutDefault = pressed(u)
		expect(u.find(".rt-cut").exists()).toBe(false)
		u.unmount()

		const w = await mountTable(forEachResult().data, null)
		const listName = (t: string) => t.replace(/\(.*$/, "")
		expect(listName(pressed(w))).toBe(listName(uncutDefault))
		expect(w.find(".rt-cut").text()).toBe("Showing 200 of 250 items")
		await w.setProps({ field: pathKey(["results"]) })
		await flushPromises()
		expect(w.find(".rt-cut").text()).toBe("Showing 200 of 250 items")
		expect(w.find(".rt-note").exists()).toBe(false)
		await w.setProps({ field: pathKey(["items"]) })
		await flushPromises()
		expect(w.find(".rt-cut").text()).toBe("Showing 200 of 250 items")
		w.unmount()
	})

	it("notes a for-each's results that carry the cap's extra row with what the block kept", async () => {
		const data = forEachResult().data
		data.results.push({ status: "error", summary: "", error: "Stopped at the 200-item cap" } as never)
		const w = await mountTable(data, pathKey(["results"]))
		expect(w.find(".rt-cut").text()).toBe("Showing 200 of 250 items")
		w.unmount()
	})

	it("never notes a results list beside a cut items list outside a for-each", async () => {
		const data = { items: recs(3), results: recs(3), truncated: { field: "items", kept: 3, total: 5 } }
		const w = await mountTable(data, pathKey(["results"]))
		expect(w.find(".rt-cut").exists()).toBe(false)
		w.unmount()
	})

	it("replaces the reported-total inference for the list it names, and only that list", async () => {
		const w = await mountTable(filterRecordsCut().data, pathKey(["items"]))
		expect(w.find(".rt-cut").text()).toBe("Showing 3 of 5 items")
		expect(w.find(".rt-note").exists()).toBe(false)
		w.unmount()

		const other = { total: 9, events: recs(3), hosts: recs(2), truncated: { field: "hosts", kept: 2, total: 4 } }
		const v = await mountTable(other, pathKey(["events"]))
		expect(v.find(".rt-cut").exists()).toBe(false)
		expect(v.find(".rt-note").text()).toContain("The block reports total 9")
		v.unmount()
	})

	it("never notes a boolean truncated", async () => {
		const w = await mountTable({ comments: recs(2), count: 2, truncated: true }, null)
		expect(w.find(".rt-cut").exists()).toBe(false)
		expect(w.text()).not.toContain("Showing")
		w.unmount()
	})

	it("shows the list's name as text, never markup", async () => {
		const w = await mountTable({ "<b>x</b>": recs(2), truncated: { field: "<b>x</b>", kept: 2, total: 5 } }, null)
		expect(w.find(".rt-cut").text()).toBe("Showing 2 of 5 <b>x</b>")
		expect(w.find(".rt-cut b").exists()).toBe(false)
		w.unmount()
	})
})
