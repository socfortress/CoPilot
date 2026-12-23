import type { VueWrapper } from "@vue/test-utils"
/**
 * The Run pane's History (RunHistory, in the pane's header): a button that opens the past runs in a popover over the
 * editor. Opening reads the runs again; each run is a row (its short id with the whole id as title, when, its
 * playbook, alert and who launched it, its state in the shared vocabulary, how far it got) with an Open button that
 * shows that run on the canvas (openRun) and closes the list; the run on screen is marked; the tabs narrow the list to
 * what a run's record can answer, with real counts. Esc, the close button and a click outside close it, and focus goes
 * back to the button. Older runs and a failed read are RunHistoryMore's, in its footer.
 */
import type { RunHistoryItem } from "@/types/playbooks.d"
import { DOMWrapper, flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import RunHistory from "../RunHistory.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { "class": "icon-stub", "data-icon": p.name }) })
}))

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

function hist(run_id: string, over: Partial<RunHistoryItem> = {}): RunHistoryItem {
	return { run_id, status: "completed", dry_run: false, mode: "live", simulated: false, node_count: 3, ok_count: 3, created_at: "2026-11-23T10:00:00Z", ...over }
}

function ctx(over: Record<string, unknown> = {}) {
	return {
		runId: ref<string | null>("run-1aaaaaaa"),
		history: ref<RunHistoryItem[]>([]),
		historyState: ref(null),
		loadHistory: vi.fn(() => Promise.resolve()),
		loadOlderHistory: vi.fn(),
		openRun: vi.fn(),
		pbName: ref(""),
		launchedAlertId: ref<number | null>(null),
		...over
	}
}

