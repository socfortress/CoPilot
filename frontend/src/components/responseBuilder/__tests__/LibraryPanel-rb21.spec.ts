/**
 * RB-21: in the library's template and saved rows, the More/Less button is no longer nested inside the row's
 * role="button" load control: the control holds the name and description, and More/Less and a saved row's facts are its
 * siblings (a template's facts, and every tag, are in the preview). Behaviour is unchanged: a click anywhere on the row loads it (once), Enter/Space on the row loads
 * it, More/Less only toggles (by click or by Enter). The library is a page now: a row is no longer draggable (a
 * sub-playbook block is added from the catalogue), and its Run / Edit / Preview buttons never also load it through the row.
 */
import type { VueWrapper } from "@vue/test-utils"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"
import { ENTRY, openEntry } from "./libraryPage"

vi.mock("../clipboard", () => ({ writeClipboard: async () => true }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", String(p.text)) })
}))
vi.mock("naive-ui", () => {
	const passthrough = (name: string, cls: string) => defineComponent({ name, setup: (_p, { slots }) => () => h("div", { class: cls }, slots.default?.()) })
	return {
		NDrawer: defineComponent({
			name: "NDrawer",
			props: { show: Boolean },
			setup: (p, { slots }) => () => h("div", { class: "n-drawer" }, p.show ? slots.default?.() : [])
		}),
		NDrawerContent: passthrough("NDrawerContent", "n-drawer-content"),
		NTabs: passthrough("NTabs", "n-tabs"),
		NTabPane: passthrough("NTabPane", "n-tabpane"),
		NTag: passthrough("NTag", "n-tag"),
		NInput: defineComponent({ name: "NInput", setup: () => () => h("input") }),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeEach(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("requestAnimationFrame", undefined)
})
afterEach(() => vi.unstubAllGlobals())

const DESC = "Block the alert's IP on the customer's network tool, then record what was done on the alert."

function row(id: string, isTemplate: boolean) {
	return {
		id,
		name: `Playbook ${id}`,
		description: DESC,
		tags: ["containment"],
		customer_code: isTemplate ? null : "acme",
		enabled: true,
		is_template: isTemplate,
		node_count: 3,
		suggested: false,
		created_by: isTemplate ? null : "ana",
		updated_at: null
	}
}

function ctx() {
	const templates = ref([row("template:a", true)])
	const saved = ref([row("p1", false)])
	return {
		libraryOpen: ref(true),
		librarySearch: ref(""),
		templates,
		savedPlaybooks: saved,
		filteredTemplates: templates,
		filteredSavedPlaybooks: saved,
		libraryLoading: ref(false),
		history: ref([]),
		loadPlaybook: vi.fn(),
		deletePlaybook: vi.fn(),
		canDeletePlaybook: () => true,
		openRun: vi.fn(),
		runAge: () => "",
		cat: null
	}
}

/** The navigation entry that lists a row: the saved playbooks, or the template's scenario (it names none: Other). */
const ENTRY_OF: Record<string, string> = { "template:a": ENTRY.other, "p1": ENTRY.saved }

/** Mounts the page on the entry that lists `id`, with every description overflowing, so each row offers More. */
async function render(c: ReturnType<typeof ctx>, id: string): Promise<VueWrapper> {
	const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	await nextTick()
	await openEntry(w, ENTRY_OF[id])
	await nextTick()
	for (const d of w.findAll("[data-pb-id]")) {
		Object.defineProperty(d.element, "scrollHeight", { value: 67, configurable: true })
		Object.defineProperty(d.element, "clientHeight", { value: 50, configurable: true })
	}
	window.dispatchEvent(new Event("resize"))
	await nextTick()
	return w
}

function rowOf(w: VueWrapper, id: string) {
	const item = w.findAll(".rb-lib-item").find(i => i.find(`[data-pb-id='${id}']`).exists())
	if (!item) throw new Error(`no row ${id}`)
	return item
}

describe("libraryPanel rows (RB-21)", () => {
	for (const id of ["template:a", "p1"]) {
		it(`${id}: More/Less is not inside the row's role=button, and only toggles`, async () => {
			const c = ctx()
			const w = await render(c, id)
			const item = rowOf(w, id)
			const more = item.find(".rb-lib-more")
			expect(more.exists()).toBe(true)
			expect(more.element.closest("[role='button']")).toBeNull()
			// the load control holds the name and description only; the tags and meta are its siblings
			const main = item.find(".rb-lib-main")
			expect(main.attributes("role")).toBe("button")
			expect(main.find(".rb-lib-name").exists()).toBe(true)
			expect(main.find(".rb-lib-desc").exists()).toBe(true)
			expect(main.find(".rb-lib-tags").exists()).toBe(false)
			expect(main.find(".rb-lib-meta").exists()).toBe(false)
			expect(main.find("button").exists()).toBe(false)
			expect(item.find(".rb-lib-body > .rb-lib-more").exists()).toBe(true)

			await more.trigger("click")
			expect(c.loadPlaybook).not.toHaveBeenCalled()
			expect(rowOf(w, id).find(".rb-lib-more").text()).toBe("Less")
			await rowOf(w, id).find(".rb-lib-more").trigger("keydown", { key: "Enter" })
			expect(c.loadPlaybook).not.toHaveBeenCalled()
			w.unmount()
		})

		it(`${id}: a click on the load control or beside it loads it once; Enter on the row loads it`, async () => {
			const c = ctx()
			const w = await render(c, id)
			await rowOf(w, id).find(".rb-lib-main").trigger("click")
			expect(c.loadPlaybook).toHaveBeenCalledTimes(1)
			expect(c.loadPlaybook).toHaveBeenLastCalledWith(id)
			// beside the control: the saved row's facts, the template row's tile
			await rowOf(w, id).find(id === "p1" ? ".rb-lib-meta" : ".rb-lib-tile").trigger("click")
			expect(c.loadPlaybook).toHaveBeenCalledTimes(2)
			await rowOf(w, id).find(".rb-lib-main").trigger("keydown", { key: "Enter" })
			expect(c.loadPlaybook).toHaveBeenCalledTimes(3)
			await rowOf(w, id).find(".rb-lib-main").trigger("keydown", { key: " " })
			expect(c.loadPlaybook).toHaveBeenCalledTimes(4)
			w.unmount()
		})

		it(`${id}: the row is not draggable (the library is a page; the canvas is not under it)`, async () => {
			const w = await render(ctx(), id)
			expect(rowOf(w, id).attributes("draggable")).toBeUndefined()
			w.unmount()
		})
	}
})
