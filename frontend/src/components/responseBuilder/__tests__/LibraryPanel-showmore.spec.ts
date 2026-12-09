/**
 * SH11 (a, b): the library drawer's description show-more. A description that fits its three lines exactly is capped
 * but never faded (its last line stays readable) and offers no More; one that overflows is faded and offers More. The
 * drawer renders its content only once opened and the rows arrive after the list loads, so the panel observes its
 * container and every description (a ResizeObserver, one measure per frame) and measures again when the listed rows
 * change: More appears without a window resize. Unmounting disconnects the observer and cancels a pending frame.
 */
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
		// like naive's drawer: its content is rendered only while it is shown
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

interface FakeObserver {
	cb: () => void
	targets: Set<Element>
	disconnects: number
}
const observers: FakeObserver[] = []
let frames = new Map<number, () => void>()
let nextFrame = 1
const cancelled: number[] = []

class FakeResizeObserver {
	state: FakeObserver
	constructor(cb: () => void) {
		this.state = { cb, targets: new Set(), disconnects: 0 }
		observers.push(this.state)
	}

	observe(el: Element) {
		this.state.targets.add(el)
	}

	unobserve(el: Element) {
		this.state.targets.delete(el)
	}

	disconnect() {
		this.state.disconnects++
		this.state.targets.clear()
	}
}

function flushFrames() {
	const pending = [...frames.values()]
	frames = new Map()
	for (const f of pending) f()
}

beforeEach(() => {
	observers.length = 0
	cancelled.length = 0
	frames = new Map()
	vi.stubGlobal("ResizeObserver", FakeResizeObserver)
	vi.stubGlobal("requestAnimationFrame", (cb: () => void) => {
		const id = nextFrame++
		frames.set(id, cb)
		return id
	})
	vi.stubGlobal("cancelAnimationFrame", (id: number) => {
		cancelled.push(id)
		frames.delete(id)
	})
})
afterEach(() => vi.unstubAllGlobals())

const DESC = "Block the alert's IP on the customer's network tool, then record what was done on the alert."

function tpl(id: string, description = DESC) {
	return { id, name: `Template ${id}`, description, tags: [], customer_code: null, enabled: true, is_template: true, node_count: 3, suggested: false, created_by: null, updated_at: null }
}

function ctx(open = true) {
	const templates = ref([tpl("template:a")])
	return {
		libraryOpen: ref(open),
		librarySearch: ref(""),
		templates,
		savedPlaybooks: ref([]),
		filteredTemplates: templates,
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

function heights(el: Element, scroll: number, client: number) {
	Object.defineProperty(el, "scrollHeight", { value: scroll, configurable: true })
	Object.defineProperty(el, "clientHeight", { value: client, configurable: true })
}

function render(c: ReturnType<typeof ctx>) {
	return mount(LibraryPanel, { global: { provide: { [BuilderKey]: c } } })
}

describe("libraryPanel: description show-more (SH11)", () => {
	it("a description that fits its three lines exactly is capped but not faded, and offers no More", async () => {
		const w = render(ctx())
		await nextTick()
		const desc = w.find("[data-pb-id='template:a']")
		heights(desc.element, 50, 50)
		window.dispatchEvent(new Event("resize"))
		await nextTick()
		expect(desc.classes()).toContain("clamped")
		expect(desc.classes()).not.toContain("faded")
		expect(w.find(".rb-lib-more").exists()).toBe(false)
		w.unmount()
	})

	it("one that overflows is faded and offers More; More shows it whole", async () => {
		const w = render(ctx())
		await nextTick()
		const desc = w.find("[data-pb-id='template:a']")
		heights(desc.element, 67, 50)
		window.dispatchEvent(new Event("resize"))
		await nextTick()
		expect(desc.classes()).toEqual(expect.arrayContaining(["clamped", "faded"]))
		const more = w.find(".rb-lib-more")
		expect(more.text()).toBe("More")
		await more.trigger("click")
		const open = w.find("[data-pb-id='template:a']")
		expect(open.classes()).not.toContain("clamped")
		expect(open.classes()).not.toContain("faded")
		expect(w.find(".rb-lib-more").text()).toBe("Less")
		w.unmount()
	})

	it("a drawer opened after mount observes its descriptions and shows More with no window resize", async () => {
		const c = ctx(false)
		const w = render(c)
		await nextTick()
		expect(w.find("[data-pb-id]").exists()).toBe(false)
		c.libraryOpen.value = true
		await nextTick()
		await nextTick()
		await nextTick()
		const desc = w.find("[data-pb-id='template:a']")
		expect(desc.exists()).toBe(true)
		const ro = observers[0]
		expect(ro).toBeDefined()
		expect(ro.targets.has(desc.element)).toBe(true)
		// the layout settles only now: the observer's callback measures (once per frame)
		heights(desc.element, 67, 50)
		ro.cb()
		ro.cb()
		expect(frames.size).toBe(1)
		flushFrames()
		await nextTick()
		expect(w.find(".rb-lib-more").exists()).toBe(true)
		expect(w.find("[data-pb-id='template:a']").classes()).toContain("faded")
		w.unmount()
	})

	it("a changed list is observed and measured again: a new overflowing row gets More with no resize", async () => {
		const c = ctx()
		const w = render(c)
		await nextTick()
		await nextTick()
		expect(w.find(".rb-lib-more").exists()).toBe(false)
		// jsdom has no layout: report the overflow for every description before the new row renders
		const proto = HTMLElement.prototype
		const scroll = Object.getOwnPropertyDescriptor(proto, "scrollHeight")
		const client = Object.getOwnPropertyDescriptor(proto, "clientHeight")
		Object.defineProperty(proto, "scrollHeight", { configurable: true, get: () => 67 })
		Object.defineProperty(proto, "clientHeight", { configurable: true, get: () => 50 })
		try {
			c.filteredTemplates.value = [tpl("template:b", "Disable the alert's user in the customer's IAM, then note it on the alert.")]
			await nextTick()
			await nextTick()
			await nextTick()
			expect(w.find("[data-pb-id='template:b']").exists()).toBe(true)
			expect(w.find(".rb-lib-more").exists()).toBe(true)
			expect(observers[0].targets.has(w.find("[data-pb-id='template:b']").element)).toBe(true)
		} finally {
			if (scroll) Object.defineProperty(proto, "scrollHeight", scroll)
			else Reflect.deleteProperty(proto, "scrollHeight")
			if (client) Object.defineProperty(proto, "clientHeight", client)
			else Reflect.deleteProperty(proto, "clientHeight")
		}
		w.unmount()
	})

	it("unmounting disconnects the observer and cancels a pending frame", async () => {
		const w = render(ctx())
		await nextTick()
		await nextTick()
		const ro = observers[0]
		ro.cb()
		const pending = [...frames.keys()]
		expect(pending).toHaveLength(1)
		const before = ro.disconnects
		w.unmount()
		expect(ro.disconnects).toBeGreaterThan(before)
		expect(cancelled).toContain(pending[0])
	})
})
