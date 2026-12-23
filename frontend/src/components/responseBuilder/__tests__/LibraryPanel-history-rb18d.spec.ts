/**
 * RB-18D in the Library's Recent runs tab: a failed read says so with Retry (loadHistory), never "No runs yet."; while
 * older runs exist, Load older runs calls loadOlderHistory; a context without historyState still says "No runs yet."
 * and offers nothing older (as before).
 */
import type { RunHistoryState } from "../runHistory"
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { useRunHistory } from "@/views/responseBuilder/useRunHistory"
import LibraryPanel from "../LibraryPanel.vue"
import { emptyHistoryState, HISTORY_EMPTY, HISTORY_END, HISTORY_LOAD_FAILED } from "../runHistory"
import { ENTRY, openEntry } from "./libraryPage"

const api = vi.hoisted(() => ({ runHistory: vi.fn() }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", { class: "brk" }, String(p.text)) })
}))
vi.mock("naive-ui", () => {
	const passthrough = (name: string, cls: string) => defineComponent({ name, setup: (_p, { slots }) => () => h("div", { class: cls }, slots.default?.()) })
	return {
		NDrawer: passthrough("NDrawer", "n-drawer"),
		NDrawerContent: passthrough("NDrawerContent", "n-drawer-content"),
		NTabs: passthrough("NTabs", "n-tabs"),
		NTabPane: passthrough("NTabPane", "n-tabpane"),
		NTag: passthrough("NTag", "n-tag"),
		NInput: defineComponent({
			name: "NInput",
			props: { value: String, size: String, placeholder: String, clearable: Boolean },
			setup: () => () => h("input", { class: "n-input-stub" })
		}),
		NButton: defineComponent({
			name: "NButton",
			props: { disabled: Boolean, loading: Boolean, size: String },
			emits: ["click"],
			setup: (p, { slots, emit }) => () => h("button", { class: "n-button-stub", disabled: p.disabled, onClick: () => emit("click") }, slots.default?.())
		}),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

function ctx(over: Record<string, unknown> = {}) {
	return {
		libraryOpen: ref(true),
		librarySearch: ref(""),
		templates: ref([]),
		savedPlaybooks: ref([]),
		filteredTemplates: ref([]),
		filteredSavedPlaybooks: ref([]),
		libraryLoading: ref(false),
		history: ref([]),
		loadPlaybook: vi.fn(),
		deletePlaybook: vi.fn(),
		canDeletePlaybook: () => true,
		openRun: vi.fn(),
		runAge: () => "",
		...over
	}
}
function historyState(over: Partial<RunHistoryState> = {}): RunHistoryState {
	return reactive({ ...emptyHistoryState(), loaded: true, ...over })
}
/** The page on its Recent runs entry. */
async function render(c: Record<string, unknown>) {
	const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: c } } })
	await openEntry(w, ENTRY.runs)
	return w
}

describe("libraryPanel Recent runs paging (RB-18D)", () => {
	it("a failed read shows the error and Retry, never the empty line", async () => {
		const loadHistory = vi.fn()
		const w = await render(ctx({ historyState: historyState({ error: "Database unavailable" }), loadHistory, loadOlderHistory: vi.fn() }))
		await flushPromises()
		expect(w.find("[data-test=\"history-error\"]").text()).toContain(`${HISTORY_LOAD_FAILED}: Database unavailable`)
		expect(w.text()).not.toContain(HISTORY_EMPTY)
		await w.find("[data-test=\"history-retry\"]").trigger("click")
		expect(loadHistory).toHaveBeenCalledTimes(1)
	})

	it("load older runs calls loadOlderHistory while older runs exist", async () => {
		const loadOlderHistory = vi.fn()
		const runs = [{ run_id: "run_1", status: "completed", dry_run: false, mode: "live", simulated: false, node_count: 1, ok_count: 1 }]
		const w = await render(ctx({ history: ref(runs), historyState: historyState({ hasMore: true, cursor: "c1" }), loadHistory: vi.fn(), loadOlderHistory }))
		await flushPromises()
		await w.find("[data-test=\"history-load-older\"]").trigger("click")
		expect(loadOlderHistory).toHaveBeenCalledTimes(1)
	})

	it("a context without historyState still shows the empty line and offers nothing older", async () => {
		const w = await render(ctx())
		await flushPromises()
		expect(w.text()).toContain(HISTORY_EMPTY)
		expect(w.find("[data-test=\"history-more\"]").exists()).toBe(false)
		expect(w.find("[data-test=\"history-load-older\"]").exists()).toBe(false)
	})

	it("a first read in flight says it is loading rather than empty", async () => {
		const w = await render(ctx({ historyState: historyState({ loaded: false, loading: true }), loadHistory: vi.fn(), loadOlderHistory: vi.fn() }))
		await flushPromises()
		expect(w.find("[data-test=\"history-loading\"]").exists()).toBe(true)
		expect(w.text()).not.toContain(HISTORY_EMPTY)
	})

	it("load older runs appends the older rows below the listed ones, each once, then says the oldest is listed", async () => {
		const row = (id: string) => ({ run_id: id, status: "completed", dry_run: false, mode: "live", simulated: false, node_count: 1, ok_count: 1 })
		const page = (ids: string[], next: string | null) => ({ data: { success: true, message: "", runs: ids.map(row), has_more: next !== null, next_cursor: next } })
		api.runHistory.mockReset()
		api.runHistory.mockResolvedValueOnce(page(["run_new", "run_mid"], "c1"))
		const store = useRunHistory()
		await store.load()
		const w = await render(ctx({ history: store.runs, historyState: store.state, loadHistory: store.load, loadOlderHistory: store.loadOlder }))
		await flushPromises()
		const shown = () => w.findAll("[data-test=\"rb-run-id\"]").map(e => e.text())
		expect(shown()).toEqual(["run_new", "run_mid"])
		api.runHistory.mockResolvedValueOnce(page(["run_mid", "run_old"], null))
		await w.find("[data-test=\"history-load-older\"]").trigger("click")
		await flushPromises()
		expect(api.runHistory).toHaveBeenLastCalledWith(30, undefined, "c1")
		expect(shown()).toEqual(["run_new", "run_mid", "run_old"])
		expect(w.find("[data-test=\"history-load-older\"]").exists()).toBe(false)
		expect(w.find("[data-test=\"history-older-added\"]").text()).toContain("Added 1 older run to the list.")
		expect(w.find("[data-test=\"history-end\"]").text()).toContain(HISTORY_END)
	})
})