const mounted: VueWrapper[] = []
async function render(c: ReturnType<typeof ctx>, props: Record<string, unknown> = {}) {
	const w = mount(RunHistory, { props, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	mounted.push(w)
	await flushPromises()
	return w
}
afterEach(() => {
	while (mounted.length) mounted.pop()?.unmount()
	document.body.innerHTML = ""
})

/** The popover is teleported to <body>: found in the document, not under the component. */
function list() {
	const el = document.body.querySelector<HTMLElement>("[data-test=\"run-history-list\"]")
	return el ? new DOMWrapper(el) : null
}
async function open(w: VueWrapper) {
	await w.find("[data-test=\"run-history\"]").trigger("click")
	await flushPromises()
	const l = list()
	if (!l) throw new Error("the history did not open")
	return l
}

describe("runHistory: the button", () => {
	it("is a real button that says how many runs are known, and names the list it opens", async () => {
		const w = await render(ctx({ history: ref([hist("run-9"), hist("run-8")]) }))
		const b = w.find("[data-test=\"run-history\"]")
		expect(b.element.tagName).toBe("BUTTON")
		expect(b.attributes("type")).toBe("button")
		expect(b.text()).toBe("History · 2")
		expect(b.attributes("aria-haspopup")).toBe("dialog")
		expect(b.attributes("aria-expanded")).toBe("false")
		expect(list()).toBeNull()
		const l = await open(w)
		expect(b.attributes("aria-expanded")).toBe("true")
		expect(b.attributes("aria-controls")).toBe(l.attributes("id"))
		expect(l.attributes("role")).toBe("dialog")
		expect(l.attributes("aria-label")).toBe("Run history")
	})

	it("leaves the count out where the header is tight, and with no run known", async () => {
		const tight = await render(ctx({ history: ref([hist("run-9")]) }), { count: false })
		expect(tight.find("[data-test=\"run-history\"]").text()).toBe("History")
		const none = await render(ctx())
		expect(none.find("[data-test=\"run-history\"]").text()).toBe("History")
	})

	it("renders with a context that holds no history at all", async () => {
		const w = await render({ runId: ref(null), openRun: vi.fn() } as unknown as ReturnType<typeof ctx>)
		expect(w.find("[data-test=\"run-history\"]").text()).toBe("History")
	})
})

describe("runHistory: the list", () => {
	it("reads the runs again each time it opens, and lists each run with its Open", async () => {
		const c = ctx({
			history: ref([
				hist("run-9bbbbbbbcccc", { playbook_name: "Isolate host", simulated: true, alert_id: 5, created_by: "alice", ok_count: 2 }),
				hist("run-8", { status: "interrupted", needs_resume: true })
			])
		})
		const w = await render(c)
		c.loadHistory.mockClear()
		const l = await open(w)
		expect(c.loadHistory).toHaveBeenCalledTimes(1)
		const rows = l.findAll("[data-test=\"run-history-row\"]")
		expect(rows).toHaveLength(2)
		// the short id (the whole id is its title), the playbook, the alert and who launched it, the state, the progress
		expect(rows[0].find(".rb-hist-top .rbc-b6").text()).toBe("#run-9b")
		expect(rows[0].find(".rb-hist-top .rbc-b6").attributes("title")).toBe("run-9bbbbbbbcccc")
		expect(rows[0].find(".rb-hist-meta").text()).toBe("Isolate host · alert #5 · alice")
		expect(rows[0].find(".rb-status-chip").text()).toBe("Completed")
		expect(rows[0].find(".rb-hist-progress").text()).toBe("2 of 3")
		expect(rows[0].text()).toContain("Simulated")
		expect(rows[0].find("time").attributes("datetime")).toBe("2026-11-23T10:00:00.000Z")
		expect(rows[1].find(".rb-hist-meta").text()).toBe("Unsaved playbook")
		expect(rows[1].text()).toContain("Needs resume")
		// Open is a button named for its run; it shows the run and closes the list, focus back on History
		const openBtn = rows[1].find("[data-test=\"run-history-open\"]")
		expect(openBtn.text()).toBe("Open")
		expect(openBtn.attributes("aria-label")).toBe("Open run run-8")
		await openBtn.trigger("click")
		await flushPromises()
		expect(c.openRun).toHaveBeenCalledWith("run-8")
		expect(w.find("[data-test=\"run-history\"]").attributes("aria-expanded")).toBe("false")
		expect(document.activeElement).toBe(w.find("[data-test=\"run-history\"]").element)
		// opening again reads again
		await open(w)
		expect(c.loadHistory).toHaveBeenCalledTimes(2)
	})

	it("marks the run on screen, and says when there is none yet", async () => {
		const w = await render(ctx({ history: ref([hist("run-1aaaaaaa"), hist("run-0")]) }))
		const rows = (await open(w)).findAll("[data-test=\"run-history-row\"]")
		expect(rows[0].attributes("aria-current")).toBe("true")
		expect(rows[0].classes()).toContain("rbc-row--on")
		expect(rows[1].attributes("aria-current")).toBeUndefined()
		// said in words too, never by the tint alone
		expect(rows[0].find("[data-test=\"run-history-current\"]").text()).toBe("On screen")
		expect(rows[1].find("[data-test=\"run-history-current\"]").exists()).toBe(false)
		const empty = await render(ctx())
		await empty.find("[data-test=\"run-history\"]").trigger("click")
		await flushPromises()
		expect(document.body.textContent).toContain("No past runs yet.")
	})

	it("says what Open does, and holds the older runs' loader in its footer", async () => {
		const c = ctx({
			history: ref([hist("run-9")]),
			historyState: ref({ loading: false, loaded: true, error: null, notice: null, hasMore: true, cursor: "c1", loadingOlder: false, olderError: null, olderAdded: null, endReached: false })
		})
		const w = await render(c)
		const l = await open(w)
		// the count says it is not the whole history while older runs can still be loaded
		expect(w.find("[data-test=\"run-history\"]").text()).toBe("History · 1+")
		expect(l.find(".rb-hist-foot").text()).toContain("Open shows that run on the canvas. It launches nothing.")
		await l.find("[data-test=\"history-load-older\"]").trigger("click")
		expect(c.loadOlderHistory).toHaveBeenCalledTimes(1)
	})
})

describe("runHistory: the filters", () => {
	const RUNS = [
		hist("r1", { playbook_name: "Isolate host", alert_id: 5, created_by: "alice" }),
		hist("r2", { playbook_name: "Isolate host", alert_id: 7, created_by: "bob" }),
		hist("r3", { playbook_name: "Other", alert_id: 5, created_by: "bob" })
	]

	it("offers only what applies: every run; this playbook with a name; this alert with one loaded", async () => {
		const bare = await render(ctx({ history: ref(RUNS) }))
		// nothing to narrow by: no tab row at all
		expect((await open(bare)).find("[role=tablist]").exists()).toBe(false)
		bare.unmount()
		document.body.innerHTML = ""
		const w = await render(ctx({ history: ref(RUNS), pbName: ref("Isolate host"), launchedAlertId: ref(5) }))
		const tabs = (await open(w)).findAll("[role=tab]")
		expect(tabs.map(t => t.text())).toEqual(["All · 3", "This playbook · 2", "This alert · 2"])
		expect(tabs.map(t => t.attributes("aria-selected"))).toEqual(["true", "false", "false"])
	})

	it("a tab narrows the rows, and says so when none of the runs read so far match", async () => {
		const c = ctx({ history: ref(RUNS), pbName: ref("Isolate host"), launchedAlertId: ref(9) })
		const w = await render(c)
		const l = await open(w)
		await l.find("[data-test=\"run-history-filter-playbook\"]").trigger("click")
		expect(l.find("[data-test=\"run-history-filter-playbook\"]").attributes("aria-selected")).toBe("true")
		expect(l.findAll("[data-test=\"run-history-row\"]").map(r => r.find(".rb-hist-top .rbc-b6").text())).toEqual(["#r1", "#r2"])
		await l.find("[data-test=\"run-history-filter-alert\"]").trigger("click")
		expect(l.findAll("[data-test=\"run-history-row\"]")).toHaveLength(0)
		expect(l.text()).toContain("None of the runs listed so far")
		// the alert is cleared: its tab goes, and the list falls back to every run
		c.launchedAlertId.value = null
		await flushPromises()
		expect(l.find("[data-test=\"run-history-filter-alert\"]").exists()).toBe(false)
		expect(l.findAll("[data-test=\"run-history-row\"]")).toHaveLength(3)
	})
})

describe("runHistory: closing", () => {
	it("esc closes it without reaching the page's own Esc handlers, and focus returns to the button", async () => {
		const w = await render(ctx({ history: ref([hist("run-9")]) }))
		await open(w)
		const pageEsc = vi.fn()
		window.addEventListener("keydown", pageEsc)
		document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }))
		await flushPromises()
		window.removeEventListener("keydown", pageEsc)
		expect(w.find("[data-test=\"run-history\"]").attributes("aria-expanded")).toBe("false")
		expect(pageEsc).not.toHaveBeenCalled()
		expect(document.activeElement).toBe(w.find("[data-test=\"run-history\"]").element)
		// closed, Esc is the page's again
		window.addEventListener("keydown", pageEsc)
		document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }))
		window.removeEventListener("keydown", pageEsc)
		expect(pageEsc).toHaveBeenCalledTimes(1)
	})

	it("the close button and a second click on History close it", async () => {
		const w = await render(ctx({ history: ref([hist("run-9")]) }))
		const l = await open(w)
		await l.find("[data-test=\"run-history-close\"]").trigger("click")
		await flushPromises()
		expect(w.find("[data-test=\"run-history\"]").attributes("aria-expanded")).toBe("false")
		await open(w)
		await w.find("[data-test=\"run-history\"]").trigger("click")
		await flushPromises()
		expect(w.find("[data-test=\"run-history\"]").attributes("aria-expanded")).toBe("false")
	})

	it("a click outside closes it", async () => {
		const w = await render(ctx({ history: ref([hist("run-9")]) }))
		await open(w)
		w.findComponent({ name: "Popover" }).vm.$emit("clickoutside", new MouseEvent("click"))
		await flushPromises()
		expect(w.find("[data-test=\"run-history\"]").attributes("aria-expanded")).toBe("false")
	})
})
