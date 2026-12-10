/**
 * RB-29D: the Data pane shows a block's result through ResultViewer, so a result cut to its size limit says so there
 * (the server's note as a sentence, the limit, the list cut), for a single result and a for-each alike.
 */
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DataPanel from "../DataPanel.vue"
import { RESULT_CUT_NOTE } from "../resultShape"
import { BACKEND_RESULT_CUT_NOTE } from "./fixtures/backendTexts"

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

const SEARCH: PlaybookNodeType = {
	type: "event_search",
	label: "Event search",
	category: "enrichment",
	description: "Search events",
	icon: "carbon:search",
	inputs: [{ name: "query", label: "Query", kind: "literal", required: true }],
	required_scopes: [],
	output_kind: "result",
	risk: "read"
}
const MB2 = 2 * 1024 * 1024

function render(result: Record<string, unknown>) {
	const n = { id: "s1", data: { def: SEARCH, bindings: { query: "x" }, result, name: "event_search_1", foreach: null } }
	const ctx = {
		nodes: ref([n]),
		selectedId: ref<string | null>(n.id),
		runOrderIds: ref([n.id]),
		nodeLabels: ref({ [n.id]: "event_search_1" }),
		ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false) },
		dataTab: ref<"results" | "logs" | "debugger">("results"),
		dataPinnedId: ref<string | null>(null)
	}
	return mount(DataPanel, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

describe("dataPanel: a result cut to its size limit (RB-29D)", () => {
	it("a single cut result says the note, the limit and the count", async () => {
		const data = { events: [], truncated: { field: "events", kept: 0, total: 412 }, result_cut: { note: BACKEND_RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 2 } }
		const w = render({ status: "ok", summary: "Found 412 events", data })
		await flushPromises()
		const note = w.find("[data-test=rv-result-cut]")
		expect(note.exists()).toBe(true)
		expect(note.text()).toBe(`${RESULT_CUT_NOTE}. The limit is 2 MB. 2 values or lists shortened or left out.`)
		w.unmount()
	})

	it("a for-each whose items were cut says the list cut", async () => {
		const data = {
			count: 200,
			ok: 200,
			failed: 0,
			items: [{ row: 0 }, { row: 1 }],
			results: [{ status: "ok" }, { status: "ok" }],
			result_cut: { note: BACKEND_RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 1, field: "items", kept: 2, of: 200 }
		}
		const w = render({ status: "ok", summary: "Ran 200 items", data })
		await flushPromises()
		expect(w.find("[data-test=rv-result-cut]").text()).toBe(
			`${RESULT_CUT_NOTE}. The limit is 2 MB. 2 of 200 items kept within the stored result's 2 MB size limit.`
		)
		w.unmount()
	})
})
