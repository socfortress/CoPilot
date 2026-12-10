/**
 * RB-41: the Library drawer's width follows the window: min(720px, 92% of it), read again on every resize (the panel
 * stays mounted, so a width read once at setup kept a wide window's 720px on a window narrowed since).
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"

vi.mock("../clipboard", () => ({ writeClipboard: async () => true }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("naive-ui", () => {
	const passthrough = (name: string, cls: string) => defineComponent({ name, setup: (_p, { slots }) => () => h("div", { class: cls }, slots.default?.()) })
	return {
		NDrawer: defineComponent({
			name: "NDrawer",
			props: { show: Boolean, width: [Number, String] },
			setup: (p, { slots }) => () => h("div", { class: "n-drawer", "data-width": String(p.width) }, p.show ? slots.default?.() : [])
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
const innerWidth = window.innerWidth
function setWidth(px: number) {
	Object.defineProperty(window, "innerWidth", { configurable: true, value: px })
	window.dispatchEvent(new Event("resize"))
}
beforeEach(() => vi.stubGlobal("ResizeObserver", NoResize))
afterEach(() => {
	vi.unstubAllGlobals()
	setWidth(innerWidth)
})

function ctx() {
	return {
		libraryOpen: ref(false),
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
		cat: null
	}
}

describe("libraryPanel drawer width (RB-41)", () => {
	it("follows the window as it is resized", async () => {
		setWidth(1400)
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: ctx() } } })
		await nextTick()
		expect(w.find(".n-drawer").attributes("data-width")).toBe("720")
		setWidth(700)
		await nextTick()
		expect(w.find(".n-drawer").attributes("data-width")).toBe("644")
		setWidth(1000)
		await nextTick()
		expect(w.find(".n-drawer").attributes("data-width")).toBe("720")
		setWidth(500)
		await nextTick()
		expect(w.find(".n-drawer").attributes("data-width")).toBe("460")
		w.unmount()
	})

	it("binds the reactive width, never a width read once", () => {
		const src = readFileSync(join(__dirname, "..", "LibraryPanel.vue"), "utf-8")
		expect(src).toContain(":width=\"libraryDrawerWidth\"")
		expect(src).toContain("const libraryDrawerWidth = computed(() => drawerWidth(viewportWidth.value, 720))")
		expect(src).not.toContain("window.innerWidth")
	})
})
