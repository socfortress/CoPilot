/**
 * RB-21: in the library's template and saved rows, the More/Less button is no longer nested inside the row's
 * role="button" load control: the control holds the name and description, and More/Less, the tags and the meta line
 * are its siblings. Behaviour is unchanged: a click anywhere on the row loads it (once), Enter/Space on the row loads
 * it, More/Less only toggles (by click or by Enter), and dragging the row still carries `playbooks:<id>`.
 */
import type { VueWrapper } from "@vue/test-utils"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"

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

/** Mounts the panel with every description overflowing, so each row offers More. */
async function render(c: ReturnType<typeof ctx>): Promise<VueWrapper> {
	const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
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
			const w = await render(c)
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

		it(`${id}: a click on the load control or the meta line loads it once; Enter on the row loads it`, async () => {
			const c = ctx()
			const w = await render(c)
			await rowOf(w, id).find(".rb-lib-main").trigger("click")
			expect(c.loadPlaybook).toHaveBeenCalledTimes(1)
			expect(c.loadPlaybook).toHaveBeenLastCalledWith(id)
			await rowOf(w, id).find(".rb-lib-meta").trigger("click")
			expect(c.loadPlaybook).toHaveBeenCalledTimes(2)
			await rowOf(w, id).find(".rb-lib-main").trigger("keydown", { key: "Enter" })
			expect(c.loadPlaybook).toHaveBeenCalledTimes(3)
			await rowOf(w, id).find(".rb-lib-main").trigger("keydown", { key: " " })
			expect(c.loadPlaybook).toHaveBeenCalledTimes(4)
			w.unmount()
		})

		it(`${id}: dragging the row still carries playbooks:<id>`, async () => {
			const w = await render(ctx())
			const data: Record<string, string> = {}
			const dataTransfer = { setData: (k: string, v: string) => (data[k] = v), effectAllowed: "" }
			await rowOf(w, id).trigger("dragstart", { dataTransfer })
			expect(Object.values(data)).toContain(`playbooks:${id}`)
			w.unmount()
		})
	}
})
