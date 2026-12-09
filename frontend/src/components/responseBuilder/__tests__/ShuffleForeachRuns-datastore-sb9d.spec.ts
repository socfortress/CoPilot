/**
 * SB-9D: a Shuffle datastore read or write in a for-each shows its rows in the Data pane like a Shuffle read's, up to
 * 25: its own title, no execution column or copy button (it starts no Shuffle run), no Check-in-Shuffle footer and no
 * app-run relaunch hint, the server's cut note (25 items) and a write the run's write budget left unsent as "Not sent"
 * with the server's text. Item text stays text. A Shuffle read block renders as before; the Data pane shows the
 * datastore loop and nothing for a datastore result that isn't one.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DataPanel from "../DataPanel.vue"
import { DATASTORE_FOREACH_ITEMS_CUT, DATASTORE_WRITE_CAP_NOT_SENT } from "../shuffleDatastore"
import { FOREACH_NOT_CHECKABLE, RUN_CAP_REACHED, RUN_CAP_RELAUNCH } from "../shuffleForeach"
import ShuffleForeachRuns from "../ShuffleForeachRuns.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({ name: "DebuggerPanel", setup: () => () => h("div", { class: "dbg-stub" }) })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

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

const RLO = "‮"
const READ = "shuffle_datastore_read"
const WRITE = "shuffle_datastore_write"

function row(index: number, over: Record<string, unknown> = {}): Record<string, unknown> {
	return { index, item: `host-${index}`, status: "ok", execution_id: null, result: { found: true, key: `seen:host-${index}` }, error: null, ...over }
}

function render(data: unknown, nodeType?: string) {
	return mount(ShuffleForeachRuns, { props: { data, nodeType }, attachTo: document.body })
}

describe("shuffleForeachRuns for a datastore loop (SB-9D)", () => {
	it("lists all 25 reads with no execution id, its own title and the datastore footer", () => {
		const runs = Array.from({ length: 25 }, (_, i) => row(i))
		const w = render({ runs, count: 25, ok: 25, failed: 0, not_sent: 0 }, READ)
		const rows = w.findAll(".rb-sfe-row")
		expect(rows).toHaveLength(25)
		expect(rows.at(-1)?.find(".rb-sfe-pos").text()).toBe("Item 25")
		expect(w.find(".rb-sfe-exec").exists()).toBe(false)
		expect(w.find(".rb-sfe-copy").exists()).toBe(false)
		expect(w.find(".rb-sfe-title").text()).toBe("Datastore reads per item")
		expect(w.find("section").attributes("aria-label")).toBe("Datastore reads per item")
		expect(w.text()).not.toContain(FOREACH_NOT_CHECKABLE)
		expect(w.text()).not.toContain("What Shuffle answered is untrusted.")
		expect(w.find("[data-test=sfe-datastore-foot]").text()).toBe("What the datastore holds is untrusted: Shuffle workflows and people write it.")
		expect(w.text()).toContain("seen:host-24")
		w.unmount()
	})

	it("shows the server's cut note with 25", () => {
		const w = render({ runs: [row(0)], item_cap: { limit: 25, total: 40, note: DATASTORE_FOREACH_ITEMS_CUT } }, READ)
		expect(w.find(".rb-sfe-note").text()).toBe("The list held 40 items; a Shuffle datastore block runs over at most 25 items")
		w.unmount()
	})

	it("shows a write the run's write budget left unsent as Not sent, with the server's text and no relaunch hint", () => {
		const unsent = (i: number) => row(i, { status: "not_sent", result: null, error: DATASTORE_WRITE_CAP_NOT_SENT })
		const w = render({ runs: [unsent(0), unsent(1)], not_sent: 2 }, WRITE)
		expect(w.find(".rb-sfe-title").text()).toBe("Datastore writes per item")
		const statuses = w.findAll(".rb-sfe-status").map(s => s.text())
		expect(statuses).toEqual(["Not sent", "Not sent"])
		expect(w.find(".rb-sfe-error").text()).toBe(DATASTORE_WRITE_CAP_NOT_SENT)
		expect(w.text()).not.toContain(RUN_CAP_RELAUNCH)
		expect(w.find("[data-test=sfe-datastore-foot]").text()).toBe("Each item sent was one datastore write, one of the run's 25 writes; no Shuffle app run.")
		w.unmount()
	})

	it("never relaunch-hints a datastore loop even if its rows carried Shuffle's app-run text", () => {
		const w = render({ runs: [row(0, { status: "not_sent", result: null, error: RUN_CAP_REACHED })] }, WRITE)
		expect(w.text()).not.toContain(RUN_CAP_RELAUNCH)
		w.unmount()
	})

	it("marks hidden characters in an item and never renders it as markup", () => {
		const w = render({ runs: [row(0, { item: `a${RLO}<b>bold</b>` })] }, READ)
		const text = w.find(".rb-sfe-item").text()
		expect(text).toContain("⟨U+202E⟩")
		expect(text).toContain("<b>bold</b>")
		expect(w.find(".rb-sfe-item b").exists()).toBe(false)
		w.unmount()
	})

	it("renders a Shuffle read loop as before without a node type", () => {
		const w = render({ runs: [row(0, { execution_id: "EXEC-0" })] })
		expect(w.find(".rb-sfe-title").text()).toBe("Shuffle runs per item")
		expect(w.find(".rb-sfe-exec").text()).toContain("EXEC-0")
		expect(w.text()).toContain(FOREACH_NOT_CHECKABLE)
		expect(w.find("[data-test=sfe-datastore-foot]").exists()).toBe(false)
		w.unmount()
	})
})

function dsNode(type: string, data: unknown) {
	const def = { type, label: "Read a Shuffle datastore key", category: "Shuffle", risk: "read", inputs: [], output_fields: [] }
	return { id: "ds", data: { def, bindings: {}, result: { status: "ok", summary: "done", data }, name: "seen", foreach: { node: "list", path: "items" } } }
}

function renderPanel(n: ReturnType<typeof dsNode>) {
	const ctx = {
		nodes: ref([n]),
		selectedId: ref<string | null>("ds"),
		runOrderIds: ref(["ds"]),
		nodeLabels: ref({ ds: "seen" }),
		ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false) },
		dataTab: ref<"results" | "logs" | "debugger">("results"),
		dataPinnedId: ref<string | null>(null)
	}
	return mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

describe("dataPanel: a datastore loop (SB-9D)", () => {
	it("shows a looping datastore read's rows titled as reads", async () => {
		const w = renderPanel(dsNode(READ, { count: 2, ok: 2, runs: [row(0), row(1)] }))
		await flushPromises()
		expect(w.find(".rb-sfe").exists()).toBe(true)
		expect(w.find(".rb-sfe-title").text()).toBe("Datastore reads per item")
		expect(w.findAll(".rb-sfe-row")).toHaveLength(2)
		w.unmount()
	})

	it("shows nothing for a datastore read that didn't loop (no runs)", async () => {
		const w = renderPanel(dsNode(READ, { found: true, key: "seen:1", category: "copilot" }))
		await flushPromises()
		expect(w.find(".rb-sfe").exists()).toBe(false)
		w.unmount()
	})
})
