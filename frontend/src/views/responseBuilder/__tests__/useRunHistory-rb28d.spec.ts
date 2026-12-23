/**
 * RB-28D: since RB-28 the server drops the runs a caller may no longer view from each history page, so a page can come
 * back shorter than the limit (or empty) while `has_more` is still true. That is normal: the history keeps paging (on
 * load, through empty first pages; on Load older, through short or empty pages up to OLDER_TARGET_ROWS or
 * MAX_PAGES_PER_LOAD), keeps offering Load older while there is more, and never says "No runs yet." while has_more.
 */
import type { RunHistoryState } from "@/components/responseBuilder/runHistory"
import type { RunHistoryItem } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { ENTRY, openEntry } from "@/components/responseBuilder/__tests__/libraryPage"
import LibraryPanel from "@/components/responseBuilder/LibraryPanel.vue"
import {
	emptyHistoryState,
	HISTORY_EMPTY,
	HISTORY_NONE_YET,
	HISTORY_PAGE_LIMIT,
	historyView,
	MAX_PAGES_PER_LOAD,
	OLDER_TARGET_ROWS
} from "@/components/responseBuilder/runHistory"
import { BuilderKey } from "../useBuilder"
import { useRunHistory } from "../useRunHistory"

const api = vi.hoisted(() => ({ runHistory: vi.fn() }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("@/components/responseBuilder/Breakable.vue", () => ({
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

function run(id: string): RunHistoryItem {
	return { run_id: id, status: "completed", dry_run: false, mode: "live", simulated: false, node_count: 1, ok_count: 1 }
}
function runs(prefix: string, n: number): RunHistoryItem[] {
	return Array.from({ length: n }, (_v, i) => run(`${prefix}${i}`))
}
function page(rows: RunHistoryItem[], next: string | null = null) {
	return { data: { success: true, message: "", runs: rows, has_more: next !== null, next_cursor: next } }
}
function cursors(from = 0): (string | undefined)[] {
	return api.runHistory.mock.calls.slice(from).map(c => c[2])
}

beforeEach(() => {
	api.runHistory.mockReset()
})

describe("short pages while has_more (RB-28D)", () => {
	it("a first page shorter than the limit with has_more keeps Load older and is never empty", async () => {
		expect(3).toBeLessThan(HISTORY_PAGE_LIMIT)
		api.runHistory.mockResolvedValueOnce(page(runs("a", 3), "c1"))
		const h = useRunHistory()
		await h.load()
		expect(api.runHistory).toHaveBeenCalledTimes(1)
		expect(h.state).toMatchObject({ hasMore: true, cursor: "c1", loaded: true })
		const view = historyView(h.state, h.runs.value.length)
		expect(view).toMatchObject({ canLoadOlder: true, empty: false, noneYet: false, end: false })
	})

	it("an empty first page with has_more pages on until a run is found", async () => {
		api.runHistory
			.mockResolvedValueOnce(page([], "c1"))
			.mockResolvedValueOnce(page([], "c2"))
			.mockResolvedValueOnce(page(runs("a", 2), "c3"))
		const h = useRunHistory()
		await h.load()
		expect(cursors()).toEqual([undefined, "c1", "c2"])
		expect(h.runs.value.map(r => r.run_id)).toEqual(["a0", "a1"])
		expect(historyView(h.state, h.runs.value.length)).toMatchObject({ canLoadOlder: true, empty: false })
	})

	it("every page read empty with has_more: 'none yet' and Load older, never 'No runs yet.'", async () => {
		for (let i = 0; i < MAX_PAGES_PER_LOAD; i++) api.runHistory.mockResolvedValueOnce(page([], `c${i + 1}`))
		const h = useRunHistory()
		await h.load()
		expect(api.runHistory).toHaveBeenCalledTimes(MAX_PAGES_PER_LOAD)
		expect(h.runs.value).toEqual([])
		expect(h.state.hasMore).toBe(true)
		expect(historyView(h.state, 0)).toMatchObject({ noneYet: true, empty: false, canLoadOlder: true })
	})

	it("load older pages through short and empty pages with each next cursor until OLDER_TARGET_ROWS were added", async () => {
		api.runHistory.mockResolvedValueOnce(page(runs("a", 4), "c1"))
		const h = useRunHistory("decidable")
		await h.load()
		api.runHistory
			.mockResolvedValueOnce(page(runs("b", 2), "c2"))
			.mockResolvedValueOnce(page([], "c3"))
			.mockResolvedValueOnce(page(runs("d", 3), "c4"))
			.mockResolvedValueOnce(page(runs("e", 6), "c5"))
		await h.loadOlder()
		expect(cursors(1)).toEqual(["c1", "c2", "c3", "c4"])
		expect(api.runHistory.mock.calls.slice(1).every(c => c[1] === "decidable")).toBe(true)
		expect(h.state.olderAdded).toBe(11)
		expect(h.state.olderAdded).toBeGreaterThanOrEqual(OLDER_TARGET_ROWS)
		expect(h.state).toMatchObject({ hasMore: true, cursor: "c5", endReached: false })
		expect(historyView(h.state, h.runs.value.length)).toMatchObject({ canLoadOlder: true, end: false })
	})

	it("load older stops at MAX_PAGES_PER_LOAD; having added nothing while has_more it still offers Load older, never the end", async () => {
		api.runHistory.mockResolvedValueOnce(page(runs("a", 2), "c1"))
		const h = useRunHistory()
		await h.load()
		for (let i = 0; i < MAX_PAGES_PER_LOAD; i++) api.runHistory.mockResolvedValueOnce(page([], `d${i}`))
		await h.loadOlder()
		expect(api.runHistory).toHaveBeenCalledTimes(1 + MAX_PAGES_PER_LOAD)
		expect(h.state.olderAdded).toBe(0)
		expect(h.state).toMatchObject({ hasMore: true, endReached: false, cursor: `d${MAX_PAGES_PER_LOAD - 1}` })
		const view = historyView(h.state, h.runs.value.length)
		expect(view).toMatchObject({ canLoadOlder: true, end: false, empty: false })
	})
})

describe("libraryPanel while pages come back short (RB-28D)", () => {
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

	it("no runs listed but has_more: the none-yet line and Load older, never 'No runs yet.'", async () => {
		const loadOlderHistory = vi.fn()
		const w = mount(LibraryPanel, {
			global: { provide: { [BuilderKey]: ctx({ historyState: historyState({ hasMore: true, cursor: "c" }), loadHistory: vi.fn(), loadOlderHistory }) } }
		})
		await openEntry(w, ENTRY.runs)
		await flushPromises()
		// older runs can still be loaded: the count says there are more than the ones listed
		expect(w.find('[data-test="lib-nav"][data-key="runs"] [data-test="lib-nav-count"]').text()).toBe("0+")
		expect(w.text()).not.toContain(HISTORY_EMPTY)
		expect(w.find("[data-test=\"history-none-yet\"]").text()).toContain(HISTORY_NONE_YET)
		await w.find("[data-test=\"history-load-older\"]").trigger("click")
		expect(loadOlderHistory).toHaveBeenCalledTimes(1)
	})

	it("only once nothing more is left does it say 'No runs yet.'", async () => {
		const w = mount(LibraryPanel, {
			global: { provide: { [BuilderKey]: ctx({ historyState: historyState({ hasMore: false, cursor: null }), loadHistory: vi.fn(), loadOlderHistory: vi.fn() }) } }
		})
		await openEntry(w, ENTRY.runs)
		await flushPromises()
		expect(w.find('[data-test="lib-nav"][data-key="runs"] [data-test="lib-nav-count"]').text()).toBe("0")
		expect(w.text()).toContain(HISTORY_EMPTY)
		expect(w.find("[data-test=\"history-load-older\"]").exists()).toBe(false)
	})
})
