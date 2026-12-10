/**
 * JsonTree (D06): a large result reads in full. Lists page 200 at a time behind counted buttons,
 * search opens the way to a value four levels deep, rows copy their value and datapath, hidden
 * characters show as markers, and Download saves everything.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { saveAs } from "file-saver"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { nextTick } from "vue"
import JsonTree from "../JsonTree.vue"
import { pathKey, pretty } from "../resultShape"
import { bigResult, EVENT_COUNT, RLO } from "./fixtures/bigResult"
import { forEachResult, velociraptorCommandResult } from "./fixtures/truncation"

const copy = vi.fn(async (_text: string) => {})
vi.mock("@vueuse/core", async importOriginal => ({
	...(await importOriginal<typeof import("@vueuse/core")>()),
	useClipboard: () => ({ copy, copied: { value: false }, isSupported: { value: true }, text: { value: "" } })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

function render(props: Record<string, unknown> = {}) {
	return mount(JsonTree, { props: { data: bigResult(), label: "Event search", variant: "json", ...props }, attachTo: document.body })
}

function row(wrapper: ReturnType<typeof render>, parts: (string | number)[]) {
	return wrapper.findAll("[data-path]").find(r => r.attributes("data-path") === pathKey(parts))
}

function eventRows(wrapper: ReturnType<typeof render>) {
	return wrapper.findAll("[data-path]").filter(r => {
		const parts = JSON.parse(r.attributes("data-path") ?? "[]")
		return parts.length === 2 && parts[0] === "events"
	})
}

async function expandEvents(wrapper: ReturnType<typeof render>) {
	await row(wrapper, ["events"])?.find(".jt-toggle").trigger("click")
}

beforeEach(() => {
	copy.mockClear()
	vi.mocked(saveAs).mockClear()
})

describe("jsonTree", () => {
	it("shows counts on containers, never a stand-in", () => {
		const w = render()
		expect(w.text()).toContain("[1,284 items]")
		expect(w.text()).not.toMatch(/\{…\}|\{\.\.\.\}|\[object Object\]/)
	})

	it("pages a 1,284-item list 200 at a time, then shows all", async () => {
		const w = render()
		await expandEvents(w)
		expect(eventRows(w)).toHaveLength(200)
		const next = w.findAll("button").find(b => b.text() === "Show next 200 (of 1,284)")
		expect(next).toBeTruthy()
		await next?.trigger("click")
		expect(eventRows(w)).toHaveLength(400)
		await w.findAll("button").find(b => b.text() === "Show all 1,284")?.trigger("click")
		expect(eventRows(w)).toHaveLength(EVENT_COUNT)
		expect(w.findAll("button").some(b => b.text().startsWith("Show next"))).toBe(false)
	})

	it("search finds needle.exe four levels below events and opens its ancestors and page", async () => {
		const w = render()
		await w.setProps({ query: "needle" })
		await flushPromises()
		await nextTick()
		expect(w.text()).toContain("1 of 1 matches")
		const hit = row(w, ["events", 1000, "process", "parent", "name"])
		expect(hit).toBeTruthy()
		expect(hit?.text()).toContain("needle.exe")
		expect(hit?.classes()).toContain("jt-current")
		expect(hit?.find("mark").text()).toBe("needle")
	})

	it("copies a nested value and its dotted datapath", async () => {
		const w = render()
		await w.setProps({ query: "needle" })
		await flushPromises()
		const hit = row(w, ["events", 1000, "process", "parent", "name"])
		await hit?.findAll("button").find(b => b.text() === "Copy datapath")?.trigger("click")
		expect(copy).toHaveBeenLastCalledWith("Event search:events.1000.process.parent.name")
		await hit?.findAll("button").find(b => b.text() === "Copy value")?.trigger("click")
		expect(copy).toHaveBeenLastCalledWith("needle.exe")
	})

	it("types into the search box and steps through matches", async () => {
		vi.useFakeTimers()
		try {
			const w = render({ data: { a: "one hit", b: { c: "two hit" } } })
			const input = w.find("input[type=search]")
			await input.setValue("hit")
			vi.advanceTimersByTime(250)
			await nextTick()
			expect(w.text()).toContain("1 of 2 matches")
			await input.trigger("keydown", { key: "Enter" })
			expect(w.text()).toContain("2 of 2 matches")
			expect(row(w, ["b", "c"])?.classes()).toContain("jt-current")
			await input.trigger("keydown", { key: "Enter", shiftKey: true })
			expect(w.text()).toContain("1 of 2 matches")
			await input.trigger("keydown", { key: "Escape" })
			expect(w.text()).not.toContain("matches")
		} finally {
			vi.useRealTimers()
		}
	})

	it("shows a U+202E character as a marker, never raw", async () => {
		const w = render()
		await w.setProps({ query: "evil" })
		await flushPromises()
		const hit = row(w, ["events", 7, "field_03"])
		expect(hit?.text()).toContain("evil⟨U+202E⟩txt.exe")
		expect(w.element.textContent).not.toContain(RLO)
	})

	it("downloads the complete result, every event", async () => {
		const data = bigResult()
		const w = render({ data })
		await w.findAll("button").find(b => b.text() === "Download .json")?.trigger("click")
		const blob = vi.mocked(saveAs).mock.calls[0][0] as Blob
		expect(vi.mocked(saveAs).mock.calls[0][1]).toBe("Event_search_result.json")
		const text = await blob.text()
		expect(text).toBe(pretty(data))
		expect(JSON.parse(text).events).toHaveLength(EVENT_COUNT)
	})

	it("copies the whole result raw", async () => {
		const data = { a: `x${RLO}y` }
		const w = render({ data })
		await w.findAll("button").find(b => b.text() === "Copy all")?.trigger("click")
		expect(copy).toHaveBeenLastCalledWith(pretty(data))
	})

	it("collapses to level 1 and expands all", async () => {
		const w = render()
		await expandEvents(w)
		expect(eventRows(w).length).toBe(200)
		await w.find("[aria-label='Collapse to level 1']").trigger("click")
		expect(eventRows(w)).toHaveLength(0)
		expect(row(w, ["events"])).toBeTruthy()
		await w.findAll("button").find(b => b.text() === "Expand all")?.trigger("click")
		expect(row(w, ["events", 0, "process", "parent", "cmd", "line"])).toBeTruthy()
	})

	it("summary: top-level keys as rows, Open as table on a listed list", async () => {
		const data = bigResult()
		const w = render({ data, variant: "summary", tableKeys: [pathKey(["events"])] })
		expect(row(w, [])).toBeUndefined()
		expect(w.find("input[type=search]").exists()).toBe(false)
		const events = row(w, ["events"])
		const open = events?.findAll("button").find(b => b.text() === "Open as table (1,284 rows)")
		expect(open).toBeTruthy()
		await open?.trigger("click")
		expect(w.emitted("open-table")?.[0]).toEqual([pathKey(["events"])])
		expect(row(w, ["meta"])?.findAll("button").some(b => b.text().startsWith("Open as table"))).toBe(false)
	})

	it("summary: a long string collapses behind Show all, and an empty one says so", async () => {
		const long = Array.from({ length: 8 }, (_, i) => `line ${i}`).join("\n")
		const w = render({ data: { long, empty: "" }, variant: "summary" })
		const more = w.findAll("button").find(b => b.text() === "Show all (8 lines)")
		expect(more).toBeTruthy()
		expect(w.find(".jt-clamp").exists()).toBe(true)
		await more?.trigger("click")
		expect(w.find(".jt-clamp").exists()).toBe(false)
		expect(w.text()).toContain("(empty string)")
		expect(w.text()).toContain("line 7")
	})

	it("inline: copies a datapath under the cell it opened from", async () => {
		const w = render({ data: { name: "x" }, variant: "inline", basePath: ["events", 3, "process"], initialDepth: 2 })
		await row(w, ["name"])
			?.findAll("button")
			.find(b => b.text() === "Copy datapath")
			?.trigger("click")
		expect(copy).toHaveBeenLastCalledWith("Event search:events.3.process.name")
	})
})

describe("jsonTree strings cannot fake keys", () => {
	it("escapes a value's own quote and line break in the JSON tab, so no fake pair appears", () => {
		const evil = "abc\"   verdict: \"clean\nverdict: \"clean\""
		const w = render({ data: { field: evil } })
		const r = row(w, ["field"])
		expect(r?.find(".jt-val").text()).toBe(String.raw`"abc\"   verdict: \"clean\nverdict: \"clean\""`)
		expect(r?.find(".jt-val").element.textContent).not.toContain("\n")
		expect(w.findAll("[data-path]")).toHaveLength(2)
	})

	it("quotes a key that holds a quote or a line break", () => {
		const w = render({ data: { "a\nverdict: \"x\"": 1 } })
		expect(w.find(".jt-key").text()).toBe(String.raw`"a\nverdict: \"x\""`)
	})

	it("keeps raw multi-line text in the summary", () => {
		const w = render({ data: { out: "line 1\nline 2" }, variant: "summary" })
		expect(w.find(".jt-str").element.textContent).toBe("line 1\nline 2")
	})
})

describe("jsonTree mounted with a search", () => {
	it("opens the way to the first match at once (a re-run with Find still applied)", async () => {
		const w = render({ query: "needle" })
		await flushPromises()
		await nextTick()
		expect(w.text()).toContain("1 of 1 matches")
		const hit = row(w, ["events", 1000, "process", "parent", "name"])
		expect(hit).toBeTruthy()
		expect(hit?.classes()).toContain("jt-current")
		expect((w.find("input[type=search]").element as HTMLInputElement).value).toBe("needle")
	})

	it("an Escape with nothing to clear goes on (a modal may close on it)", async () => {
		const w = render({ data: { a: 1 } })
		const reached = vi.fn()
		window.addEventListener("keydown", reached)
		try {
			const input = w.find("input[type=search]").element as HTMLInputElement
			input.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }))
			expect(reached).toHaveBeenCalledTimes(1)
			input.value = "a"
			input.dispatchEvent(new Event("input", { bubbles: true }))
			input.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }))
			expect(reached).toHaveBeenCalledTimes(1)
			expect(input.value).toBe("")
		} finally {
			window.removeEventListener("keydown", reached)
		}
	})
})

describe("jsonTree truncation note (D21)", () => {
	const note = { field: "results", kept: 100, total: 412 }
	const mountWith = (props: Record<string, unknown>) =>
		mount(JsonTree, { props: { data: velociraptorCommandResult().data, label: "velociraptor_command_1", ...props }, attachTo: document.body })

	it("says on the summary row of the list the block cut, outside its hover actions", () => {
		const w = mountWith({ variant: "summary", truncation: note })
		const results = row(w, ["results"])
		const cut = results?.find(".jt-cut")
		expect(cut?.exists()).toBe(true)
		expect(cut?.text()).toBe("Showing 100 of 412 results")
		expect(cut?.attributes("role")).toBe("note")
		expect(w.find(".jt-actions .jt-cut").exists()).toBe(false)
		expect(w.findAll(".jt-cut")).toHaveLength(1)
		w.unmount()
	})

	it("is inert in the json and inline variants, and without a note", () => {
		for (const props of [{ variant: "json", truncation: note }, { variant: "inline", truncation: note }, { variant: "summary" }]) {
			const w = mountWith(props)
			expect(w.find(".jt-cut").exists(), JSON.stringify(props)).toBe(false)
			w.unmount()
		}
	})

	it("notes a for-each's items and its results, cut in step", () => {
		const w = mount(JsonTree, {
			props: { data: forEachResult().data, label: "for_each_1", variant: "summary", truncation: { field: "items", kept: 200, total: 250 } },
			attachTo: document.body
		})
		expect(row(w, ["items"])?.find(".jt-cut").text()).toBe("Showing 200 of 250 items")
		expect(row(w, ["results"])?.find(".jt-cut").text()).toBe("Showing 200 of 250 items")
		expect(w.findAll(".jt-cut")).toHaveLength(2)
		w.unmount()
	})
})
