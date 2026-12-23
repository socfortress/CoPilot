/**
 * RB-31 on the library page: a library read that failed with nothing held says so above the list of every entry that
 * lists playbooks (the server's message, as text) with Retry (cat.reload("library")), never "No starter templates." /
 * "No saved playbooks yet."; a successful empty answer still says those (the templates' line under the navigation's
 * Templates label, the saved playbooks' in their entry); a failed re-read over a list still held says it couldn't
 * refresh above the rows; a read in flight says it is loading; an older context without the state reads as before.
 */
import type { LibraryLoadState } from "../libraryLoad"
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { LIBRARY_LOAD_FAILED, LIBRARY_REFRESH_FAILED, LIBRARY_STALE_NOTE } from "../libraryLoad"
import LibraryPanel from "../LibraryPanel.vue"
import { ENTRY, navEntries, openEntry, openPreview, PreviewStub, sectionHeads } from "./libraryPage"

const api = vi.hoisted(() => ({ runHistory: vi.fn() }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", { class: "brk" }, String(p.text)) })
}))
vi.mock("../ShuffleUsecases.vue", () => ({
	default: defineComponent({ name: "ShuffleUsecases", props: { live: Object, search: String }, setup: () => () => h("div", { class: "usecases-stub" }) })
}))
vi.mock("naive-ui", () => {
	const passthrough = (name: string, cls: string) => defineComponent({ name, setup: (_p, { slots }) => () => h("div", { class: cls }, slots.default?.()) })
	return {
		NDrawer: passthrough("NDrawer", "n-drawer"),
		NDrawerContent: passthrough("NDrawerContent", "n-drawer-content"),
		NTabs: passthrough("NTabs", "n-tabs"),
		NTabPane: defineComponent({ name: "NTabPane", props: { name: String, tab: String }, setup: (p, { slots }) => () => h("div", { class: "n-tabpane", "data-pane": p.name }, slots.default?.()) }),
		NTag: passthrough("NTag", "n-tag"),
		NInput: defineComponent({
			name: "NInput",
			props: { value: String, size: String, placeholder: String, clearable: Boolean },
			setup: () => () => h("input", { class: "n-input-stub" })
		}),
		NButton: defineComponent({
			name: "NButton",
			props: { disabled: Boolean, loading: Boolean, size: String, tertiary: Boolean },
			emits: ["click"],
			setup: (p, { slots, emit }) => () =>
				h("button", { "class": "n-button-stub", "disabled": p.disabled, "data-loading": p.loading ? "true" : "false", "onClick": () => emit("click") }, slots.default?.())
		}),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

const ROW = { id: "7", name: "Contain host", description: "", tags: [], node_count: 2, created_by: "ana", updated_at: null, customer_code: null }

function ctx(over: Record<string, unknown> = {}, cat: Record<string, unknown> | null = null) {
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
		...(cat ? { cat } : {}),
		...over
	}
}
function catWith(state: { held: boolean; loading: boolean; error: string | null }) {
	return { libraryLoad: ref(state), reload: vi.fn(async () => {}) }
}
function render(c: Record<string, unknown>) {
	return mount(LibraryPanel, { global: { provide: { [BuilderKey]: c }, stubs: { LibraryPreview: PreviewStub } } })
}
/** The navigation column (the templates' loading and empty lines) and the open entry's list. */
const nav = (w: ReturnType<typeof render>) => w.find(".rb-lib-nav")
const list = (w: ReturnType<typeof render>) => w.find(".rb-lib-list")

describe("libraryPanel when the library read failed (RB-31)", () => {
	it("shows the error with Retry above the list, never the empty lines; Retry reads the library again", async () => {
		const cat = catWith({ held: false, loading: false, error: "Database unavailable" })
		const w = render(ctx({}, cat))
		await flushPromises()
		// nothing is held: the page opens on the saved playbooks, with no scenario to list
		expect(navEntries(w).map(e => e.key)).toEqual(["saved", "runs", "usecases"])
		expect(list(w).findAll("[data-test=\"library-error\"]")).toHaveLength(1)
		expect(list(w).find("[data-test=\"library-error\"]").text()).toContain(`${LIBRARY_LOAD_FAILED}: Database unavailable`)
		expect(list(w).find("[data-test=\"library-error\"]").attributes("role")).toBe("alert")
		// no empty section head under the note, and neither empty line
		expect(sectionHeads(w)).toEqual([])
		expect(w.text()).not.toContain("No starter templates.")
		expect(w.text()).not.toContain("No saved playbooks yet.")
		await list(w).find("[data-test=\"library-retry\"]").trigger("click")
		expect(cat.reload).toHaveBeenCalledWith("library")
		expect(cat.reload).toHaveBeenCalledTimes(1)
		// Recent runs has its own read: the library's failure is not said there
		await openEntry(w, ENTRY.runs)
		expect(w.find("[data-test=\"library-error\"]").exists()).toBe(false)
	})

	it("a successful empty answer still says there is nothing, with no error", async () => {
		const w = render(ctx({}, catWith({ held: true, loading: false, error: null })))
		await flushPromises()
		expect(nav(w).text()).toContain("No starter templates.")
		expect(list(w).text()).toContain("No saved playbooks yet.")
		expect(sectionHeads(w)).toEqual(["Saved playbooks · 0"])
		expect(w.find("[data-test=\"library-error\"]").exists()).toBe(false)
		expect(w.find("[data-test=\"library-stale\"]").exists()).toBe(false)
	})

	it("a stale list held after a failed re-read says it couldn't refresh, above its rows", async () => {
		const cat = catWith({ held: true, loading: false, error: "Timed out after 60 s" })
		const w = render(
			ctx({ savedPlaybooks: ref([ROW]), filteredSavedPlaybooks: ref([ROW]), templates: ref([{ ...ROW, id: "template:t" }]), filteredTemplates: ref([{ ...ROW, id: "template:t" }]) }, cat)
		)
		await flushPromises()
		const saved = list(w)
		const stale = saved.find("[data-test=\"library-stale\"]")
		expect(stale.text()).toContain(`${LIBRARY_REFRESH_FAILED}: Timed out after 60 s. ${LIBRARY_STALE_NOTE}`)
		expect(stale.attributes("role")).toBe("status")
		expect(saved.text()).toContain("Contain host")
		expect(saved.find("[data-test=\"library-error\"]").exists()).toBe(false)
		// the note sits above the rows
		const html = saved.html()
		expect(html.indexOf("library-stale")).toBeLessThan(html.indexOf("Contain host"))
		await stale.find("[data-test=\"library-stale-retry\"]").trigger("click")
		expect(cat.reload).toHaveBeenCalledWith("library")
		// the template's scenario (it names none: Other) says it too, above its row
		await openEntry(w, ENTRY.other)
		expect(list(w).find("[data-test=\"library-stale\"]").exists()).toBe(true)
		expect(list(w).findAll(".rb-lib-item")).toHaveLength(1)
	})

	it("a first read in flight says it is loading, never empty nor failed", async () => {
		const w = render(ctx({ libraryLoading: ref(true) }, catWith({ held: false, loading: true, error: null })))
		await flushPromises()
		expect(nav(w).text()).toContain("Loading starter templates")
		expect(list(w).text()).toContain("Loading saved playbooks")
		expect(w.text()).not.toContain("No saved playbooks yet.")
		expect(w.text()).not.toContain("No starter templates.")
		expect(w.find("[data-test=\"library-error\"]").exists()).toBe(false)
	})

	it("an older context without the library's state reads as before", async () => {
		const w = render(ctx())
		await flushPromises()
		expect(nav(w).text()).toContain("No starter templates.")
		expect(list(w).text()).toContain("No saved playbooks yet.")
		expect(w.find("[data-test=\"library-error\"]").exists()).toBe(false)
	})
})

describe("libraryPanel while a Retry is in flight, and the Shuffle rows (RB-31)", () => {
	it("keeps the failure and its Retry mounted while the Retry reads, the button showing it works", async () => {
		const state = ref<LibraryLoadState>({ held: false, loading: false, error: "Database unavailable" })
		const cat = { libraryLoad: state, reload: vi.fn(async () => {}) }
		const loading = ref(false)
		const w = render(ctx({ libraryLoading: loading }, cat))
		await flushPromises()
		const retry = () => list(w).find("[data-test=\"library-retry\"]")
		expect(retry().attributes("data-loading")).toBe("false")
		// the Retry is pressed: the read is in flight, the note (and the button holding focus) stays
		state.value = { held: false, loading: true, error: "Database unavailable" }
		loading.value = true
		await flushPromises()
		expect(retry().exists()).toBe(true)
		expect(retry().attributes("data-loading")).toBe("true")
		expect(w.text()).not.toContain("Loading saved playbooks")
		expect(w.text()).not.toContain("Loading starter templates")
		// it answers: the note goes, the empty answer is said
		state.value = { held: true, loading: false, error: null }
		loading.value = false
		await flushPromises()
		expect(w.find("[data-test=\"library-error\"]").exists()).toBe(false)
		expect(list(w).text()).toContain("No saved playbooks yet.")
	})

	it("a stale list keeps its note while its Retry reads", async () => {
		const state = ref<LibraryLoadState>({ held: true, loading: true, error: "Timed out after 60 s" })
		const w = render(ctx({ savedPlaybooks: ref([ROW]), filteredSavedPlaybooks: ref([ROW]) }, { libraryLoad: state, reload: vi.fn(async () => {}) }))
		await flushPromises()
		const retry = list(w).find("[data-test=\"library-stale-retry\"]")
		expect(retry.exists()).toBe(true)
		expect(retry.attributes("data-loading")).toBe("true")
	})

	it("a Shuffle row whose customer's re-read failed points at the note's Retry, not at reopening the library", async () => {
		const TPL = {
			...ROW,
			id: "template:hive",
			name: "Open a TheHive case",
			is_template: true,
			requires_shuffle_apps: ["TheHive 5"],
			shuffle_available: true,
			shuffle_missing_apps: [],
			shuffle_unready_apps: []
		}
		const state = ref<LibraryLoadState>({ held: true, loading: false, error: "Timed out after 60 s" })
		const cat = {
			libraryLoad: state,
			reload: vi.fn(async () => {}),
			shuffleCustomer: ref<string | null>("globex"),
			libraryListedFor: ref<number | string | null>("acme"),
			libraryCurrent: ref(false),
			credentialChecks: () => null
		}
		const w = render(ctx({ templates: ref([TPL]), filteredTemplates: ref([TPL]) }, cat))
		await flushPromises()
		// no saved playbook: the page opens on the template's scenario (it names none: Other)
		const templates = list(w)
		expect(templates.find("[data-test=\"library-stale\"]").exists()).toBe(true)
		await openPreview(w)
		expect(w.find("[data-test=\"lib-shuffle-checking\"]").text()).toBe("This customer's Shuffle hasn't been checked: use Retry above the list")
		expect(w.text()).not.toContain("reopen the library")
	})
})
